"""Build stable, source-labelled evidence snapshots from normalized market feeds."""
from __future__ import annotations

import hashlib
import json
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from ..reports.market_feed import MarketFeed


EvidenceKind = Literal[
    "futures_quote", "spot_quote", "benchmark_quote", "industry_metric", "peer_metric",
]


class EvidenceRecord(BaseModel):
    """One normalized observation with provenance and a stable reference ID."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    evidence_id: str
    kind: EvidenceKind
    facts: dict[str, Any]
    source_name: str
    source_url: str = ""
    observed_at: datetime
    fetched_at: datetime | None = None
    quality: dict[str, Any] = Field(default_factory=dict)


class EvidenceBundle(BaseModel):
    """Immutable input snapshot shared by the baseline agent and evaluator."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    snapshot_id: str
    as_of: datetime
    loaded_at: datetime
    mode: str
    records: list[EvidenceRecord]
    data_warnings: list[str] = Field(default_factory=list)
    omitted_records: int = 0

    def to_prompt_json(self) -> str:
        """Serialize the complete retained snapshot without dropping provenance."""
        return self.model_dump_json(indent=2)


def _stable_id(kind: str, source_name: str, source_url: str, observed_at: datetime, facts: dict[str, Any]) -> str:
    stable = {
        "kind": kind,
        "source_name": source_name,
        "source_url": source_url,
        "observed_at": observed_at.isoformat(),
        "facts": facts,
    }
    encoded = json.dumps(stable, sort_keys=True, ensure_ascii=False, default=str, separators=(",", ":"))
    return "E-" + hashlib.sha256(encoded.encode("utf-8")).hexdigest()[:12]


def _record(
    kind: EvidenceKind,
    facts: dict[str, Any],
    source_name: str,
    source_url: str,
    observed_at: datetime,
    fetched_at: datetime | None = None,
    quality: dict[str, Any] | None = None,
) -> EvidenceRecord:
    return EvidenceRecord(
        evidence_id=_stable_id(kind, source_name, source_url, observed_at, facts),
        kind=kind,
        facts=facts,
        source_name=source_name,
        source_url=source_url,
        observed_at=observed_at,
        fetched_at=fetched_at,
        quality=quality or {},
    )


def build_evidence_bundle(feed: MarketFeed, max_records: int = 120) -> EvidenceBundle:
    """Convert all current normalized feed records into a deterministic snapshot.

    ``fetched_at`` and UI-only state are excluded from evidence IDs; a record keeps
    its same citation ID when an unchanged observation is fetched again.
    """
    records: list[EvidenceRecord] = []
    warnings = [feed.message] if feed.message else []

    for quote in feed.quotes:
        facts = {
            "symbol": quote.symbol,
            "name": quote.name,
            "market_type": quote.market_type,
            "price_kind": quote.price_kind,
            "price": quote.price,
            "unit": quote.unit,
            "day_change_pct": quote.day_change,
            "week_change_pct": quote.week_change,
            "month_change_pct": quote.month_change,
            "three_month_change_pct": quote.three_month_change,
            "year_change_pct": quote.year_change,
            "exchange": quote.exchange,
            "contract": quote.contract,
            "data_status": quote.data_status,
            "calculation_note": quote.calculation_note,
        }
        kind: EvidenceKind = {
            "期货": "futures_quote",
            "现货": "spot_quote",
            "基准价": "benchmark_quote",
        }[quote.market_type]
        records.append(_record(kind, facts, quote.source, quote.source_url, quote.updated_at))

    for quote in feed.spot_quotes:
        facts = {
            "symbol": quote.symbol,
            "name": quote.name,
            "specification": quote.specification,
            "region": quote.region,
            "price": quote.price,
            "price_low": quote.price_low,
            "price_high": quote.price_high,
            "unit": quote.unit,
            "quote_type": quote.quote_type,
            "tax_status": quote.tax_status,
            "delivery_terms": quote.delivery_terms,
            "day_change_pct": quote.day_change,
            "week_change_pct": quote.week_change,
            "month_change_pct": quote.month_change,
            "three_month_change_pct": None,
            "year_change_pct": quote.year_change,
            "note": quote.note,
        }
        records.append(_record(
            "spot_quote", facts, quote.source_name, quote.source_url, quote.as_of,
            fetched_at=quote.fetched_at,
            quality=quote.quality.model_dump(mode="json"),
        ))

    metric_groups = (
        feed.operating_metrics,
        feed.inventory_metrics,
        feed.production_metrics,
        feed.public_price_metrics,
        feed.trade_metrics,
        feed.downstream_metrics,
    )
    for metrics in metric_groups:
        for metric in metrics:
            facts = {
                "metric": metric.metric,
                "symbol": metric.symbol,
                "value": metric.value,
                "unit": metric.unit,
                "period": metric.period,
                "region": metric.region,
                "change_pct": metric.change,
                "year_change_pct": metric.year_change,
            }
            records.append(_record(
                "industry_metric", facts, metric.source_name, metric.source_url, metric.as_of,
                fetched_at=metric.fetched_at,
                quality=metric.quality.model_dump(mode="json"),
            ))

    for metric in feed.peer_metrics:
        facts = {
            "company": metric.company,
            "capacity": metric.capacity,
            "output": metric.output,
            "utilization_pct": metric.utilization,
            "unit": metric.unit,
            "period": metric.period,
            "region": metric.region,
        }
        records.append(_record(
            "peer_metric", facts, metric.source_name, metric.source_url, metric.as_of,
            fetched_at=metric.fetched_at,
            quality=metric.quality.model_dump(mode="json"),
        ))

    if not records:
        warnings.append("当前快照没有可引用的行情或产业链证据。")
    records.sort(key=lambda item: (item.kind, item.observed_at.isoformat(), item.evidence_id))
    omitted = max(0, len(records) - max_records)
    retained = records[:max_records]
    if omitted:
        warnings.append(f"证据包因上限省略 {omitted} 条记录；本次分析不可覆盖被省略的数据。")

    content_key = {
        "as_of": feed.as_of.isoformat(),
        "mode": feed.mode,
        "record_ids": [record.evidence_id for record in retained],
        "omitted": omitted,
    }
    digest = hashlib.sha256(
        json.dumps(content_key, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    ).hexdigest()[:16]
    return EvidenceBundle(
        snapshot_id=f"market-{digest}",
        as_of=feed.as_of,
        loaded_at=feed.loaded_at,
        mode=feed.mode,
        records=retained,
        data_warnings=warnings,
        omitted_records=omitted,
    )
