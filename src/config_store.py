"""Load and save application config.yaml."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

from schedule_config import normalize_schedule

PROJECT_ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = PROJECT_ROOT / "config.yaml"


def load_config() -> dict[str, Any]:
    if not CONFIG_PATH.exists():
        raise FileNotFoundError(f"配置文件不存在：{CONFIG_PATH}")
    with CONFIG_PATH.open(encoding="utf-8") as handle:
        config = yaml.safe_load(handle) or {}
    config["schedule"] = normalize_schedule(config.get("schedule"))
    return config


def save_config(config: dict[str, Any]) -> None:
    config = dict(config)
    config["schedule"] = normalize_schedule(config.get("schedule"))
    schedule = config["schedule"]
    config["schedule"] = {"reminders": schedule["reminders"]}
    with CONFIG_PATH.open("w", encoding="utf-8") as handle:
        yaml.dump(config, handle, allow_unicode=True, sort_keys=False, default_flow_style=False)
