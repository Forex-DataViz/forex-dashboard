"""Monthly USD/PHP forecasts evaluated at historical forecast origins."""

from zoneinfo import ZoneInfo

import pandas as pd
from sklearn.ensemble import RandomForestRegressor

from forex.periods import fx_means

MIN_TRAIN_MONTHS = 60
BACKTEST_MONTHS = 60


def monthly_features(daily, as_of=None):
    if as_of is None:
        as_of = pd.Timestamp.now(tz=ZoneInfo("Asia/Manila")).date()
    monthly = fx_means(daily, "M", as_of)
    return pd.DataFrame({
        "Latest average": monthly,
        "Previous average": monthly.shift(1),
        "Three-month average": monthly.rolling(3).mean(),
    })


def evaluate_forecast(features, horizon):
    """Fit on targets observable by each origin, then predict its future target."""
    if horizon not in (1, 2):
        raise ValueError("Forecast horizon must be one or two calendar months.")
    if not features.empty:
        calendar = pd.period_range(features.index[0], features.index[-1], freq="M")
        if not features.index.equals(calendar):
            raise ValueError("Forecast features must use a consecutive monthly index.")
    target = features["Latest average"].shift(-horizon)
    usable = features.notna().all(axis=1)
    origins = features.index[usable & target.notna()]
    results = []

    def predict(origin):
        known = usable & target.notna() & (features.index + horizon <= origin)
        if known.sum() < MIN_TRAIN_MONTHS:
            return None
        model = RandomForestRegressor(n_estimators=50, min_samples_leaf=3, random_state=42)
        model.fit(features.loc[known], target.loc[known])
        return model.predict(features.loc[[origin]])[0]

    for origin in origins[-BACKTEST_MONTHS:]:
        prediction = predict(origin)
        if prediction is not None:
            results.append({
                "Month": str(origin + horizon),
                "Actual": target.loc[origin],
                "Random forest": prediction,
                "Unchanged-rate baseline": features.at[origin, "Latest average"],
            })

    forecast = None
    if usable.any():
        forecast = predict(features.index[usable][-1])
    return pd.DataFrame(results), forecast
