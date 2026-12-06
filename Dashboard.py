from base64 import b64encode
from html import escape
import json
from pathlib import Path

from math import ceil

import numpy as np
import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots
import streamlit as st

from forex.forecast import evaluate_forecast, monthly_features


TEAL = "#14B8A6"
INDIGO = "#818CF8"
AMBER = "#F59E0B"
ROSE = "#FB7185"
FX = "USD_to_PHP"
FX_UNIT = "Pesos per US dollar"
SOURCE = "Source: [Frankfurter](https://www.frankfurter.app/)."
RANGES = {"1M": 1, "3M": 3, "6M": 6, "1Y": 12, "5Y": 60, "All": None}
HISTORICAL_PERIODS = {
    "EDSA II": ("2001-01-18", "2001-01-20", "The January 2001 political transition in the Philippines."),
    "Fiscal pressures": ("2002-07-01", "2004-05-09", "A period highlighted in the original dashboard for Philippine fiscal pressures."),
    "Fiscal reform": ("2004-05-10", "2005-11-01", "The period leading into Philippine tax reforms."),
    "Expanded VAT and economic changes": ("2005-11-02", "2008-02-18", "A period covering expanded VAT, remittances, and growth in business process outsourcing."),
    "Global financial crisis": ("2008-09-01", "2009-06-01", "The global financial crisis and its aftermath."),
    "Taper tantrum": ("2013-05-22", "2013-09-30", "A period of market volatility following discussion of reduced US Federal Reserve asset purchases."),
    "US monetary tightening": ("2015-12-16", "2018-09-25", "A window covering several years of US monetary tightening."),
    "COVID-19 pandemic": ("2020-03-01", "2021-12-31", "A selected window during the pandemic and its disruptions to trade and travel."),
    "War in Ukraine and US rate increases": ("2022-02-01", "2022-09-28", "A selected period of geopolitical and monetary policy developments."),
    "Middle East oil-market disruption": ("2026-02-28", "2026-05-21", "The oil-market monitoring window used in the original dashboard."),
}

# Label, native comparison frequency, display unit, definition, and attribution.
INDICATORS = {
    "PH_Inflation": ("Philippine inflation", "Y", "%", "Annual change in consumer prices in the Philippines.", "World Bank"),
    "US_Inflation": ("US inflation", "Y", "%", "Annual change in consumer prices in the United States.", "World Bank"),
    "PH_GDP": ("Philippine GDP growth", "Y", "%", "Annual growth in Philippine economic output after adjusting for inflation.", "World Bank"),
    "US_GDP": ("US GDP growth", "Y", "%", "Annual growth in US economic output after adjusting for inflation.", "World Bank"),
    "PH_FDI": ("Philippine foreign direct investment", "Y", "US$ billions", "Net inflows of foreign direct investment into the Philippines.", "World Bank"),
    "US_FDI": ("US foreign direct investment", "Y", "US$ billions", "Net inflows of foreign direct investment into the United States.", "World Bank"),
    "PH_Policy_Rate": ("BSP policy rate", "M", "%", "The Philippine central bank’s policy rate, shown as a monthly average across observed FX dates.", "BSP policy decisions workbook"),
    "US_Policy_Rate": ("US federal funds rate", "M", "%", "The monthly average effective federal funds rate in the United States.", "FRED"),
    "Brent_Crude_Oil_Price": ("Brent crude oil", "M", "US$ per barrel", "The monthly average Brent crude oil spot price.", "US Energy Information Administration"),
    "BSP_Gross_International_Reserves": ("Philippine international reserves", "M", "US$ billions", "Reserve assets reported by the Philippine central bank. Only periods present in the dataset are shown.", "Bangko Sentral ng Pilipinas"),
}

st.set_page_config(page_title="The Philippine Peso | USD/PHP", layout="wide")
st.html(Path(__file__).with_name(".streamlit") / "dashboard.css")
theme_type = getattr(st.context.theme, "type", None)
st.html("""<script>
(() => {
    const app = document.querySelector('[data-testid="stApp"]');
    if (!app) return;
    const sync = () => {
        const channels = getComputedStyle(app).backgroundColor.match(/[0-9.]+/g);
        if (!channels || channels.length < 3) return;
        const [r, g, b] = channels.map(Number);
        const mode = 0.2126 * r + 0.7152 * g + 0.0722 * b < 128 ? "dark" : "light";
        app.dataset.pesoTheme = mode;
        window.dispatchEvent(new CustomEvent("peso-theme-changed", {detail: mode}));
        const view = app.querySelector('[data-testid="stAppViewContainer"]');
        if (view) view.dataset.pesoTheme = mode;
    };
    sync();
    if (app.dataset.pesoThemeWatched) return;
    app.dataset.pesoThemeWatched = "true";
    const observer = new MutationObserver(sync);
    observer.observe(app, {attributes: true, attributeFilter: ["class", "style"]});
})();
</script>""", unsafe_allow_javascript=True)

CHART_LABEL = (
    {"bgcolor": "#1E293B", "bordercolor": "#334155", "font_color": "#FFFFFF"}
    if theme_type == "dark"
    else {"bgcolor": "#FFFFFF", "bordercolor": "#CBD5E1", "font_color": "#0F172A"}
)


def event_annotation_style():
    return dict(
        bgcolor=CHART_LABEL["bgcolor"], bordercolor=CHART_LABEL["bordercolor"],
        borderwidth=1, borderpad=4, font=dict(color=CHART_LABEL["font_color"], size=11),
    )


INDICATOR_CATEGORIES = {
    "Inflation": ("PH_Inflation", "US_Inflation"),
    "GDP growth": ("PH_GDP", "US_GDP"),
    "Foreign direct investment": ("PH_FDI", "US_FDI"),
    "Interest rates": ("PH_Policy_Rate", "US_Policy_Rate"),
    "Commodities": ("Brent_Crude_Oil_Price",),
    "International reserves": ("BSP_Gross_International_Reserves",),
}


def metric_cards(items):
    cards = "".join(
        f'<div class="peso-kpi"><span>{escape(label)}</span>'
        f'<strong class="{escape(tone)}">{escape(value)}</strong>'
        f'<small>{escape(detail)}</small></div>'
        for label, value, detail, tone in items
    )
    st.html(f'<div class="peso-kpis">{cards}</div>')


def direction(change):
    if change > 0:
        return "▲", "Peso depreciated", "higher"
    if change < 0:
        return "▼", "Peso appreciated", "lower"
    return "●", "Peso unchanged", "flat"


