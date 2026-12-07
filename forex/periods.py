"""Coverage rules for monthly and annual USD/PHP reference-rate means."""

import pandas as pd
from pandas.tseries.holiday import (
    AbstractHolidayCalendar, EasterMonday, GoodFriday, Holiday,
)
from pandas.tseries.offsets import CustomBusinessDay


class TargetHolidays(AbstractHolidayCalendar):
    rules = [
        Holiday("New Year", month=1, day=1),
        GoodFriday,
        EasterMonday,
        Holiday("Labour Day", month=5, day=1),
        Holiday("Christmas", month=12, day=25),
        Holiday("Boxing Day", month=12, day=26),
    ]


TARGET_DAY = CustomBusinessDay(calendar=TargetHolidays())
# Exceptions checked against the Frankfurter USD/PHP series through 2026-12-04.
EXTRA_CLOSURES = ('1999-12-31', '2001-12-31')
EXTRA_SESSIONS = ()


def expected_fx_dates(start, end):
    dates = pd.date_range(start, end, freq=TARGET_DAY)
    extra = pd.DatetimeIndex(EXTRA_SESSIONS)
    return dates.difference(pd.DatetimeIndex(EXTRA_CLOSURES)).union(
        extra[(extra >= start) & (extra <= end)]
    )


def fx_means(daily, frequency, as_of):
    """Return a calendar-indexed mean only when all expected dates are present."""
    date = pd.DatetimeIndex(daily["Date"]).normalize()
    values = pd.Series(daily["USD_to_PHP"].to_numpy(), index=date)
    if values.index.has_duplicates:
        raise ValueError("FX reference dates must be unique.")
    if values.empty:
        return pd.Series(index=pd.PeriodIndex([], freq=frequency), dtype=float)
    periods = pd.period_range(date.min(), date.max(), freq=frequency)
    current = pd.Period(as_of, freq=frequency)
    means = values.groupby(date.to_period(frequency)).mean().reindex(periods)
    schedule = expected_fx_dates(periods[0].start_time, periods[-1].end_time.normalize())
    absent = schedule.difference(date).to_period(frequency)
    unexpected = date.difference(schedule).to_period(frequency)
    invalid = values.index[~(values.gt(0) & values.lt(float("inf")))].to_period(frequency)
    return means.where((periods < current) & ~periods.isin(absent.union(unexpected).union(invalid)))
