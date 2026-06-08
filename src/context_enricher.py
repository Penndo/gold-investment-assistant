"""Enrich market context with industry, fundamentals, and news."""

from __future__ import annotations

import os
from typing import Any

import akshare as ak
import pandas as pd
from loguru import logger


def _clear_proxy() -> None:
    for key in list(os.environ):
        if "proxy" in key.lower():
            os.environ.pop(key, None)
    os.environ["NO_PROXY"] = "*"


def _pick_column(df: pd.DataFrame, *names: str) -> str | None:
    for name in names:
        if name in df.columns:
            return name
    return None


def _fetch_cn_financials(symbol: str) -> dict[str, Any]:
    _clear_proxy()
    code = str(symbol).replace("sh", "").replace("sz", "")
    result: dict[str, Any] = {"industry": None, "metrics": {}, "report_date": None}
    try:
        df = ak.stock_yjbb_em(date="20260331")
        code_col = _pick_column(df, "股票代码")
        if not code_col:
            return result
        rows = df[df[code_col].astype(str).str.contains(code, na=False)]
        if rows.empty:
            for alt_date in ("20251231", "20250930", "20250630"):
                df = ak.stock_yjbb_em(date=alt_date)
                rows = df[df[code_col].astype(str).str.contains(code, na=False)]
                if not rows.empty:
                    break
        if rows.empty:
            return result
        row = rows.iloc[0]
        industry_col = _pick_column(df, "所处行业", "所属行业", "行业")
        if industry_col:
            result["industry"] = str(row.get(industry_col, ""))

        mapping = {
            "每股收益": ("eps", "每股收益"),
            "营业总收入-同比增长": ("revenue_yoy", "营业总收入-同比增长"),
            "净利润-同比增长": ("profit_yoy", "净利润-同比增长"),
            "净资产收益率": ("roe", "净资产收益率"),
            "销售毛利率": ("gross_margin", "销售毛利率"),
            "每股净资产": ("bps", "每股净资产"),
        }
        for key, (_, col_name) in mapping.items():
            col = _pick_column(df, col_name, key)
            if col and pd.notna(row.get(col)):
                result["metrics"][key] = row.get(col)

        date_col = _pick_column(df, "最新公告日期", "公告日期")
        if date_col:
            result["report_date"] = str(row.get(date_col, ""))
    except Exception as exc:  # noqa: BLE001
        logger.warning("Financial data fetch failed for {}: {}", symbol, exc)
    return result


def _fetch_cn_news(symbol: str, limit: int = 6) -> list[dict[str, str]]:
    _clear_proxy()
    code = str(symbol).replace("sh", "").replace("sz", "")
    items: list[dict[str, str]] = []
    try:
        df = ak.stock_news_em(symbol=code)
        if df.empty:
            return items
        title_col = _pick_column(df, "新闻标题") or df.columns[1]
        content_col = _pick_column(df, "新闻内容") or df.columns[2]
        time_col = _pick_column(df, "发布时间") or df.columns[3]
        for _, row in df.head(limit).iterrows():
            items.append(
                {
                    "title": str(row.get(title_col, ""))[:120],
                    "summary": str(row.get(content_col, ""))[:200],
                    "time": str(row.get(time_col, "")),
                }
            )
    except Exception as exc:  # noqa: BLE001
        logger.warning("News fetch failed for {}: {}", symbol, exc)
    return items


def _infer_industry_themes(industry: str | None, news: list[dict[str, str]]) -> list[str]:
    themes: list[str] = []
    seen: set[str] = set()
    if industry:
        themes.append(f"所属行业：{industry}")
    keywords = ("黄金", "金价", "矿产", "并购", "投产", "美联储", "降息", "地缘", "央行", "增持", "有色金属")
    for item in news:
        text = f"{item.get('title', '')} {item.get('summary', '')}"
        for kw in keywords:
            if kw in text and kw not in seen:
                seen.add(kw)
                themes.append(f"热点关联：{kw}")
    return themes[:8]


def enrich_item(item: dict[str, Any]) -> dict[str, Any]:
    """Return enrichment block for AI context."""
    market_id = item.get("market_id", "")
    kind = item.get("kind", "stock")
    symbol = item.get("symbol", "")

    enrichment: dict[str, Any] = {
        "industry": None,
        "financials": {},
        "news": [],
        "themes": [],
        "note": None,
    }

    if kind == "index":
        enrichment["note"] = (
            "指数标的：请结合宏观政策、资金面、板块轮动与国际市场情绪进行综合分析。"
        )
        macro_news = _fetch_cn_news("600489", limit=3) if market_id.startswith("cn") else []
        enrichment["news"] = macro_news
        enrichment["themes"] = _infer_industry_themes("大盘指数", macro_news)
        return enrichment

    if market_id == "cn_a":
        fin = _fetch_cn_financials(symbol)
        enrichment["industry"] = fin.get("industry")
        enrichment["financials"] = fin.get("metrics", {})
        enrichment["report_date"] = fin.get("report_date")
        news = _fetch_cn_news(symbol)
        enrichment["news"] = news
        enrichment["themes"] = _infer_industry_themes(enrichment["industry"], news)
        return enrichment

    enrichment["note"] = (
        "非 A 股标的：基本面与行业数据有限，请结合行情、参考大盘及国际市场热点分析。"
    )
    return enrichment


def format_enrichment_for_prompt(enrichment: dict[str, Any]) -> str:
    lines: list[str] = ["【综合分析参考】"]

    if enrichment.get("industry"):
        lines.append(f"所属行业：{enrichment['industry']}")

    financials = enrichment.get("financials") or {}
    if financials:
        lines.append("【公司效益/财务摘要】")
        for label, value in financials.items():
            lines.append(f"- {label}：{value}")
        if enrichment.get("report_date"):
            lines.append(f"- 财报日期：{enrichment['report_date']}")

    themes = enrichment.get("themes") or []
    if themes:
        lines.append("【行业与热点主题】")
        for theme in themes:
            lines.append(f"- {theme}")

    news = enrichment.get("news") or []
    if news:
        lines.append("【近期关联新闻】")
        for idx, item in enumerate(news[:5], start=1):
            title = item.get("title", "")
            summary = item.get("summary", "")
            time_str = item.get("time", "")
            lines.append(f"{idx}. [{time_str}] {title}")
            if summary:
                lines.append(f"   {summary[:150]}")

    if enrichment.get("note"):
        lines.append(f"【说明】{enrichment['note']}")

    if len(lines) == 1:
        lines.append("暂无额外基本面与新闻数据，请基于行情分析。")
    return "\n".join(lines)
