"""Public daily rare-earth prices from the Baotou exchange price page."""
from __future__ import annotations

from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

import httpx

from .market_data import DataQuality, SHANGHAI, SpotFeed, SpotQuote

XITUJIAGE_PAGE_URL = "https://www.xitujiage.com/prices.html"
XITUJIAGE_API_BASE = "https://www.xitujiage.com/api/v1"
TREND_SYMBOLS = {"NdPrO", "NdPrM", "Dy2O3", "Tb4O7"}


class XitujiageSnapshotError(ValueError):
    """Raised when the public price API has an unsupported response."""


def _json_data(response: httpx.Response, label: str) -> list[dict[str, Any]]:
    response.raise_for_status()
    payload = response.json()
    data = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(data, list):
        raise XitujiageSnapshotError(f"包头稀土公开接口 {label} 缺少 data 列表。")
    return [item for item in data if isinstance(item, dict)]


def _float(value: Any) -> float | None:
    try:
        return None if value in (None, "") else float(value)
    except (TypeError, ValueError):
        return None


def load_xitujiage_snapshot(
    *,
    client: httpx.Client | None = None,
    timeout: float = 20.0,
    fetched_at: datetime | None = None,
) -> SpotFeed:
    """Load current prices and the public seven-day history window."""
    loaded_at = (fetched_at or datetime.now(SHANGHAI)).astimezone(SHANGHAI)
    own_client = client is None
    http_client = client or httpx.Client(timeout=timeout, follow_redirects=True, headers={"User-Agent": "Mozilla/5.0 metals-decision-dashboard/1.0"})
    try:
        elements = _json_data(http_client.get(f"{XITUJIAGE_API_BASE}/prices/elements"), "elements")
        latest = _json_data(http_client.get(f"{XITUJIAGE_API_BASE}/prices/latest"), "latest")
        element_by_id = {item.get("id"): item for item in elements}
        selected = [item for item in latest if item.get("element_id") in element_by_id]
        if not selected:
            raise XitujiageSnapshotError("包头稀土公开接口没有返回最新价格。")
        quality = DataQuality(
            freshness="delayed",
            completeness=1.0,
            source_level="public",
            authorization="public",
            anomalies=["公开日度行情；游客历史序列仅开放最近7天。"],
        )
        quotes: list[SpotQuote] = []
        as_of = loaded_at
        for item in selected:
            element = element_by_id[item["element_id"]]
            price = _float(item.get("price"))
            if price is None:
                continue
            price_date = datetime.fromisoformat(str(item["price_date"])).replace(tzinfo=SHANGHAI)
            as_of = max(as_of, price_date)
            history_rows = []
            if element.get("symbol") in TREND_SYMBOLS:
                history_rows = _json_data(
                    http_client.get(f"{XITUJIAGE_API_BASE}/prices/history/{item['element_id']}?limit=7"),
                    f"history/{item['element_id']}",
                )
            history = sorted(
                [(datetime.fromisoformat(str(row["price_date"])).date(), _float(row.get("price"))) for row in history_rows],
                key=lambda pair: pair[0],
            )
            trend = [value for _, value in history if value is not None]
            oldest = trend[0] if trend else None
            week_change = round((price / oldest - 1) * 100, 4) if oldest not in (None, 0) else None
            high = _float(item.get("high_price"))
            low = _float(item.get("low_price"))
            price_low, price_high = (min(high, low), max(high, low)) if high is not None and low is not None else (None, None)
            quotes.append(SpotQuote(
                symbol=str(element.get("symbol", "")),
                name=str(element.get("name", "")),
                specification=str(item.get("specification") or ""),
                region="中国",
                price=price,
                price_low=price_low,
                price_high=price_high,
                unit=str(item.get("unit") or element.get("unit") or "元/吨"),
                quote_type="区间价",
                day_change=_float(item.get("change_percent")),
                week_change=week_change,
                trend=trend,
                trend_dates=[day for day, value in history if value is not None],
                source_name="包头稀土产品交易所公开行情",
                source_url=XITUJIAGE_PAGE_URL,
                as_of=price_date,
                fetched_at=loaded_at,
                quality=quality,
                note="公开日度均价与区间；历史趋势使用游客可见的最近7天序列。",
            ))
        return SpotFeed(
            quotes=quotes,
            source_name="包头稀土产品交易所公开行情",
            source_url=XITUJIAGE_PAGE_URL,
            as_of=max(quote.as_of for quote in quotes),
            fetched_at=loaded_at,
            mode="delayed",
            message="现货来自包头稀土产品交易所公开日度行情；历史趋势为公开接口可见的最近7天序列。",
            raw_payload={"count": len(quotes), "history_window": "7d"},
        )
    finally:
        if own_client:
            http_client.close()
