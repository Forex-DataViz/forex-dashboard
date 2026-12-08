from base64 import b64encode
from functools import lru_cache
from gzip import compress
from hashlib import sha256
from io import BytesIO
from html import escape
import json
from pathlib import Path

from math import ceil

import numpy as np
import pandas as pd
import plotly.graph_objects as go
from plotly.offline import get_plotlyjs
import streamlit as st

from forex.dataset import read_snapshot
from forex.forecast import evaluate_forecast, monthly_features
from forex.indicators import POLICY, RESERVES, comparison, correlation_sample, validate_observations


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
def load_data(fx_bytes):
    frame = pd.read_csv(BytesIO(fx_bytes))
    frame["Date"] = pd.to_datetime(frame["Date"], errors="coerce")
    frame[FX] = pd.to_numeric(frame[FX], errors="coerce")
    if (frame["Date"].isna().any() or frame["Date"].duplicated().any()
            or not (np.isfinite(frame[FX]) & frame[FX].gt(0)).all()):
        raise ValueError("Exchange rates require unique dates and finite positive values.")
    return frame.sort_values("Date")


@st.cache_data
def load_observations(data):
    return validate_observations(pd.read_csv(BytesIO(data), dtype={"reference_period": str}))


@st.cache_data(show_spinner=False)
def backtest_forecast(features, horizon):
    return evaluate_forecast(features, horizon)


def style_chart(fig, height, hovermode, interactive):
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
def show_chart(fig, height=350, hovermode="x unified", interactive=False, **chart_options):
    style_chart(fig, height, hovermode, interactive)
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


def format_rate(value, *, detailed=False):
    precision = 3 if detailed else 2
    return f"₱{value:,.{precision}f}"


def format_signed(value, *, precision=2):
    return f"{value:+,.{precision}f}"


def reference_freshness(observation, current_date):
    age = (current_date - observation).days
    if age < 0:
        return "Observation dated ahead of today"
    # Weekdays are expected publication days. Allow one weekday for timing
    # or a single holiday. This is not a publisher holiday calendar.
    missed = len(pd.bdate_range(observation + pd.Timedelta(days=1), current_date))
    status = "Stale reference rate" if missed > 1 else "Recent observation"
    if age > 0:
        status += f" · {age} calendar {'day' if age == 1 else 'days'} ago"
    return status


