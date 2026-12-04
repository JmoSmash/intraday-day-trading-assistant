# Intraday Trading Assistant: final dashboard.

import streamlit as st
import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots

st.set_page_config(
    page_title="Intraday Trading Assistant",
    page_icon="📈",
    layout="wide",
)

st.title("📈 Intraday Trading Assistant")
st.caption("Explore market data, technical indicators, and summaries.")

st.write(
    "Choose a stock to explore price candles, moving averages, VWAP, "
    "RSI, volatility, volume, and rule-based explanations."
)
from pathlib import Path
import runpy

# Locate your existing analysis script in the same folder.
analysis_file = Path(__file__).with_name("intraday_assistant.py")

# Let me choose a stock.
st.sidebar.header("Stock Settings")

with st.sidebar.form("stock_form"):
    selected_ticker = st.text_input(
        "Enter a ticker symbol",
        value="AAPL",
        help="Examples: AAPL, MSFT, AMZN",
    ).strip().upper()

    st.form_submit_button("Analyze / Refresh")

if not selected_ticker:
    st.info("Enter a ticker symbol in the sidebar.")
    st.stop()

from datetime import datetime
from zoneinfo import ZoneInfo


@st.cache_data(ttl=60, show_spinner=False)
def load_analysis(ticker, script_version):
    """Reuse downloaded results during chart interactions for up to a minute."""
    outputs = runpy.run_path(
        str(analysis_file),
        init_globals={"DASHBOARD_TICKER": ticker, "RUN_FROM_DASHBOARD": True},
    )
    return (
        outputs["summary_data"], outputs["data"],
        outputs["signal_test_summary"],
        datetime.now(ZoneInfo("America/Chicago")),
    )


# Clicking this button reruns the dashboard and downloads data again.
if st.sidebar.button("Refresh Market Data"):
    load_analysis.clear()

st.sidebar.caption(
    "Refresh retrieves the latest data available from Yahoo Finance. "
    "This dashboard does not stream live prices."
)

# Run the analysis using the selected ticker.
try:
    with st.spinner(f"Analyzing {selected_ticker}..."):
        summary, market_data, test_summary, retrieved_at = load_analysis(
            selected_ticker, analysis_file.stat().st_mtime_ns,
        )

    if summary is None or market_data is None or market_data.empty:
        st.error("No usable data returned. Check the ticker and try again.")
        st.stop()

except Exception as error:
    st.error("Unable to load this stock. Check the ticker or try again.")
    with st.expander("Error details"):
        st.code(str(error))
    st.stop()

# Display the stock and the timestamp of its latest data.
st.header(f"{summary['Ticker']} Market Overview")
st.caption(
    f"Latest data: {summary['Timestamp']} | "
    f"Interval: {summary['Interval']}"
)

# Display three key values side by side.
price_column, rsi_column, volume_column = st.columns(3)

price_column.metric("Latest Close", f"${summary['Close']:.2f}")
rsi_column.metric("RSI (14)", f"{summary['RSI_14']:.2f}")
volume_column.metric("Volume", f"{summary['Volume']:,}")

# Display interactive candles for a selected trading session.
st.subheader("Interactive Candlestick Chart")
sessions = sorted(set(market_data.index.date), reverse=True)
chart_session = st.selectbox("Trading session", sessions, key="chart_session")
candles = market_data.loc[market_data.index.date == chart_session].copy()
show_averages = st.checkbox("Show moving averages", value=True)
show_vwap = st.checkbox("Show session VWAP", value=True)

# Use exchange-local clock times so browser timezone settings cannot shift bars.
chart_times = candles.index.strftime("%Y-%m-%d %H:%M")
figure = make_subplots(
    rows=2, cols=1, shared_xaxes=True,
    vertical_spacing=0.04, row_heights=[0.78, 0.22],
)
figure.add_trace(go.Candlestick(
    x=chart_times,
    open=candles["Open"], high=candles["High"],
    low=candles["Low"], close=candles["Close"],
    name="Price", increasing_line_color="#22c55e",
    decreasing_line_color="#ef4444",
), row=1, col=1)
overlays = []
if show_averages:
    overlays.extend([("SMA_5", "#38bdf8"), ("SMA_20", "#f59e0b")])
if show_vwap:
    overlays.append(("VWAP", "#a78bfa"))
for indicator, color in overlays:
    figure.add_trace(go.Scatter(
        x=chart_times, y=candles[indicator], name=indicator,
        mode="lines", line=dict(color=color, width=2),
    ), row=1, col=1)
