"""Verified metals market dashboard for decision makers."""
from __future__ import annotations

import json
from base64 import b64encode
from datetime import timedelta
from html import escape
from urllib.parse import quote as url_quote
from zoneinfo import ZoneInfo

import altair as alt
import pandas as pd
from mas_platform.settings import load_settings

import streamlit as st
import streamlit.components.v1 as components

from mas_platform.decision import (
    analyze_market_question,
    build_evidence_bundle,
    classify_market_task,
    render_market_workflow_markdown,
    run_market_workflow,
)
from mas_platform.decision.single_agent import render_analysis_markdown
from mas_platform.llm import make_llm_client
from mas_platform.reports.market_feed import MarketFeed, load_market_feed
from mas_platform.reports.market_intelligence import MarketQuote
from mas_platform.reports.market_data import SpotQuote
from mas_platform.reports.news_feed import (
    NEWS_QUERY_MAX_LENGTH,
    NEWS_SEARCH_DAYS,
    IntelligenceCard,
    IntelligenceFeed,
    load_intelligence_feed,
    search_intelligence,
)
from mas_platform.reports.uploaded import parse_date_values


SHANGHAI = ZoneInfo("Asia/Shanghai")
DEFAULT_WATCHLIST = ["铜", "铝", "镍", "锡", "黄金", "白银"]
CATEGORY_ORDER = ["工业基本金属", "新能源与基本金属", "战略小金属", "贵金属", "稀土磁材", "其他金属"]
INDUSTRY_PRODUCT_GROUPS = {
    "基本金属": ["铜", "铝", "铅", "锌", "锡", "镍", "不锈钢"],
    "小贵金属": ["锑", "钨", "钼", "铟", "镓", "锗", "硒", "碲", "镁", "钛", "硅"],
    "贵金属": ["黄金", "白银", "铂", "钯"],
    "稀土": ["氧化镨钕", "镨钕金属", "金属铽", "镝铁合金", "钕铁硼磁材", "金力永磁"],
    "新能源材料": ["碳酸锂", "氢氧化锂", "电解钴", "硫酸镍", "工业硅", "多晶硅"],
    "其他小金属": ["金属镓", "锗", "铋", "铼", "铟", "锆", "钒", "钛"],
}
INDUSTRY_NAV_ROWS = (
    (
        ("基本金属", INDUSTRY_PRODUCT_GROUPS["基本金属"]),
        ("小贵金属", INDUSTRY_PRODUCT_GROUPS["小贵金属"]),
        ("贵金属", INDUSTRY_PRODUCT_GROUPS["贵金属"]),
        ("稀土", INDUSTRY_PRODUCT_GROUPS["稀土"]),
        ("其他小金属", INDUSTRY_PRODUCT_GROUPS["其他小金属"]),
    ),
    (
        ("新能源", INDUSTRY_PRODUCT_GROUPS["新能源材料"]),
        ("黑色金属", ["钢坯", "建筑钢材", "热卷", "冷镀", "铁矿石", "煤焦", "硅钢", "特钢", "国际钢铁", "废钢", "汽车钢"]),
    ),
)
MARKET_CATEGORY_GROUP = {
    "工业基本金属": "基本金属",
    "新能源与基本金属": "基本金属",
    "战略小金属": "小贵金属",
    "贵金属": "贵金属",
    "稀土磁材": "稀土",
    "其他金属": "其他小金属",
}
ELEMENT_SYMBOLS = {
    "铜": "Cu", "铝": "Al", "锌": "Zn", "铅": "Pb", "镍": "Ni", "锡": "Sn",
    "黄金": "Au", "白银": "Ag", "氧化铝": "Al₂O₃",
}


def _date_columns(frame: pd.DataFrame) -> list[str]:
    """Compatibility helper retained for internal-data report tests."""
    candidates = []
    for column in frame.columns:
        parsed = parse_date_values(frame[column], str(column))
        if parsed.notna().any() and parsed.notna().mean() >= 0.8:
            candidates.append(column)
    return candidates


@st.cache_data(ttl=300, show_spinner="正在读取官方行情并计算历史变化……")
def _cached_feed() -> MarketFeed:
    return load_market_feed()


@st.cache_data(ttl=60, show_spinner="正在检索近30天资讯；不足时补充近90天结果……")
def _cached_intelligence() -> IntelligenceFeed:
    return load_intelligence_feed()


def _retain_recent_intelligence(intelligence: IntelligenceFeed) -> IntelligenceFeed:
    """Keep valid recent articles across manual refreshes if discovery dips."""
    backup = st.session_state.get("industry_intelligence_backup", [])
    current = list(intelligence.items)
    existing = {item.source_url for item in current}
    minimum_per_kind = 7
    for kind in ("消息面", "机构观点"):
        count = sum(item.kind == kind for item in current)
        if count >= minimum_per_kind:
            continue
        for item in backup:
            if item.kind != kind or item.source_url in existing:
                continue
            if item.published_at < intelligence.fetched_at - timedelta(days=90):
                continue
            current.append(item)
            existing.add(item.source_url)
            count += 1
            if count >= minimum_per_kind:
                break
    merged = intelligence.model_copy(update={"items": current})
    st.session_state["industry_intelligence_backup"] = current
    return merged


@st.cache_resource(show_spinner=False)
def _cached_market_llm():
    """Build the configured DeepSeek-compatible client for the P0 baseline."""
    return make_llm_client(load_settings().llm)


def _navigate_to(page: str, **params: str) -> None:
    """Switch views using session state; URL mutations can desync reruns."""
    st.session_state["active_page"] = page
    st.session_state["scroll_to_top"] = True
    st.session_state["active_symbol"] = params.get("symbol", "")
    st.rerun()


