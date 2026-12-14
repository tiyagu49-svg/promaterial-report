"""Single-agent, evidence-grounded market analysis baseline."""

from .evidence import EvidenceBundle, EvidenceRecord, build_evidence_bundle
from .single_agent import MarketAnalysis, MarketAnalysisRun, analyze_market_question
from .market_workflow import MarketWorkflowRun, render_market_workflow_markdown, run_market_workflow
from .workflow import MarketTaskDecision, classify_market_task

__all__ = [
    "EvidenceBundle",
    "EvidenceRecord",
    "MarketAnalysis",
    "MarketAnalysisRun",
    "MarketWorkflowRun",
    "analyze_market_question",
    "run_market_workflow",
    "render_market_workflow_markdown",
    "MarketTaskDecision",
    "classify_market_task",
    "build_evidence_bundle",
]
