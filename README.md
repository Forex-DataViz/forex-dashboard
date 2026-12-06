# USD/PHP Forex Dashboard

An interactive Streamlit dashboard for exploring the US dollar–Philippine peso exchange rate and related economic indicators. Rates are expressed in Philippine pesos per US dollar. A higher USD/PHP rate means a weaker peso against the dollar.

[Open the live dashboard](https://forex-dashboard-carolino-favorada-lavado-punzalan-yutuc.streamlit.app)

## What you can explore

| Section | What it shows |
| --- | --- |
| Dataset overview | Latest available exchange rate, historical high and low, and summary statistics |
| Trend analysis | Moving averages, annual average exchange rates, and rolling volatility based on daily returns |
| Economic indicators | Philippine and US GDP growth, inflation, foreign direct investment, policy rates, Brent crude oil, and Philippine reserves |
| Correlation analysis | Historical associations between the exchange rate and economic indicators |
| Monthly forecasts | Separate one- and two-month walk-forward evaluations against an unchanged-rate baseline |

## Run locally

From the repository root, use Python 3.11, the same version used by GitHub Actions:

```sh
python -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m streamlit run Dashboard.py
```

The dashboard reads the checked-in [FX_WIDE.csv](FX_WIDE.csv) and displays the latest available exchange-rate observation date. You can run the dashboard locally without API keys or Google Sheets credentials.

## Data sources

| Source | Series | Frequency |
| --- | --- | --- |
| [Frankfurter](https://www.frankfurter.app/) | USD/PHP reference exchange rate | Trading days |
| [World Bank](https://datahelpdesk.worldbank.org/knowledgebase/articles/889392) | GDP growth, CPI inflation, and FDI inflows for the Philippines and United States | Annual |
| [US Energy Information Administration](https://www.eia.gov/opendata/) | Brent crude oil spot price | Monthly |
| [Federal Reserve Economic Data](https://fred.stlouisfed.org/series/FEDFUNDS) | Effective federal funds rate | Monthly |
| [BSP policy decisions workbook](MonetaryPolicyDecisions.xlsx) | Philippine policy rate | Per decision |
| [Bangko Sentral ng Pilipinas](https://www.bsp.gov.ph/Statistics/sdds/table12_data.aspx) | Philippine gross international reserves, shown in billions of US dollars | Monthly, with annual observations where available |

The dashboard aligns macroeconomic observations by reference period. Some values may reflect later releases or revisions, so the economic and correlation charts are descriptive. Missing observations remain blank. BSP policy rates are carried forward from their decision dates.

## How the forecasts are evaluated

The random forest model uses completed monthly USD/PHP averages and features derived from historical exchange rates. In each walk-forward evaluation, the model trains on outcomes available at the forecast date. The baseline predicts that the exchange rate will stay at the latest completed month’s average.

The dashboard reports mean absolute error in PHP per USD and directional accuracy. The two-month forecast is displayed only when the model beats the baseline on mean absolute error for that horizon.

## Refresh the data

[Daily Forex Pipeline](.github/workflows/forex_pipeline.yml) is scheduled for weekdays at 6:00 p.m. Manila time. To run it manually, open [GitHub Actions](https://github.com/Forex-DataViz/forex-dashboard/actions), select **Daily Forex Pipeline**, and choose **Run workflow** on `main`.

| Secret | Purpose |
| --- | --- |
| `EIA_API_KEY` | Access the Brent crude oil series |
| `FRED_API_KEY` | Access the federal funds rate series |
| `GOOGLE_CREDENTIALS` | Service-account JSON with edit access to the **PH Forex Dashboard** spreadsheet |

For a local refresh, install the dependencies, set the environment variables above, and run:

```sh
python Forex_API_V5.py
```

A local refresh updates the configured Google Sheet. It can use a local `credentials.json` file when `GOOGLE_CREDENTIALS` is unset. Keep credentials out of commits.

The refresh validates the schema, unique dates, and positive exchange rates before publishing. A validation failure leaves the previous CSV in place.

To verify a refresh:

1. Check that **Run script** reports a Google Sheets update and `CSV saved: FX_WIDE.csv`.
2. If the CSV changed, check that **Commit CSV** shows a push to GitHub.
3. Compare the dashboard’s latest FX observation date with the last date in the refreshed CSV.

## Repository layout

| Path | Purpose |
| --- | --- |
| [Dashboard.py](Dashboard.py) | Streamlit entry point |
| [Forex_API_V5.py](Forex_API_V5.py) | Data refresh entry point |
| [forex/](forex/) | Dataset validation, FX dates, forecasting, and Google Sheets utilities |
| [tests/](tests/) | Offline regression tests for FX dates and Google Sheets payloads |
| [FX_WIDE.csv](FX_WIDE.csv) | Published dataset |
| [MonetaryPolicyDecisions.xlsx](MonetaryPolicyDecisions.xlsx) | BSP policy decisions |
| [.github/workflows/forex_pipeline.yml](.github/workflows/forex_pipeline.yml) | GitHub Actions workflow |

## Run the tests

After installing the project dependencies, run:

```sh
python -m unittest discover -s tests -v
```

The tests use simulated API responses and require no credentials.

## Contributors

Bryant Kenzo Carolino, Ulrik Gabriyel Favorada, Sean Eldridge Lavado, Sam Dominique Punzalan, and Thom Daniel Yutuc.