def _theme() -> None:
    st.markdown(
        """
        <style>
        :root { --navy:#092a42; --blue:#174d6c; --ink:#0a2030; --muted:#6c8396; --line:#dbe5ec; --up:#c8372d; --down:#087d63; }
        .stApp { background:#f6f8fa; color:var(--ink); }
        .block-container { max-width:1500px; padding:0 1.7rem 3rem; }
        [data-testid="stHeader"] { background:transparent; }
        /* Streamlit keeps its toolbar fixed over the first content row. Keep
           subpage navigation buttons below that hit-test area. */
        .st-key-return_to_dashboard, .st-key-industry_to_dashboard, .st-key-news_to_dashboard { margin-top:3.5rem !important; }
        .hero { margin:0 -1.7rem; padding:28px max(2rem,calc((100vw - 1440px)/2)) 23px; background:linear-gradient(118deg,#08283f,#1b5776); color:white; }
        .hero-main { display:flex; justify-content:space-between; gap:30px; align-items:flex-start; }
        .eyebrow { color:#86c9ee; font-size:.78rem; letter-spacing:.19em; font-weight:800; }
        .hero h1 { color:white; margin:.28rem 0 .28rem; font-size:2.25rem; letter-spacing:-.04em; }
        .hero-copy { color:#c5e1ef; font-size:.98rem; }
        .hero-date { text-align:right; padding-left:30px; border-left:1px solid rgba(255,255,255,.24); min-width:190px; }
        .hero-date b { display:block; font-size:3.2rem; line-height:1; letter-spacing:-.06em; }
        .hero-date span { color:#8bc5e5; letter-spacing:.1em; }
        .meta { margin-top:18px; padding-top:14px; border-top:1px solid rgba(255,255,255,.2); display:flex; gap:26px; flex-wrap:wrap; color:#8bc5e5; font-size:.84rem; }
        .meta strong { color:white; }
        .status { display:inline-block; padding:2px 9px; border-radius:999px; background:rgba(64,184,139,.2); color:#c6f5e4; }
        .summary-strip { margin:17px 0 13px; background:white; border:1px solid var(--line); border-left:5px solid #174d6c; border-radius:10px; padding:14px 18px; color:#40596d; }
        .summary-strip strong { color:#0a2030; }
        .source-warning { margin-bottom:14px; padding:10px 14px; border:1px solid #ecd39c; border-radius:10px; background:#fff7e8; color:#765019; font-size:.86rem; }
        .section-title { display:flex; justify-content:space-between; align-items:flex-end; margin-top:18px; margin-bottom:7px; }
        .section-title h3 { margin:0; font-size:1.08rem; }
        .section-title span { color:#7890a3; font-size:.78rem; }
        .pending { padding:13px 16px; border:1px dashed #b9c9d4; border-radius:10px; background:#f8fafb; color:#637b8e; font-size:.85rem; }
        div[data-testid="stMetric"] { background:white; border:1px solid var(--line); border-radius:12px; padding:12px 14px; box-shadow:0 5px 16px rgba(15,52,78,.035); }
        div[data-testid="stDataFrame"] { border:1px solid var(--line); border-radius:12px; overflow:hidden; background:white; }
        .source-card { padding:12px 14px; background:#f3f7fa; border:1px solid #dce6ed; border-radius:10px; line-height:1.65; }
        .formula { padding:10px 12px; background:#fff8eb; border-radius:8px; color:#6f5128; font-size:.84rem; }
        .market-cards { display:grid; grid-template-columns:repeat(4,minmax(0,1fr)); gap:12px; margin:18px 0 14px; }
        .market-card { position:relative; min-height:128px; overflow:hidden; padding:16px 17px; border:1px solid var(--line); border-radius:14px; background:linear-gradient(145deg,#fff,#f8fbfd); box-shadow:0 8px 24px rgba(15,52,78,.045); }
        .market-card .label { color:#70889a; font-size:.78rem; font-weight:700; letter-spacing:.05em; }
        .market-card .metal { display:flex; align-items:baseline; gap:8px; margin-top:8px; }
        .market-card .metal strong { color:#102b3e; font-size:1.35rem; }
        .market-card .symbol { color:#7892a5; font:700 1rem ui-monospace,SFMono-Regular,monospace; }
        .market-card .price { margin-top:7px; color:#173f57; font-size:.92rem; font-weight:750; }
        .market-card .delta { margin-top:5px; font-size:.88rem; font-weight:750; }
        .market-card.up .delta { color:var(--up); } .market-card.down .delta { color:var(--down); }
        .market-card svg { position:absolute; right:10px; bottom:8px; width:44%; height:46px; opacity:.85; }
        .market-card path { fill:none; stroke-width:2.2; stroke-linecap:round; stroke-linejoin:round; stroke-dasharray:240; stroke-dashoffset:240; animation:draw-line 1.15s cubic-bezier(.2,.7,.2,1) forwards; }
        .market-card.up path { stroke:var(--up); } .market-card.down path { stroke:var(--down); } .market-card.neutral path { stroke:#1d6688; }
        .change-grid { display:grid; grid-template-columns:repeat(4,minmax(0,1fr)); gap:12px; margin:8px 0 16px; }
        .change-card { padding:14px 16px; border:1px solid var(--line); border-radius:12px; background:white; }
        .change-card .period { color:#405667; font-size:.84rem; font-weight:650; }
        .change-card .value { margin-top:6px; font-size:1.65rem; line-height:1.15; font-weight:750; letter-spacing:-.035em; }
        .change-card.up .value { color:var(--up); } .change-card.down .value { color:var(--down); } .change-card.neutral .value { color:#607d90; }
        .intel-head { display:flex; align-items:flex-end; justify-content:space-between; gap:18px; margin:30px 0 12px; padding-top:20px; border-top:1px solid var(--line); }
        .intel-head h2 { margin:0; color:#102b3e; font-size:1.38rem; letter-spacing:-.025em; }
        .intel-head p { margin:5px 0 0; color:#70889a; font-size:.86rem; }
        .intel-count { color:#315d77; font-size:.8rem; white-space:nowrap; }
        html:has(.industry-metal-nav), body:has(.industry-metal-nav) { overflow:hidden !important; }
        [data-testid="stMain"]:has(.industry-metal-nav) { overflow:hidden !important; }
        [data-testid="stMainBlockContainer"]:has(.industry-metal-nav) { height:calc(100vh - 3rem); overflow:hidden !important; padding-bottom:0 !important; }
        .st-key-industry_to_dashboard { position:fixed !important; top:3.3rem; right:max(1.7rem,calc((100vw - 1500px)/2 + 1.7rem)); margin:0 !important; z-index:1001; }
        [data-testid="stMainBlockContainer"]:has(.industry-metal-nav) .intel-head { align-items:center; margin:0 0 8px; padding-top:4px; border-top:0; }
        .industry-metal-nav { position:static; z-index:2; margin:10px 0 12px; padding-top:4px; border-top:1px dashed #cbd6df; background:#f6f8fa; }
        .industry-metal-nav-spacer { display:none; }
        .industry-metal-nav-row { display:flex; align-items:center; gap:22px; min-height:46px; padding:7px 4px; overflow-x:auto; border-bottom:1px dashed #cbd6df; white-space:nowrap; scrollbar-width:thin; }
        .industry-metal-group { display:inline-flex; align-items:center; gap:17px; flex:none; }
        .industry-metal-group + .industry-metal-group { border-left:1px solid #d5dee6; padding-left:22px; }
        .industry-metal-group-title { color:#25384c; font-size:.92rem; font-weight:800; }
        .industry-metal-link { color:#34465b !important; font-size:.91rem; font-weight:550; text-decoration:none !important; transition:color .15s ease; }
        .industry-metal-link:hover, .industry-metal-link.active { color:#d12e35 !important; font-weight:800; }
        .industry-metric-link { display:block; margin:0 0 8px; padding:9px 11px; border-left:3px solid transparent; border-radius:6px; color:#34465b !important; background:#fff; text-decoration:none !important; }
        .industry-metric-link:hover { border-left-color:#d12e35; color:#d12e35 !important; background:#f2f6f8; }
        [id^="industry-metric-"] { scroll-margin-top:16px; }
        .stHorizontalBlock:has(a.industry-metric-link) { align-items:flex-start; }
        .stHorizontalBlock:has(a.industry-metric-link) > [data-testid="stColumn"]:first-child { position:fixed !important; top:15.5rem; left:max(1.7rem,calc((100vw - 1500px)/2 + 1.7rem)); width:clamp(190px,20.7vw,306px); max-height:calc(100vh - 16.5rem); overflow-y:auto; z-index:5; }
        .stHorizontalBlock:has(a.industry-metric-link) > [data-testid="stColumn"]:nth-child(2) { position:fixed !important; top:15rem; bottom:1rem; left:calc(max(1.7rem,(100vw - 1500px)/2 + 1.7rem) + clamp(190px,20.7vw,306px) + 12px); right:max(1.7rem,calc((100vw - 1500px)/2 + 1.7rem)); width:auto !important; min-width:0; overflow-y:auto; overflow-x:hidden; padding:1.2rem clamp(1.25rem,3.6vw,3.4rem) 2rem 1.4rem; box-sizing:border-box; z-index:4; }
        @media (max-width: 700px) { .industry-metal-nav-row { gap:14px; } .industry-metal-group { gap:12px; } .industry-metal-group + .industry-metal-group { padding-left:14px; } }
        @media (max-width: 700px) { [data-testid="stMainBlockContainer"]:has(.industry-metal-nav) { height:calc(100vh - 2rem); } .industry-metal-nav-row { gap:10px; } .industry-metal-group { gap:8px; } .stHorizontalBlock:has(a.industry-metric-link) > [data-testid="stColumn"]:first-child { top:12rem; left:.7rem; width:calc(100vw - 1.4rem); max-height:20vh; } .stHorizontalBlock:has(a.industry-metric-link) > [data-testid="stColumn"]:nth-child(2) { top:15rem; left:.7rem; right:.7rem; bottom:.5rem; padding:1rem; } }
        .intel-card { margin-bottom:10px; padding:15px 16px 14px; border:1px solid var(--line); border-left:4px solid #587b90; border-radius:12px; background:white; box-shadow:0 5px 16px rgba(15,52,78,.03); transition:transform .16s ease,box-shadow .16s ease,border-color .16s ease; }
        .intel-card:hover { transform:translateY(-1px); box-shadow:0 9px 24px rgba(15,52,78,.07); border-color:#b8cbd7; }
        .intel-card.policy { border-left-color:#9a603c; } .intel-card.export { border-left-color:#be4537; }
        .intel-card.supply { border-left-color:#16816e; } .intel-card.standard { border-left-color:#3a7091; }
        .intel-card.market-news { border-left-color:#b56b2a; }
        .intel-card.global { border-left-color:#486aaf; } .intel-card.risk { border-left-color:#7656a9; }
        .intel-card.resource { border-left-color:#3f7488; }
        .intel-meta { display:flex; align-items:center; gap:8px; flex-wrap:wrap; margin-bottom:8px; color:#7890a3; font-size:.76rem; }
        .intel-tag { padding:2px 8px; border-radius:999px; background:#edf3f6; color:#31566e; font-weight:750; }
        .source-state { display:inline-flex; align-items:center; gap:5px; }
        .source-state::before { content:""; width:6px; height:6px; border-radius:50%; background:#1e9474; }
        .source-state.offline::before { background:#c54438; }
        .intel-title { color:#102b3e !important; font-size:1rem; font-weight:800; line-height:1.45; text-decoration:none !important; }
        .intel-title:hover { color:#17628b !important; }
        .intel-takeaway { margin:7px 0 10px; color:#496274; font-size:.88rem; line-height:1.65; }
        .intel-affected { color:#7890a3; font-size:.76rem; }
        .intel-page-status { padding-top:8px; color:#70889a; text-align:center; font-size:.82rem; }
        .st-key-agent-answer [data-testid="stMarkdownContainer"] { font-size:1rem !important; line-height:1.6; }
        .st-key-agent-answer [data-testid="stMarkdownContainer"] :is(p,ul,ol,li,blockquote,pre,code,table,th,td) { font-size:1rem !important; line-height:1.6; }
        .st-key-agent-answer [data-testid="stMarkdownContainer"] :is(h1,h2,h3,h4,h5,h6) { font-size:1rem !important; line-height:1.5; margin:.7em 0 .3em; }
        .agent-fab { position:fixed; right:28px; bottom:26px; z-index:999; display:flex; align-items:center; gap:9px; padding:13px 19px; border:1px solid #b7d5e4; border-radius:999px; background:#0c3b57; color:white !important; text-decoration:none !important; font-weight:750; box-shadow:0 10px 28px rgba(9,42,66,.24); transition:transform .16s ease,background .16s ease; }
        .agent-fab:hover { transform:translateY(-2px); background:#145575; }
        .st-key-open_agent_page { position:fixed !important; right:28px; bottom:26px; z-index:999; width:auto !important; }
        .st-key-open_agent_page button { border:1px solid #b7d5e4; border-radius:999px; background:#0c3b57; color:white; font-weight:750; box-shadow:0 10px 28px rgba(9,42,66,.24); }
        .agent-page-head { margin:8px 0 20px; padding:24px 28px; border:1px solid var(--line); border-radius:16px; background:linear-gradient(125deg,#fff,#edf5f9); }
        .agent-page-head h1 { margin:0 0 7px; color:#102b3e; font-size:1.8rem; }
        .agent-page-head p { margin:0; color:#627b8d; }
        @media (max-width:760px) { .agent-fab { right:14px; bottom:14px; padding:11px 15px; } .st-key-open_agent_page { right:14px; bottom:14px; } }
        @keyframes draw-line { to { stroke-dashoffset:0; } }
        @media (prefers-reduced-motion:reduce) { .market-card path { animation:none; stroke-dashoffset:0; } }
        .up-text { color:var(--up); } .down-text { color:var(--down); }
        @media (max-width:760px) {
          .block-container { padding:0 .75rem 2rem; }
          .hero { margin:0 -.75rem; padding:23px 16px; }
          .hero-main { display:block; }
          .hero-date { border:0; padding:14px 0 0; text-align:left; }
          .hero-date b { font-size:2rem; }
          .market-cards { grid-template-columns:repeat(2,minmax(0,1fr)); }
          .change-grid { grid-template-columns:repeat(2,minmax(0,1fr)); }
        }
        </style>
        """,
        unsafe_allow_html=True,
    )


