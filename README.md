# USD/PHP Forex Dashboard

An interactive Streamlit dashboard for exploring the US dollar–Philippine peso exchange rate and related economic indicators. Rates are expressed in Philippine pesos per US dollar. A higher USD/PHP rate means a weaker peso against the dollar.

[Open the live dashboard](https://forex-dashboard-carolino-favorada-lavado-punzalan-yutuc.streamlit.app)

## What you can explore

| Section | What it shows |
| --- | --- |
| Peso overview and exchange-rate history | Latest reference rate, change since about one month ago, an interactive date range, historical event windows, and downloadable chart data |
| Economic indicators | Plain-language indicator definitions, charts with separate units, and correlations at monthly or annual frequency |
| Monthly forecast | One- and two-month walk-forward evaluations against an unchanged-rate baseline |

The dashboard scrolls through the exchange-rate history, historical timeline, economic indicators, and forecast. Use the section buttons to jump between them. Select a year on the historical timeline to see the event, the window’s start and peak rates, and the net change. **About** is in the same sticky navigation bar. Section links can be shared with a tab query such as `?tab=timeline`. Choose **System**, **Light**, or **Dark** in the top-right menu under **Settings → Theme**.

## Run locally

GitHub Actions uses Python 3.11. From the repository root, run:

```sh
python -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m streamlit run Dashboard.py
```

The dashboard reads the checked-in [FX_WIDE.csv](FX_WIDE.csv) and displays the latest available FX observation date. Running the dashboard locally requires no API keys or Google Sheets credentials.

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

The random forest model uses completed monthly USD/PHP averages and features derived from prior exchange-rate observations. For each forecast origin, walk-forward evaluation trains the model using outcomes available by that point. The baseline predicts that the monthly rate will stay at the origin month's average.

The dashboard shows the predicted monthly average, unchanged-rate baseline, and projected difference for either horizon when an estimate is available. It reports mean absolute error in PHP per USD and directional accuracy for the historical forecasts.

## Refresh the data

[Daily Forex Pipeline](.github/workflows/forex_pipeline.yml) is scheduled for weekdays at 6:00 p.m. Manila time. For a manual run, open [GitHub Actions](https://github.com/Forex-DataViz/forex-dashboard/actions), select **Daily Forex Pipeline**, and choose **Run workflow** on `main`.

| Secret | Purpose |
| --- | --- |
| `EIA_API_KEY` | Access the Brent crude oil series |
| `FRED_API_KEY` | Access the federal funds rate series |
| `GOOGLE_CREDENTIALS` | Service-account JSON with edit access to the **PH Forex Dashboard** spreadsheet |

For a local refresh, install the dependencies, set these environment variables, and run:

```sh
python Forex_API_V5.py
```

A local refresh also updates the configured Google Sheet. It can use a local `credentials.json` file when `GOOGLE_CREDENTIALS` is unset. Keep credentials out of commits.

The refresh validates the schema, unique dates, and positive FX rates before publishing. A validation failure leaves the previous CSV in place. To verify a run, check that **Run script** reports a Google Sheets update and `CSV saved: FX_WIDE.csv`. If the CSV changed, **Commit CSV** should show a push to GitHub. Compare the dashboard’s latest FX observation with the last date in the refreshed CSV.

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

Run the regression tests after installing the dependencies. The tests use simulated API responses and require no credentials.

```sh
python -m unittest discover -s tests -v
```

## Contributors

Bryant Kenzo Carolino, Ulrik Garbriyel Favorada, Sean Eldridge Lavado, Sam Dominique Punzalan, and Thom Daniel Yutuc.
