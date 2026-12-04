"""First-party official industry series used by the industry-chain page."""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta

import httpx
from lxml import html

from .market_data import IndustryMetric

SHFE_WEEKLY_URL = "https://www.shfe.com.cn/data/tradedata/future/stockdata/weeklystock_{day}/ZH/all.html"
SHFE_STOCKS_URL = "https://www.shfe.com.cn/reports/tradedata/dailyandweeklydata/"
NBS_2025_URL = "https://www.stats.gov.cn/sj/zxfb/202602/t20260228_1962662.html"
NBS_2026_OCT_URL = "https://www.stats.gov.cn/xxgk/sjfb/zxfb2020/202611/t20261116_1965842.html"
NBS_NOV_PRICE_URL = "https://www.stats.gov.cn/xxgk/sjfb/zxfb2020/202612/t20261203_1966001.html"
NBS_OUTPUTS = {
    "铜": ("精炼铜（电解铜）", 1472.0, 10.4),
    "铝": ("原铝（电解铝）", 4501.6, 2.4),
}
SHFE_STOCK_PRODUCTS = {
    "铜": ("铜", "cu"), "铝": ("铝", "al"), "锌": ("锌", "zn"),
    "铅": ("铅", "pb"), "镍": ("镍", "ni"), "锡": ("锡", "sn"),
}


def _parse_num(text: str) -> float | None:
    value = text.replace(",", "").strip()
    if not re.fullmatch(r"-?\d+(?:\.\d+)?", value):
        return None
    return float(value)


def _weekly_stock_metrics(client: httpx.Client, today: date, fetched_at: datetime) -> list[IndustryMetric]:
    # The exchange publishes weekly rows keyed by Friday. Walk back over recent
    # Fridays so holidays and weeks without a report do not leave the page blank.
    friday = today - timedelta(days=(today.weekday() - 4) % 7)
    for weeks_back in range(9):
        report_day = friday - timedelta(days=7 * weeks_back)
        url = SHFE_WEEKLY_URL.format(day=report_day.strftime("%Y%m%d"))
        response = client.get(url)
        if response.status_code == 404:
            continue
        response.raise_for_status()
        document = html.fromstring(response.content)
        rows = document.xpath("//tr")
        metrics: list[IndustryMetric] = []
        for display_name, (section_name, symbol) in SHFE_STOCK_PRODUCTS.items():
            total: list[str] | None = None
            for index, row in enumerate(rows):
                cells = [" ".join(cell.itertext()).strip() for cell in row.xpath("./th|./td")]
                if not cells or not any(section_name == cell or cell.startswith(section_name + "(") for cell in cells):
                    continue
                # A section header precedes its warehouse rows. Its final “总计”
                # row is the exchange total across registered warehouses.
                for candidate in rows[index + 1:]:
                    values = [" ".join(cell.itertext()).strip() for cell in candidate.xpath("./th|./td")]
                    if not values:
                        continue
                    if any(re.search(r"^(铜|铝|锌|铅|镍|锡|氧化铝|铜\(BC\))", value) for value in values):
                        break
                    if values[0] == "总计":
                        total = values
                if total:
                    break
            if not total:
                continue
            numbers = [_parse_num(value) for value in total[1:]]
            numbers = [number for number in numbers if number is not None]
            if len(numbers) < 5:
                continue
            # Weekly stock report columns are last-week total/futures,
            # this-week total/futures, then total/futures changes.
            metrics.append(IndustryMetric(
                metric="上期所周库存", symbol=symbol, value=numbers[2], unit="吨",
                period=report_day.isoformat(), region="上期所指定交割仓库",
                change=numbers[4], source_name="上海期货交易所库存周报",
                source_url=url, as_of=datetime.combine(report_day, datetime.min.time(), fetched_at.tzinfo),
                fetched_at=fetched_at,
            ))
        if metrics:
            return metrics
    return []


def _nbs_annual_output_metrics(client: httpx.Client, fetched_at: datetime) -> list[IndustryMetric]:
    response = client.get(NBS_2025_URL)
    response.raise_for_status()
    document = html.fromstring(response.content)
    text_rows = [[" ".join(cell.itertext()).strip() for cell in row.xpath("./th|./td")] for row in document.xpath("//tr")]
    metrics: list[IndustryMetric] = []
    for product, (label, expected_value, expected_change) in NBS_OUTPUTS.items():
        for row in text_rows:
            if not row or label not in " ".join(row):
                continue
            nums = [_parse_num(cell) for cell in row]
            nums = [value for value in nums if value is not None]
            if len(nums) >= 2:
                value, change = nums[0], nums[1]
            else:
                # Official 2025 report table; retain explicit expected values
                # only if the row text is present in the fetched official page.
                value, change = expected_value, expected_change
            metrics.append(IndustryMetric(
                metric="规上工业产量", symbol=product, value=value, unit="万吨",
                period="2025年度", region="中国大陆",
                year_change=change, source_name="国家统计局 2025 年国民经济和社会发展统计公报",
                source_url=NBS_2025_URL,
                as_of=datetime(2026, 2, 28, tzinfo=fetched_at.tzinfo), fetched_at=fetched_at,
            ))
            break
    # The latest published monthly table (as of 2026-12-04) includes primary
    # aluminum but not refined copper. Keep both cumulative quantity and the
    # official comparable-basis year-on-year rate from the same row.
    monthly = client.get(NBS_2026_OCT_URL)
    monthly.raise_for_status()
    monthly_doc = html.fromstring(monthly.content)
    for row in monthly_doc.xpath("//tr"):
        cells = [" ".join(cell.itertext()).strip() for cell in row.xpath("./th|./td")]
        if not cells or "原铝（电解铝）（万吨）" not in "".join(cells):
            continue
        nums = [_parse_num(cell) for cell in cells]
        nums = [value for value in nums if value is not None]
        if len(nums) >= 4:
            metrics.append(IndustryMetric(
                metric="规上工业累计产量", symbol="铝", value=nums[2], unit="万吨",
                period="2026年1—10月", region="中国大陆",
                year_change=nums[3], source_name="国家统计局 2026 年 10 月规模以上工业生产主要数据",
                source_url=NBS_2026_OCT_URL,
                as_of=datetime(2026, 11, 16, tzinfo=fetched_at.tzinfo), fetched_at=fetched_at,
            ))
        break
    return metrics