def show_today(frame):
    latest = frame.iloc[-1]
    last_date, rate = latest["Date"], latest[FX]
    recent = frame.loc[frame["Date"] >= last_date - pd.Timedelta(days=30)]
    local_today = pd.Timestamp.now(tz="Asia/Manila").tz_localize(None).normalize()
    freshness = reference_freshness(last_date, local_today)
    previous = frame[FX].iloc[-2] if len(frame) > 1 else None
    change_label, tone = "Previous observation unavailable", "flat"
    if previous is not None:
        change = rate - previous
        symbol, meaning, tone = direction(round(change, 2))
        change_label = f"{symbol} {format_signed(change)} PHP ({change / previous:+.2%}) · {meaning}"

    with st.container(key="peso_hero_panel"):
        left, right = st.columns(2, vertical_alignment="center")
        left.html(f"""
            <div class="peso-hero">
              <p class="peso-unit">Latest available USD/PHP reference rate · Pesos per US dollar</p>
              <p class="peso-rate">{format_rate(rate)}</p>
              <p class="peso-signal {tone}">{change_label}</p>
              <p class="peso-date">{last_date:%d %b %Y} · Frankfurter</p>
              <p class="peso-freshness">{freshness}</p>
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
            st.html(f'<p class="peso-unit spark-caption">{recent["Date"].iloc[0]:%d %b %Y} – {last_date:%d %b %Y}</p>')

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
            <div class="peso-range" role="img" aria-label="Current {format_rate(rate)}, low {format_rate(low)}, high {format_rate(high)}">
                <span class="peso-range-marker" style="left:{position:.4f}%"></span>
            </div>
            <div class="peso-range-labels"><small>Low {format_rate(low)}</small><small>High {format_rate(high)}</small></div>
          </div>
          <div class="peso-kpi"><span>30-day average</span><strong>{format_rate(recent[FX].mean())}</strong>
            <small>{len(recent)} published observations</small></div>
        </div>
    """)

    features = monthly_features(frame, as_of=today.date())
    candidate = features.dropna()
    if not candidate.empty:
        st.caption(f"Latest eligible forecast input: {candidate.index[-1]:%B %Y}. "
                       "Run a forecast to see its evaluated window and unchanged-rate comparison.")

    chart_frame = st.container(key="exchange_chart_frame")
    with chart_frame:
        st.header("Exchange-rate history", anchor="exchange-rate-history")
    with chart_frame, filter_toolbar("exchange_toolbar"):
        selected = st.segmented_control(
            "Chart date range", list(RANGES), default="3M", label_visibility="collapsed",
        ) or "3M"
        fullscreen_slot = st.empty()
    months = RANGES[selected]
    history = frame.assign(change=frame[FX].diff(), percent=frame[FX].pct_change(fill_method=None) * 100)
    visible = history if months is None else history.loc[history["Date"] >= last_date - pd.DateOffset(months=months)]
    fig = go.Figure()
    trace = line(history, FX, "USD/PHP")
    trace.update(
        customdata=[
            f"Prior observation: {format_signed(row.change)} PHP ({row.percent:+.2f}%)"
            if pd.notna(row.change) else "Previous observation unavailable"
            for row in history.itertuples()
        ],
        hovertemplate="%{x|%d %b %Y}<br>₱%{y:,.2f}<br>%{customdata}<extra></extra>",
        showlegend=False,
    )
    shaded_rate(fig, history, trace)
    fig.add_hline(y=rate, line_dash="dot", line_width=1, line_color=TEAL)
    fig.add_trace(go.Scatter(x=[last_date], y=[rate], mode="markers", marker=dict(color=TEAL, size=8),
                             showlegend=False, hoverinfo="skip"))
    fig.add_annotation(xref="paper", x=0.99, xanchor="right", y=rate, yshift=12,
                       text=format_rate(rate), showarrow=False, bgcolor="#0F766E",
                       font=dict(color="white"), borderpad=3)
    views = {}
    x_padding = pd.Timedelta(days=2)
    for label, count in RANGES.items():
        start = history["Date"].iloc[0] if count is None else last_date - pd.DateOffset(months=count)
        values = history.loc[history["Date"] >= start, FX]
        low, high = values.min(), values.max()
        floor = low - max((high - low) * .12, .1)
        views[label] = {
            "x": [start.isoformat(), (last_date + x_padding).isoformat()],
            "y": [floor, high + max((high - floor) * .10, .12)],
        }
    fig.update_yaxes(side="right", title_text=FX_UNIT, tickprefix="₱", tickformat=".2f", rangemode="normal")
    fig.update_xaxes(type="date", nticks=7)
    style_chart(fig, 365, "closest", True)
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
        """, width="content", unsafe_allow_javascript=True)
    with chart_frame:
        chart = (
            '<div id="exchange-viewport" role="group" aria-label="USD/PHP exchange-rate history" '
            f'data-views="{escape(json.dumps(views), quote=True)}">'
            '<p class="plot-status" role="status">Loading exchange-rate history…</p></div>'
        )
        script = Path(__file__).with_name(".streamlit").joinpath("exchange-viewport.js").read_text()
        st.html(chart + f"<script>(() => {{const figure = {fig.to_json()};\n{script}}})();</script>",
                unsafe_allow_javascript=True)
    st.caption(f"A rising rate means one US dollar buys more pesos. {SOURCE}")

    show_exchange_table(visible)


def analysis_expander(label, key, icon):
    return st.expander(label, key=key, icon=f":material/{icon}:", type="compact", on_change="rerun")


def filter_toolbar(key):
    return st.container(key=key, horizontal=True, vertical_alignment="bottom", gap="small")


def analysis_table(key, label, columns, rows, numeric=(), newest_first=False):
    headers = "".join(
        f'<th scope="col" class="{"numeric" if index in numeric else ""}"'
        f'{" aria-sort=descending" if newest_first and index == 0 else ""}>'
        f'<button type="button">{escape(column)}<span aria-hidden="true"></span></button></th>'
        for index, column in enumerate(columns)
    )
    body = "".join(
        "<tr>" + "".join(
            f'<td class="{"numeric" if index in numeric else ""} {escape(tone)}"'
            + (f' data-value="{escape(str(value), quote=True)}"' if value is not None else "")
            + f'>{escape(display)}</td>'
            for index, (display, value, tone) in enumerate(row)
        ) + "</tr>"
        for row in rows
    )
    st.html(f"""
        <div id="{key}" class="analysis-table" role="region" aria-label="{escape(label)}" tabindex="0">
            <table aria-label="{escape(label)}">
                <thead><tr>{headers}</tr></thead><tbody>{body}</tbody>
            </table>
        </div>
        <script>
        (() => {{
            const region = document.getElementById("{key}");
            if (!region) return;
            const table = region.querySelector("table");
            const body = table.tBodies[0];
            const headers = [...table.tHead.rows[0].cells];
            const originalRows = [...body.rows];
            const collator = new Intl.Collator(undefined, {{numeric: true}});
            headers.forEach((header, column) => {{
                header.querySelector("button").onclick = () => {{
                    const ascending = header.getAttribute("aria-sort") !== "ascending";
                    const sorted = [...originalRows].sort((first, second) => {{
                        const a = first.cells[column].dataset.value;
                        const b = second.cells[column].dataset.value;
                        if (a === undefined || b === undefined) {{
                            return Number(a === undefined) - Number(b === undefined);
                        }}
                        const order = Number.isFinite(Number(a)) && Number.isFinite(Number(b))
                            ? Number(a) - Number(b) : collator.compare(a, b);
                        return ascending ? order : -order;
                    }});
                    headers.forEach(cell => cell.removeAttribute("aria-sort"));
                    header.setAttribute("aria-sort", ascending ? "ascending" : "descending");
                    body.append(...sorted);
                    region.scrollTop = 0;
                }};
            }});
        }})();
        </script>
    """, unsafe_allow_javascript=True)


def show_exchange_table(rates):
    # Changes are computed on the full chronological series before chart filtering.
    ordered = rates.sort_values("Date", ascending=False)
    exported = ordered[["Date", FX]].rename(columns={FX: FX_UNIT})
    exported["Date"] = exported["Date"].dt.strftime("%Y-%m-%d")
    rows = []
    for date, rate, change, percent in ordered[["Date", FX, "change", "percent"]].itertuples(index=False, name=None):
        movement = percentage = ("—", None, "")
        if pd.notna(change) and pd.notna(percent):
            _, _, tone = direction(change)
            arrow = {"higher": "↑", "lower": "↓", "flat": "•"}[tone]
            movement = (f"{arrow} {change:+.3f}", change, tone)
            percentage = (f"{percent:+.2f}%", percent, tone)
        rows.append(((f"{date:%Y-%m-%d}", f"{date:%Y%m%d}", ""), (f"{rate:,.3f}", rate, ""), movement, percentage))
    with analysis_expander("View exchange-rate data", "analysis_exchange", "table_chart"):
        st.download_button("Download CSV", exported.to_csv(index=False), file_name="usd-php.csv",
                           mime="text/csv", icon=":material/download:", on_click="ignore", key="exchange_csv")
        analysis_table("exchange-table", "Published exchange-rate observations",
                       ("Date", "Rate (PHP)", "Daily Change (PHP)", "Change (%)"),
                       rows, numeric=(1, 2, 3), newest_first=True)


def show_history(frame):
    st.header("Historical timeline", anchor="historical-timeline")
    st.write("Select a period to see how the exchange rate moved around it.")
    history_selection(frame)
    show_history_chart(frame)
    titles = escape(json.dumps([f"{date[:4]} · {label}" for label, (date, _, _) in HISTORICAL_PERIODS.items()]), quote=True)
    st.html(f'<div id="timeline-tooltip" data-titles="{titles}" role="tooltip" aria-hidden="true"></div>')
    timeline_script = Path(__file__).with_name(".streamlit").joinpath("timeline.js").read_text()
    st.html(f"<script>{timeline_script}</script>", unsafe_allow_javascript=True)
    st.caption("Shading marks the selected dates. It does not isolate the event’s effect on the exchange rate.")

    with analysis_expander("Longer-term trends and volatility", "analysis_trends", "show_chart"):
        trends = frame.assign(
            average=frame[FX].rolling(30).mean(),
            volatility=frame[FX].pct_change(fill_method=None).rolling(30).std() * 100,
        )
        with filter_toolbar("trend_toolbar"):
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


@st.fragment
def history_selection(frame):
    event = st.session_state.get("history_event", "Global financial crisis")
    with st.container(key="timeline_controls"):
        for label, (start_date, _, _) in HISTORICAL_PERIODS.items():
            st.button(
                start_date[:4], key=f"timeline_{start_date[:4]}",
                type="primary" if label == event else "secondary",
                on_click=st.session_state.update, args=({"history_event": label},),
            )
    st.html('<p id="timeline-navigation-status" class="timeline-status" role="status"></p>')
    with st.container(key="history_stage"):
        show_history_event(frame, event)
    start, end, _ = HISTORICAL_PERIODS[event]
    observations = frame.loc[frame["Date"].between(start, end)]
    details = analysis_expander("View historical event observations", "timeline_observations", "table_chart")
    with details:
        if details.open:
            rows = [
                ((f"{date:%d %b %Y}", f"{date:%Y%m%d}", ""), (f"{rate:,.3f}", rate, ""))
                for date, rate in observations[["Date", FX]].itertuples(index=False, name=None)
            ]
            analysis_table("timeline-observation-table", f"{event} · published daily reference rates",
                           ("Date", "USD/PHP (pesos per US dollar)"), rows, numeric=(1,))


def show_history_event(frame, event):
    start_text, end_text, description = HISTORICAL_PERIODS[event]
    start, end = pd.Timestamp(start_text), pd.Timestamp(end_text)
    window = frame.loc[frame["Date"].between(start, end)]
    metrics = [(label, None, "—", "Unavailable", "", "") for label in
               ("Start rate", "Peak rate", "Lowest rate", "Ending rate", "Net change")]
    if not window.empty:
        first, last = window.iloc[0], window.iloc[-1]
        peak = window.loc[window[FX].idxmax()]
        trough = window.loc[window[FX].idxmin()]
        delta = last[FX] / first[FX] - 1
        symbol, meaning, tone = direction(round(delta, 4))
        metrics[:4] = [
            (label, row[FX], format_rate(row[FX], detailed=True), f"{row['Date']:%d %b %Y}", "", "")
            for label, row in zip(("Start rate", "Peak rate", "Lowest rate", "Ending rate"), (first, peak, trough, last))
        ]
        metrics[4] = (
            "Net change", delta * 100 if len(window) > 1 else None,
            f"{delta:+.2%}" if len(window) > 1 else "—",
            meaning if len(window) > 1 else "One observation", tone,
            symbol if len(window) > 1 else "",
        )
    cards = "".join(
        f'<div class="peso-kpi timeline-kpi"><span>{label}</span>'
        f'<strong class="{tone}" data-number="{value if value is not None else ""}">'
        f'<span class="timeline-direction" aria-hidden="true">{symbol}</span>'
        f'<span class="timeline-number" aria-hidden="true">{display}</span>'
        f'<span class="peso-visually-hidden">{display}</span></strong><small>{detail}</small></div>'
        for label, value, display, detail, tone, symbol in metrics
    )
    st.html(f"""
        <div class="timeline-event" data-year="{start.year}">
            <div class="timeline-summary">
                <h3>{escape(event)}</h3><p>{escape(description)}</p>
                <small>{start:%d %b %Y} – {end:%d %b %Y}</small>
            </div>
            <div class="peso-kpis timeline-kpis">{cards}</div>
        </div>
    """)


def show_history_chart(frame):
    """Render a single observed series so viewport changes never interpolate rates."""
    views = {}
    for start_text, end_text, _ in HISTORICAL_PERIODS.values():
        start, end = pd.Timestamp(start_text), pd.Timestamp(end_text)
        left, right = start - pd.Timedelta(days=30), end + pd.Timedelta(days=30)
        nearby = frame.loc[frame["Date"].between(left, right)]
        window = nearby.loc[nearby["Date"].between(start, end)]
        rates = nearby[FX] if not nearby.empty else frame[FX]
        low, high = rates.min(), rates.max()
        floor = low - max((high - low) * .12, .1)
        ceiling = high + max((high - floor) * .24, .35)
        annotations = []
        markers = []
        if not window.empty:
            first, last = window.iloc[0], window.iloc[-1]
            peak, trough = window.loc[window[FX].idxmax()], window.loc[window[FX].idxmin()]
            markers = [(label, row["Date"].isoformat(), float(row[FX])) for label, row in
                       (("Start", first), ("Peak", peak), ("Low", trough), ("End", last))]
            for label, row in (("Start", first), ("Peak", peak)):
                if label == "Start" and first["Date"] == peak["Date"]:
                    continue
                annotations.append(dict(
                    x=row["Date"].isoformat(), y=float(row[FX]),
                    text="Start" if label == "Start" else f"Peak ₱{row[FX]:,.2f}",
                    showarrow=True, arrowhead=0, arrowcolor="#39A79D", ay=24 if label == "Start" else -22,
                    **event_annotation_style(),
                ))
        views[str(start.year)] = dict(
            x=[left.isoformat(), right.isoformat()], y=[float(floor), float(ceiling)],
            window=[start.isoformat(), end.isoformat()], annotations=annotations, markers=markers,
            dtick=max(1, ceil((high - floor) / 5)),
        )

    # Keep this figure's HTML constant across widget reruns. The client
    # applies the selected fragment state when the persistent chart mounts.
    year = HISTORICAL_PERIODS["Global financial crisis"][0][:4]
    initial = views[year]
    dates = frame["Date"].dt.strftime("%Y-%m-%d").tolist()
    trace = go.Scatter(
        x=dates, y=frame[FX].tolist(), mode="lines", name="USD/PHP", line=dict(color=TEAL, width=2.5),
        fill="tozeroy", fillgradient=dict(type="vertical", colorscale=[
            [0, "rgba(20,184,166,0)"], [1, "rgba(20,184,166,.27)"],
        ]), hovertemplate="%{x|%b %d, %Y} — ₱%{y:,.3f}<extra>USD/PHP</extra>",
    )
    markers = go.Scatter(
        x=[row[1] for row in initial["markers"]], y=[row[2] for row in initial["markers"]],
        text=[row[0] for row in initial["markers"]], mode="markers", showlegend=False,
        marker=dict(color=TEAL, size=7, line=dict(color="#0F172A", width=1)),
        hovertemplate="%{text}: %{x|%b %d, %Y} — ₱%{y:,.3f}<extra></extra>",
    )
    fig = go.Figure([trace, markers])
    start, end = initial["window"]
    fig.add_vrect(x0=start, x1=end, fillcolor="rgba(34,179,165,0.13)", line_width=0, layer="below")
    for boundary in (start, end):
        fig.add_vline(x=boundary, line_color="#39A79D", line_dash="dash", line_width=1)
    fig.update_layout(
        height=385, margin=dict(l=12, r=14, t=22, b=24), showlegend=False, dragmode=False,
        paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)", template="none",
        font=dict(family="Inter, system-ui, sans-serif", size=12, color=CHART_LABEL["font_color"]),
        hovermode="closest", hoverlabel=CHART_LABEL, annotations=initial["annotations"],
    )
    fig.update_xaxes(type="date", range=initial["x"], showgrid=False, showspikes=True,
                     spikemode="across", spikesnap="cursor", spikecolor="#94A3B8", spikethickness=1)
    fig.update_yaxes(title_text=FX_UNIT, tickprefix="₱", tickformat=".0f", range=initial["y"],
                     dtick=initial["dtick"], gridcolor="rgba(148,163,184,.17)", zeroline=False,
                     automargin=True, showspikes=True, spikemode="across", spikesnap="cursor",
                     spikecolor="#94A3B8", spikethickness=1)
    chart = (
        f'<div class="st-key-history_chart" id="history-viewport" role="group" '
        f'aria-label="Historical USD/PHP chart" data-year="{year}" '
        f'data-views="{escape(json.dumps(views), quote=True)}">'
        '<p class="plot-status" role="status">Loading historical chart…</p></div>'
    )
    st.html(chart + f"""
        <script>
        (() => {{
            const chart = document.getElementById("history-viewport");
            if (!chart || chart.plotReady) return;
            chart.plotReady = (window.pesoPlotlyReady || new Promise(resolve =>
                window.addEventListener("peso-plotly-ready", () => resolve(window.pesoPlotlyReady), {{once: true}})
            )).then(async plotly => {{
                if (!chart.isConnected) return null;
                const figure = {fig.to_json()};
                const latest = chart.dataset.targetYear
                    || document.querySelector(".timeline-event")?.dataset.year || chart.dataset.year;
                const view = JSON.parse(chart.dataset.views)[latest];
                if (view) {{
                    figure.layout.xaxis.range = view.x;
                    Object.assign(figure.layout.yaxis, {{range: view.y, dtick: view.dtick}});
                    figure.layout.annotations = view.annotations;
                    const [start, end] = view.window;
                    [[start, end], [start, start], [end, end]].forEach(([x0, x1], i) =>
                        Object.assign(figure.layout.shapes[i], {{x0, x1}}));
                    ["text", "x", "y"].forEach((key, i) => {{
                        figure.data[1][key] = view.markers.map(row => row[i]);
                    }});
                    chart.dataset.year = latest;
                }}
                chart.replaceChildren();
                await plotly.newPlot(chart, figure.data, figure.layout, {{
                    responsive: true, displayModeBar: false, scrollZoom: false,
                }});
                return plotly;
            }}).catch(error => {{
                console.error("Historical chart initialization:", error);
                if (chart.isConnected) {{
                    const status = document.createElement("p");
                    status.className = "plot-status";
                    status.setAttribute("role", "status");
                    status.textContent = "Historical chart unavailable. Reload to retry, or use the event observations table.";
                    chart.replaceChildren(status);
                }}
                return null;
            }});
        }})();
        </script>
    """, unsafe_allow_javascript=True)


correlation_ranking_component = st.components.v2.component(
    "correlation_ranking",
    html="""
        <div class="correlation-ranking" role="group" aria-label="Historical correlation ranking">
            <div class="correlation-ranking-body">
                <div class="correlation-plot-area" aria-hidden="true">
                    <div class="correlation-plot-grid"><i></i><i></i><i></i><i></i><i></i></div>
                </div>
                <div class="correlation-rows"></div>
                <p class="correlation-empty" hidden>No correlations are available at this frequency.</p>
            </div>
            <div class="correlation-axis correlation-plot-area" aria-hidden="true">
                <div class="correlation-axis-ticks"><span>−1</span><span>−0.5</span><span>0</span><span>+0.5</span><span>+1</span></div>
                <div class="correlation-axis-title">Correlation</div>
            </div>
            <div class="correlation-tooltip" hidden aria-hidden="true"></div>
        </div>
    """,
    js=Path(__file__).with_name(".streamlit").joinpath("correlations.js").read_text(),
    isolate_styles=False,
)


def show_context(frame, observations):
    st.header("Economic indicators", anchor="economic-indicators")
    st.write("See how the peso moved alongside economic indicators for the Philippines and the United States.")
    available = [column for column in INDICATORS if column in set(observations["indicator"])]
    if not available:
        st.info("Economic indicators are unavailable for this dataset.")
        return

    categories = {
        name: [column for column in columns if column in available]
        for name, columns in INDICATOR_CATEGORIES.items()
    }
    comparisons = {
        key: comparison(frame, observations, key, INDICATORS[key][1], today) for key in available
    }
    show_indicator_comparison(categories, comparisons, observations)

    st.subheader("Historical correlations")
    st.caption("Positive correlations indicate movement in the same direction as USD/PHP. Negative correlations indicate movement in opposite directions.")
    tables = {}
    for method in ("Levels", "First differences"):
        rows = []
        for column in available:
            label, interval, *_ = INDICATORS[column]
            matched, coefficient = correlation_sample(comparisons[column], column, method)
            period_format = "%Y" if interval == "Y" else "%b %Y"
            coverage = (
                f"{matched.index.min().strftime(period_format)} – {matched.index.max().strftime(period_format)}"
                if not matched.empty else "Unavailable"
            )
            rows.append({
                "id": column, "Indicator": label, "Frequency": "Annual" if interval == "Y" else "Monthly",
                "Matched periods": len(matched), "Correlation": coefficient, "Coverage": coverage,
            })
        tables[method] = pd.DataFrame(rows).set_index("id")
    show_correlation_ranking(tables, categories)


indicator_comparison_component = st.components.v2.component(
    "indicator_comparison",
    html="""
        <div class="indicator-comparison">
            <p class="indicator-description"></p>
            <div class="peso-kpis indicator-kpis">
                <div class="peso-kpi"><span>Latest matched value</span><strong></strong><small></small></div>
                <div class="peso-kpi"><span>Correlation with USD/PHP</span><strong></strong><small>Historical association</small>
                    <div class="indicator-correlation-gauge" aria-hidden="true"><i></i></div></div>
                <div class="peso-kpi"><span>Matched periods</span><strong></strong><small></small></div>
            </div>
            <div class="indicator-plot" role="group" aria-label="Synchronized USD/PHP and economic indicator charts"></div>
            <p class="indicator-empty" hidden>No completed periods have both an exchange rate and an observation for this indicator.</p>
            <p class="indicator-association"></p>
            <p class="indicator-sources"></p>
            <p class="indicator-data-note" hidden></p>
        </div>
    """,
    js=Path(__file__).with_name(".streamlit").joinpath("indicators.js").read_text(),
    isolate_styles=False,
)


def chart_range(values):
    low, high = float(values.min()), float(values.max())
    padding = max((high - low) * .09, abs(low) * .04 if high == low else 0, .01)
    return [low - padding, high + padding]


@st.fragment
def show_indicator_comparison(categories, comparisons, observations):
    with filter_toolbar("indicator_toolbar"):
        category = st.selectbox(
            "Category", [name for name, values in categories.items() if values],
            key="indicator_category", width=220,
        )
        selected = st.selectbox(
            "Indicator", categories[category], format_func=lambda key: INDICATORS[key][0],
            key=f"indicator_{category}", width=310,
        )
    label, frequency, unit, explanation, source = INDICATORS[selected]
    periods = comparisons[selected]
    matched, coefficient = correlation_sample(periods, selected, "Levels")
    payload = dict(key=selected, name=label, frequency=frequency, unit=unit,
                   compatibility=category, description=explanation, source=source, count=len(matched))
    if not matched.empty:
        chart_data = periods.loc[periods["Date"].between(matched.index.min(), matched.index.max())]
        values = chart_data[selected] / 1_000_000_000 if selected.endswith("_FDI") else chart_data[selected]
        dates = chart_data["Date"].dt.strftime("%Y-%m-%d").tolist()
        date_padding = pd.Timedelta(days=12 if frequency == "M" else 65)
        payload.update(
            dates=dates,
            fx=chart_data[FX].astype(object).where(chart_data[FX].notna(), None).tolist(),
            series=values.astype(object).where(values.notna(), None).tolist(),
            coverage=[(chart_data["Date"].iloc[0] - date_padding).strftime("%Y-%m-%d"),
                      (chart_data["Date"].iloc[-1] + date_padding).strftime("%Y-%m-%d")],
            fxRange=chart_range(chart_data[FX]), seriesRange=chart_range(values),
            latest=float(values.dropna().iloc[-1]),
            latestPeriod=matched.index[-1].strftime("%Y" if frequency == "Y" else "%B %Y"),
            correlation=float(coefficient) if np.isfinite(coefficient) else None,
            association=(
                f"Levels · {matched.index.min():%b %Y} – {matched.index.max():%b %Y}. "
                + describe_association(coefficient, len(matched), "years" if frequency == "Y" else "periods")
            ),
        )
    if selected == RESERVES:
        payload["dataNote"] = (
            "BSP year-end observations through 2024 and monthly observations from 2025. "
            "Blank months are omitted from the sample. Markers show source observations."
        )
        payload["sparse"] = True
    elif selected == POLICY:
        payload["source"] = "BSP via BIS daily policy rates"
        payload["dataNote"] = "Effective target rates are averaged over FX publication dates within each complete month."
    native = observations.loc[observations["indicator"].eq(selected)]
    if selected == POLICY:
        native = native.loc[native["source"].str.startswith("BIS")]
    seen = pd.to_datetime(native["retrieval_date"], errors="coerce").max()
    source_periods = native.loc[native["status"].isin(["observed", "coverage_end"]), "reference_period"]
    cutoff = source_periods.max() if not source_periods.empty else "unavailable"
    checked = f"{seen:%d %b %Y} ({(today - seen).days} days ago)" if pd.notna(seen) else "unavailable"
    payload["dataNote"] = (
        f"{payload.get('dataNote', '')} Latest source period: {cutoff}. "
        f"Source last checked: {checked}. Retrieval date and release date are separate."
    ).strip()
    indicator_comparison_component(key="economic_comparison", data=payload)
    details = analysis_expander("View matched indicator periods", "indicator_observations", "table_chart")
    with details:
        if details.open:
            if matched.empty:
                st.caption("No matched observations are available.")
            else:
                period_format = "%Y" if frequency == "Y" else "%b %Y"
                st.caption(
                    "BSP year-end and monthly observations on a monthly grid." if selected == RESERVES
                    else ("Annual periods." if frequency == "Y" else "Monthly periods.")
                )
                def cell(value, precision):
                    return (f"{value:,.{precision}f}", value, "") if value is not None else ("Missing", None, "")
                rows = [
                    ((pd.Timestamp(date).strftime(period_format), date, ""), cell(fx, 3), cell(value, 2))
                    for date, fx, value in zip(payload["dates"], payload["fx"], payload["series"])
                ]
                analysis_table("indicator-observation-table", f"USD/PHP and {label}",
                               ("Period", "Average USD/PHP (pesos per US dollar)", f"{label} ({unit})"),
                               rows, numeric=(1, 2))


@st.fragment
def show_correlation_ranking(tables, categories):
    with filter_toolbar("correlation_toolbar"):
        method = st.segmented_control("Analysis method", ("Levels", "First differences"),
                                      default="Levels", key="correlation_method") or "Levels"
        frequency_filter = st.segmented_control(
            "Frequency", ("All", "Annual", "Monthly"), default="All", key="correlation_frequency",
        ) or "All"
        ranking = st.selectbox(
            "Sort by", ("Absolute strength", "Most positive", "Most negative", "Indicator name"),
            width=240,
        )
    table = tables[method]
    if frequency_filter != "All":
        table = table.loc[table["Frequency"] == frequency_filter]
    if ranking == "Absolute strength":
        table = table.sort_values("Correlation", key=lambda values: values.abs(), ascending=False)
    elif ranking == "Indicator name":
        table = table.sort_values("Indicator")
    else:
        table = table.sort_values("Correlation", ascending=ranking == "Most negative")
    chart_rows = [
        dict(id=key, name=row["Indicator"], value=float(row["Correlation"]), formatted=format_signed(row["Correlation"]),
             frequency=row["Frequency"], matched=int(row["Matched periods"]), coverage=row["Coverage"])
        for key, row in table.dropna(subset=["Correlation"]).iterrows()
    ]

    def select_indicator():
        key = st.session_state["correlation_ranking"]["selected"]
        for category, indicators in categories.items():
            if key in indicators:
                st.session_state["indicator_category"] = category
                st.session_state[f"indicator_{category}"] = key
                st.session_state["correlation_open_indicator"] = True
                break

    correlation_ranking_component(
        key="correlation_ranking", data={"rows": chart_rows}, on_selected_change=select_indicator,
    )
    if st.session_state.pop("correlation_open_indicator", False):
        st.rerun()
    if chart_rows:
        st.caption("Select a bar to update the indicator chart above.")
    st.caption(
        f"{method} · Pearson correlation · Three or more matched pairs required. "
        "Samples differ in frequency, coverage, and size. Missing periods are excluded. "
        "Reserves include sparse year-ends through 2024. Correlation does not establish causation."
    )
    if method == "First differences":
        st.caption("Each pair compares changes between consecutive calendar periods. Coverage dates mark the ending periods.")
    if table["Correlation"].isna().any():
        st.caption("The table shows unavailable coefficients for insufficient or constant samples.")
    count = len(table)
    st.caption(f"{count} {'indicator matches' if count == 1 else 'indicators match'} the frequency filter.")
    with analysis_expander("Correlation data", "analysis_correlations", "table_chart"):
        table_rows = []
        for name, frequency, matched, coefficient, coverage in table.itertuples(index=False, name=None):
            correlation = ("—", None, "")
            if pd.notna(coefficient):
                tone = "correlation-positive" if coefficient > 0 else "correlation-negative" if coefficient < 0 else ""
                correlation = (format_signed(coefficient), coefficient, tone)
            table_rows.append(((name, name, ""), (frequency, frequency, ""), (str(matched), matched, ""),
                               correlation, (coverage, coverage, "")))
        analysis_table("correlation-data-table", f"Historical correlations · {method}", table.columns,
                       table_rows, numeric=(2, 3))


def show_forecast(frame):
    st.header("Monthly forecast", anchor="monthly-forecast")
    st.write(
        "The model estimates the average USD/PHP rate for a future month. "
        "The comparison assumes the rate stays at the latest completed month’s average."
    )
    with filter_toolbar("forecast_toolbar"):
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
        origin = features.dropna().index[-1]
        target = origin + horizon
        baseline_rate = features.at[origin, "Latest average"]
        delta = round(prediction - baseline_rate, 2)
        delta_sign = "+" if delta > 0 else "−" if delta < 0 else ""
        st.html(f"""
            <div class="peso-kpi peso-forecast-summary">
                <div>
                    <p class="peso-unit">Predicted average · {target:%B %Y}</p>
                    <p class="peso-rate">{format_rate(prediction)}</p>
                    <p class="peso-unit">Per US dollar</p>
                    <p class="peso-unit">Data through {origin:%B %Y} (last completed month used)</p>
                </div>
                <div>
                    <p class="peso-unit">Unchanged-rate baseline</p>
                    <p><strong>{format_rate(baseline_rate)}</strong></p>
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
    error_labels = errors.map(format_rate)
    rmse = history[list(methods)].sub(actual, axis=0).pow(2).mean().pow(.5)
    relative = (model_error / baseline_error - 1) * 100 if baseline_error else None
    first, last = pd.Period(history["Month"].iloc[0]), pd.Period(history["Month"].iloc[-1])
    st.caption(f"Evaluated targets: {first:%b %Y} – {last:%b %Y} · "
               f"{len(history)} shared forecast origins.")
    if relative is not None:
        st.caption(f"Random Forest MAE relative to baseline: {format_signed(relative, precision=1)}%.")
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

    with analysis_expander("Historical forecast results", "analysis_forecast", "query_stats"):
        analysis_table(
            "forecast-comparison-table", "Historical forecast comparison",
            ("Method", "MAE (PHP per USD)", "RMSE (PHP per USD)", "Direction correct (%)"),
            [((method, method, ""), (error_labels[method], errors[method], ""),
              (format_rate(rmse[method]), rmse[method], ""),
              (f"{accuracy:.1%}", accuracy, "") if index == 0 else ("—", None, ""))
             for index, method in enumerate(methods)],
            numeric=(1, 2, 3),
        )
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
    with analysis_expander("Forecast methodology", "analysis_method", "description"):
        st.write(
            "Training targets end by the forecast origin. Historical FX release timestamps and vintages "
            "are unavailable. Direction uses exact signs relative to the origin mean; an unchanged outcome "
            "is correct only for a prediction of no change. The unchanged-rate baseline always predicts no "
            "change and is used to compare forecast errors."
        )


