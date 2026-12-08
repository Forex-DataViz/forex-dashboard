# Dashboard motion standards

Use continuous, deliberate spatial movement as the main transition. Keep fades restrained and secondary. The items below define the behavior to preserve or verify. Inspect the rendered application before reporting any behavior as confirmed.

| Area | Expected behavior and implementation to inspect |
| --- | --- |
| Exchange-rate history | Move the viewport continuously, expand or contract the date axis, and rescale the Y-axis smoothly. Keep the historical series rendered while the viewport moves. Start with the exchange-rate history plot and range controls in `Dashboard.py`. |
| Historical timeline | Pan and zoom across actual observations. Scale motion to the distance between events. Keep the selected year indicator, moving event highlight, dynamic axes, and animated KPI values synchronized. Inspect `.streamlit/timeline.js` and the timeline figure in `Dashboard.py`. |
| Economic indicators | Adapt axes and series to the selected indicator and its units. Synchronize dates across panels, animate KPIs where the comparison is meaningful, and retain the USD/PHP reference series. Inspect `.streamlit/indicators.js`. |
| Historical correlations | Reorder bars vertically with distance-based motion. Retract or expand bars when filters change, while keeping the zero-reference axis stationary. Inspect `.streamlit/correlations.js`. |
| Global controls | Keep dropdown transitions subtle, slide segmented indicators, restrain hover effects, and expand containers smoothly where useful. Inspect `.streamlit/dashboard.css` and the navigation handlers in `Dashboard.py`. |

- Respect `prefers-reduced-motion`. Make the final state available promptly with focus, selection, and labels intact.
- Cancel or supersede in-flight motion when input changes. A rapid sequence must settle on the latest selection without stale callbacks overwriting it.
- Maintain stable layout dimensions during transitions. Verify that the final viewport, scales, event window, and displayed values match the active selection.
- Animate presentation properties such as the viewport or a KPI counter. Keep chart observations, dates, and gaps faithful to the source data. Never fabricate financial observations to smooth a transition.
