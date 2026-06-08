"""Compact multi-period price trend summaries for AI context."""

from __future__ import annotations

import pandas as pd

# Daily windows in trading days.
DAILY_WINDOWS: list[tuple[str, int]] = [
    ("5日线", 5),
    ("30日线", 30),
]

# Bar counts after resampling (not trading days).
WEEKLY_WINDOWS: list[tuple[str, int]] = [
    ("近4周", 4),
    ("近12周", 12),
    ("近26周", 26),
]

MONTHLY_WINDOWS: list[tuple[str, int]] = [
    ("近3月", 3),
    ("近6月", 6),
    ("近12月", 12),
]

YEARLY_WINDOWS: list[tuple[str, int]] = [
    ("近1年", 1),
    ("近3年", 3),
    ("近5年", 5),
]


def _resolve_columns(df: pd.DataFrame) -> tuple[str, str, str, str | None]:
    if "收盘" in df.columns:
        close_col, high_col, low_col, open_col = "收盘", "最高", "最低", "开盘"
    elif "close" in df.columns:
        close_col, high_col, low_col, open_col = "close", "high", "low", "open"
    else:
        raise ValueError("Daily dataframe missing OHLC columns")
    return close_col, high_col, low_col, open_col


def _normalize_daily_df(daily_df: pd.DataFrame) -> pd.DataFrame:
    df = daily_df.copy()
    date_col = "日期" if "日期" in df.columns else "date"
    if date_col not in df.columns:
        raise ValueError("Daily dataframe missing date column")
    df[date_col] = pd.to_datetime(df[date_col])
    return df.sort_values(date_col).set_index(date_col)


def _format_period_line(
    label: str,
    window: pd.DataFrame,
    close_col: str,
    high_col: str,
    low_col: str,
    target_size: int,
    unit: str,
) -> str | None:
    if window.empty:
        return None

    actual = len(window)
    start_close = float(window.iloc[0][close_col])
    end_close = float(window.iloc[-1][close_col])
    if start_close <= 0:
        return None

    change_pct = (end_close - start_close) / start_close * 100
    period_high = float(window[high_col].max())
    period_low = float(window[low_col].min())
    span_note = "" if actual >= target_size else f"（仅{actual}{unit}）"
    return (
        f"- {label}{span_note}：{change_pct:+.1f}%，"
        f"区间 {period_low:.2f}~{period_high:.2f}，收 {end_close:.2f}"
    )


def _resample_ohlc(df: pd.DataFrame, rule: str) -> pd.DataFrame:
    close_col, high_col, low_col, open_col = _resolve_columns(df)
    agg: dict[str, str] = {
        close_col: "last",
        high_col: "max",
        low_col: "min",
    }
    if open_col and open_col in df.columns:
        agg[open_col] = "first"
    if "成交量" in df.columns:
        agg["成交量"] = "sum"
    elif "volume" in df.columns:
        agg["volume"] = "sum"

    resampled = df.resample(rule).agg(agg)
    return resampled.dropna(subset=[close_col])


def _summarize_windows(
    df: pd.DataFrame,
    windows: list[tuple[str, int]],
    unit: str,
) -> list[str]:
    if df.empty:
        return []

    close_col, high_col, low_col, _ = _resolve_columns(df)
    lines: list[str] = []
    for label, size in windows:
        window = df.tail(size)
        line = _format_period_line(label, window, close_col, high_col, low_col, size, unit)
        if line:
            lines.append(line)
    return lines


def build_price_trend_summary(daily_df: pd.DataFrame | None) -> str:
    """Return compact daily / weekly / monthly / yearly trend stats for the AI prompt."""
    if daily_df is None or daily_df.empty:
        return ""

    try:
        indexed = _normalize_daily_df(daily_df)
    except ValueError:
        return ""

    close_col, high_col, low_col, _ = _resolve_columns(indexed)
    lines = [
        "【多周期价格趋势摘要】（日线+周线+月线+年线压缩统计，请综合判断，勿逐根复述）",
        "【日线】",
    ]

    daily_lines: list[str] = []
    for label, window_days in DAILY_WINDOWS:
        window = indexed.tail(window_days)
        line = _format_period_line(
            label, window, close_col, high_col, low_col, window_days, "个交易日"
        )
        if line:
            daily_lines.append(line)
    lines.extend(daily_lines or ["- 暂无足够日线数据"])

    weekly_df = _resample_ohlc(indexed, "W-FRI")
    weekly_lines = _summarize_windows(weekly_df, WEEKLY_WINDOWS, "周")
    lines.append("【周线】")
    lines.extend(weekly_lines or ["- 暂无足够周线数据"])

    monthly_df = _resample_ohlc(indexed, "ME")
    monthly_lines = _summarize_windows(monthly_df, MONTHLY_WINDOWS, "个月")
    lines.append("【月线】")
    lines.extend(monthly_lines or ["- 暂无足够月线数据"])

    yearly_df = _resample_ohlc(indexed, "YE")
    yearly_lines = _summarize_windows(yearly_df, YEARLY_WINDOWS, "年")
    lines.append("【年线】")
    lines.extend(yearly_lines or ["- 暂无足够年线数据"])

    return "\n".join(lines)
