"""Public industry intelligence feed and keyword search."""
from __future__ import annotations

import json
import sys
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))


class handler(BaseHTTPRequestHandler):
    def do_GET(self):
        params = parse_qs(urlsplit(self.path).query, keep_blank_values=True)
        query = params.get("q", [None])[0]
        try:
            from mas_platform.reports.news_feed import load_intelligence_feed, search_intelligence

            if query is None:
                feed = load_intelligence_feed(timeout=8, max_items=120)
            else:
                try:
                    feed = search_intelligence(query)
                except ValueError as exc:
                    self._json_response(400, {"error": str(exc)})
                    return
                if feed.unavailable_sources:
                    self._json_response(502, {"error": "Google News 暂时无法连接，请稍后重试。"})
                    return
        except Exception:
            self._json_response(503, {"error": "资讯服务暂时不可用，请稍后重试。"})
            return

        cache = "s-maxage=60, stale-while-revalidate=300" if query is None else "no-store"
        self._json_response(200, feed.model_dump(mode="json"), cache)

    def _json_response(self, status, payload, cache="no-store"):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", cache)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
