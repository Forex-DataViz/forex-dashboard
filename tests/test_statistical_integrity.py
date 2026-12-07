from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import numpy as np
import pandas as pd

from forex.forecast import evaluate_forecast, monthly_features
from forex.indicators import (
    FIELDS, POLICY, RESERVES, comparison, correlation_sample, observation, read_observations,
)
from forex.periods import expected_fx_dates, fx_means
from forex.policy import effective_policy_rates, parse_policy_decision


ROOT = Path(__file__).resolve().parents[1]


def reference_frame(start, end):
    dates = expected_fx_dates(pd.Timestamp(start), pd.Timestamp(end))
    sequence = np.arange(len(dates), dtype=float)
    return pd.DataFrame({"Date": dates, "USD_to_PHP": 45 + sequence / 1000 + np.sin(sequence / 17)})


class CompletenessTests(unittest.TestCase):
    def test_monthly_coverage_and_lags(self):
        frame = reference_frame("2023-12-20", "2024-06-13")
        periods = frame.Date.dt.to_period("M")
        frame = frame.loc[
            ~(periods.eq("2024-01") & frame.Date.dt.day.ne(2))
            & ~periods.eq("2024-03")
            & ~frame.Date.eq("2024-05-02")
        ]
        result = monthly_features(frame, "2024-06-13")
        averages = result["Latest average"]
        self.assertEqual(averages.notna().tolist(), [False, False, True, False, True, False, False])
        self.assertIn(pd.Timestamp("2024-02-29"), frame.Date.tolist())
        self.assertNotIn(pd.Timestamp("2024-04-01"), frame.Date.tolist())  # Easter Monday
        self.assertTrue(result["Three-month average"].isna().all())
        self.assertTrue(pd.isna(result.loc["2024-04", "Previous average"]))

    def test_each_expected_day_is_required(self):
        for month in ("2024-02", "2024-03", "2024-12"):
            period = pd.Period(month, freq="M")
            frame = reference_frame(period.start_time, period.end_time.normalize())
            boundary = (period + 1).start_time
            self.assertAlmostEqual(fx_means(frame, "M", boundary).iloc[0], frame.USD_to_PHP.mean())
            for day in frame.index:
                with self.subTest(month=month, missing=day):
                    result = fx_means(frame.drop(index=day), "M", boundary)
                    self.assertTrue(pd.isna(result.iloc[0]))

    def test_annual_completeness_checks_interior_dates_and_boundaries(self):
        frame = reference_frame("2022-10-01", "2025-02-01")
        frame = frame.loc[frame.Date.ne("2023-04-13")]
        result = fx_means(frame, "Y", "2025-02-01")
        self.assertEqual(result.notna().tolist(), [False, False, True, False])

    def test_nonpositive_or_nonfinite_fx_excludes_affected_period_and_duplicates_fail(self):
        frame = reference_frame("2024-01-01", "2024-01-31")
        with self.assertRaisesRegex(ValueError, "unique"):
            fx_means(pd.concat([frame, frame.iloc[[0]]]), "M", "2024-02-01")
        for bad in (0, -1, np.inf, np.nan):
            variant = frame.copy()
            variant.loc[0, "USD_to_PHP"] = bad
            self.assertTrue(pd.isna(fx_means(variant, "M", "2024-02-01").iloc[0]))


class ProvenanceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.records = read_observations(ROOT / "FX_OBSERVATIONS.csv")

    def test_fedfunds_joins_by_reference_month(self):
        frame = reference_frame("2000-01-01", "2001-01-31")
        column = "US_Policy_Rate"
        result = comparison(frame, self.records, column, "M", "2001-02-01").set_index("Date")
        for date, value in (("2000-01-01", 5.45), ("2000-02-01", 5.73), ("2001-01-01", 5.98)):
            self.assertAlmostEqual(result.loc[date, column], value)

    def test_reserves_excludes_legacy_fill_and_preserves_gap(self):
        daily = pd.read_csv(ROOT / "FX_WIDE.csv", parse_dates=["Date"])
        result = comparison(daily, self.records, RESERVES, "M", "2026-12-07").set_index("Date")
        self.assertTrue(pd.isna(result.loc["2000-01-01", RESERVES]))
        self.assertAlmostEqual(result.loc["2016-12-01", RESERVES], 80.6918)
        self.assertTrue(pd.isna(result.loc["2017-01-01", RESERVES]))
        for method, count, expected in (("Levels", 32, .40551), ("First differences", 23, -.39908)):
            matched, value = correlation_sample(result.reset_index(), RESERVES, method)
            self.assertEqual(len(matched), count)
            self.assertAlmostEqual(value, expected, places=5)

    def test_interpolated_values_do_not_enter_analysis(self):
        indicator = "US_Policy_Rate"
        records = pd.DataFrame([
            observation(indicator, "2024-01", 5, retrieved=None),
            observation(indicator, "2024-02", 5, retrieved=None, status="interpolated"),
            observation(indicator, "2024-03", 6, retrieved=None),
        ])
        periods = comparison(reference_frame("2024-01-01", "2024-03-31"), records,
                             indicator, "M", "2024-04-01")
        self.assertEqual(periods[indicator].notna().tolist(), [True, False, True])
        self.assertTrue(correlation_sample(periods, indicator, "First differences")[0].empty)

    def test_invalid_observation_units_and_frequency_are_rejected(self):
        for field, value in (("original_unit", "dollars"), ("frequency", "Y")):
            with TemporaryDirectory() as temp:
                path = Path(temp) / "obs.csv"
                record = observation("US_Policy_Rate", "2024-01", 5, retrieved=None, **{field: value})
                pd.DataFrame([record], columns=FIELDS).to_csv(path, index=False)
                with self.assertRaisesRegex(ValueError, "units or frequency"):
                    read_observations(path)

    def test_bsp_effective_date_and_facility_selection(self):
        change = parse_policy_decision(
            "2023-10-26", "The Board raised the target RRP rate to 6.50 percent, effective 27 October 2023. "
            "The deposit facility was set to 6.00 percent and the lending facility to 7.00 percent.",
        )
        self.assertEqual((change["effective_date"], change["value"]), ("2023-10-27", 6.5))
        self.assertEqual(parse_policy_decision("2011-06-16", "The Board kept policy rates steady.")["status"], "unchanged")
        rate = effective_policy_rates(
            self.records.loc[self.records.indicator.eq(POLICY)],
            pd.DatetimeIndex(["2001-12-28", "2023-10-26", "2023-10-27"]),
        )
        self.assertTrue(pd.isna(rate.iloc[0]))
        self.assertEqual(rate.iloc[1:].tolist(), [6.25, 6.50])


class ForecastIsolationTests(unittest.TestCase):
    def test_current_partial_month_preserves_latest_completed_forecast(self):
        data = reference_frame("2000-01-01", "2008-01-08")
        with patch("forex.forecast.BACKTEST_MONTHS", 1):
            for horizon in (1, 2):
                earlier = monthly_features(data.loc[data.Date.lt("2008-01-01")], "2008-01-08")
                current = monthly_features(data, "2008-01-08")
                self.assertTrue(pd.isna(current.loc["2008-01", "Latest average"]))
                prior, expected = evaluate_forecast(earlier, horizon)
                actual, prediction = evaluate_forecast(current, horizon)
                pd.testing.assert_frame_equal(actual, prior)
                self.assertIsNotNone(prediction)
                self.assertAlmostEqual(prediction, expected)

    def test_prefix_replay_at_both_horizons_and_paired_evaluation(self):
        data = reference_frame("2000-01-01", "2007-12-31")
        full = monthly_features(data, "2008-01-01")
        for horizon in (1, 2):
            with self.subTest(horizon=horizon), patch("forex.forecast.BACKTEST_MONTHS", 3):
                history, _ = evaluate_forecast(full, horizon)
                self.assertEqual(len(history), 3)
                for row in history.to_dict("records"):
                    target = pd.Period(row["Month"], freq="M")
                    origin = target - horizon
                    cutoff = origin.end_time.normalize()
                    prefix = monthly_features(data.loc[data.Date.le(cutoff)], (origin + 1).start_time)
                    pd.testing.assert_frame_equal(prefix, full.loc[:origin])
                    self.assertAlmostEqual(prefix.iloc[-1]["Previous average"], prefix.iloc[-2]["Latest average"])
                    self.assertAlmostEqual(prefix.iloc[-1]["Three-month average"], prefix["Latest average"].iloc[-3:].mean())
                    _, prediction = evaluate_forecast(prefix, horizon)
                    self.assertAlmostEqual(prediction, row["Random forest"])
                    self.assertAlmostEqual(row["Actual"], full.loc[target, "Latest average"])
                    self.assertAlmostEqual(row["Unchanged-rate baseline"], full.loc[origin, "Latest average"])


class PresentationTests(unittest.TestCase):
    def test_dynamic_overview_and_method_selector(self):
        from streamlit.testing.v1 import AppTest

        app = AppTest.from_file(str(ROOT / "Dashboard.py"), default_timeout=25).run()
        self.assertFalse(app.exception)
        daily = pd.read_csv(ROOT / "FX_WIDE.csv", parse_dates=["Date"])
        cutoff = monthly_features(daily).dropna().index[-1]
        captions = [caption.value for caption in app.caption]
        self.assertTrue(any(f"Latest eligible forecast input: {cutoff:%B %Y}." in text for text in captions))
        method = next(widget for widget in app.get("button_group") if widget.label == "Analysis method")
        method.set_value("First differences").run()
        self.assertFalse(app.exception)
        self.assertTrue(any("Each pair compares changes between consecutive calendar periods" in item.value
                            for item in app.caption))


if __name__ == "__main__":
    unittest.main()