@st.cache_data
def load_data(csv_path, modified_at):
    frame = pd.read_csv(csv_path)
    frame["Date"] = pd.to_datetime(frame["Date"], errors="coerce")
    frame[FX] = pd.to_numeric(frame[FX], errors="coerce")
    return frame.loc[np.isfinite(frame[FX]) & frame[FX].gt(0)].dropna(subset=["Date"]).sort_values("Date")


@st.cache_data(show_spinner=False)
def backtest_forecast(features, horizon):
    return evaluate_forecast(features, horizon)


def show_chart(fig, height=350, hovermode="x unified", interactive=False, **chart_options):
    fig.update_layout(
        height=height, margin=dict(l=12, r=14, t=fig.layout.margin.t or 22, b=12),
        paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
        font=dict(family="Inter, system-ui, sans-serif", size=12),
        hovermode=hovermode, legend=dict(orientation="h", y=1.12),
        hoverlabel=CHART_LABEL,
        dragmode="pan" if interactive else False,
    )
    fig.for_each_xaxis(lambda axis: axis.update(showgrid=False) if axis.showgrid is None else None)
    if hovermode:
        fig.update_xaxes(showspikes=True, spikemode="across", spikesnap="cursor",
                         spikethickness=1, spikecolor="#94A3B8")
        fig.update_yaxes(showspikes=True, spikemode="across", spikesnap="cursor",
                         spikethickness=1, spikecolor="#94A3B8")
    fig.update_yaxes(automargin=True, gridcolor="rgba(148,163,184,.17)")
    fig.for_each_yaxis(lambda axis: axis.update(zeroline=False) if axis.zeroline is None else None)
    st.plotly_chart(
        fig, width="stretch", theme="streamlit", config={
            "displaylogo": False, "scrollZoom": False,
            "displayModeBar": interactive,
            "modeBarButtons": [["pan2d", "zoom2d", "resetScale2d", "toImage"]],
            "toImageButtonOptions": {"filename": "usd-php-chart", "scale": 2},
        },
        **chart_options,
    )


def shaded_rate(fig, frame, trace):
    floor = frame[FX].min() - max((frame[FX].max() - frame[FX].min()) * 0.12, 0.1)
    fig.add_trace(go.Scatter(
        x=frame["Date"], y=[floor] * len(frame), mode="lines", line=dict(width=0),
        showlegend=False, hoverinfo="skip",
    ))
    trace.update(fill="tonexty", fillgradient=dict(
        type="vertical", colorscale=[[0, "rgba(20,184,166,0)"], [1, "rgba(20,184,166,.27)"]],
    ))
    fig.add_trace(trace)
    return floor


def line(frame, column, name, color=TEAL, suffix=""):
    return go.Scatter(
        x=frame["Date"], y=frame[column], mode="lines", name=name,
        line=dict(color=color, width=2.5),
        hovertemplate=f"%{{y:,.2f}}{suffix}<extra>{name}</extra>",
    )


def period_comparison(frame, column, frequency):
    pair = frame[["Date", FX, column]].copy()
    pair[column] = pd.to_numeric(pair[column], errors="coerce").replace([np.inf, -np.inf], np.nan)
    periods = pair["Date"].dt.to_period(frequency)
    # For FX, exclude the current incomplete period and any stale final period
    # whose last observation is more than two weekdays before its usual close.
    last_dates = pair.groupby(periods)["Date"].max()
    closing_days = [
        pd.offsets.BMonthEnd().rollback(period.end_time.normalize())
        for period in last_dates.index
    ]
    complete = last_dates.ge(pd.DatetimeIndex(closing_days) - pd.offsets.BDay(2))
    complete &= last_dates.index < today.to_period(frequency)
    means = pair.groupby(periods)[[FX, column]].mean().loc[complete]
    means.index = means.index.to_timestamp()
    return means.rename_axis("Date").reset_index()


def describe_association(correlation, count, period_name):
    if count < 3 or not np.isfinite(correlation):
        return f"Too few comparable {period_name} observations to summarize an association."
    if correlation > 0.15:
        direction = "higher indicator values tended to coincide with a weaker peso"
    elif correlation < -0.15:
        direction = "higher indicator values tended to coincide with a stronger peso"
    else:
        direction = "the two series had little linear relationship"
    return f"Across {count} matched {period_name}, {direction} (correlation {correlation:+.2f})."


