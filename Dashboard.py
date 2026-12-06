# General Libraries
import streamlit as st
import pandas as pd
import numpy as np
import plotly.express as px
import plotly.graph_objs as go

from pathlib import Path

from forex_forecast import evaluate_forecast, monthly_features

# =========================================================
# PAGE CONFIGURATION
# =========================================================

st.set_page_config(
    page_title="USD/PHP Forex Dashboard",
    layout="wide",
)

# =========================================================
# CUSTOM SIDEBAR STYLE
# =========================================================

st.markdown("""
<style>

section[data-testid="stSidebar"] {
    width: 350px !important;
}

section[data-testid="stSidebar"] .stRadio label {
    font-size: 18px !important;
    padding: 8px 0px;
}

section[data-testid="stSidebar"] .stRadio div {
    gap: 10px;
}

</style>
""", unsafe_allow_html=True)

# =========================================================
# LOAD DATA
# =========================================================

@st.cache_data
def load_data(csv_path, modified_at):
    df = pd.read_csv(csv_path)

    df["Date"] = pd.to_datetime(df["Date"], errors="coerce")
    df = df.dropna(subset=["Date"])

    df = df.sort_values("Date")

    return df

csv_path = Path(__file__).with_name("FX_WIDE.csv")
df = load_data(csv_path, csv_path.stat().st_mtime_ns)
if df.empty:
    st.error("No exchange-rate observations are available.")
    st.stop()

@st.cache_data(show_spinner=False)
def backtest_forecast(features, horizon):
    return evaluate_forecast(features, horizon)


# =========================================================
# DIFFERENCE VARIABLES
# =========================================================

if "PH_Inflation" in df.columns and "US_Inflation" in df.columns:

    df["Inflation_Differential"] = (df["PH_Inflation"] - df["US_Inflation"])

if "PH_Policy_Rate" in df.columns and "US_Policy_Rate" in df.columns:

    df["Interest_Differential"] = (df["PH_Policy_Rate"] - df["US_Policy_Rate"])

# =========================================================
# CORRELATION INTERPRETER
# =========================================================

def corr_strength(corr):

    abs_corr = abs(corr)

    if abs_corr >= 0.8:
        return "Very Strong"

    elif abs_corr >= 0.6:
        return "Strong"

    elif abs_corr >= 0.4:
        return "Moderate"

    elif abs_corr >= 0.2:
        return "Weak"

    else:
        return "Very Weak"

# =========================================================
# TITLE
# =========================================================

st.title("USD/PHP Forex Analysis Dashboard")

st.caption(f"Latest available FX observation: {df['Date'].max():%d %b %Y}")
st.markdown("Explore historical USD/PHP exchange rates and Philippine and US economic indicators.")

# =========================================================
# SIDEBAR
# =========================================================

st.sidebar.header("Dashboard Navigation")

section = st.sidebar.radio(
    "Go to:",
    [
        "Overview",
        "Trend Analysis",
        "Economic Indicators",
        "Correlation Analysis",
        "Predictive Modeling",
        "Credits"
    ]
)

# =========================================================
# OVERVIEW
# =========================================================

