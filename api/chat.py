"""Evidence-grounded P0/P1 Agent endpoint, with bounded serverless execution."""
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


def answer_question(question: str, clarification_for: str = "") -> dict:
    from mas_platform.decision import (
        analyze_market_question, build_evidence_bundle, classify_market_task,
        render_market_workflow_markdown, run_market_workflow,
    )
    from mas_platform.decision.market_workflow import WORKFLOW_VERSION
    from mas_platform.decision.single_agent import render_analysis_markdown

    effective = f"原问题：{clarification_for}\n用户补充：{question}" if clarification_for else question
    routing = classify_market_task(effective)
    result = {"agent_version": WORKFLOW_VERSION, "routing": routing.model_dump(mode="json")}
    if routing.requires_clarification:
        return {**result, "answer": routing.clarification_question,
                "clarification_for": effective, "run": None, "evidence": []}

    from mas_platform.llm.client import make_llm_client
    from mas_platform.settings import load_settings
    from mas_platform.reports.market_feed import load_market_feed

    settings = load_settings()
    if not settings.llm.api_key and settings.llm.provider != "mock":
        settings.llm.api_key = os.getenv("LLM_API_KEY", "")
    # One attempt per stage: the complete workflow must fit the function budget.
    settings.llm.timeout_s = min(settings.llm.timeout_s, 35)
    settings.llm.max_retries = 1
    evidence = build_evidence_bundle(load_market_feed(timeout=8, include_public=True))
    client = make_llm_client(settings.llm)
    try:
        if routing.route == "fixed_workflow":
            run = run_market_workflow(effective, evidence, client)
            answer = render_market_workflow_markdown(run, evidence)
        else:
            run = analyze_market_question(effective, evidence, client)
            answer = render_analysis_markdown(run, evidence)
    finally:
        close = getattr(client, "close", None)
        if callable(close):
            close()
    return {**result, "answer": answer, "clarification_for": None,
            "run": run.model_dump(mode="json"),
            "evidence": [record.model_dump(mode="json") for record in evidence.records]}


class handler(BaseHTTPRequestHandler):
    def do_GET(self):
        from mas_platform.decision.market_workflow import WORKFLOW_VERSION
        from mas_platform.decision.workflow import TASK_ROUTER_VERSION
        self._send(200, {"agent_version": WORKFLOW_VERSION, "router_version": TASK_ROUTER_VERSION,
                         "routes": ["single_agent", "fixed_workflow"]})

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

            clarification_for = payload.get("clarification_for", "") or ""
            if not isinstance(clarification_for, str) or len(clarification_for) > 4000:
                return self._send(400, {"error": "补充问题格式无效或过长。"})
            self._send(200, answer_question(safe_messages[-1]["content"], clarification_for))
        except Exception as exc:
            print(f"Market Agent request failed: {type(exc).__name__}")
            self._send(503, {"error": "分析暂未完成，请稍后重试；若持续失败，请检查模型配置与数据源连接。"})

    def _send(self, status: int, payload: dict):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
