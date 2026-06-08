"""Windows desktop notifications and daily decision logs."""

from __future__ import annotations

from datetime import date
from pathlib import Path

from loguru import logger
from winotify import Notification, audio


PROJECT_ROOT = Path(__file__).resolve().parent.parent
LOGS_DIR = PROJECT_ROOT / "logs"


def notify(title: str, message: str, *, log_type: str = "info") -> None:
    """Send a Windows toast and append to the daily log file."""
    body = message.strip()
    logger.info("{} | {}", title, body.replace("\n", " / "))

    try:
        toast = Notification(
            app_id="GoldInvestmentAssistant",
            title=title,
            msg=body[:500],
            duration="long",
        )
        toast.set_audio(audio.Default, loop=False)
        toast.show()
    except Exception as exc:  # noqa: BLE001
        logger.error("Toast notification failed: {}", exc)

    _append_daily_log(title, body, log_type)


def _append_daily_log(title: str, body: str, log_type: str) -> None:
    LOGS_DIR.mkdir(parents=True, exist_ok=True)
    log_path = LOGS_DIR / f"{date.today().isoformat()}.md"
    with log_path.open("a", encoding="utf-8") as handle:
        handle.write(f"\n## [{log_type}] {title}\n\n")
        handle.write(body)
        handle.write("\n")


def notify_error(message: str) -> None:
    notify("数据获取失败", message, log_type="error")
