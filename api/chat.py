"""Constrained, stateless market Q&A. Does not expose the multi-agent tools."""
from __future__ import annotations

import json
import os
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
_RATE_LOCK = threading.Lock()
_RATE_WINDOW: dict[str, list[float]] = {}


class handler(BaseHTTPRequestHandler):
    def do_POST(self):
        try:
            client_ip = self.headers.get("x-forwarded-for", "unknown").split(",", 1)[0].strip()
            now = time.time()
            with _RATE_LOCK:
                recent = [stamp for stamp in _RATE_WINDOW.get(client_ip, []) if now - stamp < 60]
                if len(recent) >= 10:
                    return self._send(429, {"error": "请求太频繁，请稍后再试。"})
                recent.append(now)
                _RATE_WINDOW[client_ip] = recent
            length = int(self.headers.get("Content-Length", "0"))
            if length < 1 or length > 32_000:
                return self._send(400, {"error": "请求内容无效或过长。"})
            payload = json.loads(self.rfile.read(length))
            messages = payload.get("messages", [])
            if not isinstance(messages, list) or not messages or len(messages) > 20:
                return self._send(400, {"error": "对话格式无效。"})
            safe_messages = []
            for item in messages[-12:]:
                if not isinstance(item, dict) or item.get("role") not in ("user", "assistant"):
                    continue
                content = item.get("content")
                if isinstance(content, str) and content.strip():
                    safe_messages.append({"role": item["role"], "content": content[:2000]})
            if not safe_messages or safe_messages[-1]["role"] != "user":
                return self._send(400, {"error": "请输入一个问题。"})

            from mas_platform.llm.client import make_llm_client
            from mas_platform.settings import load_settings

            settings = load_settings()
            if not settings.llm.api_key and settings.llm.provider != "mock":
                settings.llm.api_key = os.getenv("LLM_API_KEY", "")
            client = make_llm_client(settings.llm)
            from mas_platform.reports.market_feed import load_market_feed

            feed = load_market_feed(timeout=8, include_public=True)
            quote_rows = [q.model_dump(mode="json") for q in feed.quotes[:20]]
            system = (
                "你是金属行情问答助手。仅根据服务器实时读取的行情数据回答；先说明数据时间和来源，"
                "把可核对的数据与推断分开。不知道就明确说当前数据不足，不得编造价格、新闻、库存或来源。"
                "回答简洁，中文为主，不提供个性化投资建议。当前数据：" +
                json.dumps({"as_of": feed.as_of.isoformat(), "source": feed.source_name, "quotes": quote_rows}, ensure_ascii=False)
            )
            response = client.chat([{"role": "system", "content": system}, *safe_messages], max_tokens=1200)
            answer = response.content.strip() or "当前暂时无法生成回答，请稍后重试。"
            self._send(200, {"answer": answer})
        except Exception as exc:
            message = str(exc)
            if "LLM_API_KEY" in message or "api_key" in message.lower():
                message = "AI 助手尚未配置模型密钥，请在 Vercel 项目设置中添加 LLM_API_KEY。"
            self._send(503, {"error": message[:500]})

    def _send(self, status: int, payload: dict):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