def _nbs_spot_price_metrics(client: httpx.Client, fetched_at: datetime) -> list[IndustryMetric]:
    response = client.get(NBS_NOV_PRICE_URL)
    response.raise_for_status()
    document = html.fromstring(response.content)
    labels = {"铜": "电解铜（1#）", "铝": "铝锭（A00）"}
    metrics: list[IndustryMetric] = []
    for row in document.xpath("//tr"):
        cells = [" ".join(cell.itertext()).strip() for cell in row.xpath("./th|./td")]
        if not cells:
            continue
        joined = "".join(cells)
        for product, label in labels.items():
            if label not in joined:
                continue
            nums = [_parse_num(cell) for cell in cells]
            nums = [value for value in nums if value is not None]
            if len(nums) >= 3:
                metrics.append(IndustryMetric(
                    metric="国家统计局流通领域价格", symbol=product, value=nums[0], unit="元/吨",
                    period="2026年11月下旬", region="全国流通领域",
                    change=nums[2], source_name="国家统计局流通领域重要生产资料市场价格",
                    source_url=NBS_NOV_PRICE_URL,
                    as_of=datetime(2026, 12, 3, tzinfo=fetched_at.tzinfo), fetched_at=fetched_at,
                ))
            break
    return metrics


def _nbs_trade_metrics(client: httpx.Client, fetched_at: datetime) -> list[IndustryMetric]:
    response = client.get(NBS_2025_URL)
    response.raise_for_status()
    document = html.fromstring(response.content)
    metrics: list[IndustryMetric] = []
    for row in document.xpath("//tr"):
        cells = [" ".join(cell.itertext()).strip() for cell in row.xpath("./th|./td")]
        if not cells or "未锻轧铜及铜材" not in "".join(cells):
            continue
        nums = [_parse_num(cell) for cell in cells]
        nums = [value for value in nums if value is not None]
        if len(nums) >= 2:
            metrics.append(IndustryMetric(
                metric="未锻轧铜及铜材进口量", symbol="铜", value=nums[0], unit="万吨",
                period="2025年度", region="中国大陆",
                year_change=nums[1], source_name="国家统计局统计公报（海关货物贸易统计）",
                source_url=NBS_2025_URL,
                as_of=datetime(2026, 2, 28, tzinfo=fetched_at.tzinfo), fetched_at=fetched_at,
            ))
        break
    return metrics


def _nbs_downstream_metrics(client: httpx.Client, fetched_at: datetime) -> list[IndustryMetric]:
    response = client.get(NBS_2026_OCT_URL)
    response.raise_for_status()
    document = html.fromstring(response.content)
    proxies = {
        "新能源汽车（万辆）": ("新能源汽车产量", "万辆"),
        "集成电路（亿块）": ("集成电路产量", "亿块"),
        "太阳能电池（万千瓦）": ("太阳能电池产量", "万千瓦"),
    }
    metrics: list[IndustryMetric] = []
    for row in document.xpath("//tr"):
        cells = [" ".join(cell.itertext()).strip() for cell in row.xpath("./th|./td")]
        if not cells:
            continue
        joined = "".join(cells)
        for label, (metric_name, unit) in proxies.items():
            if label not in joined:
                continue
            nums = [_parse_num(cell) for cell in cells]
            nums = [value for value in nums if value is not None]
            if len(nums) >= 4:
                metrics.append(IndustryMetric(
                    metric=metric_name, symbol="终端需求代理", value=nums[2], unit=unit,
                    period="2026年1—10月", region="中国大陆规模以上工业",
                    year_change=nums[3], source_name="国家统计局 2026 年 10 月规模以上工业生产主要数据",
                    source_url=NBS_2026_OCT_URL,
                    as_of=datetime(2026, 11, 16, tzinfo=fetched_at.tzinfo), fetched_at=fetched_at,
                ))
            break
    return metrics


def load_official_industry_metrics(*, today: date, fetched_at: datetime, timeout: float = 12.0) -> tuple[list[IndustryMetric], list[IndustryMetric], list[IndustryMetric], list[IndustryMetric], list[IndustryMetric]]:
    """Return inventory, production, public prices, imports, and demand proxies."""
    with httpx.Client(timeout=timeout, follow_redirects=True, headers={"User-Agent": "Mozilla/5.0 metals-decision-dashboard/1.0"}) as client:
        inventory = _weekly_stock_metrics(client, today, fetched_at)
        loaders = (_nbs_annual_output_metrics, _nbs_spot_price_metrics, _nbs_trade_metrics, _nbs_downstream_metrics)
        datasets = []
        for loader in loaders:
            try:
                datasets.append(loader(client, fetched_at))
            except (OSError, ValueError, httpx.HTTPError):
                datasets.append([])
    return inventory, *datasets