def _percent(value: float | None) -> str:
    if value is None:
        return "—"
    return f"{value:+.2f}%" if value else "0.00%"


def _movement_tone(value: float | None) -> str:
    if value is None or value == 0:
        return "neutral"
    return "up" if value > 0 else "down"


def _sparkline_uri(values: list[float], change: float | None) -> str:
    tone = _movement_tone(change)
    color = {"up": "#c8372d", "down": "#087d63", "neutral": "#607d90"}[tone]
    points = _sparkline(values)
    path = " L ".join(points.split())
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" width="190" height="42" viewBox="0 0 100 44" '
        'preserveAspectRatio="none">'
        f'<path d="M {path}" fill="none" stroke="{color}" stroke-width="2.4" '
        'stroke-linecap="round" stroke-linejoin="round"/>'
        f'<circle cx="100" cy="{points.split()[-1].split(",")[1]}" r="2.7" fill="white" '
        f'stroke="{color}" stroke-width="2"/></svg>'
    )
    return "data:image/svg+xml;base64," + b64encode(svg.encode()).decode()


def _quote_frame(quotes: list[MarketQuote]) -> pd.DataFrame:
    return pd.DataFrame([{
        "品种": quote.name,
        "规格 / 合约": quote.contract or quote.specification,
        "最新价": quote.price,
        "单位": quote.unit,
        "日": quote.day_change,
        "周": quote.week_change,
        "3个月": quote.three_month_change,
        "同比": quote.year_change,
        "近三个月周度走势": _sparkline_uri(quote.trend, quote.day_change),
        "一句话要点": quote.signal,
        "状态": quote.data_status,
    } for quote in quotes])


def _change_cards(quote: MarketQuote) -> str:
    periods = [
        ("日", quote.day_change),
        ("周", quote.week_change),
        ("3个月", quote.three_month_change),
        ("同比", quote.year_change),
    ]
    cards = []
    for label, value in periods:
        cards.append(
            f'<div class="change-card {_movement_tone(value)}">'
            f'<div class="period">{label}</div>'
            f'<div class="value">{escape(_percent(value))}</div></div>'
        )
    return '<div class="change-grid">' + "".join(cards) + "</div>"


def _source_dialog(quote: MarketQuote) -> None:
    @st.dialog(f"{quote.name} · 数据来源与口径", width="large")
    def dialog() -> None:
        st.markdown(
            f"<div class='source-card'><strong>{escape(quote.source)}</strong><br>"
            f"{escape(quote.market_type)} · {escape(quote.price_kind)} · "
            f"{escape(quote.contract or quote.specification)}<br>"
            f"行情时间：{quote.updated_at.astimezone(SHANGHAI):%Y-%m-%d %H:%M:%S} · "
            f"状态：{escape(quote.data_status)}</div>",
            unsafe_allow_html=True,
        )
        left, middle, right = st.columns(3)
        left.metric("最新价", f"{quote.price:,.2f} {quote.unit}", _percent(quote.day_change), delta_color="inverse")
        middle.metric("当日最高 / 最低", f"{quote.high:,.2f}" if quote.high is not None else "—", f"最低 {quote.low:,.2f}" if quote.low is not None else "—", delta_color="off")
        right.metric("成交量 / 持仓量", f"{quote.volume:,.0f} 手" if quote.volume is not None else "—", f"持仓 {quote.open_interest:,.0f}" if quote.open_interest is not None else "—", delta_color="off")

        if quote.trend and len(quote.trend_dates) == len(quote.trend):
            history = pd.DataFrame({
                "日期": [day.isoformat() for day in quote.trend_dates],
                "价格": quote.trend,
            }).replace([float("inf"), -float("inf")], float("nan")).dropna().sort_values("日期")
            if history.empty:
                st.info("暂无可核验的历史日期和价格。")
            else:
                _render_price_history(history, quote.unit)
        else:
            st.info("暂无可核验的历史日期和价格。")

        st.markdown("#### 变化率")
        st.markdown(_change_cards(quote), unsafe_allow_html=True)
        st.markdown(f"<div class='formula'><strong>计算口径：</strong>{escape(quote.calculation_note or '以数据源公布口径为准。')}</div>", unsafe_allow_html=True)
        link_a, link_b = st.columns(2)
        if quote.source_url:
            link_a.link_button("打开官方行情页面", quote.source_url, use_container_width=True)
        if quote.methodology_url:
            link_b.link_button("查看来源说明", quote.methodology_url, use_container_width=True)
        if st.button("查看该品种关联的产业链数据", key=f"industry-{quote.symbol}"):
            _navigate_to("industry", symbol=quote.name)
        raw_record = {
            "品种": quote.name, "元素符号": ELEMENT_SYMBOLS.get(quote.name, ""),
            "合约": quote.contract, "最新价": quote.price, "单位": quote.unit,
            "最高价": quote.high, "最低价": quote.low, "成交量": quote.volume,
            "持仓量": quote.open_interest, "更新时间": quote.updated_at.isoformat(),
            # Stay compatible with an already-running process that imported the
            # pre-migration MarketQuote model before raw_source_url was added.
            "来源": quote.source, "机器接口": getattr(quote, "raw_source_url", ""),
        }
        with st.expander("查看本品种结构化原始字段"):
            st.json(raw_record)
            st.download_button(
                "下载本品种 JSON",
                json.dumps(raw_record, ensure_ascii=False, indent=2),
                file_name=f"{quote.name}-{quote.contract}.json",
                mime="application/json",
                use_container_width=True,
            )
        st.caption("原始链接用于交叉核验。交易所数据可能在结算完成后更新，页面以来源时间戳为准。")
    dialog()


