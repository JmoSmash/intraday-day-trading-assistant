"""Download, clean, and analyze intraday stock data.

Run this file in Spyder for console results, or let trading_dashboard.py
call it. All indicators use the selected interval (five minutes by default).
RSI and ATR use simple rolling averages, not Wilder's smoothing.
"""

import pandas as pd
import yfinance as yf

TICKER = globals().get("DASHBOARD_TICKER", "AAPL")
PERIOD = "5d"
INTERVAL = "5m"


def calculate_indicators(raw_data):
    """Clean OHLCV observations and calculate backward-looking indicators."""
    columns = ["Open", "High", "Low", "Close", "Volume"]
    if raw_data is None or raw_data.empty:
        raise ValueError("No data returned. Check the ticker and internet connection.")
    missing = set(columns) - set(raw_data.columns)
    if missing:
        raise ValueError(f"Required data columns are missing: {sorted(missing)}")

    data = raw_data[columns].copy()
    data[columns] = data[columns].apply(pd.to_numeric, errors="coerce")
    data = data.replace([float("inf"), -float("inf")], float("nan"))
    data = data.dropna(subset=columns)
    data = data.loc[~data.index.duplicated(keep="last")].sort_index()
    data = data.loc[
        data[["Open", "High", "Low", "Close"]].gt(0).all(axis=1)
        & data["Volume"].ge(0)
    ].copy()
    if len(data) < 21:
        raise ValueError("At least 21 usable bars are needed for the indicators.")
    if not isinstance(data.index, pd.DatetimeIndex):
        raise ValueError("Market data must have a DatetimeIndex.")

    data["SMA_5"] = data["Close"].rolling(5).mean()
    data["SMA_20"] = data["Close"].rolling(20).mean()
    change = data["Close"].diff()
    average_gain = change.clip(lower=0).rolling(14).mean()
    average_loss = (-change.clip(upper=0)).rolling(14).mean()
    strength = average_gain / average_loss.replace(0, float("nan"))
    data["RSI_14"] = 100 - 100 / (1 + strength)
    data.loc[(average_loss == 0) & (average_gain > 0), "RSI_14"] = 100.0
    data.loc[(average_loss == 0) & (average_gain == 0), "RSI_14"] = 50.0

    data["Return"] = data["Close"].pct_change(fill_method=None)
    data["Volatility"] = data["Return"].rolling(20).std()
    previous_volume = data["Volume"].shift(1).replace(0, float("nan"))
    data["Volume_Change"] = (data["Volume"] / previous_volume - 1) * 100
    data["Average_Volume_20"] = data["Volume"].rolling(20).mean()
    data["Volume_vs_Average"] = (
        data["Volume"] / data["Average_Volume_20"].replace(0, float("nan")) - 1
    ) * 100

    # yfinance history supplies timestamps in the exchange's timezone.
    session = data.index.date
    typical_price = (data["High"] + data["Low"] + data["Close"]) / 3
    cumulative_value = (typical_price * data["Volume"]).groupby(session).cumsum()
    cumulative_volume = data["Volume"].groupby(session).cumsum()
    data["VWAP"] = cumulative_value / cumulative_volume.replace(0, float("nan"))
    previous_close = data["Close"].shift(1)
    data["True_Range"] = pd.concat([
        data["High"] - data["Low"],
        (data["High"] - previous_close).abs(),
        (data["Low"] - previous_close).abs(),
    ], axis=1).max(axis=1)
    data["ATR_14"] = data["True_Range"].rolling(14).mean()
    data["Distance_From_VWAP_Pct"] = (data["Close"] / data["VWAP"] - 1) * 100
    return data


