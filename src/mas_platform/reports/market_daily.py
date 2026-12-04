"""Deterministic market daily report baseline.

The baseline deliberately reports verified facts and data quality. It does not
turn a price movement into a causal explanation or a purchase instruction.
That boundary gives the later Decision Agent a stable comparison point.
"""
from __future__ import annotations

from datetime import datetime
from typing import Iterable

from .market_data import IndustryMetric, PeerMetric, SpotQuote
from .market_feed import MarketFeed
from .market_intelligence import MarketQuote


def _percent(value: float | None) -> str:
    return "—" if value is None else f"{value:+.2f}%"


def _number(value: float | None) -> str:
    return "—" if value is None else f"{value:,.2f}".rstrip("0").rstrip(".")


def _quote_rows(quotes: Iterable[MarketQuote]) -> list[list[str]]:
    return [[
        quote.name,
        "现货" if quote.market_type == "现货" else "期货",
        f"{_number(quote.price)} {quote.unit}",
        "—" if quote.market_type == "现货" and quote.price_kind == "周均价" else _percent(quote.day_change),
        "—" if quote.market_type == "现货" and quote.price_kind == "周均价" else _percent(quote.week_change),
        quote.data_status,
        quote.source,
    ] for quote in quotes]


def _spot_to_quote(spot: SpotQuote) -> MarketQuote:
    return MarketQuote(
        symbol=spot.symbol,
        name=spot.name,
        specification=spot.specification or "公开现货行情",
        price=spot.price,
        unit=spot.unit,
        day_change=spot.day_change or 0.0,
        week_change=spot.week_change or 0.0,
        month_change=spot.month_change or 0.0,
        year_change=spot.year_change,
        trend=spot.trend or [spot.price, spot.price],
        trend_dates=spot.trend_dates,
        signal=spot.note,
        source=spot.source_name,
        source_url=spot.source_url,
        updated_at=spot.as_of,
        category="稀土磁材",
        market_type="现货",
        price_kind=spot.quote_type,
        calculation_note=spot.note,
        data_status="快照" if spot.quality.freshness == "stale" else "延迟",
    )


def _table(headers: list[str], rows: list[list[str]]) -> list[str]:
    lines = ["| " + " | ".join(headers) + " |", "| " + " | ".join("---" for _ in headers) + " |"]
    lines.extend("| " + " | ".join(row) + " |" for row in rows)
    return lines


def generate_market_daily_report(feed: MarketFeed, *, generated_at: datetime | None = None) -> str:
    """Generate a reproducible Markdown report from one normalized feed."""
    generated = generated_at or feed.loaded_at
    quotes = list(feed.quotes) + [_spot_to_quote(item) for item in feed.spot_quotes]
    if not quotes:
        raise ValueError("当前没有可验证行情，不能生成市场日报。")
    strongest = max(quotes, key=lambda item: item.day_change)
    weakest = min(quotes, key=lambda item: item.day_change)
    quote_rows = _quote_rows(quotes)
    operating_rows = [[
        item.metric, _number(item.value), item.unit, _percent(item.change),
        _percent(item.year_change), item.period, item.source_name,
    ] for item in feed.operating_metrics]
    inventory_rows = [[
        item.metric, _number(item.value), item.unit, item.period,
        item.source_name, "; ".join(item.quality.anomalies) or "无",
    ] for item in feed.inventory_metrics]
    peer_rows = [[
        item.company, _number(item.capacity), _number(item.output),
        _number(item.utilization), item.region or "—", item.period,
        item.source_name,
    ] for item in feed.peer_metrics]

    lines = [
        f"# 金属材料市场日报 — {feed.as_of:%Y-%m-%d}",
        "",
        f"> 生成时间：{generated:%Y-%m-%d %H:%M:%S %z}；行情数据时点：{feed.as_of:%Y-%m-%d %H:%M:%S %z}",
        f"> 数据源：{feed.source_name or '暂无'}；数据状态：{feed.freshness_label}",
        "> 报告定位：规则型 baseline，只报告结构化事实、变化和数据质量，不把相关性写成因果，也不直接替代采购审批。",
        "",
        "## 一、市场摘要",
        "",
        f"- 今日领涨：{strongest.name}，{_number(strongest.price)} {strongest.unit}，日变化 {_percent(strongest.day_change)}。",
        f"- 今日领跌：{weakest.name}，{_number(weakest.price)} {weakest.unit}，日变化 {_percent(weakest.day_change)}。",
        f"- 当前覆盖：{len(quotes)} 个品种；现货和期货按不同报价口径分别保留。",
        "- 采购动作：本 baseline 不生成买入、锁价或等待建议，后续由 Decision Agent 在加入企业约束后生成。",
        "",
        "## 二、行情事实",
        "",
    ]
    lines.extend(_table(["品种", "市场", "价格", "日变化", "周变化", "状态", "来源"], quote_rows))
    lines.extend(["", "## 三、产业链指标", ""])
    if operating_rows:
        lines.extend(["### 开工率", ""])
        lines.extend(_table(["指标", "数值", "单位", "环比", "同比", "周期", "来源"], operating_rows))
    else:
        lines.append("- 开工率：暂无可验证数据。")
    lines.append("")
    if inventory_rows:
        lines.extend(["### 库存变化指标", ""])
        lines.extend(_table(["指标", "数值", "单位", "周期", "来源", "质量说明"], inventory_rows))
    else:
        lines.append("- 库存：暂无可验证数据。")
    lines.append("")
    if peer_rows:
        lines.extend(["### 同行公开披露", ""])
        lines.extend(_table(["企业", "产能", "产量", "开工率", "区域", "报告期", "来源"], peer_rows))
    else:
        lines.append("- 同行数据：暂无可验证数据。")
    lines.extend(["", "## 四、数据质量与限制", ""])
    if feed.message:
        lines.append(f"- 数据源状态：{feed.message}")
    for spot in feed.spot_quotes:
        quality = spot.quality
        lines.append(
            f"- {spot.name}：来源等级={quality.source_level}，授权={quality.authorization}，"
            f"新鲜度={quality.freshness}，口径={spot.quote_type}。"
        )
    for item in feed.inventory_metrics + feed.operating_metrics:
        if item.quality.anomalies:
            lines.append(f"- {item.metric}：" + "；".join(item.quality.anomalies))
    lines.extend([
        "- 当前报告没有使用无法追溯的模拟价格；缺失字段保持缺失。",
        "- 公开行业数据可能是调研样本、预测值或同比指标，不能直接解释为全行业绝对量。",
        "",
        "## 五、后续决策 Agent 输入",
        "",
        "- 需要补充：企业库存、日均消耗、采购周期、预算、供应商和可接受价格区间。",
        "- 决策 Agent 将基于本报告的结构化事实生成采购、分批采购、等待或套保候选方案。",
        "- Reviewer 需要检查来源、计算、约束满足和事实与推断的边界。",
        "",
    ])
    return "\n".join(lines)
