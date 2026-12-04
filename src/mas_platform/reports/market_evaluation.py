"""Deterministic evaluation for the market-data baseline.

The checks measure schema and provenance coverage. They do not claim that a
public snapshot is equivalent to a licensed real-time feed.
"""
from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from .market_feed import MarketFeed
from .market_intelligence import MarketQuote
from .market_data import IndustryMetric, PeerMetric, SpotQuote


EvaluationStatus = Literal["pass", "warn", "fail"]


class EvaluationCheck(BaseModel):
    """One reproducible baseline metric."""

    name: str
    status: EvaluationStatus
    value: float = Field(ge=0.0)
    target: float = Field(ge=0.0)
    unit: str
    evidence: str
    limitation: str = ""


class BaselineEvaluation(BaseModel):
    """Evaluation result that can be rendered into an interim-report table."""

    generated_at: datetime
    as_of: datetime
    total_records: int = Field(ge=0)
    checks: list[EvaluationCheck]
    summary: str


def _ratio_status(value: float, *, warn_below: float = 0.95) -> EvaluationStatus:
    if value >= 1.0:
        return "pass"
    if value >= warn_below:
        return "warn"
    return "fail"


def _coverage_check(
    name: str,
    numerator: int,
    denominator: int,
    evidence: str,
    limitation: str = "",
) -> EvaluationCheck:
    value = numerator / denominator if denominator else 0.0
    status = _ratio_status(value) if denominator else "fail"
    return EvaluationCheck(
        name=name,
        status=status,
        value=value,
        target=1.0,
        unit="比例",
        evidence=f"{numerator}/{denominator}；{evidence}",
        limitation=limitation,
    )


def _quote_records(feed: MarketFeed) -> list[MarketQuote | SpotQuote]:
    return [*feed.quotes, *feed.spot_quotes]


def _source_records(feed: MarketFeed) -> list[IndustryMetric | PeerMetric]:
    return [*feed.operating_metrics, *feed.inventory_metrics, *feed.peer_metrics]


