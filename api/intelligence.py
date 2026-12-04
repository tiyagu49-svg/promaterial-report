"""Public rare-earth and strategic-metal intelligence feed."""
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
            from mas_platform.reports.news_feed import load_intelligence_feed

            feed = load_intelligence_feed(timeout=8, max_items=120)
            body = json.dumps(feed.model_dump(mode="json"), ensure_ascii=False).encode("utf-8")
            self.send_response(200)
        except Exception:
            body = json.dumps({"items": [], "unavailable_sources": ["实时资讯检索暂不可用"],
                               "discovery_note": "资讯服务暂时无法连接，系统未使用虚构内容补齐。"},
                              ensure_ascii=False).encode("utf-8")
            self.send_response(503)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "s-maxage=60, stale-while-revalidate=300")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