figure.add_trace(go.Bar(
    x=chart_times, y=candles["Volume"], name="Volume",
    marker_color=["#22c55e" if close >= opening else "#ef4444"
                  for close, opening in zip(candles["Close"], candles["Open"])],
    hovertemplate="%{x}<br>Volume: %{y:,.0f}<extra></extra>",
), row=2, col=1)
figure.update_layout(
    title=f"{summary['Ticker']} — {chart_session}", height=620,
    dragmode="pan", margin=dict(l=20, r=20, t=85, b=30),
    legend=dict(orientation="h", y=1.08),
    uirevision=f"{summary['Ticker']}-{chart_session}",
)
figure.update_xaxes(type="category", rangeslider_visible=False, nticks=8)
figure.update_yaxes(title_text="Price ($)", tickprefix="$", row=1, col=1)
figure.update_yaxes(title_text="Volume", rangemode="tozero", row=2, col=1)
figure.update_xaxes(title_text="Exchange-local time", row=2, col=1)
st.plotly_chart(
    figure, width="stretch", key="candlestick_chart",
    config={"scrollZoom": True, "displaylogo": False},
)
st.caption(
    f"Each candle represents a {summary['Interval']} bar; its timestamp marks "
    "the start of that interval. Green: close at or above open. Red: close below open. "
    "Hover for OHLC prices, scroll to zoom, drag to pan, and double-click to reset. "
    "Select another session to inspect earlier data. The latest candle may still "
    "be forming; click Refresh Market Data to retrieve newer observations."
)
if chart_session != sessions[0]:
    st.caption("The candles show an earlier session; dashboard metrics still show the latest available bar.")

# Display the latest observations.
st.subheader("Latest 10 Observations")
st.dataframe(market_data.tail(10).round(2))
# Plot closing prices and moving averages.
st.subheader("Price and Moving Averages")

import altair as alt

# Arrange the three price series for plotting.
chart_data = (
    market_data[["Close", "SMA_5", "SMA_20"]]
    .rename_axis("Time")
    .reset_index()
    .melt(
        id_vars="Time",
        var_name="Indicator",
        value_name="Price",
    )
)

# Fit the vertical axis to the actual price range.
chart = (
    alt.Chart(chart_data)
    .mark_line()
    .encode(
        x=alt.X("Time:T", title="Date and Time"),
        y=alt.Y(
            "Price:Q",
            title="Price ($)",
            scale=alt.Scale(zero=False),
        ),
        color="Indicator:N",
        tooltip=["Time:T", "Indicator:N", "Price:Q"],
    )
    .properties(height=400)
    .interactive()
)

st.altair_chart(chart)

st.caption(
    "Close is the price at the end of each interval. "
    "SMA 5 averages the last 5 closing prices; "
    "SMA 20 averages the last 20."
)
# Display the indicator interpretations.
st.subheader("Market Summary")

trend_col, rsi_col, volume_col = st.columns(3)

trend_col.metric("Moving-Average Trend", summary["Trend_Status"])
rsi_col.metric("RSI Status", summary["RSI_Status"])
volume_col.metric("Volume Status", summary["Volume_Status"])

# Create a summary directly from the calculated results.
summary_text = (
    f"{summary['Ticker']} has a latest closing price of "
    f"${summary['Close']:.2f}. "
    f"The 5-period moving average is ${summary['SMA_5']:.2f}, "
    f"compared with ${summary['SMA_20']:.2f} for the "
    f"20-period moving average. "
    f"RSI is {summary['RSI_14']:.2f} "
    f"({summary['RSI_Status'].lower()}). "
    f"Volume is {summary['Volume_vs_Average_Pct']:+.2f}% "
    f"relative to its 20-period average."
)

st.write(summary_text)

# Show additional numbers with readable formatting.
st.subheader("Supporting Data")

volatility_col, change_col, average_col = st.columns(3)

volatility_col.metric(
    "20-Period Return Volatility",
    f"{summary['Volatility']:.2%}",
)

change_col.metric(
    "Volume Change vs. Previous Bar",
    f"{summary['Volume_Change_Pct']:+.2f}%",
)

average_col.metric(
    "Volume vs. 20-Period Average",
    f"{summary['Volume_vs_Average_Pct']:+.2f}%",
)

st.caption(
    "Volatility is the standard deviation of interval returns "
    "over the latest 20 periods; it is not annualized. "
    "The summary describes the latest available data."
)
st.subheader("Session Price and Trading Range")

vwap_col, distance_col, atr_col = st.columns(3)

vwap_col.metric(
    "Session VWAP",
    f"${summary['VWAP']:.2f}",
)

