"""Market data fetching with Sina direct API and akshare fallbacks."""

from __future__ import annotations

import os
import re
import time
from dataclasses import dataclass
from typing import Any

import akshare as ak
import pandas as pd
import requests
from loguru import logger

from context_enricher import enrich_item
from market_registry import get_preset, resolve_sina_code
from price_trends import build_price_trend_summary

SINA_HEADERS = {
    "Referer": "https://finance.sina.com.cn",
    "User-Agent": "Mozilla/5.0",
}
NO_PROXY = {"http": None, "https": None}


@dataclass
class Quote:
    symbol: str
    name: str
    price: float
    change_pct: float
    volume_ratio: float
    prev_close: float
    open_price: float
    high: float
    low: float


@dataclass
class MarketSnapshot:
    stock: Quote
    index: Quote
    gold_futures_price: float | None
    gold_futures_change_pct: float | None
    gold_spot_usd: float | None
    fetched_at: str


def _clear_proxy_env() -> None:
    for key in list(os.environ):
        if "proxy" in key.lower():
            os.environ.pop(key, None)
    os.environ["NO_PROXY"] = "*"


def _to_float(value: Any, default: float = 0.0) -> float:
    try:
        if value is None or value == "" or value == "-":
            return default
        return float(value)
    except (TypeError, ValueError):
        return default


def _retry(fn, max_attempts: int, delay_sec: float) -> Any:
    _clear_proxy_env()
    last_error: Exception | None = None
    for attempt in range(1, max_attempts + 1):
        try:
            return fn()
        except Exception as exc:  # noqa: BLE001
            last_error = exc
            logger.warning("Fetch attempt {}/{} failed: {}", attempt, max_attempts, exc)
            if attempt < max_attempts:
                time.sleep(delay_sec)
    raise RuntimeError(f"Data fetch failed after {max_attempts} attempts: {last_error}")


def _sina_list_code(symbol: str, market: str = "stock") -> str:
    code = str(symbol).lower().replace(".sh", "").replace(".sz", "")
    if market == "index":
        return f"sh{code}" if not code.startswith(("sh", "sz")) else code
    if code.startswith(("6", "5")):
        return f"sh{code}"
    return f"sz{code}"


def _fetch_sina_line(list_code: str) -> list[str]:
    url = f"https://hq.sinajs.cn/list={list_code}"
    response = requests.get(
        url,
        headers=SINA_HEADERS,
        proxies=NO_PROXY,
        timeout=10,
    )
    response.raise_for_status()
    match = re.search(r"\"(.+)\"", response.text)
    if not match:
        raise ValueError(f"Unexpected Sina response for {list_code}")
    return match.group(1).split(",")


def _parse_stock_line(symbol: str, fallback_name: str, fields: list[str]) -> Quote:
    price = _to_float(fields[3])
    prev_close = _to_float(fields[2], price)
    open_price = _to_float(fields[1], price)
    if price <= 0:
        price = prev_close
    change_pct = ((price - prev_close) / prev_close * 100) if prev_close else 0.0
    return Quote(
        symbol=symbol,
        name=fields[0] or fallback_name,
        price=price,
        change_pct=change_pct,
        volume_ratio=1.0,
        prev_close=prev_close,
        open_price=open_price,
        high=_to_float(fields[4], price),
        low=_to_float(fields[5], price),
    )


def _parse_global_index_line(symbol: str, fallback_name: str, fields: list[str]) -> Quote:
    price = _to_float(fields[1])
    change_pct = _to_float(fields[2])
    prev_close = price / (1 + change_pct / 100) if change_pct else price
    return Quote(
        symbol=symbol,
        name=fields[0] or fallback_name,
        price=price,
        change_pct=change_pct,
        volume_ratio=1.0,
        prev_close=prev_close,
        open_price=price,
        high=price,
        low=price,
    )