def _render_price_history(history: pd.DataFrame, unit: str) -> None:
    last = len(history) - 1
    tick_count = min(len(history), 5)
    ticks = [history["日期"].iloc[round(i * last / max(1, tick_count - 1))] for i in range(tick_count)]
    date = alt.X("日期:O", axis=alt.Axis(values=ticks, labelAngle=0, labelOverlap="greedy"))
    price = alt.Y("价格:Q", title=f"价格（{unit}）", scale=alt.Scale(zero=False), axis=alt.Axis(orient="right"))
    tooltip = [alt.Tooltip("日期:O"), alt.Tooltip("价格:Q", title=f"价格（{unit}）", format=",.10~f")]
    hover = alt.selection_point(fields=["日期"], nearest=True, on="pointermove, click", clear="pointerout", empty=False)
    base = alt.Chart(history).encode(x=date, y=price)
    curve = base.mark_line(color="#087d63", point=True).encode(tooltip=tooltip)
    selector = base.mark_point(opacity=0).add_params(hover)
    crosshair = alt.Chart(history).mark_rule(color="#627b8d", strokeDash=[4, 4]).encode(
        x=date, tooltip=tooltip,
    ).transform_filter(hover)
    marker = base.mark_point(color="#087d63", filled=True, size=75).encode(
        opacity=alt.condition(hover, alt.value(1), alt.value(0)),
    )
    st.altair_chart((curve + selector + crosshair + marker).properties(height=260), use_container_width=True)


def _render_group(category: str, quotes: list[MarketQuote]) -> MarketQuote | None:
    st.markdown(
        f"<div class='section-title'><h3>{escape(category)}</h3><span>{len(quotes)} 个品种 · 点击任意一行查看来源</span></div>",
        unsafe_allow_html=True,
    )
    frame = _quote_frame(quotes)
    def movement_style(value: object) -> str:
        if not isinstance(value, (int, float)) or pd.isna(value) or value == 0:
            return "color:#607d90;font-weight:650"
        return "color:#c8372d;font-weight:700" if value > 0 else "color:#087d63;font-weight:700"

    styled_frame = frame.style.map(
        movement_style,
        subset=["日", "周", "3个月", "同比"],
    )
    event = st.dataframe(
        styled_frame,
        key=f"market-{category}",
        width="stretch",
        height=min(72 + len(frame) * 42, 330),
        hide_index=True,
        on_select="rerun",
        selection_mode="single-row",
        column_config={
            "品种": st.column_config.TextColumn(width="small"),
            "规格 / 合约": st.column_config.TextColumn(width="medium"),
            "最新价": st.column_config.NumberColumn(format="localized", width="small"),
            "单位": st.column_config.TextColumn(width="small"),
            "日": st.column_config.NumberColumn(format="%+.2f%%", width="small"),
            "周": st.column_config.NumberColumn(format="%+.2f%%", width="small"),
            "3个月": st.column_config.NumberColumn(format="%+.2f%%", width="small"),
            "同比": st.column_config.NumberColumn(format="%+.2f%%", width="small"),
            "近三个月周度走势": st.column_config.ImageColumn(width="medium", help="红色为上涨，绿色为下跌，蓝灰为持平"),
            "一句话要点": st.column_config.TextColumn(width="large"),
            "状态": st.column_config.TextColumn(width="small"),
        },
    )
    selected_rows = event.selection.rows
    if selected_rows:
        return quotes[selected_rows[0]]
    return None


def _sparkline(values: list[float]) -> str:
    if len(values) < 2:
        return ""
    low, high = min(values), max(values)
    span = high - low or 1
    points = []
    for index, value in enumerate(values):
        x = index * 100 / (len(values) - 1)
        y = 38 - (value - low) * 32 / span
        points.append(f"{x:.1f},{y:.1f}")
    return " ".join(points)


def _summary_card(label: str, quote: MarketQuote, detail: str, tone: str) -> str:
    symbol = escape(ELEMENT_SYMBOLS.get(quote.name, quote.symbol.split(":")[-1][:2]))
    return (
        f'<article class="market-card {tone}"><div class="label">{escape(label)}</div>'
        f'<div class="metal"><strong>{escape(quote.name)}</strong><span class="symbol">{symbol}</span></div>'
        f'<div class="price">{quote.price:,.2f} {escape(quote.unit)}</div>'
        f'<div class="delta">{escape(detail)}</div>'
        f'<svg viewBox="0 0 100 44" preserveAspectRatio="none" aria-hidden="true"><path d="M '
        + " L ".join(_sparkline(quote.trend).split()) + '"/></svg></article>'
    )


def _market_summary(quotes: list[MarketQuote]) -> None:
    if not quotes:
        return
    strongest = max(quotes, key=lambda quote: quote.day_change)
    weakest = min(quotes, key=lambda quote: quote.day_change)
    active = max(quotes, key=lambda quote: quote.volume or 0)
    cards = [
        _summary_card("今日领涨", strongest, _percent(strongest.day_change), _movement_tone(strongest.day_change)),
        _summary_card("今日领跌", weakest, _percent(weakest.day_change), _movement_tone(weakest.day_change)),
        _summary_card("成交最活跃", active, f"{active.volume:,.0f} 手" if active.volume is not None else "—", _movement_tone(active.day_change)),
        _summary_card("行情覆盖", quotes[0], f"{len(quotes)} 个品种 · 全部可追溯", "neutral"),
    ]
    st.markdown('<section class="market-cards">' + "".join(cards) + "</section>", unsafe_allow_html=True)


def _spot_display_quote(quote: SpotQuote) -> MarketQuote:
    """Map a normalized spot snapshot into the same row contract as futures."""
    return MarketQuote(
        symbol=quote.symbol,
        name=quote.name,
        specification=quote.specification or "公开周报周均价",
        price=quote.price,
        unit=quote.unit,
        day_change=quote.day_change if quote.day_change is not None else 0.0,
        week_change=quote.week_change if quote.week_change is not None else 0.0,
        month_change=quote.month_change or 0.0,
        year_change=quote.year_change,
        trend=quote.trend,
        trend_dates=quote.trend_dates,
        signal=("现货公开日度行情；趋势来自最近7天公开序列。" if quote.trend else
                "现货周均价快照；当前没有连续历史序列，趋势线仅表示单期快照。"),
        source=quote.source_name,
        source_url=quote.source_url,
        updated_at=quote.as_of,
        category="稀土磁材",
        market_type="现货",
        price_kind=quote.quote_type,
        methodology_url=quote.source_url,
        calculation_note=("公开日度行情的日涨跌和最近7天变化；更长周期历史未向游客开放。" if quote.trend else
                          "公开周报公布的周度均价；日/周/三个月变化未在来源中提供，因此不填充推算值。"),
        data_status="快照",
    )


def _display_quotes(feed: MarketFeed) -> list[MarketQuote]:
    """Return only quotes backed by a real multi-point trend sequence."""
    futures = [quote for quote in feed.quotes if len(quote.trend) >= 2]
    spots = [
        _spot_display_quote(quote)
        for quote in getattr(feed, "spot_quotes", [])
        if (len(quote.trend) >= 2 and len(quote.trend_dates) == len(quote.trend)
            and quote.day_change is not None and quote.week_change is not None)
    ]
    return futures + spots


def _agent_evidence_context(feed: MarketFeed) -> str:
    """Create a compact, source-labelled context for the basic web agent."""
    quotes = _display_quotes(feed)
    quote_lines = [
        f"- {quote.name}: {quote.price:,.2f} {quote.unit}; market={quote.market_type}; "
        f"day_change={quote.day_change}; status={quote.data_status}; source={quote.source}; "
        f"url={quote.source_url}"
        for quote in quotes[:40]
    ]
    industry_lines = [
        f"- {item.metric}: {item.value} {item.unit}; period={item.period}; "
        f"source={item.source_name}; url={item.source_url}"
        for item in (feed.operating_metrics + feed.inventory_metrics)
    ]
    return "\n".join([
        "## Verified market context",
        f"Data time: {feed.as_of.isoformat()}; mode: {feed.mode}; source status: {feed.message or 'available'}.",
        *quote_lines,
        "## Industry-chain context",
        *(industry_lines or ["- No verified industry-chain observations are available."]),
        "## Agent boundary",
        "Use only the evidence above. Distinguish official futures close, public spot snapshot, weekly average, and industry indicators. Do not invent missing inventory, prices, or procurement constraints. Give source URLs when making a factual claim. Do not issue a binding purchase instruction.",
    ])


