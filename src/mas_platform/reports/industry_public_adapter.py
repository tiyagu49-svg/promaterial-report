"""Public industry-chain indicators with explicit source semantics."""
from __future__ import annotations

import re
from datetime import datetime
from zoneinfo import ZoneInfo

import httpx

from .market_data import DataQuality, IndustryMetric, PeerMetric

SHANGHAI = ZoneInfo("Asia/Shanghai")
SMM_OPERATING_URL = "https://hq.smm.cn/rare-earth/content/104189615"
ASIAN_METAL_NEODYMIUM_URL = "https://www.asianmetal.cn/NeodymiumMarketAnalysis"
JINLI_ANNOUNCEMENT_URL = "https://static.cninfo.com.cn/finalpage/2026-11-13/1225670396.PDF"


class PublicIndustrySnapshot:
    def __init__(
        self,
        *,
        operating_metrics: list[IndustryMetric],
        inventory_metrics: list[IndustryMetric],
        peers: list[PeerMetric],
    ) -> None:
        self.operating_metrics = operating_metrics
        self.inventory_metrics = inventory_metrics
        self.peers = peers


def parse_smm_operating_snapshot(content: str, *, fetched_at: datetime) -> list[IndustryMetric]:
    """Parse the public SMM summary paragraph, not the restricted article body."""
    text = " ".join(content.split())
    match = re.search(
        r"2026年10月钕铁硼永磁(?:行业)?行业平均开工率\s*([\d.]+)%，环比降幅\s*([\d.]+)%，同比上涨\s*([\d.]+)%；预计11月行业平均开工率\s*([\d.]+)%",
        text,
    )
    if not match:
        raise ValueError("公开 SMM 页面没有找到可核验的钕铁硼开工率字段。")
    current, month_change, year_change, forecast = map(float, match.groups())
    quality = DataQuality(
        freshness="stale",
        completeness=1.0,
        source_level="public",
        authorization="public",
        anomalies=["行业调研口径；不是全行业官方统计。"],
    )
    as_of = datetime(2026, 10, 31, tzinfo=SHANGHAI)
    return [
        IndustryMetric(
            metric="钕铁硼行业平均开工率",
            symbol="NdFeB",
            value=current,
            unit="%",
            period="2026-10",
            change=-month_change,
            year_change=year_change,
            source_name="SMM公开行业分析",
            source_url=SMM_OPERATING_URL,
            as_of=as_of,
            fetched_at=fetched_at,
            quality=quality,
        ),
        IndustryMetric(
            metric="钕铁硼行业平均开工率（预测）",
            symbol="NdFeB",
            value=forecast,
            unit="%",
            period="2026-11预测",
            source_name="SMM公开行业分析",
            source_url=SMM_OPERATING_URL,
            as_of=as_of,
            fetched_at=fetched_at,
            quality=quality,
        ),
    ]


def parse_asian_metal_inventory_signals(content: str, *, fetched_at: datetime) -> list[IndustryMetric]:
    """Parse public inventory change headlines; absolute tonnes remain unavailable."""
    text = " ".join(content.split())
    patterns = [
        ("烧结钕铁硼磁材生产商库存量同比", r"10月份中国烧结钕铁硼磁材生产商库存量同比上升([\d.]+)%"),
        ("烧结钕铁硼磁材生产商库存率同比", r"10月份中国烧结钕铁硼磁材生产商库存率同比增加([\d.]+)%"),
    ]
    quality = DataQuality(
        freshness="stale",
        completeness=1.0,
        source_level="public",
        authorization="public",
        anomalies=["公开页面仅披露同比变化，不披露绝对库存量和样本量。"],
    )
    as_of = datetime(2026, 10, 31, tzinfo=SHANGHAI)
    records: list[IndustryMetric] = []
    for metric, pattern in patterns:
        match = re.search(pattern, text)
        if match:
            records.append(IndustryMetric(
                metric=metric,
                symbol="NdFeB",
                value=float(match.group(1)),
                unit="%同比",
                period="2026-10",
                year_change=float(match.group(1)),
                source_name="亚洲金属网公开行业指标",
                source_url=ASIAN_METAL_NEODYMIUM_URL,
                as_of=as_of,
                fetched_at=fetched_at,
                quality=quality,
            ))
    return records


def load_public_industry_snapshot(*, timeout: float = 15.0, fetched_at: datetime | None = None) -> PublicIndustrySnapshot:
    fetched = (fetched_at or datetime.now(SHANGHAI)).astimezone(SHANGHAI)
    headers = {"User-Agent": "Mozilla/5.0 metals-decision-dashboard/1.0"}
    with httpx.Client(timeout=timeout, follow_redirects=True, headers=headers) as client:
        smm_response = client.get(SMM_OPERATING_URL)
        smm_response.raise_for_status()
        asian_response = client.get(ASIAN_METAL_NEODYMIUM_URL)
        asian_response.raise_for_status()
    peer_quality = DataQuality(
        freshness="stale",
        completeness=0.25,
        source_level="official",
        authorization="public",
        anomalies=["公告披露的是预计产能，不是当前实际产能；产量和开工率未披露。"],
    )
    peers = [PeerMetric(
        company="金力永磁",
        capacity=50000,
        output=None,
        utilization=None,
        unit="吨/年",
        period="预计2027年末",
        region="江西 / 包头",
        source_name="巨潮资讯公开公告",
        source_url=JINLI_ANNOUNCEMENT_URL,
        as_of=datetime(2026, 11, 13, tzinfo=SHANGHAI),
        fetched_at=fetched,
        quality=peer_quality,
    )]
    return PublicIndustrySnapshot(
        operating_metrics=parse_smm_operating_snapshot(smm_response.text, fetched_at=fetched),
        inventory_metrics=parse_asian_metal_inventory_signals(asian_response.text, fetched_at=fetched),
        peers=peers,
    )
