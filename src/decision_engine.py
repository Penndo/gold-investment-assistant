"""Rule-based decision engine for Zhongjin Gold holdings."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import pandas as pd

from market_data import MarketSnapshot, Quote


@dataclass
class Decision:
    title: str
    action: str
    reasons: list[str]
    alert_type: str | None = None

    def format_message(self) -> str:
        lines = [
            f"建议：{self.action}",
            "",
            "理由：",
        ]
        for idx, reason in enumerate(self.reasons, start=1):
            lines.append(f"{idx}. {reason}")
        return "\n".join(lines)


def _loss_pct(price: float, cost: float) -> float:
    if cost <= 0:
        return 0.0
    return (price - cost) / cost * 100


def _index_below(index_price: float, levels: list[float]) -> float | None:
    for level in sorted(levels, reverse=True):
        if index_price < level:
            return level
    return None


def _format_position(stock: Quote, shares: int, cost: float) -> str:
    loss = _loss_pct(stock.price, cost)
    return (
        f"现价：{stock.price:.2f}元 | 成本：{cost:.2f}元 | "
        f"持仓：{shares}股 | 浮亏：{loss:.1f}%"
    )


def _two_day_down_with_volume(daily_df: pd.DataFrame | None) -> bool:
    if daily_df is None or len(daily_df) < 2:
        return False
    tail = daily_df.tail(2)
    closes = tail["收盘"].astype(float).tolist()
    volumes = tail["成交量"].astype(float).tolist()
    if len(closes) < 2 or len(volumes) < 2:
        return False
    return closes[1] < closes[0] and volumes[1] > volumes[0]


def morning_decision(
    snapshot: MarketSnapshot,
    config: dict[str, Any],
    daily_df: pd.DataFrame | None = None,
) -> Decision:
    holdings = config["holdings"]
    thresholds = config["thresholds"]
    stock = snapshot.stock
    index = snapshot.index
    cost = float(holdings["cost_price"])
    shares = int(holdings["shares"])
    support = [float(x) for x in thresholds["support"]]
    resistance = [float(x) for x in thresholds["resistance"]]
    index_support = [float(x) for x in thresholds["index_support"]]
    volume_ratio_threshold = float(thresholds["volume_ratio_threshold"])
    gold_threshold = float(config.get("gold", {}).get("international_threshold_usd", 4200))

    reasons: list[str] = []
    action = "持有观望，不加仓"

    broken_index = _index_below(index.price, index_support)
    if stock.price < support[0] and broken_index is not None:
        action = "不操作，等待市场企稳"
        reasons.append(f"中金黄金低于{support[0]}元，且沪指跌破{broken_index}点，存在系统性风险")
    elif support[0] <= stock.price < resistance[0]:
        action = "持有观望，不加仓"
        reasons.append(f"股价处于{support[0]}–{resistance[0]}元震荡区，短期趋势偏弱")
    elif stock.price >= resistance[0] and stock.volume_ratio >= volume_ratio_threshold:
        action = "可考虑减仓50–100股（反弹减亏）"
        reasons.append(
            f"股价突破{resistance[0]}元且量比{stock.volume_ratio:.2f}，"
            "存在技术性反弹，可适度降低持仓压力"
        )
    elif index_support[1] <= index.price <= index_support[0]:
        gold_ok = (
            snapshot.gold_spot_usd is not None and snapshot.gold_spot_usd >= gold_threshold
        ) or (
            snapshot.gold_futures_price is not None
            and snapshot.gold_futures_price >= gold_threshold
        )
        if gold_ok:
            action = "可考虑补仓50股（首批试探）"
            gold_ref = (
                f"国际金价{snapshot.gold_spot_usd:.0f}美元"
                if snapshot.gold_spot_usd is not None
                else f"沪金主力{snapshot.gold_futures_price:.0f}元"
            )
            reasons.append(
                f"沪指在{index_support[1]}–{index_support[0]}点企稳，"
                f"{gold_ref}附近，具备试探性补仓条件"
            )

    if stock.price < support[1] and _two_day_down_with_volume(daily_df):
        action = "提醒评估止损，暂不自动操作"
        reasons.append(f"股价低于{support[1]}元且连续两日放量下跌，需重新评估仓位风险")

    reasons.append(_format_position(stock, shares, cost))
    reasons.append(
        f"沪指：{index.price:.2f}点（关注{'/'.join(str(int(x)) for x in index_support)}）"
    )
    if snapshot.gold_spot_usd is not None:
        reasons.append(f"国际金价：{snapshot.gold_spot_usd:.2f}美元/盎司")
    if snapshot.gold_futures_price is not None:
        reasons.append(
            f"沪金主力：{snapshot.gold_futures_price:.2f}元"
            + (
                f"（{snapshot.gold_futures_change_pct:+.2f}%）"
                if snapshot.gold_futures_change_pct is not None
                else ""
            )
        )
    reasons.append("提示：黄金股常见「高PE买入、低PE卖出」周期逻辑，勿仅凭低PE判断底部")

    title = f"【盘前】{holdings['name']} 今日策略"
    return Decision(title=title, action=action, reasons=reasons, alert_type="morning")


def close_decision(snapshot: MarketSnapshot, config: dict[str, Any]) -> Decision:
    holdings = config["holdings"]
    thresholds = config["thresholds"]
    stock = snapshot.stock
    index = snapshot.index
    cost = float(holdings["cost_price"])
    shares = int(holdings["shares"])
    support = [float(x) for x in thresholds["support"]]
    resistance = [float(x) for x in thresholds["resistance"]]

    reasons: list[str] = []
    day_move = stock.change_pct

    if stock.price < support[0]:
        action = "操作：收盘前保持观望，明日若低于20.5元可考虑减100股"
        reasons.append("收盘价位于关键支撑下方，短期动能偏弱")
    elif stock.price >= resistance[0]:
        action = "操作：持有，明日关注22.5–24.0元压力区"
        reasons.append("收盘站上压力位，可观察明日能否延续反弹")
    elif day_move <= -2:
        action = "不操作：继续持有，等待企稳信号"
        reasons.append(f"当日跌幅{day_move:.2f}%，但尚未触发止损规则")
    elif day_move >= 2:
        action = "不操作：持有，反弹中勿追涨加仓"
        reasons.append(f"当日涨幅{day_move:.2f}%，暂不加仓")
    else:
        action = "不操作：继续持有，明日再评估"
        reasons.append("当日波动有限，暂无明确交易信号")

    reasons.append(_format_position(stock, shares, cost))
    reasons.append(f"沪指收盘参考：{index.price:.2f}点，日内{index.change_pct:+.2f}%")
    reasons.append(
        f"明日关键位：支撑{'/'.join(f'{x:.1f}' for x in support)}元，"
        f"压力{'/'.join(f'{x:.1f}' for x in resistance)}元"
    )

    title = f"【收盘】{holdings['name']} 操作决策"
    return Decision(title=title, action=action, reasons=reasons, alert_type="close")


def intraday_alerts(
    snapshot: MarketSnapshot,
    config: dict[str, Any],
    price_history: list[tuple[float, float]],
    index_history: list[tuple[float, float]],
) -> list[Decision]:
    thresholds = config["thresholds"]
    holdings = config["holdings"]
    stock = snapshot.stock
    index = snapshot.index
    support = [float(x) for x in thresholds["support"]]
    resistance = [float(x) for x in thresholds["resistance"]]
    move_pct = float(thresholds["intraday_move_pct"])
    index_move_pct = float(thresholds["index_move_pct"])
    lookback = float(thresholds["lookback_minutes"])

    alerts: list[Decision] = []

    for level in support:
        if stock.price < level:
            alerts.append(
                Decision(
                    title=f"【盘中】{holdings['name']} 跌破支撑",
                    action=f"关注{level:.1f}元支撑失守，暂不补仓，等待企稳",
                    reasons=[
                        f"现价{stock.price:.2f}元已跌破{level:.1f}元",
                        "若持有心态不稳，可先观望，勿恐慌杀跌",
                    ],
                    alert_type=f"support_break_{level}",
                )
            )
            break

    for level in resistance:
        if stock.price > level:
            alerts.append(
                Decision(
                    title=f"【盘中】{holdings['name']} 突破压力",
                    action=f"突破{level:.1f}元，可考虑减50–100股降低仓位",
                    reasons=[
                        f"现价{stock.price:.2f}元突破{level:.1f}元压力位",
                        "反弹中可分批减亏，不必一次清仓",
                    ],
                    alert_type=f"resistance_break_{level}",
                )
            )
            break

    if len(price_history) >= 2:
        oldest_ts, oldest_price = price_history[0]
        latest_ts, latest_price = price_history[-1]
        if latest_ts - oldest_ts >= lookback * 60 and oldest_price > 0:
            change = (latest_price - oldest_price) / oldest_price * 100
            if abs(change) >= move_pct:
                direction = "急涨" if change > 0 else "急跌"
                alerts.append(
                    Decision(
                        title=f"【盘中】{holdings['name']} {direction}提醒",
                        action="不追涨杀跌，按盘前策略执行",
                        reasons=[
                            f"近{int(lookback)}分钟股价变动{change:+.2f}%",
                            f"现价{latest_price:.2f}元，请结合关键位判断",
                        ],
                        alert_type=f"fast_move_{direction}",
                    )
                )

    if len(index_history) >= 2:
        oldest_ts, oldest_index = index_history[0]
        latest_ts, latest_index = index_history[-1]
        if latest_ts - oldest_ts >= lookback * 60 and oldest_index > 0:
            index_change = (latest_index - oldest_index) / oldest_index * 100
            if index_change <= -index_move_pct:
                alerts.append(
                    Decision(
                        title="【盘中】系统性风险提醒",
                        action="不操作，等待大盘企稳",
                        reasons=[
                            f"近{int(lookback)}分钟沪指下跌{index_change:.2f}%",
                            f"沪指现价{latest_index:.2f}点，黄金股可能联动走弱",
                        ],
                        alert_type="index_risk",
                    )
                )

    return alerts
