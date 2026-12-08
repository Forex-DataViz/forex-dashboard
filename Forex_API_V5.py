import os
import json
import re
import time
import requests
import pandas as pd
from pathlib import Path
from calendar import month_abbr, month_name
from io import StringIO
import gspread
from oauth2client.service_account import ServiceAccountCredentials

from forex.dataset import COLUMNS, publish_snapshot
from forex.dates import get_latest_date
from forex.sheets import dataframe_to_rows
from forex.indicators import FIELDS, POLICY, RESERVES, observation
from forex.policy import BIS_URL, effective_policy_rates, policy_observations, read_bis_bulk

start_time = time.perf_counter()

# ─────────────────────────────────────────
# API KEYS
# ─────────────────────────────────────────
EIA_KEY = os.environ.get("EIA_API_KEY")
FRED_KEY = os.environ.get("FRED_API_KEY")

if not EIA_KEY:
    raise RuntimeError("Missing EIA_API_KEY environment variable.")

if not FRED_KEY:
    raise RuntimeError("Missing FRED_API_KEY environment variable.")

# ─────────────────────────────────────────
# GET LATEST FOREX DATE
# ─────────────────────────────────────────
latest = get_latest_date()

if latest is None:
    raise Exception("No latest forex data available.")

# ─────────────────────────────────────────
# FOREX - Daily USD/PHP only
# ─────────────────────────────────────────
print("Fetching Daily Forex...")

url_usd = f"https://api.frankfurter.app/1999-12-30..{latest}?from=USD&to=PHP"

fx_response = requests.get(url_usd, timeout=30)
fx_response.raise_for_status()
df_usd = pd.DataFrame.from_dict(
    fx_response.json()["rates"], orient="index"
).rename(columns={"PHP": "USD_to_PHP"})

df_fx = df_usd.copy()
df_fx.index = pd.to_datetime(df_fx.index)
df_fx["Year"] = df_fx.index.year

# ─────────────────────────────────────────
# WORLD BANK DATA
# ─────────────────────────────────────────
def world_bank(country, indicator, col_name):
    print(f"Fetching World Bank: {col_name}...")

    url = (
        f"https://api.worldbank.org/v2/country/{country}"
        f"/indicator/{indicator}?format=json&per_page=20000"
    )

    try:
        data = requests.get(url, timeout=30).json()[1]

        return pd.DataFrame([
            {"Year": int(d["date"]), col_name: d["value"]}
            for d in data if d["value"] is not None
        ]).set_index("Year")

    except (requests.RequestException, KeyError, TypeError, ValueError, IndexError):
        raise RuntimeError(f"Source fetch failed for {col_name}.") from None

GDP_IND = "NY.GDP.MKTP.KD.ZG"
FDI_IND = "BX.KLT.DINV.CD.WD"
CPI_IND = "FP.CPI.TOTL.ZG"

wb_data = [
    world_bank("US", GDP_IND, "US_GDP"),
    world_bank("PH", GDP_IND, "PH_GDP"),
    world_bank("US", FDI_IND, "US_FDI"),
    world_bank("PH", FDI_IND, "PH_FDI"),
    world_bank("US", CPI_IND, "US_Inflation"),
    world_bank("PH", CPI_IND, "PH_Inflation"),
]

wb_final = pd.concat(wb_data, axis=1)

# ─────────────────────────────────────────
# EIA OIL PRICES
# ─────────────────────────────────────────
def get_oil_prices():
    print("Fetching EIA Oil Prices...")

    url = (
        f"https://api.eia.gov/v2/petroleum/pri/spt/data/"
        f"?api_key={EIA_KEY}"
        f"&frequency=monthly"
        f"&data[0]=value"
        f"&facets[series][]=RBRTE"
        f"&start=2000-01"
        f"&sort[0][column]=period"
        f"&sort[0][direction]=asc"
        f"&offset=0&length=5000"
    )

    try:
        response = requests.get(url, timeout=30).json()
        records = response["response"]["data"]

        df = pd.DataFrame([
            {"Date": r["period"], "Brent_Crude_Oil_Price": r["value"]}
            for r in records if r["value"] is not None
        ])

        df["Date"] = pd.to_datetime(df["Date"])
        df = df.set_index("Date")

        return df

    except (requests.RequestException, KeyError, TypeError, ValueError):
        raise RuntimeError("EIA source fetch failed.") from None