def _parse_hk_line(symbol: str, fallback_name: str, fields: list[str]) -> Quote:
    if len(fields) > 6 and fields[1] and _to_float(fields[2]) > 0:
        price = _to_float(fields[6] if len(fields) > 6 else fields[2])
        prev_close = _to_float(fields[2], price)
        change_pct = _to_float(fields[5] if len(fields) > 5 else 0)
        if change_pct == 0 and prev_close:
            change_pct = (price - prev_close) / prev_close * 100
        return Quote(
            symbol=symbol,
            name=fields[1] or fallback_name,
            price=price,
            change_pct=change_pct,
            volume_ratio=1.0,
            prev_close=prev_close,
            open_price=_to_float(fields[3], price),
            high=_to_float(fields[4], price),
            low=_to_float(fields[5], price) if len(fields) > 5 else price,
        )
    return _parse_stock_line(symbol, fallback_name, fields)


def _parse_index_line(symbol: str, fallback_name: str, fields: list[str]) -> Quote:
    price = _to_float(fields[3])
    prev_close = _to_float(fields[2], price)
    open_price = _to_float(fields[1], price)
    if price <= 0:
        price = prev_close
    change_pct = ((price - prev_close) / prev_close * 100) if prev_close else 0.0
    return Quote(
        symbol=symbol,
        name=fields[0] or fallback_name,
        price=price,
        change_pct=change_pct,
        volume_ratio=1.0,
        prev_close=prev_close,
        open_price=open_price,
        high=_to_float(fields[4], price),
        low=_to_float(fields[5], price),
    )


def _estimate_volume_ratio(symbol: str, current_volume: float) -> float:
    try:
        daily = ak.stock_zh_a_daily(symbol=_sina_list_code(symbol), adjust="qfq")
        if daily.empty:
            return 1.0
        avg_volume = float(daily.tail(5)["volume"].mean())
        if avg_volume <= 0:
            return 1.0
        return max(current_volume / avg_volume, 0.1)
    except Exception as exc:  # noqa: BLE001
        logger.warning("Volume ratio estimation failed: {}", exc)
        return 1.0


def _fetch_gold_prices() -> tuple[float | None, float | None, float | None]:
    futures_price: float | None = None
    futures_change: float | None = None
    spot_usd: float | None = None
    try:
        futures_fields = _fetch_sina_line("nf_AU0")
        if len(futures_fields) > 8:
            futures_price = _to_float(futures_fields[8] or futures_fields[3])
            prev = _to_float(futures_fields[10] or futures_fields[2], futures_price)
            if prev:
                futures_change = (futures_price - prev) / prev * 100
    except Exception as exc:  # noqa: BLE001
        logger.warning("Gold futures fetch failed: {}", exc)

    try:
        spot_fields = _fetch_sina_line("hf_XAU")
        if spot_fields:
            spot_usd = _to_float(spot_fields[0])
    except Exception as exc:  # noqa: BLE001
        logger.warning("International gold fetch failed: {}", exc)

    return futures_price, futures_change, spot_usd


def fetch_snapshot(
    stock_symbol: str,
    stock_name: str,
    index_symbol: str,
    index_name: str,
    gold_futures_symbol: str = "AU0",
    max_attempts: int = 3,
    delay_sec: float = 2.0,
) -> MarketSnapshot:
    del gold_futures_symbol  # Sina uses nf_AU0 for SHFE gold main contract.

    def _fetch() -> MarketSnapshot:
        from datetime import datetime

        stock_fields = _fetch_sina_line(_sina_list_code(stock_symbol, "stock"))
        index_fields = _fetch_sina_line(_sina_list_code(index_symbol, "index"))
        stock = _parse_stock_line(stock_symbol, stock_name, stock_fields)
        index = _parse_index_line(index_symbol, index_name, index_fields)

        current_volume = _to_float(stock_fields[8]) if len(stock_fields) > 8 else 0.0
        stock.volume_ratio = _estimate_volume_ratio(stock_symbol, current_volume)

        gold_futures_price, gold_futures_change_pct, gold_spot_usd = _fetch_gold_prices()

        return MarketSnapshot(
            stock=stock,
            index=index,
            gold_futures_price=gold_futures_price,
            gold_futures_change_pct=gold_futures_change_pct,
            gold_spot_usd=gold_spot_usd,
            fetched_at=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        )

    return _retry(_fetch, max_attempts, delay_sec)