if section == "Overview":

    st.header("Dataset Overview")

    # Latest
    latest_rate = df["USD_to_PHP"].iloc[-1]
    latest_date = df["Date"].iloc[-1]

    # Highest
    highest_idx = df["USD_to_PHP"].idxmax()
    highest_rate = df.loc[highest_idx, "USD_to_PHP"]
    highest_date = df.loc[highest_idx, "Date"]

    # Lowest
    lowest_idx = df["USD_to_PHP"].idxmin()
    lowest_rate = df.loc[lowest_idx, "USD_to_PHP"]
    lowest_date = df.loc[lowest_idx, "Date"]

    col1, col2, col3 = st.columns(3)

    col1.metric(
        "Latest USD/PHP",
        f"{latest_rate:.2f}"
    )

    col1.caption(
        f"Date: {latest_date.strftime('%Y-%m-%d')}"
    )

    col2.metric(
        "Highest USD/PHP",
        f"{highest_rate:.2f}"
    )

    col2.caption(
        f"Date: {highest_date.strftime('%Y-%m-%d')}"
    )

    col3.metric(
        "Lowest USD/PHP",
        f"{lowest_rate:.2f}"
    )

    col3.caption(
        f"Date: {lowest_date.strftime('%Y-%m-%d')}"
    )

    st.subheader("Dataset Preview")
    st.dataframe(df.tail(), width="stretch")

    st.subheader("Summary Statistics")
    st.dataframe(df.describe())

    # =========================================================
    # MAIN FOREX GRAPH
    # =========================================================
    
    fig = px.line(
        df,
        x="Date",
        y="USD_to_PHP",
        title="USD/PHP Exchange Rate (2000 - Present)"
    )

    # -----------------------------
    # HISTORICAL HIGHLIGHTS
    # -----------------------------
    
    # EDSA II / Political Crisis
    fig.add_vrect(
        x0="2001-01-18",
        x1="2001-01-20",
        fillcolor="purple",
        opacity=0.12,
        line_width=2,
        line_color="black",
        annotation_text="EDSA II",
        annotation_position="top left"
    )
    
    # Fiscal Crisis Escalation
    fig.add_vrect(
        x0="2002-07-01",
        x1="2004-05-10",
        fillcolor="darkred",
        opacity=0.12,
        line_width=2,
        line_color="black",
        annotation_text="Fiscal Crisis",
        annotation_position="top left"
    )
    
    # Fiscal Stabilization
    fig.add_vrect(
        x0="2004-05-10",
        x1="2005-11-01",
        fillcolor="green",
        opacity=0.12,
        line_width=2,
        line_color="black",
        annotation_text="Fiscal Reform",
        annotation_position="top left"
    )
    
    # E-VAT + OFW/BPO Boom
    fig.add_vrect(
        x0="2005-11-02",
        x1="2008-02-18",
        fillcolor="limegreen",
        opacity=0.12,
        line_width=2,
        line_color="black",
        annotation_text="EVAT Boom",
        annotation_position="top left"
    )
    
    # 2008 Global Financial Crisis
    fig.add_vrect(
        x0="2008-09-01",
        x1="2009-06-01",
        fillcolor="red",
        opacity=0.12,
        line_width=2,
        line_color="black",
        annotation_text="GFC 2008",
        annotation_position="top left"
    )
    
    # Taper Tantrum
    fig.add_vrect(
        x0="2013-05-22",
        x1="2013-09-30",
        fillcolor="gold",
        opacity=0.12,
        line_width=2,
        line_color="black",
        annotation_text="Taper",
        annotation_position="top left"
    )
    
    # Fed Hikes + Inflation
    fig.add_vrect(
        x0="2015-12-16",
        x1="2018-09-25",
        fillcolor="brown",
        opacity=0.12,
        line_width=2,
        line_color="black",
        annotation_text="Fed Tightening",
        annotation_position="top left"
    )
    
    # COVID-19 Pandemic
    fig.add_vrect(
        x0="2020-03-01",
        x1="2021-12-31",
        fillcolor="orange",
        opacity=0.12,
        line_width=2,
        line_color="black",
        annotation_text="COVID",
        annotation_position="top left"
    )
    
    # Ukraine War + Fed Tightening
    fig.add_vrect(
        x0="2022-02-01",
        x1="2022-09-28",
        fillcolor="blue",
        opacity=0.12,
        line_width=2,
        line_color="black",
        annotation_text="War Shock",
        annotation_position="top left"
    )
    
    # Middle East Oil Shock (As of 05-22, end at 05-21)
    fig.add_vrect(
        x0="2026-02-28",
        x1="2026-05-21",
        fillcolor="crimson",
        opacity=0.12,
        line_width=2,
        line_color="black",
        annotation_text="Oil Shock",
        annotation_position="top left"
    )

    fig.update_annotations(
        font=dict(size=9),
        bgcolor="white",
        bordercolor="black",
        borderwidth=1
    )

    st.plotly_chart(fig, width="stretch")
    
    st.markdown("""
    This graph shows the movement of the Philippine Peso against the US Dollar.
    
    - **Upward movement** → Peso weakens (more pesos needed to buy 1 USD)
    - **Downward movement** → Peso strengthens
    
    The highlighted regions mark major political and economic events that influenced exchange rate behavior.
    
    ### **2001 — EDSA II / Political Crisis (Purple)**
    Senate suppression of impeachment evidence triggered protests and uncertainty.  
    The peso spiked sharply to **₱54/USD intraday** before recovering after Estrada’s ouster.
    
    ### **2002–2004 — Fiscal Crisis Escalation (Dark Red)**
    Budget deficits reached **5.3% of GDP**, sovereign downgrades followed, and investor confidence weakened.
    
    ### **2004–2005 — Fiscal Stabilization (Green)**
    Arroyo’s re-election enabled fiscal reforms, including the **EVAT law**, helping restore confidence.
    
    ### **2005–2008 — E-VAT + OFW/BPO Boom (Lime Green)**
    Strong remittances, BPO expansion, and tax reform fueled sustained peso appreciation.
    
    ### **2008–2009 — Global Financial Crisis (Red)**
    Global financial instability caused capital flight and exchange-rate volatility.
    
    ### **2013 — Taper Tantrum (Gold)**
    Fed tapering fears triggered capital outflows across emerging markets, weakening the peso.
    
    ### **2015–2018 — Fed Hikes + Inflation (Brown)**
    US monetary tightening, inflation, and trade deficits steadily weakened the peso.
    
    ### **2020–2021 — COVID-19 Pandemic (Orange)**
    Trade disruptions, inflation, and uncertainty reshaped foreign exchange markets globally.
    
    ### **2022 — Ukraine War + Fed Tightening (Blue)**
    Oil shocks and aggressive Fed hikes pushed the peso to **₱59.21/USD**, then a record low.
    
    ### **2026 onward — Middle East Oil Shock (Crimson)**
    Energy supply risks and emergency declarations renewed depreciation pressure on the peso.
    """)