# ─────────────────────────────────────────
# FRED US POLICY RATE
# ─────────────────────────────────────────
def get_fred(series_id, col_name):
    print(f"Fetching FRED: {col_name}...")

    url = (
        f"https://api.stlouisfed.org/fred/series/observations"
        f"?series_id={series_id}"
        f"&api_key={FRED_KEY}"
        f"&file_type=json"
        f"&observation_start=2000-01-01"
    )

    try:
        response = requests.get(url, timeout=30).json()

        if "observations" not in response:
            raise ValueError(f"No observations for {col_name}.")

        records = response["observations"]

        df = pd.DataFrame([
            {"Date": r["date"], col_name: float(r["value"])}
            for r in records if r["value"] != "."
        ])

        df["Date"] = pd.to_datetime(df["Date"])
        df = df.set_index("Date")
        df = df.resample("ME").mean()

        return df

    except (requests.RequestException, KeyError, TypeError, ValueError, IndexError):
        raise RuntimeError(f"Source fetch failed for {col_name}.") from None

oil = get_oil_prices()
us_rate = get_fred("FEDFUNDS", "US_Policy_Rate")

# ─────────────────────────────────────────
# BSP POLICY RATE
# ─────────────────────────────────────────
retrieved = pd.Timestamp.now(tz="UTC").date().isoformat()
bis_response = requests.get(BIS_URL, timeout=90)
bis_response.raise_for_status()
policy_rows = policy_observations(
    "MonetaryPolicyDecisions.xlsx", read_bis_bulk(bis_response.content), retrieved,
)

# ─────────────────────────────────────────
# BSP GIR
# ─────────────────────────────────────────
def parse_bsp_gir_rows(rows, gir_column):
    """Read reserves from the identified GIR column and the period cells to its left."""
    months = {
        label.lower(): number
        for number in range(1, 13)
        for label in (month_name[number], month_abbr[number])
    }
    observations = {}
    year = None
    for row in rows:
        period_cells = [str(cell).strip() for cell in row[:gir_column]]
        row_year = next(
            (match for cell in period_cells
             if (match := re.fullmatch(r"((?:19|20)[0-9]{2})(?:[.]0+)?", cell))),
            None,
        )
        if row_year:
            year = int(row_year[1])
        if year is None:
            continue

        month = next(
            (months[name] for cell in period_cells if cell
             if (name := cell.lower().split()[0].rstrip(".")) in months),
            None,
        )
        if month is None and row_year is None:
            continue

        value = str(row[gir_column]).strip().replace(",", "")
        if not re.fullmatch(r"[0-9]+(?:[.][0-9]+)?", value):
            continue

        # The source is in millions of USD. The dashboard uses billions.
        period = (year, month or 12)
        if month is not None or period not in observations:
            observations[period] = round(float(value) / 1000, 4)

    return observations


def get_bsp_monthly_gir():
    print("Fetching BSP Monthly GIR data...", flush=True)
    url = "https://www.bsp.gov.ph/Statistics/sdds/table12_data.aspx"
    response = requests.get(url, timeout=30)
    response.raise_for_status()

    for table in pd.read_html(StringIO(response.text), header=None):
        rows = list(table.itertuples(index=False, name=None))
        header = list(table.columns)
        if isinstance(table.columns, pd.MultiIndex):
            header = list(zip(*header))
        else:
            header = [header]
        rows = [*header, *rows]
        for index, row in enumerate(rows):
            gir_column = next(
                (column for column, cell in enumerate(row)
                 if str(cell).strip().upper() == "GIR"),
                None,
            )
            if gir_column is None:
                continue
            observations = parse_bsp_gir_rows(rows[index + 1:], gir_column)
            if observations:
                series = pd.Series(
                    {pd.Timestamp(year=year, month=month, day=1): value
                     for (year, month), value in observations.items()},
                    name="BSP_Gross_International_Reserves",
                ).sort_index()
                print(f"Loaded {len(series)} BSP GIR observations through {series.index[-1]:%Y-%m}.")
                frame = series.to_frame()
                frame.attrs["frequency"] = {
                    pd.Timestamp(year=year, month=month, day=1): ("Y" if month == 12 and year < 2025 else "M")
                    for year, month in observations
                }
                return frame

    raise ValueError("BSP GIR table did not contain recognizable dated reserves observations.")


