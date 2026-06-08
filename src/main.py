"""Gold investment reminder daemon for Zhongjin Gold (600489)."""

from __future__ import annotations

import argparse
import sys
import threading
import time
from datetime import date, datetime
from pathlib import Path

import yaml
from loguru import logger

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SRC_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SRC_DIR))

from ai_decision_engine import ai_advice_for_item, make_decision  # noqa: E402
from calendar_util import is_reminder_window, is_trading_day  # noqa: E402
from market_data import fetch_item_context, fetch_recent_daily, fetch_snapshot  # noqa: E402
from notifier import notify, notify_error  # noqa: E402
from reference_scope import get_item_reference_scope  # noqa: E402
from schedule_config import format_reminder_summary, parse_reminder_entries  # noqa: E402
from watchlist import load_watchlist  # noqa: E402


def load_config() -> dict:
    config_path = PROJECT_ROOT / "config.yaml"
    with config_path.open(encoding="utf-8") as handle:
        return yaml.safe_load(handle)


def setup_logging() -> None:
    logs_dir = PROJECT_ROOT / "logs"
    logs_dir.mkdir(parents=True, exist_ok=True)
    logger.remove()
    logger.add(sys.stderr, level="INFO")
    logger.add(
        logs_dir / "daemon.log",
        rotation="10 MB",
        retention="30 days",
        encoding="utf-8",
        level="INFO",
    )


class ReminderDaemon:
    def __init__(self, config: dict):
        self.config = config
        self.reminders = parse_reminder_entries(config)
        self.last_triggered: dict[str, date] = {}
        self.retry = config.get("retry", {"max_attempts": 3, "delay_sec": 2})

    def _fetch_snapshot(self):
        holdings = self.config["holdings"]
        benchmark = self.config["benchmark"]
        gold = self.config.get("gold", {})
        return fetch_snapshot(
            stock_symbol=holdings["symbol"],
            stock_name=holdings["name"],
            index_symbol=benchmark["index"],
            index_name=benchmark.get("index_name", "上证指数"),
            gold_futures_symbol=gold.get("futures_symbol", "AU0"),
            max_attempts=int(self.retry.get("max_attempts", 3)),
            delay_sec=float(self.retry.get("delay_sec", 2)),
        )

    def _fetch_daily(self):
        return fetch_recent_daily(
            self.config["holdings"]["symbol"],
            days=5,
            max_attempts=int(self.retry.get("max_attempts", 3)),
            delay_sec=float(self.retry.get("delay_sec", 2)),
        )

    def _run_for_watchlist(self, session: str) -> None:
        items = load_watchlist()
        if not items:
            notify_error("定时提醒：请先添加至少一个标的")
            return
        for item in items:
            name = item.get("display_name", item["symbol"])
            try:
                ctx = fetch_item_context(
                    item,
                    max_attempts=int(self.retry.get("max_attempts", 3)),
                    delay_sec=float(self.retry.get("delay_sec", 2)),
                )
                decision = ai_advice_for_item(
                    ctx,
                    session,
                    self.config,
                    reference_scope=get_item_reference_scope(item),
                )
                notify(decision.title, decision.format_message(), log_type=session)
            except Exception as exc:  # noqa: BLE001
                logger.exception("Scheduled advice failed for {}", name)
                notify_error(f"{name} 定时建议生成失败：{exc}")

    def _run_scheduled(self, session: str) -> None:
        if load_watchlist():
            self._run_for_watchlist(session)
            return

        snapshot = self._fetch_snapshot()
        daily_df = self._fetch_daily()
        if session == "close":
            decision = make_decision("close", snapshot, self.config, daily_df)
        else:
            decision = make_decision("morning", snapshot, self.config, daily_df)
        notify(decision.title, decision.format_message(), log_type=session)

    def run_morning(self) -> None:
        try:
            self._run_scheduled("morning")
        except Exception as exc:  # noqa: BLE001
            logger.exception("Morning decision failed")
            notify_error(f"盘前策略生成失败，请手动查看行情。\n{exc}")

    def run_close(self) -> None:
        try:
            self._run_scheduled("close")
        except Exception as exc:  # noqa: BLE001
            logger.exception("Close decision failed")
            notify_error(f"收盘决策生成失败，请手动查看行情。\n{exc}")

    def tick(self, now: datetime | None = None) -> None:
        current = now or datetime.now()
        today = current.date()

        if not is_trading_day(today):
            return

        for reminder in self.reminders:
            key = reminder["key"]
            if self.last_triggered.get(key) == today:
                continue
            if not is_reminder_window(current, reminder["time"]):
                continue
            logger.info("Triggering scheduled AI reminder: {}", reminder["label"])
            try:
                self._run_scheduled(reminder["session"])
            except Exception as exc:  # noqa: BLE001
                logger.exception("Scheduled reminder failed: {}", reminder["label"])
                notify_error(f"{reminder['label']} 提醒生成失败：{exc}")
            self.last_triggered[key] = today

    def run_forever(self, stop_event: threading.Event | None = None) -> None:
        mode = self.config.get("decision", {}).get("mode", "ai")
        summary = format_reminder_summary(self.config)
        logger.info("Gold investment assistant started (mode={})", mode)
        if stop_event is None:
            notify(
                "投资助手已启动",
                f"将在交易日按配置推送{'AI' if mode == 'ai' else '规则'}决策建议：{summary}",
                log_type="startup",
            )
        while stop_event is None or not stop_event.is_set():
            try:
                self.tick()
            except Exception as exc:  # noqa: BLE001
                logger.exception("Daemon tick failed: {}", exc)
            if stop_event is not None:
                if stop_event.wait(60):
                    break
            else:
                time.sleep(60)
        logger.info("Reminder service stopped")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Zhongjin Gold investment reminder")
    parser.add_argument(
        "--test",
        choices=["morning", "close"],
        help="Run one-shot test for the selected reminder type",
    )
    return parser.parse_args()


def main() -> None:
    setup_logging()
    config = load_config()
    daemon = ReminderDaemon(config)
    args = parse_args()

    if args.test == "morning":
        daemon.run_morning()
        return
    if args.test == "close":
        daemon.run_close()
        return

    daemon.run_forever()


if __name__ == "__main__":
    main()
