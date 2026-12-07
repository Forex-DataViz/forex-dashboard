# Dashboard design standards

Use `.streamlit/config.toml`, `.streamlit/dashboard.css`, and the chart constants in `Dashboard.py` as the source for current styling. Preserve both light and dark appearance.

| Role | Current reference |
| --- | --- |
| Dark background and secondary surface | Midnight navy `#0F172A` and `#111C2E` |
| Light background and secondary surface | `#F8FAFC` and `#EAF2F4` |
| Primary accent | Teal, with `#14B8A6` in the dark theme and `#08796F` for light theme controls |
| Secondary analytical series | Indigo `#818CF8` |
| Economic indicator series | Amber `#F59E0B` |
| Volatility series | Rose `#FB7185` |

- Keep analytical containers full width. Keep filter toolbars compact and content-sized, with wrapping or stacking as space narrows.
- Align related KPI cards and keep them equal height within a row. Use consistent typography for labels, figures, units, and metadata. Use thin, neutral component borders.
- Keep focus-visible indicators clear in both themes. Use labels, signs, or text alongside color to convey direction or status.
- Quote USD/PHP in Philippine pesos per US dollar. A rising USD/PHP rate means peso weakness and a falling rate means peso strength. Apply that meaning consistently in arrows, labels, and deltas. Distinguish absolute peso change from percentage change.
- Keep precision, separators, signs, and units consistent within comparable metrics. Preserve indicator-specific units, reference periods, missing values, source notes, and the latest observation date.

## Numerical display

- Overview and forecast USD/PHP rates use two decimal places. Detailed observations and historical event levels retain three decimal places.
- Signed changes identify their units. The overview uses signed PHP and percent changes with two decimals. The historical table preserves three decimals for absolute changes.
- Percent changes and correlation coefficients use two decimals. Correlations retain their sign. Economic indicators keep their units and reference periods.
- Use tabular figures in summaries and data tables. Apply formatting at presentation time.
