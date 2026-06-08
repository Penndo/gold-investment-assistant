"""Market presets and Sina symbol resolution."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class MarketPreset:
    id: str
    label: str
    kind: str  # stock | index
    region: str
    symbol_hint: str
    sina_prefix: str  # sh, sz, gb_, hk


MARKET_PRESETS: list[MarketPreset] = [
    MarketPreset("cn_index_sh", "上证指数", "index", "CN", "000001", "sh"),
    MarketPreset("cn_index_sz", "深证成指", "index", "CN", "399001", "sz"),
    MarketPreset("cn_index_cyb", "创业板指", "index", "CN", "399006", "sz"),
    MarketPreset("cn_a", "A股", "stock", "CN", "600489", "sh"),
    MarketPreset("us_index_nasdaq", "纳斯达克", "index", "US", "ixic", "gb_"),
    MarketPreset("us_index_sp500", "标普500", "index", "US", "inx", "gb_"),
    MarketPreset("us_index_dji", "道琼斯", "index", "US", "dji", "gb_"),
    MarketPreset("us_stock", "美股", "stock", "US", "aapl", "gb_"),
    MarketPreset("hk_index", "恒生指数", "index", "HK", "HSI", "hk"),
    MarketPreset("hk_stock", "港股", "stock", "HK", "00700", "hk"),
]

PRESET_BY_ID = {item.id: item for item in MARKET_PRESETS}


def get_preset(market_id: str) -> MarketPreset:
    if market_id not in PRESET_BY_ID:
        raise ValueError(f"未知市场: {market_id}")
    return PRESET_BY_ID[market_id]


def resolve_sina_code(market_id: str, symbol: str) -> str:
    preset = get_preset(market_id)
    code = str(symbol).strip().lower()
    code = code.replace(".sh", "").replace(".sz", "").replace("sh", "").replace("sz", "")

    if preset.sina_prefix == "gb_":
        return f"gb_{code}"
    if preset.sina_prefix == "hk":
        if preset.kind == "index":
            return f"hk{code.upper()}"
        return f"hk{code.zfill(5)}"
    if preset.kind == "index":
        if code.startswith(("39", "0")):
            prefix = "sz" if code.startswith("39") else "sh"
            return f"{prefix}{code}"
        return f"sh{code}"
    if code.startswith(("6", "5", "9")):
        return f"sh{code}"
    return f"sz{code}"


def presets_for_api() -> list[dict[str, Any]]:
    return [
        {
            "id": item.id,
            "label": item.label,
            "kind": item.kind,
            "region": item.region,
            "symbol_hint": item.symbol_hint,
        }
        for item in MARKET_PRESETS
    ]
