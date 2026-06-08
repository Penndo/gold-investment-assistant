"""FastAPI web UI for multi-market AI investment advice."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any, Literal

import yaml
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

SRC_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = SRC_DIR.parent
sys.path.insert(0, str(SRC_DIR))

from ai_decision_engine import ai_advice_for_item  # noqa: E402
from market_data import fetch_item_context  # noqa: E402
from market_registry import presets_for_api  # noqa: E402
from watchlist import add_item, delete_item, load_watchlist  # noqa: E402

WEB_DIR = PROJECT_ROOT / "web"
STATIC_DIR = WEB_DIR / "static"


def load_config() -> dict[str, Any]:
    with (PROJECT_ROOT / "config.yaml").open(encoding="utf-8") as handle:
        return yaml.safe_load(handle)


app = FastAPI(title="投资 AI 助手")
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


class WatchItemCreate(BaseModel):
    market_id: str
    market_label: str
    kind: str = "stock"
    symbol: str
    display_name: str = ""
    cost_price: float | None = None
    shares: int | None = None
    ref_market_id: str | None = None
    ref_market_label: str | None = None
    ref_symbol: str | None = None


class AdviceRequest(BaseModel):
    session: Literal["morning", "close"] = "morning"
    item_ids: list[str] = Field(default_factory=list)


@app.get("/")
def index() -> FileResponse:
    return FileResponse(WEB_DIR / "index.html")


@app.get("/api/markets")
def api_markets() -> dict[str, Any]:
    return {"markets": presets_for_api()}


@app.get("/api/watchlist")
def api_watchlist() -> dict[str, Any]:
    return {"items": load_watchlist()}


@app.post("/api/watchlist")
def api_add_watchlist(payload: WatchItemCreate) -> dict[str, Any]:
    item = add_item(payload.model_dump())
    return {"item": item}


@app.delete("/api/watchlist/{item_id}")
def api_delete_watchlist(item_id: str) -> dict[str, Any]:
    if not delete_item(item_id):
        raise HTTPException(status_code=404, detail="未找到该标的")
    return {"ok": True}


@app.post("/api/advice")
def api_advice(payload: AdviceRequest) -> dict[str, Any]:
    config = load_config()
    retry = config.get("retry", {"max_attempts": 3, "delay_sec": 2})
    items = load_watchlist()
    if payload.item_ids:
        items = [item for item in items if item["id"] in payload.item_ids]
    if not items:
        raise HTTPException(status_code=400, detail="请先添加至少一个标的")

    results = []
    for item in items:
        try:
            ctx = fetch_item_context(
                item,
                max_attempts=int(retry.get("max_attempts", 3)),
                delay_sec=float(retry.get("delay_sec", 2)),
            )
            decision = ai_advice_for_item(ctx, payload.session, config)
            primary = ctx["primary"]
            results.append(
                {
                    "item_id": item["id"],
                    "title": decision.title,
                    "action": decision.action,
                    "reasons": decision.reasons,
                    "quote": {
                        "price": primary.price,
                        "change_pct": primary.change_pct,
                        "name": primary.name,
                    },
                    "fetched_at": ctx["fetched_at"],
                    "error": None,
                }
            )
        except Exception as exc:  # noqa: BLE001
            results.append(
                {
                    "item_id": item["id"],
                    "title": item.get("display_name", item["symbol"]),
                    "action": "获取失败",
                    "reasons": [str(exc)],
                    "quote": None,
                    "fetched_at": None,
                    "error": str(exc),
                }
            )
    return {"session": payload.session, "results": results}


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=8765)
