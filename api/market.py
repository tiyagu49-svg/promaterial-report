"""Read-only market data endpoint for the Vercel frontend."""
from __future__ import annotations

import json
import sys
from datetime import date, datetime
from http.server import BaseHTTPRequestHandler
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))


class handler(BaseHTTPRequestHandler):
    def do_GET(self):
        try:
            from mas_platform.reports.market_feed import load_market_feed

            feed = load_market_feed(timeout=8, include_public=True)

            def encode(value):
                if isinstance(value, (datetime, date)):
                    return value.isoformat()
                raise TypeError(f"Unsupported value: {type(value)!r}")

            quotes = [q.model_dump(mode="json") for q in feed.quotes if len(q.trend) >= 2]
            quotes.extend({
                "symbol": spot.symbol, "name": spot.name, "specification": spot.specification or "公开日度行情",
                "price": spot.price, "unit": spot.unit, "day_change": spot.day_change or 0,
                "week_change": spot.week_change or 0, "month_change": spot.month_change or 0,
                "year_change": spot.year_change, "trend": spot.trend, "trend_dates": [d.isoformat() for d in spot.trend_dates],
                "signal": "现货公开日度行情；趋势来自最近7天公开序列。", "source": spot.source_name,
                "source_url": spot.source_url, "raw_source_url": spot.source_url,
                "updated_at": spot.as_of.isoformat(), "category": "稀土磁材", "market_type": "现货",
                "price_kind": spot.quote_type, "contract": "", "high": spot.price_high, "low": spot.price_low,
                "volume": None, "open_interest": None, "methodology_url": spot.source_url,
                "calculation_note": "公开日度行情的日涨跌和最近7天变化；更长周期历史未向游客开放。",
                "data_status": "快照",
            } for spot in feed.spot_quotes if len(spot.trend) >= 2 and len(spot.trend_dates) == len(spot.trend)
                and spot.day_change is not None and spot.week_change is not None)
            payload = {
                "quotes": quotes,
                "spot_quotes": [q.model_dump(mode="json") for q in feed.spot_quotes],
                "operating_metrics": [q.model_dump(mode="json") for q in feed.operating_metrics],
                "inventory_metrics": [q.model_dump(mode="json") for q in feed.inventory_metrics],
                "production_metrics": [q.model_dump(mode="json") for q in feed.production_metrics],
                "public_price_metrics": [q.model_dump(mode="json") for q in feed.public_price_metrics],
                "trade_metrics": [q.model_dump(mode="json") for q in feed.trade_metrics],
                "downstream_metrics": [q.model_dump(mode="json") for q in feed.downstream_metrics],
                "peer_metrics": [q.model_dump(mode="json") for q in feed.peer_metrics],
                "source_name": feed.source_name,
                "source_url": feed.source_url,
                "as_of": feed.as_of.isoformat(),
                "freshness_label": feed.freshness_label,
                "message": feed.message,
            }
            body = json.dumps(payload, ensure_ascii=False, default=encode).encode("utf-8")
            self.send_response(200)
        except Exception as exc:
            body = json.dumps({"error": "行情暂时不可用，请稍后重试。"}, ensure_ascii=False).encode("utf-8")
            self.send_response(503)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "s-maxage=300, stale-while-revalidate=600")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
"""Read-only market data endpoint for the Vercel frontend."""
from __future__ import annotations

import json
import sys
from datetime import date, datetime
from http.server import BaseHTTPRequestHandler
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))


class handler(BaseHTTPRequestHandler):
    def do_GET(self):
        try:
            from mas_platform.reports.market_feed import load_market_feed

            feed = load_market_feed(timeout=8, include_public=True)

            def encode(value):
                if isinstance(value, (datetime, date)):
                    return value.isoformat()
                raise TypeError(f"Unsupported value: {type(value)!r}")

            payload = {
                "quotes": [q.model_dump(mode="json") for q in feed.quotes],
                "source_name": feed.source_name,
                "source_url": feed.source_url,
                "as_of": feed.as_of.isoformat(),
                "freshness_label": feed.freshness_label,
                "message": feed.message,
            }
            body = json.dumps(payload, ensure_ascii=False, default=encode).encode("utf-8")
            self.send_response(200)
        except Exception as exc:
            body = json.dumps({"error": "行情暂时不可用，请稍后重试。"}, ensure_ascii=False).encode("utf-8")
            self.send_response(503)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "s-maxage=300, stale-while-revalidate=600")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