distance_col.metric(
    "Price vs. VWAP",
    f"{summary['Distance_From_VWAP_Pct']:+.2f}%",
)

atr_col.metric(
    "ATR (14 Bars)",
    f"${summary['ATR_14']:.2f}",
)

st.caption(
    "VWAP resets each trading session. "
    "Positive distance means price is above VWAP; "
    "negative distance means it is below. "
    "VWAP uses volume-weighted typical prices from the available bars. "
    "ATR is a simple 14-bar average of true range, including overnight gaps; "
    "it measures movement, not direction. RSI also uses simple rolling averages."
)
st.subheader("Custom Signal Panel")

# Check whether the two trend conditions agree.
above_vwap = summary["Close"] > summary["VWAP"]
below_vwap = summary["Close"] < summary["VWAP"]

fast_above_slow = summary["SMA_5"] > summary["SMA_20"]
fast_below_slow = summary["SMA_5"] < summary["SMA_20"]

if above_vwap and fast_above_slow:
    trend_signal = "Upward conditions"
    trend_reason = (
        "Price is above session VWAP, and SMA 5 is above SMA 20."
    )
elif below_vwap and fast_below_slow:
    trend_signal = "Downward conditions"
    trend_reason = (
        "Price is below session VWAP, and SMA 5 is below SMA 20."
    )
else:
    trend_signal = "Mixed or neutral conditions"
    trend_reason = (
        "The price-versus-VWAP and moving-average conditions "
        "do not show a matching upward or downward direction."
    )

# Describe momentum separately from trend.
rsi = summary["RSI_14"]

if rsi >= 70:
    momentum_reason = (
        "RSI is in the traditional overbought range. "
        "This does not establish that a reversal will happen."
    )
elif rsi <= 30:
    momentum_reason = (
        "RSI is in the traditional oversold range. "
        "This does not establish that a rebound will happen."
    )
else:
    momentum_reason = (
        "RSI is between the traditional oversold "
        "and overbought thresholds."
    )

# Describe volume without assigning it a price direction.
volume_difference = summary["Volume_vs_Average_Pct"]

if pd.isna(volume_difference):
    activity_signal = "Unavailable"
elif volume_difference >= 50:
    activity_signal = "Elevated volume"
elif volume_difference <= -50:
    activity_signal = "Low volume"
else:
    activity_signal = "Typical volume"

# Display the custom labels.
trend_box, activity_box = st.columns(2)

trend_box.metric("Trend Conditions", trend_signal)
activity_box.metric("Trading Activity", activity_signal)

# Generate a written explanation using our rules.
st.subheader("Automatic Market Explanation")

explanation = (
    f"For {summary['Ticker']}, our rules detect "
    f"{trend_signal.lower()}. {trend_reason} "
    f"RSI is {rsi:.2f}. {momentum_reason} "
    f"The latest bar's volume is {volume_difference:+.2f}% "
    f"relative to its 20-bar average. "
    f"The simple 14-bar ATR is ${summary['ATR_14']:.2f}."
)

st.write(explanation)

st.caption(
    "These labels describe calculated conditions, not a tested "
    "forecast or a buy/sell instruction. Volume comparisons use "
    "a rolling average, not a time-of-day-adjusted baseline."
)
st.subheader("Data Status")

st.write(
    f"Latest market bar: {summary['Timestamp']}"
)

st.write(
    f"Data retrieved: "
    f"{retrieved_at.strftime('%Y-%m-%d %I:%M:%S %p %Z')}"
)

st.caption(
    "The market-bar timestamp identifies the latest available "
    "observation. The retrieval timestamp shows when this dashboard "
    "downloaded it. Chart controls reuse cached data for up to 60 seconds. "
    "Refresh Market Data forces a new download but may return the same observation. "
    "Prices are not a guaranteed real-time feed."
)
st.subheader("Historical Signal Check")

if test_summary.empty:
    st.info("Not enough eligible observations to evaluate signals.")
else:
    display_summary = test_summary.rename(columns={
        "Mean_Aligned_Return_Pct": "Average Directional Return (%)",
        "Direction_Match_Rate": "Direction Match (%)",
    })

    st.dataframe(display_summary.round(2))

st.caption(
    "Signals use SMA 5 versus SMA 20 and price versus VWAP. "
    "Movement is measured from the next bar's open through "
    "the fifth following bar's close, within the same session. "
    "Positive directional returns mean movement agreed with the signal. "
    "Each qualifying bar is counted, so observations can overlap. "
    "This is a descriptive check on the downloaded sample, "
    "not a strategy profit calculation; trading costs are excluded."
)
