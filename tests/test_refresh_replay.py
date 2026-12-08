"""Exercise the refresh entry point with isolated files and offline providers."""

from contextlib import chdir, redirect_stdout
from io import BytesIO, StringIO
import os
from pathlib import Path
import runpy
from shutil import copyfile
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch
from zipfile import ZipFile

import pandas as pd

from forex.dataset import read_snapshot
from forex.policy import BIS_URL


ROOT = Path(__file__).resolve().parents[1]


class RefreshReplayTests(unittest.TestCase):
    def test_source_refresh_partial_failure_and_repeat(self):
        with TemporaryDirectory() as directory:
            target = Path(directory)
            script = target / "Forex_API_V5.py"
            copyfile(ROOT / script.name, script)
            workbook = pd.DataFrame({
                "Date": ["2024-01-02"],
                "Description": ["The Board raised the target RRP rate to 6.5 percent, effective immediately."],
            })
            workbook.to_excel(target / "MonetaryPolicyDecisions.xlsx", index=False, startrow=1)
            bis = BytesIO()
            with ZipFile(bis, "w") as archive:
                archive.writestr(
                    "WS_CBPOL_csv_col.csv",
                    "FREQ,REF_AREA,2024-01-02,2024-02-01\nD,PH,6.5,6.5\n",
                )
            rates = {"2024-01-02": {"PHP": 55.5}, "2024-02-01": {"PHP": 56.0}}
            oil = [{"period": "2024-01", "value": 80}, {"period": "2024-02", "value": 81}]
            omit_oil = False

            def get(url, **kwargs):
                response = Mock()
                if "frankfurter" in url:
                    response.json.return_value = {"rates": rates}
                elif "worldbank.org" in url:
                    response.json.return_value = [None, [{"date": "2024", "value": 2.5}]]
                elif "api.eia.gov" in url:
                    response.json.return_value = {"response": {"data": oil[1:] if omit_oil else oil}}
                elif "api.stlouisfed.org" in url:
                    response.json.return_value = {"observations": [{"date": "2024-01-01", "value": "5.33"}]}
                elif url == BIS_URL:
                    response.content = bis.getvalue()
                elif "bsp.gov.ph" in url:
                    response.text = (
                        "<table><tr><th>Year</th><th>Month</th><th>GIR</th></tr>"
                        "<tr><td>2024</td><td>Jan</td><td>104500</td></tr></table>"
                    )
                else:
                    raise AssertionError("Unexpected source request")
                return response

            with (
                chdir(target),
                patch.dict(os.environ, {"EIA_API_KEY": "mock", "FRED_API_KEY": "mock", "GOOGLE_CREDENTIALS": "{}"}),
                patch("requests.get", side_effect=get),
                patch("forex.dates.get_latest_date", return_value="2024-02-01"),
                patch("oauth2client.service_account.ServiceAccountCredentials.from_json_keyfile_dict"),
                patch("gspread.authorize") as authorize,
                redirect_stdout(StringIO()),
            ):
                sheet = authorize.return_value.open.return_value.worksheet.return_value
                sheet.row_count, sheet.col_count = 100, 30

                runpy.run_path(str(script))
                valid = read_snapshot(target)
                frame = pd.read_csv(BytesIO(valid[0]))
                self.assertEqual(frame["USD_to_PHP"].tolist(), [55.5, 56.0])
                self.assertTrue(pd.isna(frame.iloc[-1]["BSP_Gross_International_Reserves"]))
                sheet.update.assert_called_once()

                omit_oil = True
                with self.assertRaisesRegex(ValueError, "omitted previously published"):
                    runpy.run_path(str(script))
                self.assertEqual(read_snapshot(target), valid)
                sheet.update.assert_called_once()

                omit_oil = False
                runpy.run_path(str(script))
                self.assertEqual(read_snapshot(target), valid)
                sheet.update.assert_called_once()