today = pd.Timestamp.now(tz="Asia/Manila").tz_localize(None).normalize()


@lru_cache(maxsize=1)
def plotly_bundle():
    return b64encode(compress(get_plotlyjs().encode(), mtime=0)).decode()


def load_plotly_renderer():
    # Serve the installed Plotly bundle without relying on a CDN or the order
    # in which Streamlit mounts its native Plotly elements.
    st.html(f"""
        <span hidden id="peso-plotly-bundle" data-peso-plotly="{plotly_bundle()}"></span>
        <script>
        (() => {{
            if (window.pesoPlotlyReady) return;
            const holder = document.getElementById("peso-plotly-bundle");
            window.pesoPlotlyReady = (async () => {{
                const bytes = Uint8Array.from(atob(holder.dataset.pesoPlotly), byte => byte.charCodeAt(0));
                const decompressed = new Blob([bytes]).stream().pipeThrough(new DecompressionStream("gzip"));
                const url = URL.createObjectURL(await new Response(decompressed).blob());
                try {{
                    await new Promise((resolve, reject) => {{
                        const script = document.createElement("script");
                        script.src = url;
                        script.onload = () => {{ script.remove(); resolve(); }};
                        script.onerror = () => {{ script.remove(); reject(new Error("Plotly script could not load")); }};
                        document.head.append(script);
                    }});
                    if (typeof window.Plotly?.newPlot !== "function") throw new Error("Plotly export unavailable");
                    return window.Plotly;
                }} finally {{
                    URL.revokeObjectURL(url);
                }}
            }})();
            window.pesoPlotlyReady.catch(() => {{}});
            window.dispatchEvent(new Event("peso-plotly-ready"));
        }})();
        </script>
    """, unsafe_allow_javascript=True)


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
                const state = window.pesoNavigationState ||= {until: 0, initialized: false, userScrollUntil: 0};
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
                const current = () => {
                    const url = new URL(location.href);
                    return buttons.find(button => button.dataset.tab === url.searchParams.get("tab"))
                        || buttons.find(button => `#${button.dataset.section}` === url.hash)
                        || buttons[0];
                };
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
                const go = (button, smooth, focus, attempts = 90) => {
                    if (!nav.isConnected || handlers.signal.aborted) return;
                    const section = document.getElementById(button.dataset.section);
                    if (!section) {
                        if (attempts > 0) requestAnimationFrame(() => go(button, smooth, focus, attempts - 1));
                        else state.until = 0;
                        return;
                    }
                    activate(button);
                    if (focus) {
                        section.setAttribute("tabindex", "-1");
                        section.focus({preventScroll: true});
                    }
                    const behavior = smooth && !matchMedia("(prefers-reduced-motion: reduce)").matches
                        ? "smooth" : "instant";
                    state.until = performance.now() + (behavior === "smooth" ? 850 : 140);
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
                const allowScrollTracking = () => { state.userScrollUntil = performance.now() + 900; };
                scroller.addEventListener("wheel", allowScrollTracking, options);
                scroller.addEventListener("touchmove", allowScrollTracking, options);
                document.addEventListener("keydown", event => {
                    if (["PageUp", "PageDown", "Home", "End", "ArrowUp", "ArrowDown"].includes(event.key)
                        && !event.target.closest("button,input,[role=combobox]")) allowScrollTracking();
                }, options);
                scroller.addEventListener("scroll", () => {
                    const now = performance.now();
                    if (!state.initialized || now < state.until || now > state.userScrollUntil) return;
                    const line = Math.max(nav.getBoundingClientRect().bottom + 56, 130);
                    const active = buttons.filter(button => {
                        const section = document.getElementById(button.dataset.section);
                        return section && section.getBoundingClientRect().top <= line;
                    }).at(-1) || buttons[0];
                    activate(active);
                    writeUrl(active.dataset.tab, false);
                }, options);
                activate(current());
                if (!state.initialized) {
                    state.initialized = true;
                    if (current() !== buttons[0]) {
                        // The section can arrive several Streamlit deltas after navigation.
                        state.until = Infinity;
                        go(current(), false, false);
                    }
                }
            })();
            </script>
            """,
            unsafe_allow_javascript=True,
        )
    try:
        fx_bytes, observation_bytes = read_snapshot(Path(__file__).resolve().parent)
        frame = load_data(fx_bytes)
        observations = load_observations(observation_bytes)
    except ValueError as error:
        st.error(str(error))
        return
    st.session_state["dataset_version"] = sha256(fx_bytes).hexdigest()
    if frame.empty:
        st.error("No exchange-rate observations are available.")
        return
    load_plotly_renderer()
    show_today(frame)
    st.divider()
    show_history(frame)
    st.divider()
    show_context(frame, observations)
    st.divider()
    show_forecast(frame)
    st.divider()
    show_about()
    st.html("""
        <button id="peso-back-to-top" class="peso-back-to-top" type="button"
                aria-label="Back to top" inert>
            <span class="peso-up-icon" aria-hidden="true"></span>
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
                const overview = document.querySelector('#peso-section-buttons [data-tab="overview"]');
                if (overview) {
                    overview.click();
                    return;
                }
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
