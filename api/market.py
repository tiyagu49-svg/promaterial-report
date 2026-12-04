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
