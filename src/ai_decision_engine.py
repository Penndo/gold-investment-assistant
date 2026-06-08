"""AI-powered decision engine using DeepSeek API."""

from __future__ import annotations

import json
import re
from datetime import datetime
from typing import Any, Literal

import pandas as pd
from loguru import logger
from openai import OpenAI

from context_enricher import format_enrichment_for_prompt
from investment_horizon import format_horizon_for_prompt, format_horizons_short, get_item_horizons
from reference_scope import format_scope_for_prompt
from decision_engine import Decision, close_decision, morning_decision
from market_data import MarketSnapshot, Quote

SessionType = Literal["morning", "close", "current"]


def _loss_pct(price: float, cost: float) -> float:
    if cost <= 0:
        return 0.0
    return (price - cost) / cost * 100


def _format_daily_history(daily_df: pd.DataFrame | None) -> str:
    if daily_df is None or daily_df.empty:
        return "暂无近期日线数据"
    lines = []
    for _, row in daily_df.iterrows():
        date_val = row.get("日期", "")
        close_val = row.get("收盘", "")
        volume_val = row.get("成交量", "")
        lines.append(f"- {date_val}: 收盘 {close_val}, 成交量 {volume_val}")
    return "\n".join(lines)


def _build_market_context(
    snapshot: MarketSnapshot,
    config: dict[str, Any],
    daily_df: pd.DataFrame | None,
    session: SessionType,
) -> str:
    holdings = config["holdings"]
    thresholds = config["thresholds"]
    cost = float(holdings["cost_price"])
    shares = int(holdings["shares"])
    stock = snapshot.stock
    index = snapshot.index
    loss = _loss_pct(stock.price, cost)

    session_label = "盘前（09:25）" if session == "morning" else "收盘前（14:55）"
    gold_lines = []
    if snapshot.gold_spot_usd is not None:
        gold_lines.append(f"国际金价：{snapshot.gold_spot_usd:.2f} 美元/盎司")
    if snapshot.gold_futures_price is not None:
        change = (
            f"（{snapshot.gold_futures_change_pct:+.2f}%）"
            if snapshot.gold_futures_change_pct is not None
            else ""
        )
        gold_lines.append(f"沪金主力：{snapshot.gold_futures_price:.2f} 元{change}")

    return f"""【决策时段】{session_label}
【持仓】{holdings['name']}（{holdings['symbol']}） {shares} 股，成本 {cost:.2f} 元/股
【个股】现价 {stock.price:.2f} 元，涨跌幅 {stock.change_pct:+.2f}%，开盘 {stock.open_price:.2f}，最高 {stock.high:.2f}，最低 {stock.low:.2f}，量比 {stock.volume_ratio:.2f}
【盈亏】浮盈浮亏 {loss:+.1f}%
【大盘】{index.name} {index.price:.2f} 点，涨跌幅 {index.change_pct:+.2f}%
【黄金】{chr(10).join(gold_lines) if gold_lines else "暂无"}
【关键位参考】个股支撑 {thresholds['support']}，压力 {thresholds['resistance']}；沪指支撑 {thresholds['index_support']}
【近5日走势】
{_format_daily_history(daily_df)}
【数据时间】{snapshot.fetched_at}"""


