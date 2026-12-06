## Dashboard Link
Working web dashboard [Click Here](https://forex-dashboard-carolino-favorada-lavado-punzalan-yutuc.streamlit.app)

---

## Repository layout

| Path | Purpose |
|---|---|
| `Dashboard.py` | Streamlit entry point for the USD/PHP dashboard |
| `Forex_API_V5.py` | Data refresh entry point for GitHub Actions and local runs |
| `forex/` | Shared dataset validation, FX dates, forecasting, and Google Sheets utilities |
| `tests/` | Offline regression tests for FX dates and Google Sheets uploads |
| `FX_WIDE.csv` | Published dataset used by the dashboard |
| `MonetaryPolicyDecisions.xlsx` | BSP policy decisions workbook used by the refresh |
| `.github/workflows/forex_pipeline.yml` | Scheduled and manual data refresh |

## Requirements

* **Python Script:** `Forex_API_V5.py`
* **Authentication:** A valid `credentials.json` file for Google Sheets API access.
* **Target Destination:** Editor access to the "PH Forex Dashboard" Google Sheet.
* **API Keys:** `EIA_API_KEY` (EIA oil prices) and `FRED_API_KEY` (US Federal Funds Rate)
* **Additional File:** `MonetaryPolicyDecisions.xlsx` (BSP policy rate decisions, uploaded to repo root)

---

## Installation

### Run the dashboard locally

```sh
python -m pip install -r requirements.txt
python -m streamlit run Dashboard.py
```

The dashboard reads the checked-in `FX_WIDE.csv` and displays its latest FX observation date.

### Run the data refresh

The included `.github/workflows/forex_pipeline.yml` runs weekdays at 6:00 PM Manila time. You can also trigger **Daily Forex Pipeline** from the repository's **Actions** tab.

Configure these repository secrets before running it:

| Secret | Value |
|---|---|
| `GOOGLE_CREDENTIALS` | Service-account JSON with edit access to the **PH Forex Dashboard** spreadsheet |
| `EIA_API_KEY` | EIA API key |
| `FRED_API_KEY` | FRED API key |

For a manual data refresh outside GitHub Actions, install the requirements, set the same environment variables, and run `python Forex_API_V5.py` from the repository root. The refresh checks the schema, dates, and FX rates before publishing. Validation failures leave the last CSV in place and fail the workflow.

### Forecast evaluation

The model uses completed monthly averages of observed USD/PHP rates. Each walk-forward fit uses only training outcomes available at its forecast origin. The forecast page shows mean absolute error in PHP per USD and directional accuracy against an unchanged-rate baseline. The two-month estimate appears only when its separate evaluation beats that baseline on MAE.

---

## Data Sources

The pipeline aggregates data from the following sources:

| Source | Data | Granularity |
|---|---|---|
| [Frankfurter API](https://www.frankfurter.app/) | USD→PHP exchange rate | Daily (from 2000-01-01) |
| [World Bank API](https://datahelpdesk.worldbank.org/knowledgebase/articles/889392) | GDP growth, FDI inflows, and CPI inflation for US & Philippines | Annual |
| [EIA API](https://www.eia.gov/opendata/) | Brent Crude Oil spot price (RBRTE) | Monthly |
| [FRED API](https://fred.stlouisfed.org/) | US Federal Funds Rate (FEDFUNDS) | Monthly |
| BSP (`MonetaryPolicyDecisions.xlsx`) | Philippines BSP overnight policy rate | Per decision (forward-filled daily) |
| [BSP Website](https://www.bsp.gov.ph/Statistics/sdds/table12_data.aspx) | Philippines Gross International Reserves (in million USD) | Monthly |

Annual and monthly macro observations are aligned by reference period for descriptive charts. These values may include revisions published after the reference period. Missing macro observations remain blank, and the forecasting model uses only the FX series. BSP policy rates are carried forward from their decision dates.

### Pipeline regression tests

On GitHub, run `python -m unittest discover -s tests -v` after installing the requirements. The tests cover the published FX date returned by Frankfurter and JSON-safe Google Sheets serialization without reaching either service.
