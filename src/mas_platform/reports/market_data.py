"""Unified spot, futures, industry and research data contracts.

This module is deliberately independent from the Streamlit page. Adapters can
produce these records from licensed APIs, public snapshots or local files;
the presentation layer can then consume the same contracts.
"""
from __future__ import annotations

import json
from datetime import date, datetime
from pathlib import Path
from typing import Any, Literal, Mapping
from zoneinfo import ZoneInfo

import pandas as pd
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


SHANGHAI = ZoneInfo("Asia/Shanghai")

QuoteType = Literal["实时价", "主流成交价", "周均价", "区间价", "挂牌价", "企业报价", "参考价"]
TaxStatus = Literal["含税", "不含税", "未知"]
MarketMode = Literal["live", "delayed", "snapshot"]
SourceLevel = Literal["official", "licensed", "public", "research", "user", "unknown"]
AuthorizationStatus = Literal["public", "licensed", "restricted", "unknown"]
FreshnessStatus = Literal["fresh", "delayed", "stale", "unknown"]


def _normalize_datetime(value: datetime) -> datetime:
    """Normalize naive source timestamps to the project's Shanghai timezone."""
    if value.tzinfo is None:
        return value.replace(tzinfo=SHANGHAI)
    return value.astimezone(SHANGHAI)


class DataQuality(BaseModel):
    """Quality and provenance information attached to a normalized record."""

    model_config = ConfigDict(extra="forbid")

    freshness: FreshnessStatus = "unknown"
    completeness: float = Field(default=1.0, ge=0.0, le=1.0)
    source_level: SourceLevel = "unknown"
    authorization: AuthorizationStatus = "unknown"
    anomalies: list[str] = Field(default_factory=list)


class SpotQuote(BaseModel):
    """A spot quote with explicit commercial and statistical semantics."""

    model_config = ConfigDict(extra="forbid")

    symbol: str = Field(min_length=1)
    name: str = Field(min_length=1)
    specification: str = ""
    region: str = ""
    price: float = Field(ge=0)
    price_low: float | None = Field(default=None, ge=0)
    price_high: float | None = Field(default=None, ge=0)
    unit: str = Field(min_length=1)
    quote_type: QuoteType = "参考价"
    tax_status: TaxStatus = "未知"
    delivery_terms: str = ""
    day_change: float | None = None
    week_change: float | None = None
    month_change: float | None = None
    year_change: float | None = None
    trend: list[float] = Field(default_factory=list)
    trend_dates: list[date] = Field(default_factory=list)
    source_name: str = Field(min_length=1)
    source_url: str = ""
    as_of: datetime
    fetched_at: datetime
    quality: DataQuality = Field(default_factory=DataQuality)
    note: str = ""

    @field_validator("as_of", "fetched_at")
    @classmethod
    def normalize_times(cls, value: datetime) -> datetime:
        return _normalize_datetime(value)

    @model_validator(mode="after")
    def validate_price_range(self) -> "SpotQuote":
        if self.price_low is not None and self.price_high is not None and self.price_low > self.price_high:
            raise ValueError("现货价格区间无效：price_low 不能高于 price_high。")
        if self.price_low is not None and self.price < self.price_low:
            raise ValueError("现货价格低于 price_low。")
        if self.price_high is not None and self.price > self.price_high:
            raise ValueError("现货价格高于 price_high。")
        return self


class FuturesQuote(BaseModel):
    """A futures quote normalized for comparison with a SpotQuote."""

    model_config = ConfigDict(extra="forbid")

    symbol: str = Field(min_length=1)
    name: str = Field(min_length=1)
    exchange: str = Field(min_length=1)
    contract: str = Field(min_length=1)
    settlement_price: float | None = Field(default=None, ge=0)
    close_price: float | None = Field(default=None, ge=0)
    high: float | None = Field(default=None, ge=0)
    low: float | None = Field(default=None, ge=0)
    unit: str = Field(min_length=1)
    volume: float | None = Field(default=None, ge=0)
    open_interest: float | None = Field(default=None, ge=0)
    source_name: str = Field(min_length=1)
    source_url: str = ""
    as_of: datetime
    fetched_at: datetime
    quality: DataQuality = Field(default_factory=DataQuality)

    @field_validator("as_of", "fetched_at")
    @classmethod
    def normalize_times(cls, value: datetime) -> datetime:
        return _normalize_datetime(value)

    @model_validator(mode="after")
    def require_observed_price(self) -> "FuturesQuote":
        if self.close_price is None and self.settlement_price is None:
            raise ValueError("期货记录至少需要 close_price 或 settlement_price。")
        return self


class InventoryPoint(BaseModel):
    """Inventory observation for a warehouse, exchange or industry sample."""

    model_config = ConfigDict(extra="forbid")

    symbol: str = Field(min_length=1)
    name: str = Field(min_length=1)
    location: str = ""
    value: float = Field(ge=0)
    unit: str = Field(min_length=1)
    period: date
    change: float | None = None
    year_change: float | None = None
    source_name: str = Field(min_length=1)
    source_url: str = ""
    fetched_at: datetime
    quality: DataQuality = Field(default_factory=DataQuality)

    @field_validator("fetched_at")
    @classmethod
    def normalize_fetched_at(cls, value: datetime) -> datetime:
        return _normalize_datetime(value)


