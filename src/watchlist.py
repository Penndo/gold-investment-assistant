"""Persistent watchlist storage."""

from __future__ import annotations

import json
import uuid
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from investment_horizon import DEFAULT_HORIZONS, normalize_horizons
from reference_scope import default_reference_scope, normalize_reference_scope

PROJECT_ROOT = Path(__file__).resolve().parent.parent
WATCHLIST_PATH = PROJECT_ROOT / "data" / "watchlist.json"


@dataclass
class WatchItem:
    id: str
    market_id: str
    market_label: str
    kind: str
    symbol: str
    display_name: str
    cost_price: float | None = None
    shares: int | None = None
    ref_market_id: str | None = None
    ref_market_label: str | None = None
    ref_symbol: str | None = None
    reference_scope: dict[str, Any] | None = None
    investment_horizons: list[str] | None = None

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        if data.get("reference_scope") is None:
            data["reference_scope"] = default_reference_scope()
        else:
            data["reference_scope"] = normalize_reference_scope(data["reference_scope"])
        data["investment_horizons"] = normalize_horizons(data.get("investment_horizons"))
        data.pop("investment_horizon", None)
        return data


def _default_watchlist() -> list[dict[str, Any]]:
    return [
        WatchItem(
            id=str(uuid.uuid4()),
            market_id="cn_a",
            market_label="A股",
            kind="stock",
            symbol="600489",
            display_name="中金黄金",
            cost_price=30.0,
            shares=200,
            ref_market_id="cn_index_sh",
            ref_market_label="上证指数",
            ref_symbol="000001",
            reference_scope=default_reference_scope(),
            investment_horizons=DEFAULT_HORIZONS.copy(),
        ).to_dict()
    ]


def _migrate_items(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    from reference_scope import load_reference_scope

    legacy_scope = load_reference_scope()
    changed = False
    for item in items:
        if not item.get("reference_scope"):
            item["reference_scope"] = legacy_scope
            changed = True
        else:
            normalized = normalize_reference_scope(item["reference_scope"])
            if normalized != item["reference_scope"]:
                item["reference_scope"] = normalized
                changed = True

        horizons = normalize_horizons(
            item.get("investment_horizons") or item.get("investment_horizon")
        )
        if item.get("investment_horizons") != horizons:
            item["investment_horizons"] = horizons
            changed = True
        item.pop("investment_horizon", None)

    if changed:
        save_watchlist(items)
    return items


def load_watchlist() -> list[dict[str, Any]]:
    WATCHLIST_PATH.parent.mkdir(parents=True, exist_ok=True)
    if not WATCHLIST_PATH.exists():
        items = _default_watchlist()
        save_watchlist(items)
        return items
    with WATCHLIST_PATH.open(encoding="utf-8") as handle:
        items = json.load(handle)
    return _migrate_items(items)


def save_watchlist(items: list[dict[str, Any]]) -> None:
    WATCHLIST_PATH.parent.mkdir(parents=True, exist_ok=True)
    for item in items:
        item["reference_scope"] = normalize_reference_scope(item.get("reference_scope"))
        item["investment_horizons"] = normalize_horizons(item.get("investment_horizons"))
        item.pop("investment_horizon", None)
    with WATCHLIST_PATH.open("w", encoding="utf-8") as handle:
        json.dump(items, handle, ensure_ascii=False, indent=2)


def add_item(payload: dict[str, Any]) -> dict[str, Any]:
    items = load_watchlist()
    item = WatchItem(
        id=str(uuid.uuid4()),
        market_id=payload["market_id"],
        market_label=payload.get("market_label", ""),
        kind=payload.get("kind", "stock"),
        symbol=str(payload["symbol"]).strip(),
        display_name=payload.get("display_name", payload["symbol"]),
        cost_price=payload.get("cost_price"),
        shares=payload.get("shares"),
        ref_market_id=payload.get("ref_market_id"),
        ref_market_label=payload.get("ref_market_label"),
        ref_symbol=payload.get("ref_symbol"),
        reference_scope=normalize_reference_scope(
            payload.get("reference_scope") or default_reference_scope()
        ),
        investment_horizons=normalize_horizons(payload.get("investment_horizons")),
    ).to_dict()
    items.append(item)
    save_watchlist(items)
    return item


def update_item(item_id: str, updates: dict[str, Any]) -> bool:
    items = load_watchlist()
    for item in items:
        if item["id"] == item_id:
            item.update(updates)
            if "reference_scope" in updates:
                item["reference_scope"] = normalize_reference_scope(item["reference_scope"])
            if "investment_horizons" in updates:
                item["investment_horizons"] = normalize_horizons(item["investment_horizons"])
            item.pop("investment_horizon", None)
            save_watchlist(items)
            return True
    return False


def get_item_by_id(item_id: str) -> dict[str, Any] | None:
    for item in load_watchlist():
        if item["id"] == item_id:
            return item
    return None


def delete_item(item_id: str) -> bool:
    items = load_watchlist()
    new_items = [item for item in items if item["id"] != item_id]
    if len(new_items) == len(items):
        return False
    save_watchlist(new_items)
    return True