# =========================================================
# TREND ANALYSIS
# =========================================================

elif section == "Trend Analysis":

    st.header("Trend Analysis")

    # =========================================================
    # ROLLING AVERAGES
    # =========================================================

    df["MA_30"] = df["USD_to_PHP"].rolling(30).mean()
    df["MA_90"] = df["USD_to_PHP"].rolling(90).mean()

    # =====================================================
    # ROLLING AVERAGE GRAPH
    # =====================================================

    fig = go.Figure()

    fig.add_trace(
        go.Scatter(
            x=df["Date"],
            y=df["USD_to_PHP"],
            name="USD/PHP"
        )
    )

    fig.add_trace(
        go.Scatter(
            x=df["Date"],
            y=df["MA_30"],
            name="30-Day Moving Average"
        )
    )

    fig.add_trace(
        go.Scatter(
            x=df["Date"],
            y=df["MA_90"],
            name="90-Day Moving Average"
        )
    )

    fig.update_layout(
        title = "Rolling Average Trend Analysis",
        xaxis_title="Date",
        yaxis_title="USD/PHP"
    )

    st.plotly_chart(fig, width="stretch")

    st.markdown("""
        Moving averages smooth short-term fluctuations 
        and help identify broader exchange rate trends.
        """)

    # =====================================================
    # VOLATILITY
    # =====================================================

    st.subheader("Exchange Rate Volatility")

    df["Volatility"] = df["USD_to_PHP"].pct_change(fill_method=None).rolling(30).std() * 100

    vol_fig = px.line(
        df,
        x="Date",
        y="Volatility",
        title="Volatility Over 30 Daily Returns",
        labels={"Volatility": "Standard deviation of daily returns (%)"}
    )

    st.plotly_chart(vol_fig, width="stretch")

    st.markdown("""
        Volatility is the standard deviation of the past 30 daily returns, expressed as a percentage.
        """)

    # =====================================================
    # YEARLY AVERAGE
    # =====================================================

    st.subheader("Average Yearly Exchange Rate")

    yearly = (
        df.groupby(df["Date"].dt.year)["USD_to_PHP"]
        .mean()
        .reset_index()
    )

    yearly.columns = ["Year", "Average_Rate"]

    yearly_fig = px.bar(
        yearly,
        x="Year",
        y="Average_Rate",
        title="Average Yearly USD/PHP"
    )

    st.plotly_chart(yearly_fig, width="stretch")

# =========================================================
# ECONOMIC DRIVERS
# =========================================================

elif section == "Economic Indicators":

    st.header("Economic Indicators and the Philippine Peso")
    st.caption("Macro values are shown by reference period and may include later releases or revisions.")

    numeric_cols = df.select_dtypes(include=np.number).columns.tolist()

    selectable = [col for col in numeric_cols if col != "USD_to_PHP"]

    selected = st.selectbox(
        "Select Economic Variable",
        selectable
    )

    # =========================================================
    # SCATTER PLOT
    # =========================================================

    scatter_fig = px.scatter(
        df,
        x=selected,
        y="USD_to_PHP",
        trendline="ols",
        title=f"{selected} vs USD/PHP"
    )

    st.plotly_chart(scatter_fig, width="stretch")

    # =====================================================
    # CORRELATION
    # =====================================================

    temp_df = df[[selected, "USD_to_PHP"]].dropna()

    correlation = temp_df.corr().iloc[0, 1]

    strength = corr_strength(correlation)

    col1, col2 = st.columns(2)

    col1.metric(
        "Correlation",
        round(correlation, 2),
    )

    col2.metric(
        "Strength",
        strength,
    )

    st.markdown("""
            This graph examines the relationship between the selected
            economic variable and the USD/PHP exchange rate.

            - Positive correlation:
              As the variable increases, USD/PHP tends to increase
              (peso depreciates).

            - Negative correlation:
              As the variable increases, USD/PHP tends to decrease
              (peso appreciates).

            Correlation does not necessarily imply causation,
            but it helps identify potentially influential macroeconomic factors.
            """)

