"""One-call DeepSeek baseline for evidence-grounded market analysis."""
from __future__ import annotations

import time
import uuid
import hashlib
from datetime import datetime
from typing import Any, Literal
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field, model_validator

from ..llm.client import parse_json_loose
from .evidence import EvidenceBundle


LEGACY_PROMPT_VERSION = "market-single-agent-v1"
PROMPT_VERSION = "market-single-agent-v2"
SHANGHAI = ZoneInfo("Asia/Shanghai")
LEGACY_SYSTEM_PROMPT = """你是金属市场分析助手，只能依据用户问题和给定 EvidenceBundle 回答。

规则：
1. EvidenceBundle 是唯一事实来源。不得补充外部行情、库存、供需或企业经营数据。
2. 区分 fact（记录中的事实）、inference（有限推断）、risk（风险/反向因素）和 unknown（证据不足）。
3. 每条 fact/inference/risk 必须引用一个或多个真实 evidence_id；unknown 可以不引用。不得自行编造 ID。
4. 保留原始名称、单位、报价类型、周期和 market_type。不要把库存同比称为绝对库存，不要将现货周均价和期货官方收盘当作同口径价格。
5. source_url 为空时仍引用 evidence_id，并说明来源链接未提供。引用只指向输入中的证据。
6. 公开标题或快照只能支持其明确表达的内容；不能据此宣称确定因果或未来价格。
7. 如果数据缺失、过期或与问题不匹配，直接说明无法判断，并把所需数据列入 limitations 或 follow_up。
8. 不给出具有约束力的采购指令。使用中文，简洁作答。

返回严格 JSON（不要 Markdown 代码围栏），格式如下：
{"summary":{"text":"...","claim_type":"fact|inference|risk|unknown","evidence_ids":["E-..."]},
 "claims":[{"text":"...","claim_type":"fact|inference|risk|unknown","evidence_ids":["E-..."]}],
 "limitations":["..."],"follow_up":["..."]}
summary 也是一条受证据约束的结论；如果没有充分证据，claim_type 应为 unknown 且 evidence_ids 为空。"""

SYSTEM_PROMPT = """你是金属市场分析助手，只能依据用户问题和给定 EvidenceBundle 回答。

规则：
1. EvidenceBundle 是唯一事实来源。不得补充外部行情、库存、供需或企业经营数据。
2. 区分 fact（记录中的事实）、inference（有限推断）、risk（风险/反向因素）和 unknown（证据不足）。
3. 每条 fact/inference/risk 必须引用真实 evidence_id；unknown 可以不引用。不得自行编造 ID。
4. 严格保留周期字段：day_change_pct=日、week_change_pct=周、month_change_pct=单月、three_month_change_pct=三个月、year_change_pct=同比/年度。不得把三个月变化称为月变化；字段缺失时说明缺失，不得用 0 代替。
5. 保留品种、规格、单位、报价类型、地区、税票、交货和 market_type。现货与期货、区间价与成交价、不同单位不能混为一谈。
6. 只回答问题范围内的指标。用户询问行情时，不要把产业产量/进出口统计混入行情列表，除非用户明确要求。
7. 对列表/多条报价，按共同口径合并成简洁分组 claim，并在 evidence_ids 中引用该组全部相关记录；claims 最多 12 条。不要为了逐条拆 claim 而超限。
8. source_url 为空时仍引用 evidence_id，并说明链接未提供。公开标题或快照不能单独证明因果或未来价格。
9. 数据缺失、过期、冲突或与问题不匹配时，说明无法判断，并列出限制或待补数据。不得给出有约束力的采购/交易指令。使用中文，简洁作答。

返回严格 JSON（不要 Markdown 代码围栏）：
{"summary":{"text":"...","claim_type":"fact|inference|risk|unknown","evidence_ids":["E-..."]},
 "claims":[{"text":"...","claim_type":"fact|inference|risk|unknown","evidence_ids":["E-..."]}],
 "limitations":["..."],"follow_up":["..."]}
summary 也是一条受证据约束的结论；claims 不超过 12 条。如果证据不足，summary 用 unknown 且 evidence_ids 为空。"""

PROMPTS = {
    LEGACY_PROMPT_VERSION: LEGACY_SYSTEM_PROMPT,
    PROMPT_VERSION: SYSTEM_PROMPT,
}


