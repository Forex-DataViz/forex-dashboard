"""Monthly USD/PHP forecasts evaluated at historical forecast origins."""

from zoneinfo import ZoneInfo

import pandas as pd
from sklearn.ensemble import RandomForestRegressor

MIN_TRAIN_MONTHS = 60
BACKTEST_MONTHS = 60


def monthly_features(daily, as_of=None):
    if as_of is None:
        as_of = pd.Timestamp.now(tz=ZoneInfo("Asia/Manila")).date()
    current_month = pd.Period(as_of, freq="M")
    dates = daily["Date"].dt.to_period("M")
    complete = dates < current_month
    latest_date = daily["Date"].max()
    if pd.notna(latest_date):
        latest_month = latest_date.to_period("M")
        last_weekday = pd.offsets.BMonthEnd().rollback(latest_month.end_time.normalize())
        # A stale snapshot may end mid-month even if that month has since passed.
        if latest_date < last_weekday - pd.offsets.BDay(2):
            complete &= dates != latest_month
    monthly = daily.loc[complete, "USD_to_PHP"].groupby(dates[complete]).mean()
    if monthly.empty:
        return pd.DataFrame(columns=["Latest average", "Previous average", "Three-month average"])
    monthly = monthly.reindex(pd.period_range(monthly.index.min(), monthly.index.max(), freq="M"))
    return pd.DataFrame({
        "Latest average": monthly,
        "Previous average": monthly.shift(1),
        "Three-month average": monthly.rolling(3).mean(),
    })


def evaluate_forecast(features, horizon):
    """Fit on targets observable by each origin, then predict its future target."""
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
    if len(features) and usable.iloc[-1]:
        forecast = predict(features.index[-1])
    return pd.DataFrame(results), forecast