# =========================================================
# CORRELATION ANALYSIS
# =========================================================

elif section == "Correlation Analysis":

    st.header("Correlation Analysis")
    st.caption("Correlations describe historical associations using macro values by reference period.")

    corr_df = df.select_dtypes(include=np.number)

    corr_df = corr_df.loc[
        :,
        ~corr_df.columns.str.contains(
            "Lag_|Rolling",
            case=False,
            regex=True
        )
    ]

    corr = corr_df.corr()

    heatmap = px.imshow(
        corr,
        text_auto=True,
        aspect="auto",
        title="Correlation Heatmap"
    )

    st.plotly_chart(heatmap, width="stretch")

    st.subheader("Strongest Correlations with USD/PHP")

    target_corr = (
        corr["USD_to_PHP"]
        .sort_values(ascending=False)
        .reset_index()
    )

    target_corr.columns = ["Variable", "Correlation"]

    target_corr["Strength"] = (target_corr["Correlation"].apply(corr_strength))

    st.dataframe(target_corr, width="stretch")

# =====================================================
# PREDICTIVE MODELING
# =====================================================

elif section == "Predictive Modeling":

    st.header("Monthly USD/PHP Forecast")
    st.caption(
        "The model uses completed monthly exchange-rate averages. "
        "Each historical forecast is fitted using outcomes available at that time."
    )

    features = monthly_features(df)
    forecasts = []

    for horizon in (1, 2):
        history, prediction = backtest_forecast(features, horizon)
        st.subheader(f"{horizon}-Month Horizon")
        if history.empty:
            st.info("More completed months are needed for a walk-forward evaluation.")
            continue

        actual_direction = np.sign(history["Actual"] - history["Unchanged-rate baseline"])
        metrics = []
        for method in ("Random forest", "Unchanged-rate baseline"):
            direction = np.sign(history[method] - history["Unchanged-rate baseline"])
            metrics.append({
                "Method": method,
                "MAE (PHP per USD)": (history[method] - history["Actual"]).abs().mean(),
                "Directional accuracy (%)": 100 * (direction == actual_direction).mean(),
            })
        st.caption(f"{len(history)} walk-forward forecasts from {history['Month'].iloc[0]} to {history['Month'].iloc[-1]}.")
        st.dataframe(pd.DataFrame(metrics).round(3), hide_index=True)
        st.line_chart(history.set_index("Month"))

        beats_baseline = metrics[0]["MAE (PHP per USD)"] < metrics[1]["MAE (PHP per USD)"]
        if prediction is None:
            st.info("The latest completed observation has insufficient forecast history.")
        elif horizon == 1 or beats_baseline:
            forecasts.append({
                "Target month": str(features.index[-1] + horizon),
                "Forecast (PHP per USD)": round(prediction, 3),
                "Baseline (PHP per USD)": round(features["Latest average"].iloc[-1], 3),
            })
            if not beats_baseline:
                st.info("The unchanged-rate baseline had equal or lower error in this backtest.")
        else:
            st.info("The two-month model must beat the baseline on MAE before its forecast is shown.")

    if forecasts:
        st.subheader("Forecasts Based on the Last Complete Month of Data")
        st.dataframe(pd.DataFrame(forecasts), hide_index=True)
        if features.index[-1] + 1 < pd.Timestamp.now(tz="Asia/Manila").tz_localize(None).to_period("M"):
            st.info("The local dataset lags the current month. Check the target month before using these estimates.")

# =========================================================
# CREDITS
# =========================================================

elif section == "Credits":

    st.header("Credits")

    st.markdown("""
       ## Project Developers
       - Bryant Kenzo Carolino
       - Ulrik Garbriyel Favorada
       - Sean Eldridge Lavado
       - Sam Dominique Punzalan
       - Thom Daniel Yutuc

       ## Data Sources
       - Frankfurter API - Daily USD/PHP
       - Worldbank API - GDP, FDI, Inflation
       - U.S. Energy Information Administration (EIA) - Monthly Brent Crude Oil
       - Federal Reserve Economic Data (FRED) - US monthly policy
       - Bangko Sentral ng Pilipinas (scraped) - GIR
       - Excel File (Bangko Sentral ng Pilipinas PH monetary policy)
       """)

# =========================================================
# FOOTER
# =========================================================

st.markdown("---")

st.warning("""
Disclaimer:

This dashboard is intended solely for educational purposes.

The analyses, forecasts, and visualizations presented are based on
historical data and machine learning estimates and should not be interpreted
as financial or investment advice.

Foreign exchange markets are highly volatile and influenced by numerous
unpredictable economic and geopolitical factors.
""")