class EvidenceClaim(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str = Field(min_length=1, max_length=1200)
    claim_type: Literal["fact", "inference", "risk", "unknown"]
    evidence_ids: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def require_evidence_for_assertions(self) -> "EvidenceClaim":
        if self.claim_type != "unknown" and not self.evidence_ids:
            raise ValueError("fact/inference/risk claim 必须至少引用一个 evidence_id")
        return self


class MarketAnalysis(BaseModel):
    model_config = ConfigDict(extra="forbid")

    summary: EvidenceClaim
    claims: list[EvidenceClaim] = Field(default_factory=list, max_length=20)
    limitations: list[str] = Field(default_factory=list, max_length=12)
    follow_up: list[str] = Field(default_factory=list, max_length=12)


class MarketAnalysisRun(BaseModel):
    model_config = ConfigDict(extra="forbid")

    run_id: str
    prompt_version: str = PROMPT_VERSION
    prompt_hash: str
    temperature: float = 0.0
    provider: str
    model: str
    snapshot_id: str
    question: str
    started_at: datetime
    latency_s: float
    usage: dict[str, int] = Field(default_factory=dict)
    success: bool
    analysis: MarketAnalysis | None = None
    error: str | None = None


class InvalidEvidenceReference(ValueError):
    """Raised when the model cites an ID absent from the supplied snapshot."""


def _provider_and_model(llm: Any) -> tuple[str, str]:
    cfg = getattr(llm, "cfg", None)
    return str(getattr(cfg, "provider", "unknown")), str(getattr(cfg, "model", type(llm).__name__))


def _validate_references(analysis: MarketAnalysis, bundle: EvidenceBundle) -> None:
    available = {record.evidence_id for record in bundle.records}
    for claim in [analysis.summary, *analysis.claims]:
        invalid = sorted(set(claim.evidence_ids) - available)
        if invalid:
            raise InvalidEvidenceReference(f"模型引用了当前快照不存在的证据：{', '.join(invalid)}")


def analyze_market_question(
    question: str,
    bundle: EvidenceBundle,
    llm: Any,
    prompt_version: str = PROMPT_VERSION,
) -> MarketAnalysisRun:
    """Run a single stateless model call and validate its structured claims."""
    if prompt_version not in PROMPTS:
        raise ValueError(f"Unsupported market-agent prompt version: {prompt_version}")
    system_prompt = PROMPTS[prompt_version]
    started_at = datetime.now(SHANGHAI)
    run_id = "market-run-" + uuid.uuid4().hex[:12]
    provider, model = _provider_and_model(llm)
    prompt_hash = hashlib.sha256(system_prompt.encode("utf-8")).hexdigest()
    prompt = (
        f"用户问题：\n{question.strip()}\n\n"
        "以下是本次固定证据快照。它可能不包含回答问题所需的全部信息。"
        "请按系统规定返回严格 JSON。\n\n"
        f"EvidenceBundle：\n{bundle.to_prompt_json()}"
    )
    start = time.perf_counter()
    response = None
    try:
        response = llm.chat(
            [
            {"role": "system", "content": system_prompt},
                {"role": "user", "content": prompt},
            ],
            temperature=0.0,
            json_mode=True,
        )
        analysis = MarketAnalysis.model_validate(parse_json_loose(response.content))
        _validate_references(analysis, bundle)
        usage = {key: int(value) for key, value in response.usage.items()
                 if key in {"prompt_tokens", "completion_tokens", "total_tokens"} and value is not None}
        usage["llm_calls"] = 1
        if "total_tokens" not in usage and {"prompt_tokens", "completion_tokens"} <= usage.keys():
            usage["total_tokens"] = usage["prompt_tokens"] + usage["completion_tokens"]
        return MarketAnalysisRun(
            run_id=run_id,
            prompt_version=prompt_version,
            prompt_hash=prompt_hash,
            provider=provider,
            model=model,
            snapshot_id=bundle.snapshot_id,
            question=question,
            started_at=started_at,
            latency_s=round(time.perf_counter() - start, 3),
            usage=usage,
            success=True,
            analysis=analysis,
        )
    except Exception as exc:
        usage = {key: int(value) for key, value in (response.usage if response is not None else {}).items()
                 if key in {"prompt_tokens", "completion_tokens", "total_tokens"} and value is not None}
        usage["llm_calls"] = 1
        if "total_tokens" not in usage and {"prompt_tokens", "completion_tokens"} <= usage.keys():
            usage["total_tokens"] = usage["prompt_tokens"] + usage["completion_tokens"]
        return MarketAnalysisRun(
            run_id=run_id,
            prompt_version=prompt_version,
            prompt_hash=prompt_hash,
            provider=provider,
            model=model,
            snapshot_id=bundle.snapshot_id,
            question=question,
            started_at=started_at,
            latency_s=round(time.perf_counter() - start, 3),
            usage=usage,
            success=False,
            error=f"{type(exc).__name__}: {exc}",
        )


def render_analysis_markdown(run: MarketAnalysisRun, bundle: EvidenceBundle) -> str:
    """Render validated model output and citations for Streamlit/Markdown."""
    if not run.success or run.analysis is None:
        return f"**分析未通过结构校验。** {run.error or '未知错误'}"

    by_id = {record.evidence_id: record for record in bundle.records}

    def render_claim(claim: EvidenceClaim) -> str:
        if not claim.evidence_ids:
            return f"{claim.text}（证据不足）" if claim.claim_type == "unknown" else claim.text
        refs = []
        for evidence_id in claim.evidence_ids:
            record = by_id[evidence_id]
            label = f"{evidence_id} · {record.source_name} · {record.observed_at:%Y-%m-%d}"
            refs.append(f"[{label}]({record.source_url})" if record.source_url else f"[{label}]")
        return f"{claim.text} {' '.join(refs)}"

    parts = [f"**结论：** {render_claim(run.analysis.summary)}"]
    if run.analysis.claims:
        parts.append("### 证据与分析")
        parts.extend(f"- **{claim.claim_type}**：{render_claim(claim)}" for claim in run.analysis.claims)
    if run.analysis.limitations or bundle.data_warnings:
        parts.append("### 数据限制")
        parts.extend(f"- {item}" for item in [*run.analysis.limitations, *bundle.data_warnings])
    if run.analysis.follow_up:
        parts.append("### 后续可核验")
        parts.extend(f"- {item}" for item in run.analysis.follow_up)
    return "\n\n".join(parts)