def _system_prompt(
    session: SessionType,
    *,
    is_index: bool = False,
    reference_scope: dict[str, Any] | None = None,
    investment_horizons: list[str] | None = None,
) -> str:
    if session == "morning":
        task = (
            "给出今日交易策略/市场观点。可选方向包括：持有观望、不操作、可考虑减仓、"
            "可考虑补仓（试探性）、观望等待、逢低关注等。必须给出清晰、可执行的建议。"
        )
    elif session == "close":
        task = (
            "给出收盘前操作决策。必须明确二选一：「操作」或「不操作」。"
            "若选择操作，需说明具体动作；若选择不操作，需说明理由与明日关键位。"
        )
    else:
        task = (
            "根据当前时刻盘面与基本面，给出即时操作建议。"
            "结合当下涨跌、日内位置、热点与行业情况，给出可立即参考的判断。"
        )

    role = "指数与大盘分析师" if is_index else "跨市场投资助手"
    extra = (
        "这是指数/大盘分析，从趋势、关键位、市场情绪角度给建议，不涉及具体持仓数量。"
        if is_index
        else "若提供了成本价，需结合浮盈浮亏分析；若无成本价，从趋势和风险管理角度分析。"
    )

    analysis_dims = (
        "综合分析必须结合以下维度（若数据已提供）：\n"
        "1. 所属行业发展趋势与景气度\n"
        "2. 公司效益（营收、利润、ROE 等财务指标）\n"
        "3. 近期关联热点项目/新闻事件对股价的影响\n"
        "4. 技术面（价格、涨跌幅、参考大盘）\n"
        "5. 用户持仓成本与风险管理"
        if not is_index
        else "综合分析必须结合：宏观环境、指数趋势、资金面、国际市场联动与热点事件。"
    )

    scope_block = format_scope_for_prompt(reference_scope)
    scope_section = f"\n{scope_block}\n" if scope_block else ""

    horizon_block = ""
    if investment_horizons:
        horizon_block = f"\n{format_horizon_for_prompt(investment_horizons)}\n"

    return f"""你是一位严谨的 {role}。
你的任务：{task}
{extra}

{analysis_dims}
{scope_section}{horizon_block}
要求：
1. 基于给定行情与基本面数据推理，不要编造未提供的数据
2. reasons 中至少有一条体现行业/基本面/热点分析（若有数据）
3. 语气简洁、结论明确，避免模糊表述
4. 严格按 JSON 格式回复，不要输出其他内容：

{{
  "action": "一句话明确建议",
  "reasons": ["理由1", "理由2", "理由3", "理由4"],
  "risks": ["风险点1", "风险点2"]
}}"""


def _parse_ai_response(content: str, title: str) -> Decision:
    cleaned = content.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
        cleaned = re.sub(r"\s*```$", "", cleaned)

    try:
        data = json.loads(cleaned)
        action = str(data.get("action", "持有观望"))
        reasons = [str(r) for r in data.get("reasons", [])]
        risks = [str(r) for r in data.get("risks", [])]
        if risks:
            reasons.append("风险提示：" + "；".join(risks))
        if not reasons:
            reasons = ["AI 未返回详细理由，请结合盘面自行判断"]
        return Decision(title=title, action=action, reasons=reasons, alert_type="ai")
    except json.JSONDecodeError:
        logger.warning("AI response is not valid JSON, using raw text")
        return Decision(
            title=title,
            action="请查看 AI 分析",
            reasons=[content[:500]],
            alert_type="ai",
        )


def _session_label(session: SessionType) -> str:
    if session == "morning":
        return "盘前（09:25）"
    if session == "close":
        return "收盘前（14:55）"
    return f"当前时间（{datetime.now().strftime('%Y-%m-%d %H:%M')}）"


def _build_item_context(
    ctx: dict[str, Any],
    session: SessionType,
    reference_scope: dict[str, Any] | None = None,
) -> str:
    item = ctx["item"]
    primary: Quote = ctx["primary"]
    benchmark: Quote | None = ctx.get("benchmark")
    session_label = _session_label(session)

    lines = [
        f"【决策时段】{session_label}",
        f"【标的】{item.get('display_name', item['symbol'])}（{item['market_label']} {item['symbol']}）",
        f"【类型】{'指数' if item.get('kind') == 'index' else '股票'}",
        f"【现价】{primary.price:.4f}，涨跌幅 {primary.change_pct:+.2f}%",
        f"【开盘】{primary.open_price:.4f}，最高 {primary.high:.4f}，最低 {primary.low:.4f}",
    ]

    cost = item.get("cost_price")
    if cost is not None and cost > 0:
        loss = _loss_pct(primary.price, float(cost))
        shares = item.get("shares")
        shares_text = f"，持仓 {shares} 股" if shares else ""
        lines.append(f"【成本】{float(cost):.4f}{shares_text}，浮盈浮亏 {loss:+.1f}%")
    else:
        lines.append("【成本】未提供")

    if benchmark:
        lines.append(
            f"【参考大盘】{benchmark.name} {benchmark.price:.4f} 点，涨跌幅 {benchmark.change_pct:+.2f}%"
        )

    if ctx.get("gold_spot_usd") is not None:
        lines.append(f"【国际金价】{ctx['gold_spot_usd']:.2f} 美元/盎司")
    if ctx.get("gold_futures_price") is not None:
        change = ctx.get("gold_futures_change_pct")
        suffix = f"（{change:+.2f}%）" if change is not None else ""
        lines.append(f"【沪金主力】{ctx['gold_futures_price']:.2f} 元{suffix}")

    trend_summary = ctx.get("price_trend_summary")
    if trend_summary:
        lines.append(trend_summary)

    enrichment = ctx.get("enrichment")
    if enrichment:
        lines.append(format_enrichment_for_prompt(enrichment))

    scope_text = format_scope_for_prompt(reference_scope)
    if scope_text:
        lines.append(scope_text)

    lines.append(f"【投资意向】{format_horizons_short(get_item_horizons(item))}")

    lines.append(f"【数据时间】{ctx['fetched_at']}")
    return "\n".join(lines)