def summarize_latest(data, ticker, interval):
    """Package the latest available bar, including a possibly unfinished bar."""
    latest = data.iloc[-1]
    if latest["SMA_5"] > latest["SMA_20"]:
        trend_status = "Upward Trend"
    elif latest["SMA_5"] < latest["SMA_20"]:
        trend_status = "Downward Trend"
    else:
        trend_status = "Neutral Trend"

    rsi = latest["RSI_14"]
    rsi_status = "Unavailable" if pd.isna(rsi) else (
        "Overbought" if rsi >= 70 else "Oversold" if rsi <= 30 else "Neutral"
    )
    volume_difference = latest["Volume_vs_Average"]
    volume_status = "Unavailable" if pd.isna(volume_difference) else (
        "Unusually High Volume" if volume_difference >= 50 else
        "Unusually Low Volume" if volume_difference <= -50 else "Normal Volume"
    )
    summary = {
        "Ticker": ticker,
        "Timestamp": str(data.index[-1]),
        "Interval": interval,
        "Trend_Status": trend_status,
        "RSI_Status": rsi_status,
        "Volume_Status": volume_status,
        "Volume": int(latest["Volume"]),
    }
    for field in ["Close", "SMA_5", "SMA_20", "RSI_14", "Volatility",
                  "VWAP", "ATR_14", "Distance_From_VWAP_Pct"]:
        summary[field] = float(latest[field])
    summary["Volume_Change_Pct"] = float(latest["Volume_Change"])
    summary["Volume_vs_Average_Pct"] = float(latest["Volume_vs_Average"])
    return summary


def evaluate_signals(data, interval="5m"):
    """Describe subsequent movement; this is not a trading-profit backtest.

    A condition is known at a bar's close. Entry reference is the next open,
    and exit reference is the fifth following close. Require consecutive
    timestamps within one session. The newest bar is conservatively excluded.
    """
    history = data.iloc[:-1].copy()
    history["Condition"] = "Mixed"
    history.loc[
        (history["Close"] > history["VWAP"])
        & (history["SMA_5"] > history["SMA_20"]), "Condition"
    ] = "Upward"
    history.loc[
        (history["Close"] < history["VWAP"])
        & (history["SMA_5"] < history["SMA_20"]), "Condition"
    ] = "Downward"
    history["Entry"] = history["Open"].shift(-1)
    history["Exit"] = history["Close"].shift(-5)
    sessions = pd.Series(history.index.date, index=history.index)
    timestamps = pd.Series(history.index, index=history.index)
    same_session = sessions.eq(sessions.shift(-5))
    contiguous = timestamps.shift(-5).sub(timestamps).eq(
        5 * pd.Timedelta(interval)
    )
    ready = history[["Close", "SMA_5", "SMA_20", "VWAP"]].notna().all(axis=1)
    eligible = (same_session & contiguous & ready & history["Entry"].gt(0)
                & history["Exit"].notna() & history["Condition"].ne("Mixed"))
    signal_results = history.loc[eligible].copy()
    signal_results["Price_Change_Pct"] = (
        signal_results["Exit"] / signal_results["Entry"] - 1
    ) * 100
    signal_results["Aligned_Return_Pct"] = signal_results["Price_Change_Pct"]
    signal_results.loc[
        signal_results["Condition"] == "Downward", "Aligned_Return_Pct"
    ] *= -1
    signal_results["Matched_Direction"] = signal_results["Aligned_Return_Pct"] > 0
    signal_test_summary = signal_results.groupby("Condition").agg(
        Observations=("Aligned_Return_Pct", "count"),
        Mean_Aligned_Return_Pct=("Aligned_Return_Pct", "mean"),
        Direction_Match_Rate=("Matched_Direction", "mean"),
    )
    signal_test_summary["Direction_Match_Rate"] *= 100
    return signal_results, signal_test_summary


def analyze_stock(ticker, period=PERIOD, interval=INTERVAL):
    """Download regular-hours observations and return dashboard outputs."""
    ticker = ticker.strip().upper()
    if not ticker:
        raise ValueError("Enter a ticker symbol.")
    raw_data = yf.Ticker(ticker).history(
        period=period, interval=interval, auto_adjust=False, prepost=False,
    )
    data = calculate_indicators(raw_data)
    summary_data = summarize_latest(data, ticker, interval)
    signal_results, signal_test_summary = evaluate_signals(data, interval)
    return data, summary_data, signal_results, signal_test_summary


# Keep named results available to runpy in trading_dashboard.py.
if __name__ in ("__main__", "<run_path>"):
    data, summary_data, signal_results, signal_test_summary = analyze_stock(TICKER)
    if not globals().get("RUN_FROM_DASHBOARD", False):
        print("\nLATEST 10 OBSERVATIONS")
        print(data.tail(10).round(2))
        print("\nSUMMARY DATA PACKAGE")
        for label, value in summary_data.items():
            print(f"{label}: {value}")
        print("\nHISTORICAL SIGNAL CHECK")
        print(signal_test_summary.round(2))