class IndustryMetric(BaseModel):
    """A periodic industry indicator such as output or operating rate."""

    model_config = ConfigDict(extra="forbid")

    metric: str = Field(min_length=1)
    symbol: str = ""
    value: float
    unit: str = Field(min_length=1)
    period: str = Field(min_length=1)
    region: str = ""
    change: float | None = None
    year_change: float | None = None
    source_name: str = Field(min_length=1)
    source_url: str = ""
    as_of: datetime
    fetched_at: datetime
    quality: DataQuality = Field(default_factory=DataQuality)

    @field_validator("as_of", "fetched_at")
    @classmethod
    def normalize_times(cls, value: datetime) -> datetime:
        return _normalize_datetime(value)


class PeerMetric(BaseModel):
    """A public company-level capacity/output/utilization disclosure."""

    model_config = ConfigDict(extra="forbid")

    company: str = Field(min_length=1)
    capacity: float | None = Field(default=None, ge=0)
    output: float | None = Field(default=None, ge=0)
    utilization: float | None = None
    unit: str = "吨/年"
    period: str = Field(min_length=1)
    region: str = ""
    source_name: str = Field(min_length=1)
    source_url: str = ""
    as_of: datetime
    fetched_at: datetime
    quality: DataQuality = Field(default_factory=DataQuality)

    @field_validator("as_of", "fetched_at")
    @classmethod
    def normalize_times(cls, value: datetime) -> datetime:
        return _normalize_datetime(value)


class TradeRecord(BaseModel):
    """A normalized import/export observation for a product and destination."""

    model_config = ConfigDict(extra="forbid")

    product: str = Field(min_length=1)
    direction: Literal["出口", "进口", "未知"] = "出口"
    country: str = Field(min_length=1)
    period: date
    quantity: float | None = Field(default=None, ge=0)
    quantity_unit: str = "吨"
    value: float | None = Field(default=None, ge=0)
    value_unit: str = "美元"
    average_price: float | None = Field(default=None, ge=0)
    average_price_unit: str = "美元/吨"
    source_name: str = Field(min_length=1)
    source_url: str = ""
    fetched_at: datetime
    quality: DataQuality = Field(default_factory=DataQuality)

    @field_validator("fetched_at")
    @classmethod
    def normalize_fetched_at(cls, value: datetime) -> datetime:
        return _normalize_datetime(value)


class TradeFeed(BaseModel):
    """A batch of normalized trade observations from one licensed source."""

    model_config = ConfigDict(extra="forbid")

    records: list[TradeRecord] = Field(min_length=1)
    product: str = Field(min_length=1)
    frequency: str = ""
    source_name: str = Field(min_length=1)
    source_url: str = ""
    fetched_at: datetime
    raw_payload: dict[str, Any] = Field(default_factory=dict)

    @field_validator("fetched_at")
    @classmethod
    def normalize_fetched_at(cls, value: datetime) -> datetime:
        return _normalize_datetime(value)


class ResearchInsight(BaseModel):
    """A source-backed research statement, separate from computed facts."""

    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1)
    statement: str = Field(min_length=1)
    evidence: list[str] = Field(default_factory=list)
    affected_symbols: list[str] = Field(default_factory=list)
    direction: Literal["利多", "利空", "中性", "待确认"] = "待确认"
    source_name: str = Field(min_length=1)
    source_url: str = ""
    published_at: datetime
    fetched_at: datetime
    quality: DataQuality = Field(default_factory=DataQuality)

    @field_validator("published_at", "fetched_at")
    @classmethod
    def normalize_times(cls, value: datetime) -> datetime:
        return _normalize_datetime(value)


class SpotFeed(BaseModel):
    """A batch of spot quotes loaded from one source."""

    model_config = ConfigDict(extra="forbid")

    quotes: list[SpotQuote] = Field(min_length=1)
    source_name: str = Field(min_length=1)
    source_url: str = ""
    as_of: datetime
    fetched_at: datetime
    mode: MarketMode = "snapshot"
    message: str = ""
    raw_payload: dict[str, Any] = Field(default_factory=dict)

    @field_validator("as_of", "fetched_at")
    @classmethod
    def normalize_times(cls, value: datetime) -> datetime:
        return _normalize_datetime(value)


_ALIASES = {
    "品种": "name",
    "产品": "name",
    "名称": "name",
    "规格": "specification",
    "地区": "region",
    "价格": "price",
    "单位": "unit",
    "报价类型": "quote_type",
    "税票": "tax_status",
    "来源": "source_name",
    "来源名称": "source_name",
    "来源链接": "source_url",
    "更新时间": "as_of",
    "数据时间": "as_of",
    "采集时间": "fetched_at",
    "日涨跌": "day_change",
    "周涨跌": "week_change",
    "月涨跌": "month_change",
    "同比": "year_change",
}


