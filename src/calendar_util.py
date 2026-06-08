"""A-share trading calendar utilities."""

from __future__ import annotations

from datetime import date, datetime, time
from functools import lru_cache

import akshare as ak


@lru_cache(maxsize=1)
def _trade_dates() -> set[date]:
    df = ak.tool_trade_date_hist_sina()
    return {d.date() if hasattr(d, "date") else d for d in df["trade_date"]}


def is_trading_day(day: date | None = None) -> bool:
    target = day or date.today()
    return target in _trade_dates()


def parse_hhmm(value: str) -> time:
    hour, minute = value.split(":")
    return time(int(hour), int(minute))


def is_trading_session(now: datetime | None = None) -> bool:
    """Return True during A-share continuous trading sessions."""
    current = now or datetime.now()
    if not is_trading_day(current.date()):
        return False
    t = current.time()
    morning = time(9, 30) <= t <= time(11, 30)
    afternoon = time(13, 0) <= t <= time(15, 0)
    return morning or afternoon


def is_reminder_window(now: datetime | None, scheduled: time) -> bool:
    current = now or datetime.now()
    return (
        is_trading_day(current.date())
        and current.time().hour == scheduled.hour
        and current.time().minute == scheduled.minute
    )


def is_pre_market_window(now: datetime | None = None, scheduled: time | None = None) -> bool:
    return is_reminder_window(now, scheduled or time(9, 25))


def is_pre_close_window(now: datetime | None = None, scheduled: time | None = None) -> bool:
    return is_reminder_window(now, scheduled or time(14, 55))
