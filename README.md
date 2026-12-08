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

The dashboard uses [native-period source observations](FX_OBSERVATIONS.csv) for economic analysis. The wide CSV retains the published FX dates and its compatibility schema. Legacy macro fills in the local wide file are excluded from analysis. The sidecar records source, reference period, frequency, original and display units, retrieval date and observation status. Blank publication dates and vintages mean unavailable. Daily storage repetition does not add observations. Unobserved periods remain gaps. The BSP policy state is carried from its effective date within the covered BIS daily series. Workbook decision dates and effective-date evidence are retained independently.

Levels and First differences are descriptive Pearson correlations with at least three paired periods. First differences use adjacent calendar periods only. Coverage in that method refers to the ending periods of the differences. BSP reserves include sparse year-end observations through 2024 and monthly observations thereafter. The reserves chart preserves intervening gaps. Cross-indicator rankings can compare different sample windows and do not establish causation.

## How the forecasts are evaluated

Forecast and correlation FX averages require every expected reference-rate date in a completed calendar period. Forecasts use months. Correlations use complete months or complete years according to the indicator. This excludes the initial partial December 1999 and the current period. The TARGET calendar accounts for weekends and settlement holidays. The historical exceptions in `forex/periods.py` were reconciled to the Frankfurter USD/PHP series through 4 December 2026. Outside this checked range, an unexpected publication or closure excludes its period pending calendar review.

The Random Forest uses the origin month average, previous month average and trailing three-month average. Missing months stay on the calendar grid. At each origin, the training targets must end by that origin. This is verified chronological isolation. Historical publication timestamps and point-in-time vintages are unavailable.

The model and unchanged-rate baseline share origins and observed targets. Rows without a model prediction are excluded for both. MAE and RMSE are in PHP per USD. The signed MAE comparison uses the baseline as denominator. Direction uses the exact sign relative to the origin mean, so unchanged actual outcomes require a prediction of no change. The unchanged-rate baseline always predicts no change, and is reported as an error benchmark.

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

The refresh validates the FX schema, unique dates, positive rates, indicator metadata, and previously published source coverage before writing. New periods can remain unavailable without being filled. A truncated source series or malformed record aborts the entire refresh. Intentional source withdrawals or historical reclassifications must be reviewed before replacing the prior snapshot.

`FX_DATASET.json` identifies the exact bytes of both CSVs. The refresh stages the pair and replaces the manifest last. The dashboard refuses to load mismatched bytes, and GitHub publishes the three files in one commit. The Google Sheet is an export of the wide CSV and has a separate commit boundary. If export succeeds but local or Git publication fails, reconcile the sheet with the intended snapshot before retrying. A no-change run reports `Snapshot unchanged.` A successful changed run reports `Published FX and indicator snapshot.`

Run the offline regression suite with `python -m unittest discover -s tests`. Dashboard runs and these tests do not need production credentials. The browser receives the locally installed Plotly.js renderer. See [third-party notices](THIRD_PARTY_NOTICES.md).

## Repository layout

| Path | Purpose |
| --- | --- |
| [Dashboard.py](Dashboard.py) | Streamlit entry point |
| [Forex_API_V5.py](Forex_API_V5.py) | Data refresh entry point |
| [forex/](forex/) | Dataset validation, FX dates, forecasting, and Google Sheets utilities |
| [tests/](tests/) | Offline forecast, statistics, snapshot and mocked publication regression tests |
| [FX_WIDE.csv](FX_WIDE.csv) | Published daily compatibility dataset |
| [FX_OBSERVATIONS.csv](FX_OBSERVATIONS.csv) | Native source observations, decision records and provenance |
| [FX_DATASET.json](FX_DATASET.json) | Hashes for the coordinated published snapshot |
| [MonetaryPolicyDecisions.xlsx](MonetaryPolicyDecisions.xlsx) | BSP policy decisions |
| [.github/workflows/forex_pipeline.yml](.github/workflows/forex_pipeline.yml) | GitHub Actions workflow |

Run the regression tests after installing the dependencies. The tests use simulated API responses and require no credentials.

```sh
python -m unittest discover -s tests -v
```

## Contributors

Bryant Kenzo Carolino, Ulrik Garbriyel Favorada, Sean Eldridge Lavado, Sam Dominique Punzalan, and Thom Daniel Yutuc.
