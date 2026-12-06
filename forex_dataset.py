"""Validation and atomic publishing for the dashboard dataset."""

import os
from pathlib import Path
from tempfile import NamedTemporaryFile

import numpy as np
import pandas as pd

COLUMNS = [
    "Date", "USD_to_PHP", "US_GDP", "PH_GDP", "US_FDI", "PH_FDI",
    "US_Inflation", "PH_Inflation", "Brent_Crude_Oil_Price",
    "US_Policy_Rate", "PH_Policy_Rate", "BSP_Gross_International_Reserves",
]


def validate_dataset(frame, expected_latest, previous_dates=()):
    missing = set(COLUMNS).difference(frame.columns)
    if missing:
        raise ValueError(f"Missing dataset columns: {', '.join(sorted(missing))}")

    dates = pd.to_datetime(frame["Date"], format="%Y-%m-%d", errors="coerce")
    if frame.empty or dates.isna().any() or dates.duplicated().any():
        raise ValueError("Dataset must contain valid, unique FX dates.")
    if not dates.is_monotonic_increasing or dates.iloc[-1] != pd.Timestamp(expected_latest):
        raise ValueError("FX dates must be sorted and end on the latest source observation.")
    if not pd.Index(previous_dates).isin(frame["Date"]).all():
        raise ValueError("The refreshed dataset is missing previously published FX dates.")

    for column in COLUMNS[1:]:
        values = pd.to_numeric(frame[column], errors="coerce")
        if (frame[column].notna() & ~np.isfinite(values)).any() or values.notna().sum() == 0:
            raise ValueError(f"Missing or invalid data for {column}.")
        if column == "USD_to_PHP" and (values.isna() | values.le(0)).any():
            raise ValueError("Every FX date must have a positive exchange rate.")
        frame[column] = values


def publish_csv(frame, destination):
    destination = Path(destination)
    with NamedTemporaryFile(dir=destination.parent, suffix=".csv", delete=False) as output:
        temporary_path = Path(output.name)
    try:
        frame.to_csv(temporary_path, index=False)
        os.replace(temporary_path, destination)
    finally:
        temporary_path.unlink(missing_ok=True)
