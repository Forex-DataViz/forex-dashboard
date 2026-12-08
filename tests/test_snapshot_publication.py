from pathlib import Path
from shutil import copyfile
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

import pandas as pd

from forex import dataset


ROOT = Path(__file__).resolve().parents[1]
FILES = (dataset.FX_FILE, dataset.OBSERVATION_FILE, dataset.MANIFEST_FILE)


class SnapshotPublicationTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name)
        for name in FILES:
            copyfile(ROOT / name, self.directory / name)
        self.before = dataset.read_snapshot(self.directory)
        self.fx = pd.read_csv(self.directory / dataset.FX_FILE)
        self.obs = pd.read_csv(self.directory / dataset.OBSERVATION_FILE, dtype={"reference_period": str})
        self.upload = Mock()

    def publish(self):
        return dataset.publish_snapshot(
            self.directory, self.fx, self.obs, self.fx.Date.iloc[-1], upload=self.upload,
        )

    def add_fx_day(self):
        row = self.fx.iloc[-1].copy()
        row["Date"] = (pd.Timestamp(row["Date"]) + pd.offsets.BDay()).date().isoformat()
        row["USD_to_PHP"] = 63.547
        self.fx.loc[len(self.fx)] = row

    def test_successful_refresh_and_repeat(self):
        self.add_fx_day()
        self.assertTrue(self.publish())
        self.upload.assert_called_once()
        after = dataset.read_snapshot(self.directory)
        self.assertNotEqual(after, self.before)
        self.assertFalse(self.publish())
        self.upload.assert_called_once()
        self.assertEqual(after, dataset.read_snapshot(self.directory))

    def test_partial_source_and_malformed_data_never_reach_sheet(self):
        original = self.obs.copy()
        for invalid in (original.iloc[1:].copy(),
                        original.loc[original.indicator.ne("US_Policy_Rate")].copy(),
                        original.assign(reference_period="not-a-period")):
            self.obs = invalid
            with self.assertRaises(ValueError):
                self.publish()
            self.upload.assert_not_called()
            self.assertEqual(dataset.read_snapshot(self.directory), self.before)

    def test_valid_missing_period_remains_missing_after_refresh(self):
        self.add_fx_day()
        self.assertTrue(self.publish())
        result = pd.read_csv(self.directory / dataset.OBSERVATION_FILE)
        missing = result.indicator.eq("BSP_Gross_International_Reserves") & result.reference_period.eq("2017-01")
        self.assertFalse(missing.any())

    def test_failed_sheet_leaves_snapshot_intact(self):
        self.add_fx_day()
        self.upload.side_effect = RuntimeError("Mock sheet failure")
        with self.assertRaises(RuntimeError):
            self.publish()
        self.assertEqual(dataset.read_snapshot(self.directory), self.before)
        self.assertEqual(set(path.name for path in self.directory.iterdir()), set(FILES))

    def test_replace_failure_rolls_back_local_snapshot(self):
        self.add_fx_day()
        original = dataset.os.replace

        def replace(source, target):
            if Path(target).name == dataset.OBSERVATION_FILE:
                raise OSError("Mock disk failure")
            original(source, target)

        with patch.object(dataset.os, "replace", side_effect=replace), self.assertRaises(OSError):
            self.publish()
        self.assertEqual(dataset.read_snapshot(self.directory), self.before)
        self.assertEqual(set(path.name for path in self.directory.iterdir()), set(FILES))

    def test_reader_rejects_files_from_different_publications(self):
        with (self.directory / dataset.OBSERVATION_FILE).open("a") as file:
            file.write("\n")
        with self.assertRaisesRegex(ValueError, "inconsistent"):
            dataset.read_snapshot(self.directory)