gir_monthly = get_bsp_monthly_gir()

# ─────────────────────────────────────────
# MERGE ALL DATA
# ─────────────────────────────────────────
# Annual and monthly macro series are descriptive reference-period data.
# The dashboard forecast uses only the FX observations.
df = df_fx.join(wb_final, on="Year").drop(columns="Year").sort_index()
fx_months = df.index.to_period("M")
for series in (oil, us_rate, gir_monthly):
    if not series.empty:
        monthly = series.copy()
        monthly.index = monthly.index.to_period("M")
        matched = monthly.reindex(fx_months)
        matched.index = df.index
        df = df.join(matched)

df[POLICY] = effective_policy_rates(pd.DataFrame(policy_rows, columns=FIELDS), df.index)
native_rows = list(policy_rows)
for indicator, series in wb_final.items():
    native_rows.extend(observation(indicator, year, value, retrieved=retrieved)
                       for year, value in series.dropna().items())
for series in (oil, us_rate, gir_monthly):
    for indicator, values in series.items():
        native_rows.extend(
            observation(indicator, date.to_period("M"), value * 1000 if indicator == RESERVES else value,
                        retrieved=retrieved, frequency=series.attrs.get("frequency", {}).get(date))
            for date, value in values.dropna().items()
        )
native = pd.DataFrame(native_rows, columns=FIELDS)

df_wide = df.rename_axis("Date").reset_index()
df_wide["Date"] = df_wide["Date"].dt.strftime("%Y-%m-%d")

df_wide = df_wide[COLUMNS]

# ─────────────────────────────────────────
# GOOGLE SHEETS UPLOAD
# ─────────────────────────────────────────
print("Uploading to Google Sheets...")

scope = [
    "https://spreadsheets.google.com/feeds",
    "https://www.googleapis.com/auth/drive"
]

creds_env = os.environ.get("GOOGLE_CREDENTIALS")

def update_sheet(title, dataframe):
    if creds_env:
        credentials = ServiceAccountCredentials.from_json_keyfile_dict(json.loads(creds_env), scope)
    else:
        credentials = ServiceAccountCredentials.from_json_keyfile_name("credentials.json", scope)
    spreadsheet = gspread.authorize(credentials).open("PH Forex Dashboard")
    try:
        sheet = spreadsheet.worksheet(title)
    except gspread.WorksheetNotFound:
        sheet = spreadsheet.add_worksheet(
            title=title, rows="100000", cols="30"
        )

    rows = [dataframe.columns.tolist(), *dataframe_to_rows(dataframe)]
    if sheet.row_count < len(rows) or sheet.col_count < len(rows[0]):
        sheet.resize(rows=max(sheet.row_count, len(rows)), cols=max(sheet.col_count, len(rows[0])))
    sheet.update(range_name="A1", values=rows, raw=True)
    print(f"Updated {title} with {len(dataframe)} FX observations.")


changed = publish_snapshot(Path(__file__).resolve().parent, df_wide, native, latest,
                           upload=lambda frame: update_sheet("FX_WIDE", frame))
print("Published FX and indicator snapshot." if changed else "Snapshot unchanged.")

# ─────────────────────────────────────────
# LOGGING
# ─────────────────────────────────────────
print(f"\nTask completed in {time.perf_counter() - start_time:.2f} seconds")
print(df_wide.tail(5).to_string())