def show_today(frame):
    latest = frame.iloc[-1]
    last_date, rate = latest["Date"], latest[FX]
    recent = frame.loc[frame["Date"] >= last_date - pd.Timedelta(days=30)]
    previous = frame[FX].iloc[-2] if len(frame) > 1 else None
    change_label, tone = "Previous observation unavailable", "flat"
    if previous is not None:
        change = rate - previous
        symbol, meaning, tone = direction(round(change, 2))
        change_label = f"{symbol} ₱{abs(change):.2f} ({change / previous:+.2%}) · {meaning}"

    with st.container(key="peso_hero_panel"):
        left, right = st.columns(2, vertical_alignment="center")
        left.html(f"""
            <div class="peso-hero">
              <p class="peso-unit">USD/PHP · Philippine pesos per US dollar</p>
              <p class="peso-rate">₱{rate:,.2f}</p>
              <p class="peso-signal {tone}">{change_label}</p>
              <p class="peso-date">{last_date:%d %b %Y} · Frankfurter reference rate</p>
            </div>
        """)
        with right:
            spark = go.Figure()
            spark_line = line(recent, FX, "USD/PHP")
            spark_line.update(hovertemplate="%{x|%d %b %Y} · ₱%{y:.3f}<extra></extra>")
            floor = shaded_rate(spark, recent, spark_line)
            spark.add_trace(go.Scatter(
                x=[last_date], y=[rate], mode="markers",
                marker=dict(color=TEAL, size=7), hoverinfo="skip",
            ))
            spark.update_layout(
                height=128, margin=dict(l=5, r=9, t=8, b=3), showlegend=False,
                hovermode="closest", hoverlabel=CHART_LABEL, paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
            )
            spark.update_xaxes(visible=False, fixedrange=True)
            spark.update_yaxes(visible=False, fixedrange=True, range=[floor, recent[FX].max() + .12])
            st.plotly_chart(spark, config={"displayModeBar": False}, width="stretch")
            st.html('<p class="peso-unit spark-caption">Last 30 calendar days</p>')

    previous_month = frame.loc[frame["Date"] <= last_date - pd.Timedelta(days=30)]
    monthly = ("Change over about a month", "Unavailable", "Earlier observation required", "flat")
    if not previous_month.empty:
        anchor = previous_month.iloc[-1]
        change = rate - anchor[FX]
        symbol, meaning, tone = direction(round(change, 2))
        monthly = ("Change over about a month", f"{symbol} {change / anchor[FX]:+.2%}",
                   f"₱{abs(change):.2f} · {meaning} since {anchor['Date']:%d %b}", tone)
    low, high = recent[FX].min(), recent[FX].max()
    position = 50 if high == low else 100 * (rate - low) / (high - low)
    label, value, detail, tone = map(escape, monthly)
    st.html(f"""
        <div class="peso-kpis overview-kpis">
          <div class="peso-kpi"><span>{label}</span><strong class="{tone}">{value}</strong><small>{detail}</small></div>
          <div class="peso-kpi"><span>30-day range</span>
            <div class="peso-range" role="img" aria-label="Current ₱{rate:,.2f}, low ₱{low:,.2f}, high ₱{high:,.2f}">
                <span class="peso-range-marker" style="left:{position:.4f}%"></span>
            </div>
            <div class="peso-range-labels"><small>Low ₱{low:,.2f}</small><small>High ₱{high:,.2f}</small></div>
          </div>
          <div class="peso-kpi"><span>30-day average</span><strong>₱{recent[FX].mean():,.2f}</strong>
            <small>{len(recent)} published observations</small></div>
        </div>
    """)

    st.markdown(
        "**Forecast takeaway.** In backtests using data through October 2026, assuming the peso–dollar "
        "rate stayed unchanged produced smaller average errors than the model at both the one- and "
        "two-month horizons."
    )

    chart_frame = st.container(key="exchange_chart_frame")
    with chart_frame, st.container(key="exchange_toolbar"):
        title, controls, fullscreen = st.columns([1.45, 1.15, .53], vertical_alignment="center", gap="small")
        title.header("Exchange-rate history", anchor="exchange-rate-history")
        selected = controls.segmented_control(
            "Chart date range", list(RANGES), default="3M", label_visibility="collapsed",
        ) or "3M"
        fullscreen_slot = fullscreen.empty()
    months = RANGES[selected]
    history = frame.assign(change=frame[FX].diff(), percent=frame[FX].pct_change(fill_method=None) * 100)
    visible = history if months is None else history.loc[history["Date"] >= last_date - pd.DateOffset(months=months)]
    fig = go.Figure()
    trace = line(visible, FX, "USD/PHP")
    trace.update(
        customdata=[
            f"Prior observation: {row.change:+.2f} PHP ({row.percent:+.2f}%)"
            if pd.notna(row.change) else "Previous observation unavailable"
            for row in visible.itertuples()
        ],
        hovertemplate="%{x|%d %b %Y}<br>₱%{y:,.2f}<br>%{customdata}<extra></extra>",
        showlegend=False,
    )
    floor = shaded_rate(fig, visible, trace)
    fig.add_hline(y=rate, line_dash="dot", line_width=1, line_color=TEAL)
    fig.add_trace(go.Scatter(x=[last_date], y=[rate], mode="markers", marker=dict(color=TEAL, size=8),
                             showlegend=False, hoverinfo="skip"))
    fig.add_annotation(xref="paper", x=0.99, xanchor="right", y=rate, yshift=12,
                       text=f"₱{rate:.2f}", showarrow=False, bgcolor="#0F766E",
                       font=dict(color="white"), borderpad=3)
    fig.update_yaxes(side="right", title_text=FX_UNIT, tickprefix="₱", tickformat=".2f", rangemode="normal",
                     range=[floor, visible[FX].max() + max((visible[FX].max() - floor) * .10, .12)])
    fig.update_xaxes(nticks=7)
    fullscreen_slot.html("""
            <button class="chart-fullscreen" id="exchange-fullscreen" type="button" aria-expanded="false">
                <span aria-hidden="true">⛶</span> Fullscreen chart
            </button>
            <script>
                (() => {
                    const button = document.getElementById("exchange-fullscreen");
                    if (!button) return;
                    const chart = button.closest(".st-key-exchange_chart_frame");
                    if (!chart) return;
                    const update = (open) => {
                        button.setAttribute("aria-expanded", String(open));
                        button.lastChild.textContent = open ? " Exit fullscreen" : " Fullscreen chart";
                    };
                    const closeOverlay = () => {
                        chart.classList.remove("chart-expanded");
                        update(false);
                    };
                    button.onclick = async () => {
                        if (chart.classList.contains("chart-expanded")) return closeOverlay();
                        if (document.fullscreenElement === chart) return document.exitFullscreen();
                        try {
                            if (document.fullscreenEnabled && chart.requestFullscreen) {
                                await chart.requestFullscreen();
                                return;
                            }
                        } catch (error) {
                            // Embedded browsers can decline native fullscreen.
                        }
                        chart.classList.add("chart-expanded");
                        update(true);
                    };
                    chart.addEventListener("keydown", (event) => {
                        if (event.key === "Escape" && chart.classList.contains("chart-expanded")) {
                            closeOverlay();
                            button.focus();
                        }
                    });
                    chart.addEventListener("fullscreenchange", () => update(document.fullscreenElement === chart));
                })();
            </script>
        """, unsafe_allow_javascript=True)
    with chart_frame:
        show_chart(fig, height=365, hovermode="closest", interactive=True)
    st.caption(f"A rising rate means one US dollar buys more pesos. {SOURCE}")

    show_exchange_table(visible)


def show_exchange_table(rates):
    # Changes are computed on the full chronological series before chart filtering.
    ordered = rates.sort_values("Date", ascending=False)
    exported = ordered[["Date", FX]].rename(columns={FX: FX_UNIT})
    exported["Date"] = exported["Date"].dt.strftime("%Y-%m-%d")
    payload = b64encode(exported.to_csv(index=False).encode()).decode()
    rows = []
    for date, rate, change, percent in ordered[["Date", FX, "change", "percent"]].itertuples(index=False, name=None):
        if pd.isna(change) or pd.isna(percent):
            movement, tone = "—", "flat"
        else:
            movement = f"{change:+.3f} ({percent:+.2f}%)"
            _, _, tone = direction(change)
        rows.append(
            f'<tr><td>{date:%Y-%m-%d}</td><td>{rate:,.3f}</td>'
            f'<td class="daily-change {tone}">{movement}</td></tr>'
        )
    table = (
        '<table aria-label="Published exchange-rate observations">'
        '<thead><tr><th scope="col">Date</th><th scope="col">Rate (PHP)</th>'
        '<th scope="col">Daily change</th></tr></thead>'
        f'<tbody>{"".join(rows)}</tbody></table>'
    )
    st.html(f"""
        <section class="exchange-data">
          <details><summary>View exchange-rate data</summary>
            <div class="exchange-table" role="region" aria-label="Scrollable exchange-rate data" tabindex="0">{table}</div>
          </details>
          <button id="exchange-csv" type="button" data-csv="{payload}">Download CSV</button>
        </section>
        <script>
            (() => {{
                const button = document.getElementById("exchange-csv");
                button.onclick = () => {{
                    const bytes = Uint8Array.from(atob(button.dataset.csv), char => char.charCodeAt(0));
                    const url = URL.createObjectURL(new Blob([bytes], {{type: "text/csv;charset=utf-8"}}));
                    const link = document.createElement("a");
                    link.href = url;
                    link.download = "usd-php.csv";
                    link.click();
                    setTimeout(() => URL.revokeObjectURL(url), 1000);
                }};
            }})();
        </script>
    """, unsafe_allow_javascript=True)


