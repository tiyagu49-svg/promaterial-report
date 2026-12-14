"""Deterministic task classification and clarification for the P1 workflow."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict


TASK_ROUTER_VERSION = "market-task-router-v1"


class MarketTaskDecision(BaseModel):
    """A transparent routing decision; this does not make an LLM call."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    router_version: str = TASK_ROUTER_VERSION
    task_type: Literal[
        "price_lookup", "price_comparison", "market_summary",
        "supply_demand_analysis", "causal_analysis", "procurement_support",
        "numeric_calculation", "general_analysis",
    ]
    route: Literal["single_agent", "fixed_workflow"]
    requires_clarification: bool = False
    clarification_question: str | None = None
    reason: str


_PROCUREMENT_TERMS = (
    "建议采购", "采购建议", "采购多少", "采购量", "采购计划", "采购策略",
    "采购时机", "备货", "补库",
)
_CAUSAL_TERMS = ("原因", "驱动", "归因", "影响因素", "为什么", "因果", "导致", "证明")
_SUPPLY_TERMS = ("供需", "库存", "产量", "开工率", "进出口", "供应", "需求", "采购节奏")
_COMPARISON_TERMS = ("对比", "比较", "排序", "差异", "相较")
_SUMMARY_TERMS = ("总结", "摘要", "综述", "整体", "综合", "主要变化", "市场概况")
_VAGUE_TERMS = ("分析一下", "看看行情", "怎么样", "给个建议", "怎么操作")
_NUMERIC_TERMS = ("绝对涨跌金额", "绝对变动", "涨跌幅换算", "涨跌金额")
_METAL_TERMS = (
    "铜", "铝", "铅", "锌", "镍", "锡", "黄金", "白银", "铂", "钯", "稀土",
    "镨钕", "镝", "铽", "钴", "锂", "钼", "钨", "钢", "不锈钢",
)


def classify_market_task(question: str) -> MarketTaskDecision:
    """Classify a market question with explicit keyword rules for reproducibility."""
    normalized = " ".join(question.strip().lower().split())
    if not normalized:
        return MarketTaskDecision(
            task_type="general_analysis", route="single_agent",
            requires_clarification=True,
            clarification_question="请说明你想了解的金属品种，以及希望核验的指标或问题。",
            reason="问题为空。",
        )

    has_procurement = any(term in normalized for term in _PROCUREMENT_TERMS)
    has_causal = any(term in normalized for term in _CAUSAL_TERMS)
    has_supply = any(term in normalized for term in _SUPPLY_TERMS)
    has_comparison = any(term in normalized for term in _COMPARISON_TERMS)
    has_summary = any(term in normalized for term in _SUMMARY_TERMS)
    has_numeric_calculation = any(term in normalized for term in _NUMERIC_TERMS)
    has_metal = any(term in normalized for term in _METAL_TERMS)
    has_clarification_reply = "用户补充：" in question

    if has_procurement:
        return MarketTaskDecision(
            task_type="procurement_support", route="fixed_workflow",
            requires_clarification=not has_clarification_reply,
            clarification_question=None if has_clarification_reply else (
                "采购情景需要明确品种和企业约束。请补充目标品种，以及可提供的库存、"
                "日均消耗、采购周期、预算和交付要求；没有的数据可以注明未知。"
            ),
            reason=("已收到采购约束补充，交由固定工作流并标明未知项。"
                    if has_clarification_reply else "采购类问题不能仅凭公开行情形成企业采购结论。"),
        )

    if has_numeric_calculation:
        task_type = "numeric_calculation"
    elif has_causal:
        task_type = "causal_analysis"
    elif has_supply:
        task_type = "supply_demand_analysis"
    elif has_comparison:
        task_type = "price_comparison"
    elif has_summary:
        task_type = "market_summary"
    elif any(term in normalized for term in ("价格", "报价", "行情", "涨跌", "收盘", "现价")):
        task_type = "price_lookup"
    else:
        task_type = "general_analysis"

    broad = has_causal or has_supply or has_comparison or has_summary or has_numeric_calculation
    if (not has_clarification_reply and not has_metal
            and any(term in normalized for term in _VAGUE_TERMS)):
        return MarketTaskDecision(
            task_type=task_type,
            route="fixed_workflow" if broad else "single_agent",
            requires_clarification=True,
            clarification_question="请补充具体金属品种，以及你希望分析价格、库存供需还是其他指标。",
            reason="问题范围过宽，缺少品种或分析目标。",
        )

    return MarketTaskDecision(
        task_type=task_type,
        route="fixed_workflow" if broad else "single_agent",
        reason="命中综合分析关键词。" if broad else "单一事实或单一指标问题。",
    )
