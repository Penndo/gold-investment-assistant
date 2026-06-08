"""Investment horizon (short / medium / long) for per-symbol advice."""

from __future__ import annotations

from typing import Any

VALID_HORIZONS: tuple[str, ...] = ("short", "medium", "long")

HORIZON_LABELS: dict[str, str] = {
    "short": "短线",
    "medium": "中线",
    "long": "长线",
}

DEFAULT_HORIZONS: list[str] = ["medium"]

HORIZON_ANALYSIS_HINTS: dict[str, str] = {
    "short": "短线（数日~2周）：关注日内/短线波动、量价、关键技术位，给出入场、观望、止盈止损等可直接执行的建议。",
    "medium": "中线（1~3个月）：关注趋势延续、财报与行业节奏，给出持仓、减仓、加仓或等待回踩等建议。",
    "long": "长线（半年以上）：关注估值、基本面与行业景气，淡化短期波动，给出配置/持有/战略减仓等建议。",
}


def normalize_horizons(value: Any) -> list[str]:
    if isinstance(value, list):
        horizons = [str(item) for item in value if str(item) in VALID_HORIZONS]
        if horizons:
            return horizons
    if isinstance(value, str) and value in VALID_HORIZONS:
        return [value]
    return DEFAULT_HORIZONS.copy()


def get_item_horizons(item: dict[str, Any]) -> list[str]:
    if "investment_horizons" in item:
        return normalize_horizons(item["investment_horizons"])
    if "investment_horizon" in item:
        return normalize_horizons(item["investment_horizon"])
    return DEFAULT_HORIZONS.copy()


def format_horizons_short(horizons: list[str]) -> str:
    labels = [HORIZON_LABELS[key] for key in horizons if key in HORIZON_LABELS]
    return "/".join(labels) if labels else HORIZON_LABELS["medium"]


def format_horizon_for_prompt(horizons: list[str]) -> str:
    normalized = normalize_horizons(horizons)
    labels = [HORIZON_LABELS[key] for key in normalized]
    lines = [
        f"【投资意向】{'、'.join(labels)}",
        "请针对用户勾选的投资周期，分别给出明确、可执行的建议（若勾选多个周期，reasons 中需体现各周期要点）：",
    ]
    for key in normalized:
        lines.append(f"- {HORIZON_ANALYSIS_HINTS[key]}")
    return "\n".join(lines)
