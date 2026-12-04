"""Controlled public weekly-report snapshot adapter for SCI99.

This adapter extracts only the explicitly labelled weekly average prices from
the public article. It does not treat the article as a real-time price API and
does not copy the full report into the application.
"""
from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import httpx
from lxml import html

from .market_data import DataQuality, SHANGHAI, SpotFeed, SpotQuote

SCI99_RARE_EARTH_WEEKLY_URL = "https://www.sci99.com/info/3_1000002_46055430.html"

_PRODUCTS = {
    "氧化镨钕": "Nd2O3-PrNd",
    "镨钕金属": "PrNd",
    "氧化镝": "Dy2O3",
    "氧化铽": "Tb4O7",
}


class SCI99SnapshotError(ValueError):
    """Raised when a public SCI99 article is not a supported snapshot."""


def _parse_datetime(text: str) -> datetime | None:
    match = re.search(r"(20\d{2})[-/年](\d{1,2})[-/月](\d{1,2})", text)
    if not match:
        return None
    return datetime(
        int(match.group(1)), int(match.group(2)), int(match.group(3)), tzinfo=SHANGHAI
    )


def _article_text(document: html.HtmlElement) -> str:
    paragraphs = [" ".join(item.split()) for item in document.xpath("//p//text()")]
    return " ".join(item for item in paragraphs if item)


def _extract_period(document: html.HtmlElement, text: str) -> datetime:
    title = " ".join(document.xpath("//title//text()"))
    period = re.search(r"（(20\d{2})(\d{2})(\d{2})-(\d{2})(\d{2})）", title)
    if period:
        return datetime(
            int(period.group(1)), int(period.group(4)), int(period.group(5)), tzinfo=SHANGHAI
        )
    published = _parse_datetime(text)
    if published:
        return published
    raise SCI99SnapshotError("SCI99 周报缺少可识别的统计日期。")


def _extract_prices(text: str) -> list[tuple[str, float]]:
    pattern = re.compile(
        r"(氧化镨钕|镨钕金属|氧化镝|氧化铽)周度均价在\s*([\d.]+)\s*万元/吨"
    )
    matches = pattern.findall(text)
    if not matches:
        raise SCI99SnapshotError("SCI99 周报没有找到支持的稀土周度均价字段。")
    found = {name: float(value) * 10000 for name, value in matches}
    return [(name, found[name]) for name in _PRODUCTS if name in found]


def parse_sci99_weekly_snapshot(
    content: str | bytes,
    *,
    source_url: str = SCI99_RARE_EARTH_WEEKLY_URL,
    fetched_at: datetime | None = None,
) -> SpotFeed:
    """Parse a SCI99 public weekly article into validated ``SpotQuote`` records."""
    document = html.fromstring(content)
    text = _article_text(document)
    as_of = _extract_period(document, text)
    prices = _extract_prices(text)
    loaded_at = fetched_at or datetime.now(SHANGHAI)
    source_name = "卓创资讯公开稀土周报快照"
    quality = DataQuality(
        freshness="stale",
        completeness=len(prices) / len(_PRODUCTS),
        source_level="public",
        authorization="public",
        anomalies=["周度均价快照，不是实时现货报价。"],
    )
    quotes = [
        SpotQuote(
            symbol=_PRODUCTS[name],
            name=name,
            region="中国",
            price=price,
            unit="元/吨",
            quote_type="周均价",
            tax_status="未知",
            source_name=source_name,
            source_url=source_url,
            as_of=as_of,
            fetched_at=loaded_at,
            quality=quality,
            note="公开周报快照；原文仅展示周度均价，未将文章展望转成价格预测。",
        )
        for name, price in prices
    ]
    title = " ".join(document.xpath("//title//text()")).strip()
    return SpotFeed(
        quotes=quotes,
        source_name=source_name,
        source_url=source_url,
        as_of=as_of,
        fetched_at=loaded_at,
        mode="snapshot",
        message="公开周报快照，不是实时现货接口。",
        raw_payload={"title": title, "extracted_fields": [name for name, _ in prices]},
    )


def load_sci99_snapshot(
    source: str | Path = SCI99_RARE_EARTH_WEEKLY_URL,
    *,
    client: httpx.Client | None = None,
    timeout: float = 20.0,
    fetched_at: datetime | None = None,
) -> SpotFeed:
    """Load one public SCI99 HTML article from HTTP or a local saved snapshot."""
    source_text = str(source)
    source_url = source_text if source_text.startswith(("http://", "https://")) else ""
    if source_url:
        own_client = client is None
        http_client = client or httpx.Client(timeout=timeout, follow_redirects=True)
        try:
            response = http_client.get(source_url, headers={"User-Agent": "Mozilla/5.0"})
            response.raise_for_status()
            # Let httpx honor the response charset; SCI99 currently serves UTF-8.
            content: str | bytes = response.text
        except httpx.HTTPError as exc:
            raise SCI99SnapshotError(f"SCI99 周报读取失败：{exc}") from exc
        finally:
            if own_client:
                http_client.close()
    else:
        path = Path(source)
        if not path.is_file():
            raise FileNotFoundError(f"找不到 SCI99 快照文件：{path}")
        content = path.read_bytes()
        source_url = SCI99_RARE_EARTH_WEEKLY_URL
    return parse_sci99_weekly_snapshot(content, source_url=source_url, fetched_at=fetched_at)
