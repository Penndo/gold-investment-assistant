"""User-defined reference scope for AI analysis focus."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SCOPE_PATH = PROJECT_ROOT / "data" / "reference_scope.json"

AVAILABLE_INDICATORS: list[tuple[str, str]] = [
    ("industry", "行业发展"),
    ("fundamentals", "公司效益"),
    ("hot_topics", "热点新闻"),
    ("technical", "技术面走势"),
    ("macro_policy", "宏观政策"),
    ("gold_price", "国际局势"),
    ("capital_flow", "资金流向"),
    ("position_cost", "持仓成本"),
]

DEFAULT_INDICATOR_KEYS = [key for key, _ in AVAILABLE_INDICATORS]


def default_reference_scope() -> dict[str, Any]:
    return {
        "indicators": DEFAULT_INDICATOR_KEYS.copy(),
        "custom_notes": "",
    }


def normalize_reference_scope(scope: dict[str, Any] | None) -> dict[str, Any]:
    if not scope:
        return default_reference_scope()
    indicators = scope.get("indicators") or DEFAULT_INDICATOR_KEYS.copy()
    return {
        "indicators": list(indicators),
        "custom_notes": str(scope.get("custom_notes", "")),
    }


def get_item_reference_scope(item: dict[str, Any]) -> dict[str, Any]:
    return normalize_reference_scope(item.get("reference_scope"))


def load_reference_scope() -> dict[str, Any]:
    """Legacy global scope file; used only as fallback for migration."""
    SCOPE_PATH.parent.mkdir(parents=True, exist_ok=True)
    if not SCOPE_PATH.exists():
        return default_reference_scope()
    with SCOPE_PATH.open(encoding="utf-8") as handle:
        data = json.load(handle)
    return normalize_reference_scope(data)


def save_reference_scope(scope: dict[str, Any]) -> None:
    SCOPE_PATH.parent.mkdir(parents=True, exist_ok=True)
    with SCOPE_PATH.open("w", encoding="utf-8") as handle:
        json.dump(normalize_reference_scope(scope), handle, ensure_ascii=False, indent=2)


def indicator_label(key: str) -> str:
    for k, label in AVAILABLE_INDICATORS:
        if k == key:
            return label
    return key


def format_scope_for_prompt(scope: dict[str, Any] | None) -> str:
    if not scope:
        return ""
    selected = scope.get("indicators") or []
    if not selected:
        selected = DEFAULT_INDICATOR_KEYS
    labels = [indicator_label(k) for k in selected]
    all_labels = [label for _, label in AVAILABLE_INDICATORS]
    omitted = [label for label in all_labels if label not in labels]

    lines = ["【用户指定分析范围】", f"请重点从以下维度展开分析：{', '.join(labels)}"]
    if omitted:
        lines.append(f"以下维度仅简要提及或可不展开：{', '.join(omitted)}")
    custom = str(scope.get("custom_notes", "")).strip()
    if custom:
        lines.append(f"用户补充关注点：{custom}")
    lines.append("请根据上述范围调整分析权重，优先回应用户关心的指标。")
    return "\n".join(lines)
