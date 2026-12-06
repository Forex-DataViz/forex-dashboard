import os
import json
import time
import requests
import pandas as pd
from pathlib import Path
import gspread
from oauth2client.service_account import ServiceAccountCredentials

from forex_dataset import COLUMNS, publish_csv, validate_dataset
from forex_dates import get_latest_date
from sheets_upload import dataframe_to_rows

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

    except Exception as e:
        print(f"Error fetching {col_name}: {e}")
        return pd.DataFrame()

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

    except Exception as e:
        print(f"Error fetching EIA oil prices: {e}")
        return pd.DataFrame()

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
            print(f"No observations for {col_name}: {response.get('error_message', 'unknown error')}")
            return pd.DataFrame()

        records = response["observations"]

        df = pd.DataFrame([
            {"Date": r["date"], col_name: float(r["value"])}
            for r in records if r["value"] != "."
        ])

        df["Date"] = pd.to_datetime(df["Date"])
        df = df.set_index("Date")
        df = df.resample("ME").mean()

        return df

    except Exception as e:
        print(f"Error fetching {col_name}: {e}")
        return pd.DataFrame()

oil = get_oil_prices()
us_rate = get_fred("FEDFUNDS", "US_Policy_Rate")

# ─────────────────────────────────────────
# BSP POLICY RATE
# ─────────────────────────────────────────
def get_bsp_policy_rate():
    print("Fetching BSP Policy Rate from Excel...")

    try:
        df = pd.read_excel(
            "MonetaryPolicyDecisions.xlsx",
            sheet_name="Sheet1",
            header=1
        )

        df.columns = ["Date", "Description"]
        df["Date"] = pd.to_datetime(df["Date"], errors="coerce")
        df = df.dropna(subset=["Date"])

        df["PH_Policy_Rate"] = (
            df["Description"]
            .str.extract(r'(?:to|at)\s+([\d.]+)\s+percent', expand=False)
            .astype(float)
        )

        df = df.dropna(subset=["PH_Policy_Rate"])
        df = df[["Date", "PH_Policy_Rate"]].set_index("Date").sort_index()

        return df

    except Exception as e:
        print(f"Error loading BSP policy rate: {e}")
        return pd.DataFrame()

ph_rate = get_bsp_policy_rate()

# ─────────────────────────────────────────
# BSP GIR
# ─────────────────────────────────────────
def get_bsp_monthly_gir():
    print("Fetching BSP Monthly GIR data...")
    url = "https://www.bsp.gov.ph/Statistics/sdds/table12_data.aspx"
    try:
        try:
            tables = pd.read_html(url, flavor="lxml")
        except Exception:
            tables = pd.read_html(url)

        # Table 0 is the one we need, 59 rows x 19 columns
        raw = tables[0].copy()

        # Based on debug output:
        # Column 0 = Year
        # Column 2 = Month
        # Column 3 = GIR value

        year_col = raw[0]
        month_col = raw[2]
        gir_col = raw[3]

        month_map = {
            "Jan": "01", "January": "01",
            "Feb": "02", "February": "02",
            "Mar": "03", "March": "03",
            "Apr": "04", "April": "04",
            "May": "05",
            "Jun": "06", "June": "06",
            "Jul": "07", "July": "07",
            "Aug": "08", "August": "08",
            "Sep": "09", "September": "09",
            "Oct": "10", "October": "10",
            "Nov": "11", "November": "11",
            "Dec": "12", "December": "12",
        }

        records = []
        current_year = None

        for i in range(len(raw)):
            year_val = str(year_col.iloc[i]).strip()
            month_val = str(month_col.iloc[i]).strip()
            gir_val = str(gir_col.iloc[i]).strip()

            # Update current year if this row has one
            if year_val.isdigit() and len(year_val) == 4:
                current_year = year_val

            if current_year is None:
                continue

            # Convert GIR to numeric
            gir_clean = gir_val.replace(",", "").replace("P", "").strip()
            try:
                gir_num = float(gir_clean)
            except ValueError:
                continue

            # Only keep valid GIR values
            if gir_num < 1000:
                continue

            # Determine month
            month_clean = month_val.replace("P", "").strip()
            month_num = month_map.get(month_clean, None)

            if month_num:
                date_str = f"{current_year}-{month_num}-01"
            else:
                # Annual row -- use December
                date_str = f"{current_year}-12-01"

            records.append({
                "Date": pd.to_datetime(date_str),
                "BSP_Gross_International_Reserves": round(gir_num / 1000, 4)
            })

        gir_df = pd.DataFrame(records)
        gir_df = gir_df.drop_duplicates(subset=["Date"])
        gir_df = gir_df.set_index("Date").sort_index()

        return gir_df

    except Exception as e:
        print(f"Error fetching BSP GIR: {e}")
        return pd.DataFrame()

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

if not ph_rate.empty:
    df = df.join(ph_rate.reindex(df.index, method="ffill"))

df_wide = df.rename_axis("Date").reset_index()
df_wide["Date"] = df_wide["Date"].dt.strftime("%Y-%m-%d")

csv_path = Path("FX_WIDE.csv")
previous_dates = pd.read_csv(csv_path, usecols=["Date"])["Date"] if csv_path.exists() else ()
validate_dataset(df_wide, latest, previous_dates)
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

if creds_env:
    creds = ServiceAccountCredentials.from_json_keyfile_dict(
        json.loads(creds_env), scope
    )
else:
    creds = ServiceAccountCredentials.from_json_keyfile_name(
        "credentials.json", scope
    )

client = gspread.authorize(creds)
spreadsheet = client.open("PH Forex Dashboard")

def update_sheet(title, dataframe):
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


update_sheet("FX_WIDE", df_wide)
publish_csv(df_wide, csv_path)
print("CSV saved: FX_WIDE.csv")

# ─────────────────────────────────────────
# LOGGING
# ─────────────────────────────────────────
print(f"\nTask completed in {time.perf_counter() - start_time:.2f} seconds")
print(df_wide.tail(5).to_string())