def _call_deepseek(
    context: str,
    session: SessionType,
    config: dict[str, Any],
    *,
    is_index: bool = False,
    reference_scope: dict[str, Any] | None = None,
    investment_horizons: list[str] | None = None,
) -> str:
    llm = config.get("llm", {})
    api_key = str(llm.get("api_key", "")).strip()
    if not api_key or api_key == "YOUR_API_KEY_HERE":
        raise ValueError("未配置 DeepSeek API Key，请在 config.yaml 中填写 llm.api_key")

    client = OpenAI(
        api_key=api_key,
        base_url=llm.get("base_url", "https://api.deepseek.com"),
    )
    response = client.chat.completions.create(
        model=llm.get("model", "deepseek-chat"),
        messages=[
            {
                "role": "system",
                "content": _system_prompt(
                    session,
                    is_index=is_index,
                    reference_scope=reference_scope,
                    investment_horizons=investment_horizons,
                ),
            },
            {"role": "user", "content": context},
        ],
        max_tokens=int(llm.get("max_tokens", 800)),
        temperature=float(llm.get("temperature", 0.3)),
        response_format={"type": "json_object"},
    )
    content = response.choices[0].message.content
    if not content:
        raise ValueError("DeepSeek 返回空内容")
    return content


def ai_morning_decision(
    snapshot: MarketSnapshot,
    config: dict[str, Any],
    daily_df: pd.DataFrame | None = None,
) -> Decision:
    holdings = config["holdings"]
    title = f"【盘前·AI】{holdings['name']} 今日策略"
    context = _build_market_context(snapshot, config, daily_df, "morning")
    content = _call_deepseek(context, "morning", config)
    return _parse_ai_response(content, title)


def ai_close_decision(
    snapshot: MarketSnapshot,
    config: dict[str, Any],
    daily_df: pd.DataFrame | None = None,
) -> Decision:
    holdings = config["holdings"]
    title = f"【收盘·AI】{holdings['name']} 操作决策"
    context = _build_market_context(snapshot, config, daily_df, "close")
    content = _call_deepseek(context, "close", config)
    return _parse_ai_response(content, title)


def ai_advice_for_item(
    ctx: dict[str, Any],
    session: SessionType,
    config: dict[str, Any],
    reference_scope: dict[str, Any] | None = None,
) -> Decision:
    item = ctx["item"]
    is_index = item.get("kind") == "index"
    label_map = {"morning": "盘前", "close": "收盘", "current": "当前"}
    session_label = label_map.get(session, "分析")
    title = f"【{session_label}·AI】{item.get('display_name', item['symbol'])}"
    horizons = get_item_horizons(item)
    context = _build_item_context(ctx, session, reference_scope)
    content = _call_deepseek(
        context,
        session,
        config,
        is_index=is_index,
        reference_scope=reference_scope,
        investment_horizons=horizons,
    )
    return _parse_ai_response(content, title)


def make_decision(
    session: SessionType,
    snapshot: MarketSnapshot,
    config: dict[str, Any],
    daily_df: pd.DataFrame | None = None,
) -> Decision:
    """Generate decision via AI, with optional rule-based fallback."""
    llm = config.get("llm", {})
    use_ai = config.get("decision", {}).get("mode", "ai") == "ai"
    fallback = llm.get("fallback_to_rules", True)

    if not use_ai:
        if session == "morning":
            return morning_decision(snapshot, config, daily_df)
        return close_decision(snapshot, config)

    try:
        if session == "morning":
            return ai_morning_decision(snapshot, config, daily_df)
        return ai_close_decision(snapshot, config, daily_df)
    except Exception as exc:  # noqa: BLE001
        logger.error("AI decision failed: {}", exc)
        if not fallback:
            raise
        logger.info("Falling back to rule-based decision engine")
        if session == "morning":
            return morning_decision(snapshot, config, daily_df)
        return close_decision(snapshot, config)
