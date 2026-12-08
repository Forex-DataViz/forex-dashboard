---
name: philippine-peso-dashboard
description: Coordinate development and verification for this repository’s Philippine Peso USD/PHP Streamlit dashboard, including its UI, chart motion, analytics, and regressions.
---

# Philippine Peso dashboard

1. Inspect the worktree status and relevant code before editing. Preserve unrelated tracked and untracked work. Keep the change as small as the request allows. Use GitHub for authorized repository inspection, revision comparisons, and version-control operations. Avoid destructive Git operations and require authorization before committing or pushing.
2. Select only the capabilities relevant to the task. Use their own guidance when available. For design, read [design standards](references/design.md). For motion, read [motion standards](references/motion.md).
3. Preserve data sources, recorded exchange rates, indicators, historical event definitions, correlations, volatility calculations, forecasting logic, and historical evaluation methods unless the user requests a change. Investigate suspected data issues separately. Keep missing observations, stale data, forecast limitations, and model underperformance visible.

| Task | Route |
| --- | --- |
| Hierarchy, typography, layout, or presentation | `$frontend-design-principles` |
| New landing page, historical storytelling, editorial art direction, or major redesign | `$hallmark` within its scope, including explicit invocation for an existing design |
| Streamlit UI, state, caching, responsive layout, charts, or custom components | `$developing-with-streamlit` |
| Interactive chart prototype or complex interaction experiment | `$visualize` |
| Python maintainability or tooling | `$modern-python` when its scope fits |
| Specification review | `$spec-to-code-compliance` |
| Suspected regression across revisions | `$regression-hunt` |
| Confirmed visual or functional defect | `$patching-bugs` |
| Focused review and maintainability iteration | `$code-improver` |
| Analytical invariants and data-quality edge cases | `$property-based-testing` |
| Completed fix that needs independent verification | `$post-patch-validation` for security-sensitive fixes within its scope. Use relevant regression checks for other fixes. |

## Verification

For meaningful UI modifications, run appropriate automated tests and inspect the rendered dashboard with Browser and Unified Computer Use when available. Cover desktop and mobile layouts, light and dark themes, and keyboard accessibility and reduced motion when relevant. Check the result against the requested specification. Report actual checks, defects or regressions, and unverified behavior. Identify AppTest and simulated JavaScript checks by name. Reserve claims of browser verification for checks performed in a real browser.

Start in `Dashboard.py` and `.streamlit/` for UI behavior, `forex/` for analytical helpers, and `tests/` for existing tests. The local dashboard uses checked-in data. The refresh pipeline is a separate operation that can write to Google Sheets.
