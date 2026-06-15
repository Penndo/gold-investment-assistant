"""历史分析记录的持久化存储，供 Web 和桌面应用共用。

提供加载、保存、分页查询功能。记录以 JSON 数组形式存储在
data/analysis_history.json 中，按时间倒序排列，最多保留 10000 条。
"""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = PROJECT_ROOT / "data"
HISTORY_FILE = DATA_DIR / "analysis_history.json"
MAX_ENTRIES = 10_000


def _ensure_data_dir() -> None:
    """确保 data 目录存在。"""
    DATA_DIR.mkdir(parents=True, exist_ok=True)


def load_history() -> list[dict[str, Any]]:
    """加载历史分析记录列表，按时间倒序排列（最新的在前）。

    Returns:
        历史记录列表，每条包含 id、timestamp、session、results 字段。
    """
    _ensure_data_dir()
    if not HISTORY_FILE.exists():
        return []
    try:
        with HISTORY_FILE.open("r", encoding="utf-8") as handle:
            data = json.load(handle)
    except (json.JSONDecodeError, OSError):
        return []
    if not isinstance(data, list):
        return []
    # 按时间倒序
    data.sort(key=lambda x: x.get("timestamp", ""), reverse=True)
    return data


def save_history_entry(results: list[dict[str, Any]], session: str) -> str:
    """将一次分析结果保存为一条历史记录并写入文件。

    Args:
        results: 本次分析的结果列表，每项包含 title、action、reasons 等。
        session: 分析类型（"morning" / "close" / "current"）。

    Returns:
        新生成的历史记录 ID（12 位十六进制）。
    """
    _ensure_data_dir()
    entry: dict[str, Any] = {
        "id": uuid.uuid4().hex[:12],
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "session": session,
        "results": results,
    }
    history = load_history()
    history.insert(0, entry)
    # 限制最多保留 MAX_ENTRIES 条
    history = history[:MAX_ENTRIES]
    with HISTORY_FILE.open("w", encoding="utf-8") as handle:
        json.dump(history, handle, ensure_ascii=False, indent=2)
    return entry["id"]


def paginate_history(
    page: int = 1,
    page_size: int = 100,
) -> dict[str, Any]:
    """分页查询历史记录。

    Args:
        page: 页码（从 1 开始）。
        page_size: 每页记录数（1-200，默认 100）。

    Returns:
        包含 items（当前页记录）、total（总条数）、page（当前页码）、
        total_pages（总页数）的字典。
    """
    history = load_history()
    total = len(history)
    total_pages = max(1, (total + page_size - 1) // page_size)
    start = (page - 1) * page_size
    end = start + page_size
    return {
        "items": history[start:end],
        "total": total,
        "page": page,
        "page_size": page_size,
        "total_pages": total_pages,
    }