def _render_agent_page(feed: MarketFeed) -> None:
    """Render the stateless, single-agent evidence-grounded baseline."""
    back, _ = st.columns([1, 5])
    if back.button("← 返回行情首页", key="return_to_dashboard"):
        _navigate_to("dashboard")
    st.markdown(
        "<section class='agent-page-head'><h1>AI 决策助手</h1>"
        "<p>每轮分析使用固定行情快照，结论附证据引用；回答区分事实、推断和缺失证据。</p></section>",
        unsafe_allow_html=True,
    )
    st.caption(f"数据时点：{feed.as_of.astimezone(SHANGHAI):%Y-%m-%d %H:%M} · {feed.freshness_label} · 分析结果需人工复核，不构成采购指令。")
    st.caption("P1 固定分析流程：简单事实问答保留 P0 基线；综合、数值运算和采购情景进入可追踪工作流。")

    history = st.session_state.setdefault("web_agent_messages", [])
    prompt = st.chat_input("询问金属行情、产业链变化或需要核验的证据……")
    if prompt:
        pending_question = st.session_state.pop("pending_market_question", None)
        effective_question = (
            f"原问题：{pending_question}\n用户补充：{prompt}" if pending_question else prompt
        )
        history.append({"role": "user", "content": prompt})
        try:
            evidence = build_evidence_bundle(feed)
            decision = classify_market_task(effective_question)
            if decision.requires_clarification:
                answer = decision.clarification_question or "请补充希望分析的品种和指标。"
                st.session_state["pending_market_question"] = effective_question
                run_data = None
            else:
                with st.spinner("AI 助手正在整理市场证据……"):
                    llm = _cached_market_llm()
                    if decision.route == "fixed_workflow":
                        run = run_market_workflow(effective_question, evidence, llm)
                        answer = render_market_workflow_markdown(run, evidence)
                    else:
                        run = analyze_market_question(effective_question, evidence, llm)
                        answer = render_analysis_markdown(run, evidence)
                run_data = run.model_dump(mode="json")
            evidence_data = [record.model_dump(mode="json") for record in evidence.records]
            routing_data = decision.model_dump(mode="json")
        except Exception as exc:
            answer = f"助手暂时无法运行：{type(exc).__name__}: {exc}"
            run_data, evidence_data, routing_data = None, [], None
        history.append({
            "role": "assistant", "content": answer,
            "run": run_data, "evidence": evidence_data, "routing": routing_data,
        })

    if not history:
        st.info("可以从一个具体问题开始，例如：铜价近期变化有哪些可核验的证据？")
    for item in history:
        with st.chat_message(item["role"]):
            st.markdown(item["content"])
            run_data = item.get("run")
            routing = item.get("routing")
            if item["role"] == "assistant" and routing:
                route_label = "固定工作流" if routing["route"] == "fixed_workflow" else "单 Agent 基线"
                st.caption(f"任务分类：{routing['task_type']} · 路由：{route_label} · {routing['reason']}")
            if item["role"] == "assistant" and run_data:
                usage = run_data.get("usage", {})
                st.caption(
                    f"{run_data['provider']} / {run_data['model']} · {run_data['prompt_version']} "
                    f"(prompt {run_data['prompt_hash'][:12]}) · "
                    f"snapshot {run_data['snapshot_id']} · {run_data['latency_s']:.2f}s · "
                    f"tokens {usage.get('total_tokens', 'n/a')} · run {run_data['run_id']}"
                )
                with st.expander("查看本次证据快照"):
                    records = item.get("evidence", [])
                    used_ids = {
                        evidence_id
                        for claim in (run_data.get("analysis") or {}).get("claims", [])
                        for evidence_id in claim.get("evidence_ids", [])
                    }
                    used_ids.update(
                        (run_data.get("analysis") or {}).get("summary", {}).get("evidence_ids", [])
                    )
                    st.caption(
                        f"快照共 {len(records)} 条记录；答案引用 {len(used_ids)} 个证据 ID。"
                        "先显示答案实际引用的记录。"
                    )
                    for record in sorted(
                        records,
                        key=lambda value: (value["evidence_id"] not in used_ids, value["kind"], value["evidence_id"]),
                    ):
                        facts = record.get("facts", {})
                        observed = record.get("observed_at", "未知")
                        fetched = record.get("fetched_at") or "未提供"
                        name = facts.get("name") or facts.get("symbol") or facts.get("metric") or facts.get("company") or "证据记录"
                        cited = "已引用" if record["evidence_id"] in used_ids else "未引用"
                        label = f"{cited} · {name} · {record['evidence_id']}"
                        with st.expander(label):
                            st.caption(f"类型：{record['kind']} · 来源：{record['source_name']}")
                            st.caption(f"观察时间：{observed} · 抓取时间：{fetched}")
                            if record.get("source_url"):
                                st.markdown(f"[打开原始来源]({record['source_url']})")
                            else:
                                st.caption("未提供原始来源链接。")
                            if record.get("quality"):
                                st.markdown("**数据质量与口径元数据**")
                                st.json(record["quality"], expanded=False)
                            st.markdown("**本条记录的原始结构化事实**")
                            st.json(facts, expanded=False)
                if run_data.get("workflow_version"):
                    with st.expander("查看固定工作流执行轨迹"):
                        st.caption(
                            f"{run_data['workflow_version']} · 修订次数 {run_data.get('revision_count', 0)} · "
                            f"Reviewer：{('通过' if (run_data.get('review') or {}).get('approved') else '未通过/未完成')}"
                        )
                        for stage in run_data.get("stage_trace", []):
                            st.markdown(
                                f"- **{stage['stage']}**：{stage['status']} · "
                                f"{stage['latency_s']:.2f}s · {stage.get('usage', {}).get('total_tokens', 0)} tokens"
                                + (f" · {stage['error']}" if stage.get("error") else "")
                            )


def _quality_label(quality: object) -> str:
    source_level = getattr(quality, "source_level", "unknown")
    authorization = getattr(quality, "authorization", "unknown")
    freshness = getattr(quality, "freshness", "unknown")
    return f"{source_level}/{authorization}/{freshness}"