def evaluate_market_feed(
    feed: MarketFeed,
    *,
    generated_at: datetime | None = None,
) -> BaselineEvaluation:
    """Evaluate one normalized feed without external calls or LLM inference."""
    generated = generated_at or feed.loaded_at
    quotes = _quote_records(feed)
    industry = _source_records(feed)
    total_records = len(quotes) + len(industry)

    checks: list[EvaluationCheck] = []
    checks.append(EvaluationCheck(
        name="行情记录解析成功率",
        status="pass" if quotes else "fail",
        value=1.0 if quotes else 0.0,
        target=1.0,
        unit="比例",
        evidence=f"{len(quotes)}/{len(quotes)} 条行情记录通过统一 Pydantic 模型。" if quotes else "0 条行情记录。",
        limitation="模型验证通过只代表字段结构有效，不代表数据源实时或商业授权。",
    ))
    checks.append(_coverage_check(
        "行情来源链接完整率",
        sum(bool(item.source_url) for item in quotes),
        len(quotes),
        "每条现货/期货行情都应能回溯到来源页面或接口。",
    ))
    checks.append(_coverage_check(
        "行情单位完整率",
        sum(bool(item.unit) for item in quotes),
        len(quotes),
        "价格单位来自统一行情模型。",
    ))
    checks.append(_coverage_check(
        "行情时间完整率",
        sum(bool(getattr(item, "as_of", None) or getattr(item, "updated_at", None)) for item in quotes),
        len(quotes),
        "现货使用 as_of，期货使用 updated_at。",
    ))

    futures = [item for item in feed.quotes if item.market_type == "期货"]
    spot = [item for item in feed.quotes if item.market_type == "现货"]
    labeled = len(futures) + len(spot) + len(feed.spot_quotes)
    checks.append(_coverage_check(
        "现货/期货标注率",
        labeled,
        len(quotes),
        f"期货 {len(futures)} 条、现货 {len(spot) + len(feed.spot_quotes)} 条。",
        "MarketFeed 保留两类记录；现货快照在 SpotQuote 中通过 quote_type 区分报价口径。",
    ))
    checks.append(_coverage_check(
        "产业链来源链接完整率",
        sum(bool(item.source_url) for item in industry),
        len(industry),
        "开工率、库存变化和同行披露均应记录来源。",
    ))
    checks.append(_coverage_check(
        "产业链质量标注率",
        sum(
            item.quality.source_level != "unknown"
            and item.quality.authorization != "unknown"
            and item.quality.freshness != "unknown"
            for item in industry
        ),
        len(industry),
        "产业链记录应带来源等级、授权状态和新鲜度。",
    ))

    has_demo = any(
        marker in (
            f"{getattr(item, 'source', '')} "
            f"{getattr(item, 'source_name', '')}"
        ).lower()
        for item in quotes
        for marker in ("演示", "demo", "示例", "synthetic")
    )
    checks.append(EvaluationCheck(
        name="真实数据与模拟数据边界",
        status="fail" if has_demo else ("pass" if total_records else "warn"),
        value=0.0 if has_demo else 1.0,
        target=1.0,
        unit="通过/未通过",
        evidence="未发现演示、示例或 synthetic 来源标记。" if not has_demo else "发现模拟来源标记。",
        limitation="公开快照仍属于公开数据，不应表述为实时授权行情。",
    ))

    operating = feed.operating_metrics
    checks.append(_coverage_check(
        "开工率字段完整率",
        sum(bool(item.metric and item.unit and item.period and item.source_name) for item in operating),
        len(operating),
        "开工率至少保留指标、单位、周期和来源。",
    ))

    checks.append(EvaluationCheck(
        name="绝对库存量覆盖率",
        status="warn",
        value=0.0,
        target=1.0,
        unit="比例",
        evidence=f"当前有 {len(feed.inventory_metrics)} 条库存变化指标，但没有 InventoryPoint 绝对库存吨数记录。",
        limitation="公开来源目前只提供库存变化或相对指标；缺少统一统计日期、仓库/样本范围和绝对库存量。",
    ))

    failed = sum(check.status == "fail" for check in checks)
    warned = sum(check.status == "warn" for check in checks)
    summary = (
        f"共评估 {total_records} 条统一记录：{len(checks)} 项检查，"
        f"{failed} 项失败、{warned} 项需关注。结果用于验证数据层边界，不等同于投资或采购建议。"
    )
    return BaselineEvaluation(
        generated_at=generated,
        as_of=feed.as_of,
        total_records=total_records,
        checks=checks,
        summary=summary,
    )


def _percent(value: float) -> str:
    return f"{value:.1%}" if 0.0 <= value <= 1.0 else f"{value:.2f}"


def render_baseline_evaluation(result: BaselineEvaluation) -> str:
    """Render a stable Markdown report for review and interim-report evidence."""
    rows = [
        f"| {check.name} | {check.status} | {_percent(check.value)} | {_percent(check.target)} | {check.evidence} | {check.limitation or '—'} |"
        for check in result.checks
    ]
    return "\n".join([
        "# 市场数据 Baseline 评估",
        "",
        f"> 评估时间：{result.generated_at:%Y-%m-%d %H:%M:%S %z}；数据时点：{result.as_of:%Y-%m-%d %H:%M:%S %z}",
        f"> 统一记录数：{result.total_records}；{result.summary}",
        "",
        "## 评估表",
        "",
        "| 指标 | 状态 | 当前值 | 目标值 | 证据 | 限制 |\n| --- | --- | ---: | ---: | --- | ---",
        *rows,
        "",
        "## 指标解释",
        "",
        "- `pass` 表示当前结构化数据满足该项完整性目标；`warn` 表示可以展示但存在明确边界；`fail` 表示不应把当前结果当作完整能力。",
        "- 本评估只检查解析、字段、来源和质量标注，不评价价格预测准确率，也不把公开快照与授权实时行情混为一谈。",
        "- 绝对库存量目前明确为缺失项，后续接入统一库存源后应改为 InventoryPoint，并重新运行同一套评估。",
        "",
    ])