def show_history(frame):
    st.header("Historical timeline", anchor="historical-timeline")
    st.write("Select a period to see how the exchange rate moved around it.")
    event = st.session_state.get("history_event", "Global financial crisis")
    with st.container(key="timeline_controls"):
        for label, (start_date, _, _) in HISTORICAL_PERIODS.items():
            st.button(
                start_date[:4], key=f"timeline_{start_date[:4]}",
                type="primary" if label == event else "secondary",
                on_click=st.session_state.update, args=({"history_event": label},),
            )
    titles = escape(json.dumps([f"{date[:4]} · {label}" for label, (date, _, _) in HISTORICAL_PERIODS.items()]), quote=True)
    st.html(f"""<div id="timeline-tooltip" data-titles="{titles}" role="tooltip" hidden></div>
    <script>
      (() => {{
        let attempts = 0;
        const attach = () => {{
        const track = document.querySelector('.st-key-timeline_controls');
        const tooltip = document.getElementById('timeline-tooltip');
        const buttons = [...(track?.querySelectorAll('button') || [])];
        if (!tooltip || buttons.length !== 10) {{
            if (++attempts < 60) requestAnimationFrame(attach);
            return;
        }}
        const titles = JSON.parse(tooltip.dataset.titles);
        buttons.forEach((button, index) => {{
            button.setAttribute('aria-label', titles[index]);
            const show = () => {{
                tooltip.textContent = titles[index];
                tooltip.hidden = false;
                const rect = button.getBoundingClientRect();
                const center = Math.min(innerWidth - tooltip.offsetWidth / 2 - 8,
                    Math.max(tooltip.offsetWidth / 2 + 8, rect.left + rect.width / 2));
                tooltip.style.left = center + 'px';
                tooltip.style.top = (rect.top - 8) + 'px';
            }};
            const hide = () => {{ tooltip.hidden = true; }};
            button.onmouseenter = button.onfocus = show;
            button.onmouseleave = button.onblur = hide;
        }});
        track.onscroll = () => {{ tooltip.hidden = true; }};
        const selected = track.querySelector('button[kind="primary"]');
        if (selected) {{
            const offset = selected.getBoundingClientRect().left - track.getBoundingClientRect().left;
            track.scrollLeft += offset - (track.clientWidth - selected.offsetWidth) / 2;
        }}
        }};
        requestAnimationFrame(attach);
      }})();
    </script>""", unsafe_allow_javascript=True)
    start_text, end_text, description = HISTORICAL_PERIODS[event]
    start, end = pd.Timestamp(start_text), pd.Timestamp(end_text)
    window = frame.loc[frame["Date"].between(start, end)]
    nearby = frame.loc[frame["Date"].between(start - pd.Timedelta(days=30), end + pd.Timedelta(days=30))]
    summary, figures = st.columns([2, 3], vertical_alignment="center")
    summary.subheader(event)
    summary.write(description)
    summary.caption(f"{start:%d %b %Y} – {end:%d %b %Y}")
    if not window.empty:
        first, last = window.iloc[0], window.iloc[-1]
        peak = window.loc[window[FX].idxmax()]
        delta = last[FX] / first[FX] - 1
        symbol, meaning, tone = direction(round(delta, 4))
        with figures:
            metric_cards([
                ("Start rate", f"₱{first[FX]:,.3f}", f"{first['Date']:%d %b %Y}", ""),
                ("Peak rate", f"₱{peak[FX]:,.3f}", f"{peak['Date']:%d %b %Y}", ""),
                ("Net change", f"{symbol} {delta:+.2%}" if len(window) > 1 else "Unavailable",
                 meaning if len(window) > 1 else "One observation", tone),
            ])
    if nearby.empty:
        st.info("No exchange-rate observations are available around this period.")
    else:
        fig = go.Figure()
        rate_line = line(nearby, FX, "USD/PHP", TEAL)
        rate_line.update(hovertemplate="%{x|%b %d, %Y} — ₱%{y:,.3f}<extra></extra>")
        baseline = shaded_rate(fig, nearby, rate_line)
        fig.add_vrect(x0=start, x1=end, fillcolor="rgba(34,179,165,0.13)", line_width=0, layer="below")
        for boundary in (start, end):
            fig.add_vline(x=boundary, line_color="#39A79D", line_dash="dash", line_width=1)
        if not window.empty:
            trough = window.loc[window[FX].idxmin()]
            for label, observation in (("Start", first), ("Peak", peak), ("Low", trough), ("End", last)):
                fig.add_trace(go.Scatter(
                    x=[observation["Date"]], y=[observation[FX]], mode="markers", showlegend=False,
                    marker=dict(color=TEAL, size=7, line=dict(color="#0F172A", width=1)),
                    hovertemplate=f"{label}: %{{x|%b %d, %Y}} — ₱%{{y:,.3f}}<extra></extra>",
                ))
            if first["Date"] != peak["Date"]:
                fig.add_annotation(
                    x=first["Date"], y=first[FX], text="Start", showarrow=True,
                    arrowhead=0, arrowcolor="#39A79D", ay=24, ax=0,
                    **event_annotation_style(),
                )
            fig.add_annotation(
                x=peak["Date"], y=peak[FX], text=f"{peak['Date']:%b %d} · Peak ₱{peak[FX]:,.2f}",
                showarrow=True, arrowhead=0, arrowcolor="#39A79D", ax=0, ay=-22,
                **event_annotation_style(),
                xanchor="left" if peak["Date"] <= nearby["Date"].iloc[len(nearby)//2] else "right", xshift=4,
            )
        fig.update_yaxes(
            title_text=FX_UNIT, tickprefix="₱", tickformat=".0f",
            dtick=max(1, ceil((nearby[FX].max() - baseline) / 5)),
            gridcolor="rgba(128,150,177,0.10)",
            range=[baseline, nearby[FX].max() + max((nearby[FX].max() - baseline) * 0.24, 0.35)],
        )
        fig.update_xaxes(showgrid=False)
        show_chart(fig, height=385, hovermode="closest")
    st.caption("Shading marks the selected dates. It does not isolate the event’s effect on the exchange rate.")

    with st.expander("Longer-term trends and volatility"):
        trends = frame.assign(
            average=frame[FX].rolling(30).mean(),
            volatility=frame[FX].pct_change(fill_method=None).rolling(30).std() * 100,
        )
        selected_range = st.segmented_control("Trend range", ("1Y", "5Y", "All"), default="All") or "All"
        if selected_range != "All":
            trends = trends.loc[trends["Date"] >= frame["Date"].iloc[-1] - pd.DateOffset(months=RANGES[selected_range])]
        average = line(trends, "average", "30-observation average", INDIGO)
        average.update(line=dict(dash="dash", width=1.6))
        fig = go.Figure([line(trends, FX, "USD/PHP"), average])
        fig.update_yaxes(title_text=FX_UNIT)
        show_chart(fig, height=310)
        left, right = st.columns(2)
        annual = frame.assign(Year=frame["Date"].dt.year).groupby("Year").agg(
            Rate=(FX, "mean"), First=("Date", "min"), Last=("Date", "max"),
        ).reset_index()
        with left:
            st.subheader("Annual average exchange rate")
            partial = frame["Date"].iloc[-1] < pd.offsets.BYearEnd().rollback(
                pd.Timestamp(year=int(annual["Year"].iloc[-1]), month=12, day=31))
            coverage = annual["First"].dt.strftime("%d %b") + " – " + annual["Last"].dt.strftime("%d %b")
            if partial:
                coverage.iloc[-1] += " (partial year)"
            fig = go.Figure(go.Bar(
                x=annual["Year"], y=annual["Rate"], customdata=coverage,
                marker_color=[TEAL] * (len(annual) - 1) + ["#5EEAD4"],
                hovertemplate="%{x}: ₱%{y:.2f}<br>%{customdata}<extra></extra>",
            ))
            fig.update_yaxes(title_text=FX_UNIT, rangemode="tozero")
            show_chart(fig, height=250)
        with right:
            st.subheader("30-observation rolling volatility", help="Standard deviation of the last 30 daily percentage changes.")
            fig = go.Figure(line(trends, "volatility", "Volatility", ROSE, suffix="%"))
            fig.update_yaxes(title_text="Daily return volatility (%)")
            show_chart(fig, height=250)


def show_context(frame):
    st.header("Economic indicators", anchor="economic-indicators")
    st.write("See how the peso moved alongside economic indicators for the Philippines and the United States.")
    available = [column for column in INDICATORS if column in frame and frame[column].notna().any()]
    if not available:
        st.info("Economic indicators are unavailable for this dataset.")
        return

    categories = {
        name: [column for column in columns if column in available]
        for name, columns in INDICATOR_CATEGORIES.items()
    }
    group, series = st.columns(2)
    category = group.selectbox(
        "Indicator category", [name for name, values in categories.items() if values],
        key="indicator_category",
    )
    selected = series.selectbox(
        "Series", categories[category], format_func=lambda key: INDICATORS[key][0],
        key=f"indicator_{category}",
    )
    label, frequency, unit, explanation, source = INDICATORS[selected]
    st.markdown(explanation)
    periods = period_comparison(frame, selected, frequency)
    comparison = periods.dropna(subset=[FX, selected])
    if comparison.empty:
        st.info("No completed periods have both an exchange rate and an observation for this indicator.")
        return
    period_name = "years" if frequency == "Y" else "months"
    chart_data = periods.loc[periods["Date"].between(comparison["Date"].min(), comparison["Date"].max())].copy()
    if selected.endswith("_FDI"):
        chart_data[selected] /= 1_000_000_000

    latest_pair = chart_data.loc[chart_data[selected].notna()].iloc[-1]
    selected_period = latest_pair["Date"].strftime("%Y" if frequency == "Y" else "%B %Y")
    coefficient = comparison[FX].corr(comparison[selected]) if len(comparison) >= 3 else np.nan
    metric_cards([
        ("Latest matched value", f"{latest_pair[selected]:,.2f} {unit}", selected_period, ""),
        ("Correlation with USD/PHP", f"{coefficient:+.2f}" if np.isfinite(coefficient) else "Unavailable",
         "Historical association", ""),
        ("Matched periods", str(len(comparison)), "Annual" if frequency == "Y" else "Monthly", ""),
    ])

    fig = make_subplots(rows=2, cols=1, shared_xaxes=True, vertical_spacing=0.08)
    fig.update_layout(hoversubplots="axis")
    fig.add_trace(line(chart_data, FX, "Average USD/PHP"), row=1, col=1)
    fig.add_trace(line(chart_data, selected, label, AMBER), row=2, col=1)
    fig.update_yaxes(title_text=FX_UNIT, row=1, col=1)
    fig.update_yaxes(title_text=unit, row=2, col=1)
    fig.update_xaxes(hoverformat="%Y" if frequency == "Y" else "%b %Y")
    show_chart(fig, height=380)
    st.write(describe_association(coefficient, len(comparison), period_name))
    st.caption(f"Sources: Frankfurter and {source}. The charts compare observations from the same period. This is a historical association and does not establish causation.")

    st.subheader("Historical correlations")
    st.caption("Positive values move in the same direction as USD/PHP (weaker peso); negative values move inversely (stronger peso).")
    with st.container(key="correlation_toolbar"):
        filter_column, sort_column = st.columns([1, 1], vertical_alignment="center")
        frequency_filter = filter_column.segmented_control(
            "Observation frequency", ("All", "Annual", "Monthly"), default="All",
        ) or "All"
        ranking = sort_column.selectbox(
            "Sort correlations", ("Absolute strength", "Most positive", "Most negative", "Indicator name"),
            width=240,
        )
    rows = []
    for column in available:
        other_label, interval, *_ = INDICATORS[column]
        matched = period_comparison(frame, column, interval).dropna(subset=[FX, column])
        coefficient = matched[FX].corr(matched[column]) if len(matched) >= 3 else np.nan
        rows.append({
            "Indicator": other_label, "Frequency": "Annual" if interval == "Y" else "Monthly",
            "Matched periods": len(matched), "Correlation": coefficient,
            "Coverage": (f"{matched['Date'].min():%b %Y} – {matched['Date'].max():%b %Y}"
                         if not matched.empty else "Unavailable"),
        })
    table = pd.DataFrame(rows)
    if frequency_filter != "All":
        table = table.loc[table["Frequency"] == frequency_filter]
    if ranking == "Absolute strength":
        table = table.sort_values("Correlation", key=lambda values: values.abs(), ascending=False)
    elif ranking == "Indicator name":
        table = table.sort_values("Indicator")
    else:
        table = table.sort_values("Correlation", ascending=ranking == "Most negative")
    chart_rows = table.dropna(subset=["Correlation"])
    if chart_rows.empty:
        st.info("No correlations are available at this frequency.")
    else:
        fig = go.Figure(go.Bar(
            x=chart_rows["Correlation"], y=chart_rows["Indicator"], orientation="h",
            marker=dict(
                color=[INDIGO if value < 0 else TEAL for value in chart_rows["Correlation"]],
                cornerradius=4,
            ),
            text=chart_rows["Correlation"].map("{:+.2f}".format), textposition="outside",
            textfont=dict(color="#F8FAFC" if theme_type == "dark" else "#0F172A"),
            cliponaxis=False, selected=dict(marker=dict(opacity=1)), unselected=dict(marker=dict(opacity=1)),
            customdata=chart_rows[["Frequency", "Matched periods", "Coverage"]],
            hovertemplate="%{y}<br>Correlation %{x:+.2f}<br>%{customdata[0]} · %{customdata[1]} periods"
                          "<br>%{customdata[2]}<extra></extra>",
        ))
        fig.update_layout(clickmode="event+select")
        fig.update_xaxes(
            range=[-1.12, 1.12], title_text="Correlation", dtick=.5,
            showgrid=True, gridcolor="rgba(148,163,184,.17)",
            zeroline=True, zerolinecolor="rgba(148,163,184,.75)", zerolinewidth=2,
        )
        fig.update_yaxes(autorange="reversed")
        def select_correlation_indicator():
            points = st.session_state["correlation_bars"].selection.points
            if not points:
                return
            name = points[-1]["y"]
            for group_name, columns in categories.items():
                for column in columns:
                    if INDICATORS[column][0] == name:
                        st.session_state["indicator_category"] = group_name
                        st.session_state[f"indicator_{group_name}"] = column
                        return

        with st.container(key="correlation_chart"):
            show_chart(
                fig, height=max(210, 43 * len(chart_rows) + 48), hovermode="closest",
                key="correlation_bars", on_select=select_correlation_indicator, selection_mode="points",
            )
        st.caption("Select a bar to update the indicator chart above.")
    st.caption("Correlation does not establish causation. Annual and monthly results differ in resolution and sample size.")
    with st.expander("Correlation data"):
        correlation_table = table.to_html(
            index=False, border=0, justify="left", na_rep="—",
            formatters={"Matched periods": "{:d}".format, "Correlation": "{:+.2f}".format},
        )
        st.html(
            '<div class="correlation-data-table" role="region" aria-label="Correlation data" tabindex="0">'
            f'{correlation_table}</div>'
        )


def show_forecast(frame):
    st.header("Monthly forecast", anchor="monthly-forecast")
    st.write(
        "The model estimates the average USD/PHP rate for a future month. "
        "The comparison assumes the rate stays at the latest completed month’s average."
    )
    with st.container(horizontal=True, vertical_alignment="bottom", gap="small"):
        horizon = st.segmented_control(
            "Forecast horizon", (1, 2), default=1, required=True, key="forecast_horizon", wrap=False,
            format_func=lambda value: "1 month" if value == 1 else "2 months",
        )
        run_forecast = st.button("Run forecast", type="primary", key="run_forecast")
    cache = st.session_state.setdefault("forecast_results", {})
    key = (horizon, today.date(), frame["Date"].iloc[-1], st.session_state.get("dataset_version"))
    if run_forecast:
        try:
            with st.spinner("Evaluating historical forecasts…"):
                features = monthly_features(frame, as_of=today.date())
                cache[key] = (features, *backtest_forecast(features, horizon))
        except (ValueError, RuntimeError) as error:
            st.error(f"Forecast evaluation could not complete: {error}")
    if key not in cache:
        st.caption("Run the selected horizon to see its predicted average and historical evaluation.")
        return
    features, history, prediction = cache[key]
    methods = ("Random forest", "Unchanged-rate baseline")
    if history.empty:
        reliability_note = "There are too few historical forecasts to compare this estimate with the baseline."
    else:
        actual = history["Actual"]
        baseline = history[methods[1]]
        errors = history[list(methods)].sub(actual, axis=0).abs().mean()
        model_error, baseline_error = errors
        if np.isclose(model_error, baseline_error, rtol=1e-9, atol=1e-12):
            reliability_note = "The model and unchanged-rate baseline were equally accurate"
        elif model_error < baseline_error:
            reliability_note = "The model was historically more accurate than the unchanged-rate baseline"
        else:
            reliability_note = "Historically, assuming the rate stayed unchanged was more accurate than the model"
        reliability_note += f" at the {horizon}-month horizon."

    if prediction is None:
        st.info("The latest available month has insufficient history for this forecast.")
    else:
        origin = features.index[-1]
        target = origin + horizon
        baseline_rate = features.at[origin, "Latest average"]
        delta = round(prediction - baseline_rate, 2)
        delta_sign = "+" if delta > 0 else "−" if delta < 0 else ""
        st.html(f"""
            <div class="peso-kpi peso-forecast-summary">
                <div>
                    <p class="peso-unit">Predicted average · {target:%B %Y}</p>
                    <p class="peso-rate">₱{prediction:.2f}</p>
                    <p class="peso-unit">Per US dollar</p>
                    <p class="peso-unit">Data through {origin:%B %Y} (last completed month used)</p>
                </div>
                <div>
                    <p class="peso-unit">Unchanged-rate baseline</p>
                    <p><strong>₱{baseline_rate:.2f}</strong></p>
                    <p class="peso-unit">{delta_sign}₱{abs(delta):.2f} vs. baseline per US dollar</p>
                </div>
                <p class="peso-forecast-reliability">{reliability_note}</p>
            </div>
        """)
        if target < today.to_period("M"):
            st.info("This target month has passed. A current forecast requires more recent observations.")

    if history.empty:
        st.info("More completed months are needed to compare the model with the unchanged-rate baseline.")
        return

    if prediction is None:
        st.write(reliability_note)
    error_labels = errors.map("₱{:.2f}".format)
    accuracy = (np.sign(history[methods[0]] - baseline) == np.sign(actual - baseline)).mean()
    metric_cards([
        ("Random forest MAE", error_labels[methods[0]], "Per US dollar", ""),
        ("Baseline MAE", error_labels[methods[1]], "Per US dollar", ""),
        ("Model direction correct", f"{accuracy:.1%}", "Across historical forecasts", ""),
        ("Historical forecasts", str(len(history)), f"{horizon}-month horizon", ""),
    ])
    fig = go.Figure(go.Bar(
        x=errors.to_list(), y=list(methods), orientation="h",
        marker=dict(color=[INDIGO, AMBER], cornerradius=6),
        text=error_labels.to_list(), textposition="outside", cliponaxis=False,
        textfont=dict(color="#f8fafc" if theme_type == "dark" else "#0f172a"),
        hovertemplate="%{y}: %{text}<extra></extra>",
    ))
    fig.update_layout(bargap=0.45)
    fig.update_xaxes(
        range=[0, max(errors.max() * 1.25, 0.1)], tickprefix="₱", tickformat=".1f",
        title_text="Mean absolute error per US dollar · lower is better",
    )
    with st.container(key="forecast_mae_chart"):
        show_chart(fig, height=190, hovermode="closest")

    with st.expander("See historical results and method"):
        st.html(f"""
            <div class="forecast-comparison-table">
                <table aria-label="Historical forecast comparison">
                    <thead><tr>
                        <th scope="col">Method</th>
                        <th scope="col">Mean absolute error (PHP per USD)</th>
                        <th scope="col">Direction correct (%)</th>
                    </tr></thead>
                    <tbody>
                        <tr><th scope="row">{methods[0]}</th><td>{error_labels[methods[0]]}</td><td>{accuracy:.1%}</td></tr>
                        <tr><th scope="row">{methods[1]}</th><td>{error_labels[methods[1]]}</td><td>—</td></tr>
                    </tbody>
                </table>
            </div>
        """)
        chart = history.assign(Date=pd.to_datetime(history["Month"]))
        model = line(chart, methods[0], methods[0], INDIGO)
        comparison = line(chart, methods[1], methods[1], AMBER)
        comparison.update(line_dash="dash")
        observed = line(chart, "Actual", "Observed")
        fig = go.Figure([observed, model, comparison])
        fig.update_traces(hovertemplate="₱%{y:.2f}<extra>%{fullData.name}</extra>")
        fig.update_xaxes(hoverformat="%b %Y")
        fig.update_yaxes(title_text=FX_UNIT, tickprefix="₱")
        show_chart(fig, height=300)
        st.subheader("Historical forecast errors")
        residuals = chart.assign(
            model_error=chart[methods[0]] - chart["Actual"],
            baseline_error=chart[methods[1]] - chart["Actual"],
        )
        fig = go.Figure([
            go.Scatter(
                x=chart["Date"], y=np.zeros(len(chart)), mode="lines", name="Observed",
                line=dict(width=0), showlegend=False,
            ),
            line(residuals, "model_error", methods[0], INDIGO),
            line(residuals, "baseline_error", methods[1], AMBER),
        ])
        fig.update_traces(hovertemplate="₱%{y:.2f}<extra>%{fullData.name}</extra>")
        fig.update_layout(margin=dict(t=40))
        fig.update_xaxes(hoverformat="%b %Y")
        fig.update_yaxes(
            title_text="Forecast error (PHP)", tickprefix="₱", zeroline=True,
            zerolinewidth=1.5, zerolinecolor="#64748b",
        )
        show_chart(fig, height=240)
        st.caption("Each forecast uses information available at its historical forecast date. Direction counts whether the rate rose, fell, or stayed unchanged relative to the starting monthly average.")


today = pd.Timestamp.now(tz="Asia/Manila").tz_localize(None).normalize()


def dashboard_page():
    st.title("The Philippine Peso", anchor="overview")
    tabs = (
        ("overview", "overview", "⌂", "Overview"),
        ("history", "exchange-rate-history", "↗", "Exchange-rate history"),
        ("timeline", "historical-timeline", "◴", "Historical timeline"),
        ("indicators", "economic-indicators", "▥", "Economic indicators"),
        ("forecast", "monthly-forecast", "∿", "Monthly forecast"),
        ("about", "about", "ⓘ", "About"),
    )
    initial = st.query_params.get("tab", "overview")
    if initial not in {tab for tab, *_ in tabs}:
        initial = "overview"
    buttons = "".join(
        f'<button type="button" data-tab="{tab}" data-section="{section}"'
        f'{" aria-current=location" if tab == initial else ""}>'
        f'<span aria-hidden="true">{icon}</span>{label}</button>'
        for tab, section, icon, label in tabs
    )
    with st.container(key="section_navigation"):
        st.html(
            f'<nav class="section-buttons" id="peso-section-buttons" aria-label="Dashboard sections">{buttons}'
            '<button class="peso-theme-toggle" type="button" aria-label="Switch theme" title="Switch theme">'
            '<span class="peso-theme-icon" aria-hidden="true"></span></button></nav>'
            + """
            <script>
            (() => {
                const nav = document.getElementById("peso-section-buttons");
                if (!nav) return;
                const buttons = [...nav.querySelectorAll("button[data-tab]")];
                const scroller = nav.closest('[data-testid="stMain"]') || window;
                window.pesoNavigationCleanup?.();
                const initialNavigation = !window.pesoNavigationCleanup;
                const handlers = new AbortController();
                const options = {passive: true, signal: handlers.signal};
                const toggle = nav.querySelector(".peso-theme-toggle");
                const currentTheme = () => nav.closest('[data-testid="stApp"]')?.dataset.pesoTheme || "light";
                const updateThemeButton = () => {
                    const dark = currentTheme() === "dark";
                    const label = dark ? "Switch to light mode" : "Switch to dark mode";
                    toggle.dataset.icon = dark ? "sun" : "moon";
                    toggle.setAttribute("aria-label", label);
                    toggle.title = label;
                };
                updateThemeButton();
                window.addEventListener("peso-theme-changed", updateThemeButton, options);
                toggle.addEventListener("click", () => {
                    const menu = document.querySelector('[data-testid="stMainMenuButton"]');
                    if (!menu) return;
                    const target = currentTheme() === "dark" ? "light" : "dark";
                    if (menu.getAttribute("aria-expanded") !== "true") menu.click();
                    let retries = 30;
                    const chooseTheme = () => {
                        if (handlers.signal.aborted) return;
                        const group = document.querySelector('[data-testid="stThemeSwitcher"]');
                        const option = [...(group?.querySelectorAll('[role="menuitemradio"]') || [])]
                            .find(item => (item.getAttribute("aria-label") || item.textContent).trim().toLowerCase().endsWith(target));
                        if (option) {
                            option.click();
                            requestAnimationFrame(() => {
                                if (menu.getAttribute("aria-expanded") === "true") menu.click();
                                toggle.focus({preventScroll: true});
                            });
                        } else if (--retries > 0) {
                            requestAnimationFrame(chooseTheme);
                        }
                    };
                    requestAnimationFrame(chooseTheme);
                }, options);

                window.pesoNavigationCleanup = () => handlers.abort();
                const current = () => buttons.find(button => button.dataset.tab ===
                    new URL(location.href).searchParams.get("tab")) || buttons[0];
                const activate = (active) => buttons.forEach(button => {
                    if (button === active) button.setAttribute("aria-current", "location");
                    else button.removeAttribute("aria-current");
                });
                const writeUrl = (tab, push) => {
                    const url = new URL(location.href);
                    if (url.searchParams.get("tab") === tab) return;
                    url.searchParams.set("tab", tab);
                    if (push) history.pushState(history.state, "", url);
                    else history.replaceState(history.state, "", url);
                };
                let suppressScroll = 0;
                const go = (button, smooth, focus, attempts = 90) => {
                    if (!nav.isConnected || handlers.signal.aborted) return;
                    const section = document.getElementById(button.dataset.section);
                    if (!section) {
                        if (attempts > 0) requestAnimationFrame(() => go(button, smooth, focus, attempts - 1));
                        return;
                    }
                    activate(button);
                    if (focus) {
                        section.setAttribute("tabindex", "-1");
                        section.focus({preventScroll: true});
                    }
                    const behavior = smooth && !matchMedia("(prefers-reduced-motion: reduce)").matches
                        ? "smooth" : "instant";
                    suppressScroll = performance.now() + (behavior === "smooth" ? 850 : 140);
                    section.scrollIntoView({behavior, block: "start"});
                };
                nav.addEventListener("click", event => {
                    const button = event.target.closest("button[data-tab]");
                    if (!button) return;
                    writeUrl(button.dataset.tab, true);
                    go(button, true, true);
                }, options);
                const restore = () => go(current(), false, false);
                window.addEventListener("popstate", restore, options);
                scroller.addEventListener("scroll", () => {
                    if (performance.now() < suppressScroll) return;
                    const line = Math.max(nav.getBoundingClientRect().bottom + 56, 130);
                    const active = buttons.filter(button => {
                        const section = document.getElementById(button.dataset.section);
                        return section && section.getBoundingClientRect().top <= line;
                    }).at(-1) || buttons[0];
                    activate(active);
                    writeUrl(active.dataset.tab, false);
                }, options);
                activate(current());
                if (initialNavigation && new URL(location.href).searchParams.has("tab")) restore();
            })();
            </script>
            """,
            unsafe_allow_javascript=True,
        )
    csv_path = Path(__file__).with_name("FX_WIDE.csv")
    if not csv_path.is_file():
        st.error("The published exchange-rate dataset is unavailable.")
        return
    version = csv_path.stat().st_mtime_ns
    st.session_state["dataset_version"] = version
    frame = load_data(csv_path, version)
    if frame.empty:
        st.error("No exchange-rate observations are available.")
        return
    show_today(frame)
    st.divider()
    show_history(frame)
    st.divider()
    show_context(frame)
    st.divider()
    show_forecast(frame)
    st.divider()
    show_about()
    st.html("""
        <button id="peso-back-to-top" class="peso-back-to-top" type="button"
                aria-label="Back to top" inert>
            <svg aria-hidden="true" width="18" height="18" viewBox="0 0 24 24"
                 fill="none" stroke="currentColor" stroke-width="2.25"
                 stroke-linecap="round" stroke-linejoin="round">
                <path d="M12 19V5m-7 7 7-7 7 7"/>
            </svg>
        </button>
        <script>
        (() => {
            const button = document.getElementById("peso-back-to-top");
            if (!button) return;
            const scroller = button.closest('[data-testid="stMain"]') || window;
            window.pesoBackToTopHandlers?.abort();
            const handlers = new AbortController();
            window.pesoBackToTopHandlers = handlers;

            const updateVisibility = () => {
                const visible = (scroller === window ? window.scrollY : scroller.scrollTop) > 350;
                button.classList.toggle("is-visible", visible);
                button.inert = !visible;
            };
            scroller.addEventListener("scroll", updateVisibility, {passive: true, signal: handlers.signal});
            button.addEventListener("click", () => {
                const heading = document.getElementById("overview");
                if (heading) {
                    heading.setAttribute("tabindex", "-1");
                    heading.focus({preventScroll: true});
                }
                const behavior = matchMedia("(prefers-reduced-motion: reduce)").matches ? "instant" : "smooth";
                scroller.scrollTo({top: 0, behavior});
            }, {signal: handlers.signal});
            updateVisibility();
        })();
        </script>
        """, unsafe_allow_javascript=True)


def show_about():
    st.header("About this dashboard", anchor="about")
    st.write("The Philippine Peso is a public dashboard for exploring USD/PHP history, economic indicators, and monthly forecasts.")

    st.header("Data and methodology")
    st.write(
        "Exchange rates come from Frankfurter. Economic indicators come from the World Bank, "
        "US Energy Information Administration, Federal Reserve Economic Data, and Bangko Sentral ng Pilipinas."
    )
    st.write(
        "The exchange rate is expressed in Philippine pesos per US dollar. A higher value means "
        "one US dollar buys more pesos. Reference rates may differ from prices offered by banks and remittance services."
    )
    st.markdown("[Data sources, forecast methods, and update schedule](https://github.com/Forex-DataViz/forex-dashboard#readme)")

    st.header("Team")
    st.write("Bryant Kenzo Carolino, Ulrik Garbriyel Favorada, Sean Eldridge Lavado, Sam Dominique Punzalan, and Thom Daniel Yutuc.")

    st.header("Appearance")
    st.write("Use the theme button beside About to switch between Light and Dark. The Streamlit menu also offers System mode.")
    st.caption("For education and research.")


dashboard_page()
