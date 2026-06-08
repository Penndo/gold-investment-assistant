"""Schedule reminder configuration helpers."""

from __future__ import annotations

from datetime import time
from typing import Any

from calendar_util import parse_hhmm

DEFAULT_REMINDERS: list[dict[str, str]] = [
    {"time": "09:25", "session": "morning"},
    {"time": "14:55", "session": "close"},
]

VALID_SESSIONS = ("morning", "close", "current")

SESSION_LABELS: dict[str, str] = {
    "morning": "盘前",
    "close": "收盘",
    "current": "当前时间",
}


def normalize_schedule(schedule: dict[str, Any] | None) -> dict[str, Any]:
    if not schedule:
        return {"reminders": [item.copy() for item in DEFAULT_REMINDERS]}

    if schedule.get("reminders"):
        reminders: list[dict[str, str]] = []
        for item in schedule["reminders"]:
            session = str(item.get("session", "morning"))
            if session not in VALID_SESSIONS:
                session = "morning"
            reminders.append(
                {
                    "time": str(item.get("time", "09:25")),
                    "session": session,
                }
            )
        if reminders:
            return {"reminders": reminders}

    reminders = []
    if schedule.get("pre_market"):
        reminders.append({"time": str(schedule["pre_market"]), "session": "morning"})
    if schedule.get("pre_close"):
        reminders.append({"time": str(schedule["pre_close"]), "session": "close"})
    if reminders:
        return {"reminders": reminders}

    return {"reminders": [item.copy() for item in DEFAULT_REMINDERS]}


def parse_reminder_entries(config: dict[str, Any]) -> list[dict[str, Any]]:
    schedule = normalize_schedule(config.get("schedule"))
    entries: list[dict[str, Any]] = []
    for index, item in enumerate(schedule["reminders"]):
        when = parse_hhmm(item["time"])
        session = item["session"]
        entries.append(
            {
                "index": index,
                "time": when,
                "time_str": item["time"],
                "session": session,
                "key": f"{session}@{item['time']}",
                "label": f"{SESSION_LABELS.get(session, session)} {item['time']}",
            }
        )
    return entries


def format_reminder_summary(config: dict[str, Any]) -> str:
    entries = parse_reminder_entries(config)
    if not entries:
        return "未配置提醒"
    return "、".join(entry["label"] for entry in entries)