def _render_industry_summary(feed: MarketFeed, intelligence: IntelligenceFeed) -> None:
    """Keep the dashboard compact while separating data and article summaries."""
    st.markdown(
        "<div class='intel-head'><div><h2>产业链数据摘要</h2></div></div>",
        unsafe_allow_html=True,
    )
    if st.button("查看产业链数据详情 →", key="open_industry_detail", type="secondary"):
        _navigate_to("industry")

    online_items = [item for item in intelligence.items if item.available]
    st.markdown(
        "<div class='intel-head'><div><h2>产业链资讯与机构观点</h2>"
        "<p>默认展示稀土与战略小金属动态，也可联网搜索其他品种、企业或政策。</p></div></div>",
        unsafe_allow_html=True,
    )
    keyword = _news_search_form("intelligence_summary_search")
    if keyword:
        st.session_state["intelligence_search_keyword"] = keyword
        _navigate_to("news")
    section_specs = [
        ("实时热门资讯", "消息面", "industry_news_page", "市场动态、供应变化与政策消息"),
        ("行业分析（专家分析）", "机构观点", "industry_analysis_page", "来源或标题标记研究、报告、预测或分析观点"),
    ]
    page_size = 4
    section_columns = st.columns(2, gap="medium")
    for column, (heading, kind, state_key, subtitle) in zip(section_columns, section_specs):
        with column:
            items = [item for item in online_items if item.kind == kind]
            st.markdown(
                f"<div class='section-title'><h3>{heading}</h3><span>{subtitle}</span></div>",
                unsafe_allow_html=True,
            )
            if not items:
                st.info(f"暂无可展示的{heading}。")
                continue

            page_count = max(1, (len(items) + page_size - 1) // page_size)
            page = min(int(st.session_state.get(state_key, 0)), page_count - 1)
            st.session_state[state_key] = page
            visible_items = items[page * page_size:(page + 1) * page_size]
            for item in visible_items:
                st.markdown(_intelligence_card(item), unsafe_allow_html=True)

            previous, page_status, next_page = st.columns([1, 1.6, 1])
            with previous:
                if st.button("← 上一页", key=f"{state_key}_previous", disabled=page == 0, use_container_width=True):
                    st.session_state[state_key] = page - 1
                    st.rerun()
            with page_status:
                st.markdown(
                    f"<div class='intel-page-status'>第 {page + 1} / {page_count} 页 · 共 {len(items)} 条</div>",
                    unsafe_allow_html=True,
                )
            with next_page:
                if st.button("下一页查看更多 →", key=f"{state_key}_next", disabled=page + 1 >= page_count, use_container_width=True):
                    st.session_state[state_key] = page + 1
                    st.rerun()


def _render_industry_chain(feed: MarketFeed, selected_symbol: str = "") -> None:
    """Render categorized, source-linked records on their own detail page."""
    if st.button("← 返回行情首页", key="industry_to_dashboard"):
        _navigate_to("dashboard")
    st.markdown(
        "<div class='intel-head'><div><h2>产业链数据详情</h2>"
        "<p>按金属品种归类；结构化指标保留统计口径、质量和来源链接。</p></div>"
        "<div class='intel-count'>公开数据优先 · 缺失项明确标注</div></div>",
        unsafe_allow_html=True,
    )
    records_by_product: dict[str, dict[str, list[object]]] = {}
    product_by_symbol = {
        "cu": "铜", "al": "铝", "zn": "锌", "pb": "铅", "ni": "镍", "sn": "锡",
        "NdFeB": "钕铁硼磁材", "铜": "铜", "铝": "铝", "锌": "锌",
        "铅": "铅", "镍": "镍", "锡": "锡",
    }
    for quote in _display_quotes(feed):
        product = quote.name
        records_by_product.setdefault(product, {"price": [], "inventory": [], "rate": [], "peer": []})["price"].append(quote)
    for metric in getattr(feed, "inventory_metrics", []):
        product = product_by_symbol.get(metric.symbol, metric.metric)
        records_by_product.setdefault(product, {"price": [], "inventory": [], "rate": [], "peer": []})["inventory"].append(metric)
    for metric in getattr(feed, "operating_metrics", []):
        product = product_by_symbol.get(metric.symbol, metric.metric)
        records_by_product.setdefault(product, {"price": [], "inventory": [], "rate": [], "peer": []})["rate"].append(metric)
    for peer in getattr(feed, "peer_metrics", []):
        product = "金力永磁" if peer.company == "金力永磁" else peer.company
        records_by_product.setdefault(product, {"price": [], "inventory": [], "rate": [], "peer": []})["peer"].append(peer)

    metric_specs = {
        "价格基准": "期货和基准价，显示官方交易数据及当前已接入的报价。",
        "现货与进口信号": "现货报价、升贴水和进口溢价；区域报价按来源口径区分。",
        "库存": "交易所库存及公开行业库存；不同统计范围不直接相加。",
        "供给与贸易": "产量、进口和出口数据，优先采用统计部门和海关公开口径。",
        "下游需求脉冲": "优先观察加工费、开工率等领先信号；没有可核验值时只显示来源入口。",
    }
    copper_links = {
        "价格基准": [("沪铜期货", 13819), ("国际铜期货", 13832), ("LME伦铜", 13820)],
        "现货与进口信号": [("SMM 1#电解铜报价", 178), ("分时段报价", 172), ("洋山铜溢价", 274), ("沪铜现货", 12919), ("进口铜现货", 12922)],
        "库存": [("交易所库存", 12915), ("中国社会库存", 12916), ("保税库存", 12917), ("广东库存", 12918), ("铜库存", 186)],
        "供给与贸易": [("电解铜产量", 262), ("电解铜进出口", 208)],
        "下游需求脉冲": [("精铜杆", 12910), ("鹰潭铜杆加工费", 11462), ("铜板带", 13458), ("铜管", 12905), ("铜箔", 12906), ("线缆", 12907), ("再生杆", 12908), ("漆包线", 12909), ("铜棒", 12911)],
    }
    general_links = {
        "价格基准": [("上期所行情", "https://www.shfe.com.cn/reports/tradedata/dailyandweeklydata/"), ("LME数据与库存报告", "https://www.lme.com/Market-Data/Reports-and-data/")],
        "现货与进口信号": [("SMM行情首页", "https://hq.smm.cn/"), ("海关统计查询", "https://stats.customs.gov.cn/")],
        "库存": [("上期所仓单与库存", "https://www.shfe.com.cn/reports/tradedata/dailyandweeklydata/"), ("LME仓库库存报告", "https://www.lme.com/Market-Data/Reports-and-data/Warehouse-and-stocks-reports/")],
        "供给与贸易": [("国家统计局数据发布", "https://www.stats.gov.cn/sj/zxfb/"), ("海关统计查询", "https://stats.customs.gov.cn/"), ("有色金属加工工业协会", "https://www.cnfa.net.cn/")],
        "下游需求脉冲": [("SMM行业行情", "https://hq.smm.cn/"), ("有色金属加工工业协会", "https://www.cnfa.net.cn/")],
    }
    # Keep only products with at least one numeric, source-backed indicator in
    # the current feed. A source directory alone is not enough to make a metal
    # selectable in the detail page.
    available_products = {quote.name for quote in _display_quotes(feed)}
    for collection_name in (
        "inventory_metrics", "operating_metrics", "production_metrics",
        "public_price_metrics", "trade_metrics",
    ):
        for metric in getattr(feed, collection_name, []):
            product = product_by_symbol.get(metric.symbol)
            if product:
                available_products.add(product)
    if getattr(feed, "downstream_metrics", []):
        available_products.update({"铜", "铝"})
    grouped_products = {name for names in INDUSTRY_PRODUCT_GROUPS.values() for name in names}
    product_options = list(dict.fromkeys(
        [name for names in INDUSTRY_PRODUCT_GROUPS.values() for name in names if name in available_products]
        + sorted(name for name in available_products if name not in grouped_products)
    ))
    if not product_options:
        st.info("当前没有可核验指标的金属品种，详情页筛选项已留空。数据源恢复后会自动显示有数据的品种。")
        return
    if st.session_state.get("industry_selected_metal") not in product_options:
        st.session_state.pop("industry_selected_metal", None)
    selected_product = selected_symbol if selected_symbol in product_options else product_options[0]
    nav_rows: list[str] = []
    for row_groups in INDUSTRY_NAV_ROWS:
        groups_html: list[str] = []
        for group_name, group_products in row_groups:
            visible = [product for product in group_products if product in available_products]
            if not visible:
                continue
            links = []
            for product in visible:
                href = f"?page=industry&symbol={url_quote(product, safe='')}"
                active_class = " active" if product == selected_product else ""
                links.append(
                    f'<a class="industry-metal-link{active_class}" href="{href}" target="_self" '
                    f'aria-current="{"page" if product == selected_product else "false"}">{escape(product)}</a>'
                )
            groups_html.append(
                f'<div class="industry-metal-group"><strong class="industry-metal-group-title">'
                f'{escape(group_name)}</strong>{"".join(links)}</div>'
            )
        if groups_html:
            nav_rows.append(f'<div class="industry-metal-nav-row">{"".join(groups_html)}</div>')
    ungrouped = [product for product in product_options if product not in grouped_products]
    if ungrouped:
        nav_rows.append(
            '<div class="industry-metal-nav-row"><div class="industry-metal-group">'
            '<strong class="industry-metal-group-title">其他金属</strong>'
            + "".join(
                f'<a class="industry-metal-link{" active" if product == selected_product else ""}" target="_self" '
                f'href="?page=industry&symbol={url_quote(product, safe="")}">{escape(product)}</a>'
                for product in ungrouped
            )
            + "</div></div>"
        )
    st.markdown(f'<nav class="industry-metal-nav" aria-label="按类别筛选金属">{"".join(nav_rows)}</nav>', unsafe_allow_html=True)
    filters, details = st.columns([1, 3.2], gap="large")
    with filters:
        st.markdown("### 指标")
        st.markdown(
            "".join(
                f'<a class="industry-metric-link" href="#industry-metric-{index}">'
                f'{escape(label)}</a>'
                for index, label in enumerate(metric_specs)
            ),
            unsafe_allow_html=True,
        )

    def show_frame(rows: list[dict[str, object]]) -> None:
        frame = pd.DataFrame(rows)
        st.dataframe(
            frame, width="stretch", hide_index=True,
            column_config={"原文": st.column_config.LinkColumn("原文", display_text="打开来源")},
        )

    with details:
        selected_records = records_by_product.get(
            selected_product, {"price": [], "inventory": [], "rate": [], "peer": []},
        )
        for metric_index, selected_metric in enumerate(metric_specs):
            st.markdown(
                f'<div id="industry-metric-{metric_index}"></div>',
                unsafe_allow_html=True,
            )
            st.markdown(f"### {selected_product} · {selected_metric}")
            st.caption(metric_specs[selected_metric])
            source_links: list[tuple[str, str]] = list(general_links[selected_metric])
            if selected_product == "铜":
                source_links.extend((label, f"https://hq.smm.cn/copper/list/{page_id}") for label, page_id in copper_links[selected_metric])
            if selected_metric == "价格基准":
                quotes = selected_records["price"]
                if quotes:
                    show_frame([{
                        "市场": item.market_type, "价格类型": item.price_kind,
                        "规格 / 合约": item.contract or item.specification or "—",
                        "价格": item.price, "单位": item.unit,
                        "日变化": item.day_change, "周变化": item.week_change,
                        "更新时间": item.updated_at.strftime("%Y-%m-%d %H:%M"),
                        "来源": item.source, "原文": item.source_url,
                        "数据状态": item.data_status,
                    } for item in quotes])
                    st.caption("期货收盘、现货快照和行业评估价保留各自口径，不混作同一基准。")
                    source_links.extend((item.source, item.source_url) for item in quotes if item.source_url)
                else:
                    st.info("当前品种没有已接入的可核验价格数据。")
            elif selected_metric == "现货与进口信号":
                quotes = [item for item in selected_records["price"] if item.market_type != "期货"]
                product_symbols = {"铜": {"铜"}, "铝": {"铝"}}.get(selected_product, {selected_product})
                public_prices = [item for item in getattr(feed, "public_price_metrics", []) if item.symbol in product_symbols]
                if quotes:
                    show_frame([{
                        "市场": item.market_type, "价格类型": item.price_kind,
                        "规格": item.specification or "—", "价格": item.price,
                        "单位": item.unit, "日变化": item.day_change,
                        "更新时间": item.updated_at.strftime("%Y-%m-%d %H:%M"),
                        "来源": item.source, "原文": item.source_url,
                        "数据状态": item.data_status,
                    } for item in quotes])
                    source_links.extend((item.source, item.source_url) for item in quotes if item.source_url)
                if public_prices:
                    latest = public_prices[0]
                    st.metric(latest.metric, f"{latest.value:,.1f} {latest.unit}", f"{latest.change:+g}% 较上期")
                    st.caption(f"{latest.period} · {latest.region} · 官方统计监测价，不等同于实时成交价")
                    show_frame([{
                        "指标": item.metric, "价格": item.value, "单位": item.unit,
                        "统计期": item.period, "较上期变化": f"{item.change:+g}%" if item.change is not None else "未披露",
                        "地区": item.region, "来源": item.source_name, "原文": item.source_url,
                    } for item in public_prices])
                    source_links.extend((item.source_name, item.source_url) for item in public_prices)
                else:
                    if not quotes:
                        st.info("当前品种暂未接入免费公开的现货/进口溢价数值。")
            elif selected_metric == "库存":
                product_symbols = {
                    "铜": {"cu", "铜"}, "铝": {"al", "铝"}, "锌": {"zn", "锌"},
                    "铅": {"pb", "铅"}, "镍": {"ni", "镍"}, "锡": {"sn", "锡"},
                    "钕铁硼磁材": {"NdFeB"},
                }.get(selected_product, {selected_product})
                metrics = [item for item in feed.inventory_metrics if item.symbol in product_symbols or selected_product in item.metric]
                if metrics:
                    latest_stock = next((item for item in metrics if item.source_name == "上海期货交易所库存周报"), None)
                    if latest_stock:
                        delta = f"{latest_stock.change:+,.0f} 吨周环比" if latest_stock.change is not None else None
                        st.metric("上期所交割仓库库存", f"{latest_stock.value:,.0f} 吨", delta)
                        st.caption(f"统计期：{latest_stock.period} · 上期所指定交割仓库 · 周报库存不代表全社会库存")
                    show_frame([{
                        "指标": item.metric, "数值": item.value, "单位": item.unit,
                        "本周变化": item.change if item.change is not None else "未披露",
                        "统计周期": item.period, "统计范围": item.region or "—",
                        "来源": item.source_name, "原文": item.source_url,
                        "数据质量": _quality_label(item.quality),
                    } for item in metrics])
                    if any(item.source_name == "上海期货交易所库存周报" for item in metrics):
                        st.caption("上期所口径为指定交割仓库库存；本周变化为相对上周增减。它不等于全社会库存。")
                    source_links.extend((item.source_name, item.source_url) for item in metrics if item.source_url)
                else:
                    st.info("当前品种没有已接入的公开库存数值；交易所库存与社会库存的统计范围不同，请勿直接相加。")
            elif selected_metric == "供给与贸易":
                product_symbols = {"铜": {"铜"}, "铝": {"铝"}}.get(selected_product, {selected_product})
                outputs = [item for item in getattr(feed, "production_metrics", []) if item.symbol in product_symbols]
                trade = [item for item in getattr(feed, "trade_metrics", []) if item.symbol in product_symbols]
                if outputs:
                    latest_output = max(outputs, key=lambda item: item.period)
                    delta = f"{latest_output.year_change:+g}% 同比" if latest_output.year_change is not None else None
                    st.metric(f"{latest_output.period} {latest_output.metric}", f"{latest_output.value:,.1f} {latest_output.unit}", delta)
                    show_frame([{
                        "指标": item.metric, "产量": item.value, "单位": item.unit,
                        "统计期": item.period, "同比": f"{item.year_change:+g}%" if item.year_change is not None else "未披露",
                        "统计范围": item.region, "发布来源": item.source_name,
                        "原文": item.source_url,
                    } for item in outputs])
                    st.caption("该指标为国家统计局规模以上工业产量；不同金属按当前可核验的最新官方统计期展示，不代表全口径供需平衡。同比按官方可比口径。")
                    source_links.extend((item.source_name, item.source_url) for item in outputs)
                if trade:
                    show_frame([{
                        "指标": item.metric, "数量": item.value, "单位": item.unit,
                        "统计期": item.period,
                        "同比": f"{item.year_change:+g}%" if item.year_change is not None else "未披露",
                        "范围": item.region, "来源": item.source_name, "原文": item.source_url,
                    } for item in trade])
                    st.caption("未锻轧铜及铜材覆盖铜原料与半成品的合并海关商品口径，不等同于精炼铜单项进口量。")
                    source_links.extend((item.source_name, item.source_url) for item in trade)
                if not outputs and not trade:
                    st.info(f"{selected_product}：当前接入范围内未取得国家统计局可核验的对应金属年度产量序列。这里不以行业转载或链接目录代替官方数值。")
                if not trade:
                    st.caption("海关总署按 HS 商品编码提供进出口统计；当前已从官方统计公报结构化接入铜进口合并口径，其余品种仍需映射并校验商品编码后接入。")
                source_links.extend([
                    ("国家统计局：2025 年统计公报", "https://www.stats.gov.cn/sj/zxfb/202602/t20260228_1962662.html"),
                    ("海关统计数据在线查询", "https://stats.customs.gov.cn/"),
                ])
            else:
                demand_proxies = getattr(feed, "downstream_metrics", []) if selected_product in {"铜", "铝"} else []
                metrics = [item for item in feed.operating_metrics if item.symbol in {selected_product, "NdFeB" if selected_product == "钕铁硼磁材" else selected_product} or selected_product in item.metric]
                if metrics:
                    show_frame([{
                        "指标": item.metric, "当前值": item.value, "单位": item.unit,
                        "环比": item.change if item.change is not None else "未披露",
                        "同比": item.year_change if item.year_change is not None else "未披露",
                        "统计周期": item.period, "来源": item.source_name,
                        "原文": item.source_url, "数据质量": _quality_label(item.quality),
                    } for item in metrics])
                    source_links.extend((item.source_name, item.source_url) for item in metrics if item.source_url)
                if demand_proxies:
                    show_frame([{
                        "下游产量代理指标": item.metric, "累计产量": item.value, "单位": item.unit,
                        "统计期": item.period,
                        "同比": f"{item.year_change:+g}%" if item.year_change is not None else "未披露",
                        "统计范围": item.region, "来源": item.source_name, "原文": item.source_url,
                    } for item in demand_proxies])
                    st.caption("新能源汽车、集成电路、太阳能电池为终端行业产量代理指标，用于观察需求脉冲；它们不等同于铜/铝消费量或单一金属开工率。")
                    source_links.extend((item.source_name, item.source_url) for item in demand_proxies)
                else:
                    if not metrics:
                        st.info("当前品种暂无可核验的加工费、开工率或官方下游行业代理数据；不会用相邻品种或估算值补齐。")
            if source_links:
                unique_links = list(dict.fromkeys((label, url) for label, url in source_links if url))
                st.markdown("**数据来源与指标入口**")
                st.markdown("　 ·  ".join(f"[{label}]({url})" for label, url in unique_links), unsafe_allow_html=False)


def _intelligence_card(item: IntelligenceCard) -> str:
    category_class = {
        "政策": "policy", "出口": "export", "供应": "supply", "标准": "standard",
        "市场": "market-news", "全球布局": "global", "风险研判": "risk", "资源数据": "resource",
    }[item.category]
    state_class = "" if item.available else " offline"
    state_text = "公开收录" if item.available else "暂时无法连接"
    affected = " · ".join(item.affected)
    category = f'<span class="intel-tag">{escape(item.category)}</span>' if item.takeaway else ""
    details = (
        f'<div class="intel-takeaway">{escape(item.takeaway)}</div>'
        f'<div class="intel-affected">关联：{escape(affected)}</div>'
        if item.takeaway else ""
    )
    return (
        f'<article class="intel-card {category_class}">'
        f'<div class="intel-meta">{category}'
        f'<span>{escape(item.published_label)}</span><span>·</span><span>{escape(item.source)}</span>'
        f'<span class="source-state{state_class}">{state_text}</span></div>'
        f'<a class="intel-title" href="{escape(item.source_url, quote=True)}" target="_blank" '
        f'rel="noopener noreferrer">{escape(item.title)}</a>'
        f'{details}</article>'
    )


def _news_search_form(key: str) -> str:
    with st.form(key, clear_on_submit=True):
        keyword = st.text_input("资讯关键词", placeholder="例如：铜矿供应、碳酸锂、钢铁出口", max_chars=NEWS_QUERY_MAX_LENGTH)
        submitted = st.form_submit_button("联网搜索", type="primary")
    if submitted and not keyword.strip():
        st.info("请输入资讯关键词。")
    return keyword.strip() if submitted else ""


def _render_intelligence() -> None:
    if st.button("← 返回行情首页", key="news_to_dashboard"):
        _navigate_to("dashboard")
    st.header("产业链资讯与机构观点")
    st.caption("默认展示稀土与战略小金属动态，也可联网搜索其他品种、企业或政策。")
    pending_keyword = st.session_state.pop("intelligence_search_keyword", "")
    keyword = _news_search_form("intelligence_search") or pending_keyword
    if keyword:
        with st.spinner("正在联网搜索资讯……"):
            st.session_state["intelligence_search_result"] = (keyword, search_intelligence(keyword))

    active_search = st.session_state.get("intelligence_search_result")
    if active_search and st.button("返回默认资讯"):
        del st.session_state["intelligence_search_result"]
        st.rerun()
    if active_search:
        query, feed = active_search
        st.text(f"「{query}」的近 {NEWS_SEARCH_DAYS} 天结果 · 共 {len(feed.items)} 条")
    else:
        feed = _cached_intelligence()
        st.caption(f"稀土与战略小金属资讯 · 共 {len(feed.items)} 条")

    if feed.unavailable_sources:
        st.warning("Google News 暂时无法连接，请稍后重试。" if active_search else "部分资讯来源暂时不可用，未使用替代内容填充。")
    if not feed.items and not feed.unavailable_sources:
        st.info("未找到相关资讯，请尝试更短或更通用的关键词。" if active_search else "当前没有可展示的默认资讯。")
    if feed.items:
        for column, kind in zip(st.columns(2, gap="medium"), ("消息面", "机构观点")):
            with column:
                items = [item for item in feed.items if item.kind == kind and item.available]
                st.markdown(f"### {kind} · {len(items)}")
                for item in items:
                    st.markdown(_intelligence_card(item), unsafe_allow_html=True)
                if not items:
                    st.info(f"暂无{kind}。")
    st.caption("机构观点按来源名与标题关键词分类，不代表完整研报覆盖。")
    with st.expander("数据覆盖与连接说明"):
        st.write(feed.discovery_note)


def main() -> None:
    st.set_page_config(
        page_title="金属行情决策台",
        page_icon="◈",
        layout="wide",
        initial_sidebar_state="collapsed",
    )
    _theme()
    if "active_page" not in st.session_state:
        st.session_state["active_page"] = st.query_params.get("page", "dashboard")
        st.session_state["active_symbol"] = st.query_params.get("symbol", "")
    page = st.session_state["active_page"]
    if st.session_state.pop("scroll_to_top", False):
        components.html("<script>window.parent.scrollTo({top: 0, behavior: 'instant'});</script>", height=0)
    if page == "news":
        _render_intelligence()
        return
    feed = _cached_feed()
    if page == "agent":
        _render_agent_page(feed)
        return
    if page == "industry":
        _render_industry_chain(feed, st.session_state.get("active_symbol", ""))
        return
    now = feed.loaded_at.astimezone(SHANGHAI)
    as_of = feed.as_of.astimezone(SHANGHAI)
    weekday = "一二三四五六日"[now.weekday()]
    date_window = as_of - timedelta(days=90)

    st.markdown(
        f"""
        <section class="hero">
          <div class="hero-main">
            <div><div class="eyebrow">VERIFIED METALS MARKET · DAILY</div><h1>金属行情决策台</h1><div class="hero-copy">国内现货 · 国内期货 · 国际基准 ｜ 每个价格都可追溯到原始来源</div></div>
            <div class="hero-date"><b>{now:%m.%d}</b><span>{now:%Y} / 星期{weekday}</span></div>
          </div>
          <div class="meta">
            <span>数据时点 <strong>{as_of:%m.%d %H:%M}</strong></span>
            <span>趋势区间 <strong>{date_window:%m.%d} — {as_of:%m.%d}</strong></span>
            <span>来源 <strong>{escape(feed.source_name)}</strong></span>
            <span>状态 <strong class="status">{escape(feed.freshness_label)}</strong></span>
          </div>
        </section>
        """,
        unsafe_allow_html=True,
    )

    if feed.message:
        st.markdown(f"<div class='source-warning'>{escape(feed.message)}</div>", unsafe_allow_html=True)
    if st.button("✦ AI 决策助手", key="open_agent_page"):
        _navigate_to("agent")
    if st.button("搜索产业链资讯 →", key="open_intelligence_page"):
        _navigate_to("news")
    if not feed.quotes:
        st.error("当前没有可验证的行情数据。系统不会用演示数字填充空缺，请检查网络或授权接口。")
        return

    display_quotes = _display_quotes(feed)
    _market_summary(display_quotes)
    st.markdown(
        "<div class='summary-strip'><strong>阅读方式：</strong>先看领涨、领跌和成交活跃度，再按金属类别查看日/周/三个月/同比。点击任意行情行，可核验来源、时间戳、原始数据和计算口径。</div>",
        unsafe_allow_html=True,
    )
    control_a, control_b, control_c = st.columns([1, 2, 2])
    view = control_a.segmented_control("视图", ["我的关注", "全部品种"], default="我的关注")
    available_names = [quote.name for quote in display_quotes]
    default_watchlist = [name for name in DEFAULT_WATCHLIST if name in available_names]
    watchlist = control_b.multiselect("关注品种", available_names, default=default_watchlist)
    search = control_c.text_input("搜索品种或合约", placeholder="例如：铜、镍、AU……")

    visible = display_quotes
    if view == "我的关注":
        visible = [quote for quote in visible if quote.name in watchlist]
    needle = search.strip().casefold()
    if needle:
        visible = [quote for quote in visible if needle in " ".join([quote.name, quote.symbol, quote.contract, quote.specification]).casefold()]

    selected_quote = None
    for category in CATEGORY_ORDER:
        category_quotes = [quote for quote in visible if quote.category == category]
        if category_quotes:
            group_selection = _render_group(category, category_quotes)
            if group_selection is not None and selected_quote is None:
                selected_quote = group_selection

    # Streamlit only permits one dialog per script run. Multiple dataframes may
    # retain selections across reruns, so resolve them first and open once here.
    if selected_quote is not None:
        _source_dialog(selected_quote)

    if not visible:
        st.info("当前筛选条件没有匹配的品种。")

    _render_industry_summary(feed, _retain_recent_intelligence(_cached_intelligence()))

    with st.expander("待接入的授权现货品种", expanded=False):
        st.markdown(
            "<div class='pending'><strong>稀土磁材：</strong>氧化镨钕、镨钕金属、氧化镝、镝铁、氧化铽、金属铽。<br>"
            "<strong>新能源与战略小金属：</strong>碳酸锂、氢氧化锂、电解钴、硫酸镍、工业硅、多晶硅、镓、锗、锑、钨、钼、铟、铂、钯。<br>"
            "这些品种只有在 SMM 或其他授权接口返回真实价格和历史序列后才会进入主表。</div>",
            unsafe_allow_html=True,
        )

    footer_a, footer_b = st.columns([3, 1])
    footer_a.caption("数据不会使用参考图中的静态数值。期货来自上期所官方收盘；现货优先使用包头稀土产品交易所公开日度行情，失败时回退到卓创周报快照。")
    if footer_b.button("立即刷新", use_container_width=True):
        _cached_feed.clear()
        _cached_intelligence.clear()
        st.rerun()


if __name__ == "__main__":
    main()
