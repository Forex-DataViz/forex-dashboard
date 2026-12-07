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


FX_FILE = "FX_WIDE.csv"
OBSERVATION_FILE = "FX_OBSERVATIONS.csv"
MANIFEST_FILE = "FX_DATASET.json"


def dataset_manifest(payloads):
    import hashlib
    import json

    hashes = {name: hashlib.sha256(data).hexdigest() for name, data in payloads.items()}
    return (json.dumps({"schema": 1, "sha256": hashes}, indent=2, sort_keys=True) + "\n").encode()


def read_snapshot(directory):
    """Accept only the exact bytes named by one commit marker."""
    directory = Path(directory)
    try:
        marker = (directory / MANIFEST_FILE).read_bytes()
        payloads = {name: (directory / name).read_bytes() for name in (FX_FILE, OBSERVATION_FILE)}
    except OSError as error:
        raise ValueError("The FX and economic observation snapshot is incomplete.") from error
    if dataset_manifest(payloads) != marker:
        raise ValueError("The FX and economic observation snapshot is inconsistent. Retry after publication completes.")
    return payloads[FX_FILE], payloads[OBSERVATION_FILE]


def publish_snapshot(directory, fx, observations, latest, *, upload):
    """Validate and stage the complete pair before the external write or local commit."""
    from io import BytesIO

    from forex.indicators import METADATA, validate_observations

    directory = Path(directory)
    fx = fx.copy()
    marker_path = directory / MANIFEST_FILE
    previous = read_snapshot(directory) if marker_path.exists() else None
    prior_fx = pd.read_csv(BytesIO(previous[0])) if previous else None
    validate_dataset(fx, latest, prior_fx["Date"] if prior_fx is not None else ())
    observations = validate_observations(observations)
    observed = observations.loc[observations["status"].eq("observed")]
    if set(observed["indicator"]) != set(METADATA):
        raise ValueError("One or more economic sources returned no observations.")

    if previous:
        prior = pd.read_csv(BytesIO(previous[1]), dtype={"reference_period": str})
        keys = ["indicator", "source", "reference_period"]
        old_keys = pd.MultiIndex.from_frame(prior.loc[prior["status"].eq("observed"), keys])
        new_keys = pd.MultiIndex.from_frame(observed[keys])
        if not old_keys.isin(new_keys).all():
            raise ValueError("A source omitted previously published observations. The refresh was rejected.")
        prior_end = prior.loc[prior["status"].eq("coverage_end"), "reference_period"].max()
        new_end = observations.loc[observations["status"].eq("coverage_end"), "reference_period"].max()
        if isinstance(prior_end, str) and (not isinstance(new_end, str) or new_end < prior_end):
            raise ValueError("Policy coverage regressed. The refresh was rejected.")

    payloads = {FX_FILE: fx.to_csv(index=False).encode(), OBSERVATION_FILE: observations.to_csv(index=False).encode()}
    payloads[MANIFEST_FILE] = dataset_manifest(payloads)
    if previous and all((directory / name).read_bytes() == data for name, data in payloads.items()):
        return False

    staged = {}
    originals = {}
    try:
        for name, data in payloads.items():
            destination = directory / name
            if destination.exists():
                originals[name] = destination.read_bytes()
            with NamedTemporaryFile(dir=directory, prefix=".fx-stage-", delete=False) as output:
                staged[name] = Path(output.name)
                output.write(data)
        upload(fx)
        replaced = []
        try:
            for name, path in staged.items():
                os.replace(path, directory / name)
                replaced.append(name)
        except OSError:
            for name in reversed(replaced):
                destination = directory / name
                if name in originals:
                    with NamedTemporaryFile(dir=directory, prefix=".fx-rollback-", delete=False) as backup:
                        backup.write(originals[name])
                    try:
                        os.replace(backup.name, destination)
                    finally:
                        Path(backup.name).unlink(missing_ok=True)
                else:
                    destination.unlink(missing_ok=True)
            raise
    finally:
        for path in staged.values():
            path.unlink(missing_ok=True)
    return True