def _coerce_float(value: Any, field: str, row_number: int) -> float | None:
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    try:
        return float(str(value).replace(",", "").strip())
    except (TypeError, ValueError) as exc:
        raise ValueError(f"第 {row_number} 行字段 {field} 不是有效数字：{value!r}") from exc


def _read_local_source(path: Path) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    suffix = path.suffix.lower()
    if suffix == ".json":
        payload = json.loads(path.read_text(encoding="utf-8-sig"))
        if isinstance(payload, list):
            return {}, payload
        if isinstance(payload, dict) and isinstance(payload.get("quotes"), list):
            metadata = {key: value for key, value in payload.items() if key != "quotes"}
            return metadata, payload["quotes"]
        raise ValueError("现货 JSON 必须是记录数组，或包含 quotes 数组的对象。")
    if suffix not in {".csv", ".tsv"}:
        raise ValueError("现货文件只支持 .json、.csv 和 .tsv。")
    errors: list[str] = []
    for encoding in ("utf-8-sig", "utf-8", "gb18030"):
        try:
            frame = pd.read_csv(path, sep="\t" if suffix == ".tsv" else ",", encoding=encoding)
            return {}, frame.where(pd.notna(frame), None).to_dict(orient="records")
        except (UnicodeDecodeError, pd.errors.ParserError, pd.errors.EmptyDataError) as exc:
            errors.append(str(exc))
    raise ValueError(f"现货表格无法读取：{errors[-1]}")


def load_spot_feed(
    source: str | Path,
    *,
    source_name: str | None = None,
    source_url: str | None = None,
    fetched_at: datetime | None = None,
) -> SpotFeed:
    """Load and validate a local JSON/CSV/TSV spot snapshot."""
    path = Path(source)
    if not path.is_file():
        raise FileNotFoundError(f"找不到现货数据文件：{path}")
    metadata, records = _read_local_source(path)
    loaded_at = _normalize_datetime(fetched_at or datetime.now(SHANGHAI))
    default_name = str(source_name or metadata.get("source_name") or path.stem)
    default_url = str(source_url or metadata.get("source_url") or "")
    default_as_of = metadata.get("as_of")
    quotes: list[SpotQuote] = []
    for index, record in enumerate(records, start=2):
        if not isinstance(record, dict):
            raise ValueError(f"第 {index} 行不是对象记录。")
        normalized = {_ALIASES.get(str(key), str(key)): value for key, value in record.items()}
        name = str(normalized.get("name") or "").strip()
        if not name:
            raise ValueError(f"第 {index} 行缺少品种名称。")
        as_of_raw = normalized.get("as_of") or default_as_of
        if not as_of_raw:
            raise ValueError(f"第 {index} 行缺少数据时间 as_of/更新时间。")
        price = _coerce_float(normalized.get("price"), "price/价格", index)
        if price is None:
            raise ValueError(f"第 {index} 行缺少价格。")
        symbol = str(normalized.get("symbol") or name).strip()
        record_fetched_at = normalized.get("fetched_at") or loaded_at
        quotes.append(SpotQuote(
            symbol=symbol,
            name=name,
            specification=str(normalized.get("specification") or ""),
            region=str(normalized.get("region") or ""),
            price=price,
            price_low=_coerce_float(normalized.get("price_low"), "price_low", index),
            price_high=_coerce_float(normalized.get("price_high"), "price_high", index),
            unit=str(normalized.get("unit") or "").strip(),
            quote_type=normalized.get("quote_type") or "参考价",
            tax_status=normalized.get("tax_status") or "未知",
            delivery_terms=str(normalized.get("delivery_terms") or ""),
            day_change=_coerce_float(normalized.get("day_change"), "day_change", index),
            week_change=_coerce_float(normalized.get("week_change"), "week_change", index),
            month_change=_coerce_float(normalized.get("month_change"), "month_change", index),
            year_change=_coerce_float(normalized.get("year_change"), "year_change", index),
            source_name=str(normalized.get("source_name") or default_name),
            source_url=str(normalized.get("source_url") or default_url),
            as_of=as_of_raw,
            fetched_at=record_fetched_at,
            quality=normalized.get("quality") or metadata.get("quality") or DataQuality(
                source_level="user", authorization="unknown", freshness="unknown",
            ),
            note=str(normalized.get("note") or ""),
        ))
    if not quotes:
        raise ValueError("现货数据不包含任何记录。")
    as_of = metadata.get("as_of") or max(quote.as_of for quote in quotes)
    return SpotFeed(
        quotes=quotes,
        source_name=default_name,
        source_url=default_url,
        as_of=as_of,
        fetched_at=loaded_at,
        mode=metadata.get("mode", "snapshot"),
        message=str(metadata.get("message") or ""),
        raw_payload=metadata,
    )
