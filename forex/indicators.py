"""Native-period indicator observations and eligibility for descriptive analysis."""

from pathlib import Path

import numpy as np
import pandas as pd

from forex.periods import fx_means

SOURCE_FILE = "FX_OBSERVATIONS.csv"
RESERVES = "BSP_Gross_International_Reserves"
POLICY = "PH_Policy_Rate"
METADATA = {
    **{f"{country}_{suffix}": (f"World Bank WDI {code} ({country})", "Y", unit, display)
       for country in ("US", "PH")
       for suffix, code, unit, display in (
           ("Inflation", "FP.CPI.TOTL.ZG", "%", "%"),
           ("GDP", "NY.GDP.MKTP.KD.ZG", "%", "%"),
           ("FDI", "BX.KLT.DINV.CD.WD", "US dollars", "US$ billions"),
       )},
    "Brent_Crude_Oil_Price": ("EIA RBRTE", "M", "US$ per barrel", "US$ per barrel"),
    "US_Policy_Rate": ("FRED FEDFUNDS", "M", "%", "%"),
    RESERVES: ("BSP SDDS table 12", "M", "US$ millions", "US$ billions"),
    POLICY: ("BSP monetary policy decisions workbook", "D", "%", "%"),
}
FIELDS = (
    "source", "indicator", "value", "reference_period", "frequency", "original_unit",
    "display_unit", "publication_date", "retrieval_date", "vintage", "status",
    "decision_date", "effective_date", "note",
)


def observation(indicator, period, value, *, retrieved, frequency=None, **fields):
    source, default_frequency, original, display = METADATA[indicator]
    return dict.fromkeys(FIELDS) | {
        "source": source, "indicator": indicator, "value": value, "reference_period": str(period),
        "frequency": frequency or default_frequency, "original_unit": original,
        "display_unit": display, "retrieval_date": retrieved, "status": "observed",
    } | fields


def read_observations(path):
    if not Path(path).exists():
        return pd.DataFrame(columns=FIELDS)
    return validate_observations(pd.read_csv(path, dtype={"reference_period": str}))


def validate_observations(records):
    if tuple(records.columns) != FIELDS:
        raise ValueError("Invalid indicator provenance columns.")
    if records["indicator"].isna().any() or records["source"].isna().any():
        raise ValueError("Observation source and indicator are required.")
    for name, group in records.groupby("indicator"):
        if name not in METADATA:
            raise ValueError(f"Unknown indicator {name}.")
        _, frequency, unit, display = METADATA[name]
        allowed = {frequency, "Y"} if name == RESERVES else {frequency}
        if (not group["frequency"].isin(allowed).all() or
                not group["original_unit"].eq(unit).all() or not group["display_unit"].eq(display).all()):
            raise ValueError(f"Invalid observation units or frequency for {name}.")
        if group.duplicated(["source", "reference_period", "status"]).any():
            raise ValueError(f"Duplicate observation period for {name}.")
        pattern = r"\d{4}-\d{2}-\d{2}" if frequency == "D" else (r"\d{4}-\d{2}" if frequency == "M" else r"\d{4}")
        if (not group["reference_period"].str.fullmatch(pattern, na=False).all()
                or pd.to_datetime(group["reference_period"], errors="coerce").isna().any()):
            raise ValueError(f"Invalid observation reference period for {name}.")
        numeric = pd.to_numeric(group["value"], errors="coerce")
        if not np.isfinite(numeric[group["status"].eq("observed")]).all():
            raise ValueError(f"Invalid source observation for {name}.")
    return records


def comparison(daily, records, indicator, frequency, as_of):
    """Use a full calendar grid so gaps stay visible and differences cannot jump them."""
    fx = fx_means(daily, frequency, as_of)
    grid = fx.to_frame("USD_to_PHP")
    rows = records.loc[records["indicator"].eq(indicator)]
    if indicator == POLICY:
        from forex.policy import effective_policy_rates

        dates = pd.DatetimeIndex(daily["Date"])
        rate = effective_policy_rates(rows, dates)
        grouped = rate.groupby(dates.to_period(frequency))
        values = grouped.mean().where(grouped.count().eq(grouped.size()))
    else:
        rows = rows.loc[rows["status"].eq("observed")]
        # A year-end reserve stock is retained at December but has annual
        # frequency metadata. Missing months are never filled.
        periods = pd.PeriodIndex(rows["reference_period"], freq=frequency)
        values = pd.Series(rows["value"].to_numpy(dtype=float), index=periods)
        if indicator == RESERVES:
            values /= 1000
    grid[indicator] = values.reindex(grid.index)
    grid.index = grid.index.to_timestamp()
    return grid.rename_axis("Date").reset_index()


def correlation_sample(periods, indicator, method):
    values = periods.set_index("Date")[["USD_to_PHP", indicator]]
    if method == "First differences":
        values = values.diff()
    matched = values.dropna()
    coefficient = matched.iloc[:, 0].corr(matched.iloc[:, 1]) if len(matched) >= 3 else np.nan
    return matched, coefficient