def fetch_quote(
    market_id: str,
    symbol: str,
    fallback_name: str = "",
    max_attempts: int = 3,
    delay_sec: float = 2.0,
) -> Quote:
    preset = get_preset(market_id)
    list_code = resolve_sina_code(market_id, symbol)

    def _fetch() -> Quote:
        fields = _fetch_sina_line(list_code)
        if preset.sina_prefix == "gb_":
            return _parse_global_index_line(symbol, fallback_name or symbol, fields)
        if preset.sina_prefix == "hk":
            return _parse_hk_line(symbol, fallback_name or symbol, fields)
        if preset.kind == "index":
            return _parse_index_line(symbol, fallback_name or symbol, fields)
        quote = _parse_stock_line(symbol, fallback_name or symbol, fields)
        if preset.region == "CN" and len(fields) > 8:
            quote.volume_ratio = _estimate_volume_ratio(symbol, _to_float(fields[8]))
        return quote

    return _retry(_fetch, max_attempts, delay_sec)


def fetch_item_context(
    item: dict[str, Any],
    max_attempts: int = 3,
    delay_sec: float = 2.0,
) -> dict[str, Any]:
    from datetime import datetime

    primary = fetch_quote(
        item["market_id"],
        item["symbol"],
        item.get("display_name", item["symbol"]),
        max_attempts,
        delay_sec,
    )
    benchmark: Quote | None = None
    if item.get("kind") == "stock" and item.get("ref_market_id") and item.get("ref_symbol"):
        benchmark = fetch_quote(
            item["ref_market_id"],
            item["ref_symbol"],
            item.get("ref_market_label", ""),
            max_attempts,
            delay_sec,
        )
    elif item.get("kind") == "index":
        benchmark = None

    daily_df = None
    price_trend_summary = ""
    if item.get("market_id") == "cn_a":
        try:
            daily_df = fetch_daily_history(
                item["symbol"],
                max_attempts=max_attempts,
                delay_sec=delay_sec,
            )
            price_trend_summary = build_price_trend_summary(daily_df)
        except Exception as exc:  # noqa: BLE001
            logger.warning("Daily history unavailable for {}: {}", item["symbol"], exc)

    gold_futures_price, gold_futures_change_pct, gold_spot_usd = _fetch_gold_prices()

    enrichment = enrich_item(item)

    return {
        "item": item,
        "primary": primary,
        "benchmark": benchmark,
        "daily_df": daily_df,
        "price_trend_summary": price_trend_summary,
        "enrichment": enrichment,
        "gold_futures_price": gold_futures_price,
        "gold_futures_change_pct": gold_futures_change_pct,
        "gold_spot_usd": gold_spot_usd,
        "fetched_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    }


def _rename_daily_columns(df: pd.DataFrame) -> pd.DataFrame:
    rename_map = {
        "date": "日期",
        "open": "开盘",
        "close": "收盘",
        "high": "最高",
        "low": "最低",
        "volume": "成交量",
    }
    return df.rename(columns=rename_map)


def fetch_daily_history(
    stock_symbol: str,
    max_attempts: int = 3,
    delay_sec: float = 2.0,
) -> pd.DataFrame:
    def _fetch() -> pd.DataFrame:
        df = ak.stock_zh_a_daily(symbol=_sina_list_code(stock_symbol, "stock"), adjust="qfq")
        return _rename_daily_columns(df)

    return _retry(_fetch, max_attempts, delay_sec)


def fetch_recent_daily(
    stock_symbol: str,
    days: int = 5,
    max_attempts: int = 3,
    delay_sec: float = 2.0,
) -> pd.DataFrame:
    return fetch_daily_history(stock_symbol, max_attempts, delay_sec).tail(days).copy()
