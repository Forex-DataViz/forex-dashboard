"""Interpret policy decisions and carry the verified target RRP state."""

import re

import numpy as np
import pandas as pd


TARGET = r"(?:reverse repurchase|\bRRP\b|(?:key )?policy (?:interest )?rates?)"
VALUE = r"(\d+(?:\.\d+)?)\s*(?:percent|%)"
EXPLICIT_DATE = r"effective(?:\s+on)?\s+(?:(?:Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday),?\s+)?(\d{1,2}\s+[A-Za-z]+(?:\s+\d{4})?)"


def parse_policy_decision(date, text):
    date = pd.Timestamp(date).normalize()
    label = date.date().isoformat()
    result = {"decision_date": label, "effective_date": None, "value": None, "status": "unresolved"}
    # Facility terms in later sentences must not supply the target rate.
    clauses = re.split(r"\.\s+(?=[A-Z(\[])", text)
    candidates = [part for part in clauses if re.search(TARGET, part, re.I)
                  and not re.search(r"\breverse repurchase placements\b", part, re.I)]
    for clause in candidates:
        match = re.search(TARGET + r"[^.;]{0,125}?\b(?:to|at|of)\s+" + VALUE, clause, re.I)
        if match is None:
            match = re.search(VALUE + r"\s+(?:for|on)\s+(?:the\s+)?(?:overnight\s+)?" + TARGET, clause, re.I)
        if match is not None:
            break
    else:
        if any(re.search(r"\b(?:maintain|maintained|keep|kept|unchanged|steady|retain|left)\b", part, re.I)
               for part in candidates):
            return result | {"status": "unchanged", "note": "Explicit hold with no numeric target."}
        if (not candidates and re.search(r"inflation target|reserve requirement|rediscounting", text, re.I)
                or re.search(r"official target for the average annual inflation", text, re.I)):
            return result | {"status": "non_policy", "note": "Inflation framework/target, reserve requirements, or rediscounting decision."}
        return result | {"note": "Target RRP level could not be reliably extracted."}
    unchanged = bool(re.search(r"\b(?:maintain|maintained|keep|kept|unchanged|steady|retain|left)\b", clause, re.I))
    effective = re.search(EXPLICIT_DATE, clause, re.I)
    if effective:
        value = effective[1]
        if not re.search(r"\b\d{4}$", value):
            value += f" {date.year}"
        effective_date = pd.to_datetime(value, errors="coerce", dayfirst=True)
        if pd.isna(effective_date) or effective_date < date:
            return result | {"note": "Effective date could not be verified."}
    elif "effective immediately" in clause.lower():
        effective_date = date
    else:
        effective_date = None
    return result | {
        "value": float(match[1]),
        "effective_date": effective_date.date().isoformat() if effective_date is not None else None,
        "status": "unchanged" if unchanged else ("observed" if effective_date is not None else "unresolved"),
        "note": None if effective_date is not None else "No explicit target effective date in the selected clause.",
    }


def workbook_decisions(path):
    raw = pd.read_excel(path, sheet_name="Sheet1", header=1)
    raw.columns = ["date", "description"]
    return [parse_policy_decision(day, str(description)) for day, description in raw.itertuples(index=False, name=None)
            if pd.notna(pd.to_datetime(day, errors="coerce"))]


def effective_policy_rates(records, dates):
    """Step series with no predecessor before coverage or across unresolved changes."""
    official = records.loc[records["source"].eq(BIS_SOURCE)]
    end = official.loc[official["status"].eq("coverage_end"), "effective_date"]
    selected = official if not end.empty else records
    changes = selected.loc[selected["status"].isin(["observed", "unresolved"])].copy()
    if changes.empty:
        return pd.Series(np.nan, index=dates, dtype=float)
    changes["day"] = pd.to_datetime(changes["effective_date"].fillna(changes["decision_date"]))
    changes["rate"] = pd.to_numeric(changes["value"], errors="coerce").where(changes["status"].eq("observed"))
    steps = changes.sort_values(["day", "decision_date"]).drop_duplicates("day", keep="last").set_index("day")["rate"]
    rates = steps.reindex(dates, method="ffill")
    return rates.where(dates <= pd.Timestamp(end.iloc[-1])) if not end.empty else rates


BIS_URL = "https://data.bis.org/static/bulk/WS_CBPOL_csv_col.zip"
BIS_SOURCE = "BIS WS_CBPOL D.PH (Bangko Sentral ng Pilipinas)"


def bis_policy_records(raw):
    """Retain dated rate changes and the last independently covered date."""
    valid = raw.loc[raw["REF_AREA"].eq("PH") & raw["FREQ"].eq("D")].copy()
    valid["OBS_VALUE"] = pd.to_numeric(valid["OBS_VALUE"], errors="coerce")
    series = valid.dropna(subset=["OBS_VALUE"]).set_index("TIME_PERIOD")["OBS_VALUE"].sort_index()
    if series.empty or series.index.has_duplicates:
        raise ValueError("BIS policy data are empty or contain duplicate dates.")
    changes = series.loc[series.ne(series.shift())]
    return [
        dict(source=BIS_SOURCE, reference_period=date, effective_date=date, value=float(value))
        for date, value in changes.items()
    ] + [
        dict(source=BIS_SOURCE, reference_period=series.index[-1], effective_date=series.index[-1],
             value=None, status="coverage_end"),
    ]


def policy_observations(path, bis, retrieved):
    from forex.indicators import POLICY, observation

    official = bis_policy_records(bis)
    decisions = workbook_decisions(path)
    for decision in decisions:
        if decision["status"] == "unresolved":
            day = pd.Timestamp(decision["decision_date"])
            nearby = [row for row in official[:-1]
                      if pd.Timedelta(0) <= pd.Timestamp(row["effective_date"]) - day <= pd.Timedelta(days=7)]
            if len(nearby) == 1 and nearby[0]["value"] == decision["value"]:
                decision["effective_date"] = nearby[0]["effective_date"]
                decision["status"] = "observed"
                decision["note"] = "Effective date corroborated by BIS daily BSP policy series."
    records = []
    for decision in decisions:
        date = decision["decision_date"]
        value = decision.pop("value")
        records.append(observation(POLICY, date, value, retrieved=retrieved, **decision))
    for row in official:
        period, value = row.pop("reference_period"), row.pop("value")
        records.append(observation(POLICY, period, value, retrieved=retrieved, **row))
    return records


def read_bis_bulk(content):
    """Convert the public BIS zipped wide CSV to the D.PH observation schema."""
    from io import BytesIO
    from zipfile import ZipFile

    with ZipFile(BytesIO(content)) as archive:
        with archive.open("WS_CBPOL_csv_col.csv") as stream:
            raw = pd.read_csv(stream, low_memory=False)
    rows = raw.loc[raw["FREQ"].eq("D") & raw["REF_AREA"].eq("PH")]
    if len(rows) != 1:
        raise ValueError("Expected a single BIS daily Philippines policy series.")
    row = rows.iloc[0]
    dates = row.index.str.fullmatch(r"\d{4}-\d{2}-\d{2}") & (row.index >= "2002-01-01")
    values = pd.to_numeric(row.loc[dates], errors="coerce").dropna()
    return pd.DataFrame({"REF_AREA": "PH", "FREQ": "D", "TIME_PERIOD": values.index,
                         "OBS_VALUE": values.to_numpy()})
