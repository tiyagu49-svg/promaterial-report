"""Licensed SMM data API adapter.

The adapter only calls the documented JSON API. It does not scrape SMM pages
or invent values when the account is not authorized for an indicator.
"""
from __future__ import annotations

from datetime import date, datetime
import os
from typing import Any, Mapping

import httpx

from .market_data import (
    DataQuality,
    SHANGHAI,
    TradeFeed,
    TradeRecord,
)

SMM_AUTH_URL = "https://platform.smm.cn/usercenter/auth"
SMM_TERNARY_EXPORTS_URL = "https://dataapi.smm.cn/GetData/coli_ternary_precursor_exports"


class SMMApiError(RuntimeError):
    """Raised when SMM authentication or data access fails."""


def _setting(name: str) -> str | None:
    """Read Streamlit Secrets first, then regular environment variables."""
    try:
        import streamlit as st

        value = st.secrets.get(name)
        if value:
            return str(value)
    except (ImportError, FileNotFoundError, KeyError, AttributeError):
        pass
    value = os.getenv(name)
    return value or None


def _as_date(value: Any) -> date:
    if isinstance(value, date) and not isinstance(value, datetime):
        return value
    text = str(value).strip()
    for candidate in (text, f"{text}-01" if len(text) == 7 else text):
        try:
            return date.fromisoformat(candidate[:10])
        except ValueError:
            continue
    raise ValueError(f"无法解析 SMM 数据日期：{value!r}")


def _as_number(value: Any) -> float | None:
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    if isinstance(value, str):
        value = value.replace(",", "").strip()
    return float(value)


def _clean_field_name(value: Any) -> str:
    return str(value or "").replace("\u3000", " ").strip()


def _response_error(payload: Mapping[str, Any]) -> str | None:
    code = payload.get("Code")
    message = str(payload.get("Msg") or "")
    if code not in (None, 0, 200, "0", "200"):
        return f"SMM API Code={code}: {message or '请求失败'}"
    return None


def _field_map(data: Mapping[str, Any]) -> list[dict[str, str]]:
    fields = data.get("Field") or []
    result: list[dict[str, str]] = []
    for field in fields:
        if not isinstance(field, Mapping):
            raise SMMApiError("SMM Data.Field 包含非对象字段定义。")
        result.append({
            "name": _clean_field_name(field.get("Name")),
            "unit": _clean_field_name(field.get("Unit")),
            "info": _clean_field_name(field.get("Info")),
        })
    if not result or any(not item["name"] for item in result):
        raise SMMApiError("SMM 返回缺少有效的 Data.Field。")
    return result


def parse_ternary_precursor_exports(
    payload: Mapping[str, Any],
    *,
    fetched_at: datetime | None = None,
    source_name: str = "SMM 上海有色网数据 API",
) -> TradeFeed:
    """Parse SMM's Field/Content matrix into country-level trade records."""
    error = _response_error(payload)
    if error:
        raise SMMApiError(error)
    data = payload.get("Data")
    if not isinstance(data, Mapping):
        raise SMMApiError("SMM 返回缺少 Data 对象。")
    if data.get("Status") not in (None, 1, "1"):
        raise SMMApiError("SMM 当前账号无权访问该数据接口（Data.Status != 1）。")

    fields = _field_map(data)
    content = data.get("Content") or []
    if not isinstance(content, list):
        raise SMMApiError("SMM Data.Content 不是二维数组。")
    fetched = fetched_at or datetime.now(SHANGHAI)
    records: list[TradeRecord] = []
    for row_number, row in enumerate(content, start=1):
        if not isinstance(row, (list, tuple)):
            raise SMMApiError(f"SMM Data.Content 第 {row_number} 行不是数组。")
        values = dict(zip((field["name"] for field in fields), row, strict=False))
        period_value = values.get("日期")
        if period_value in (None, ""):
            raise SMMApiError(f"SMM Data.Content 第 {row_number} 行缺少日期。")
        period = _as_date(period_value)
        for field in fields[1:]:
            name = field["name"]
            if "丨" not in name:
                continue
            country, metric = name.split("丨", 1)
            country = country.strip()
            metric = metric.strip()
            if metric not in {"出口数量", "出口总额", "出口均价"}:
                continue
            bucket = next(
                (record for record in records if record.period == period and record.country == country),
                None,
            )
            if bucket is None:
                bucket = TradeRecord(
                    product="三元前驱体",
                    country=country,
                    period=period,
                    source_name=source_name,
                    source_url=SMM_TERNARY_EXPORTS_URL,
                    fetched_at=fetched,
                    quality=DataQuality(
                        freshness="fresh",
                        source_level="licensed",
                        authorization="licensed",
                    ),
                )
                records.append(bucket)
            value = _as_number(values.get(name))
            if metric == "出口数量":
                bucket.quantity = value
                bucket.quantity_unit = field["unit"] or "吨"
            elif metric == "出口总额":
                bucket.value = value
                bucket.value_unit = field["unit"] or "美元"
            elif metric == "出口均价":
                bucket.average_price = value
                bucket.average_price_unit = field["unit"] or "美元/吨"
    if not records:
        raise SMMApiError("SMM 返回没有可解析的出口数据。")
    return TradeFeed(
        records=records,
        product="三元前驱体",
        frequency=_clean_field_name(data.get("frequency")),
        source_name=source_name,
        source_url=SMM_TERNARY_EXPORTS_URL,
        fetched_at=fetched,
        raw_payload=dict(payload),
    )


class SMMClient:
    """Small client for the documented SMM OAuth token and data endpoints."""

    def __init__(
        self,
        *,
        token: str | None = None,
        user_name: str | None = None,
        password_md5: str | None = None,
        client: httpx.Client | None = None,
        timeout: float = 20.0,
    ) -> None:
        self.token = token
        self.user_name = user_name
        self.password_md5 = password_md5
        self.client = client or httpx.Client(timeout=timeout, follow_redirects=True)

    @classmethod
    def from_env(cls, *, client: httpx.Client | None = None, timeout: float = 20.0) -> "SMMClient":
        """Build a client from Streamlit Secrets or process environment variables."""
        return cls(
            token=_setting("SMM_API_TOKEN"),
            user_name=_setting("SMM_USER_NAME"),
            password_md5=_setting("SMM_PASSWORD_MD5"),
            client=client,
            timeout=timeout,
        )

    def authenticate(self) -> str:
        if not self.user_name or not self.password_md5:
            raise SMMApiError("获取 SMM token 需要 user_name 和已 MD5 加密的 password_md5。")
        response = self.client.post(
            SMM_AUTH_URL,
            json={"user_name": self.user_name, "password": self.password_md5, "source": "dataapi"},
            headers={"Accept": "application/json", "Content-Type": "application/json"},
        )
        response.raise_for_status()
        payload = response.json()
        error = _response_error(payload)
        token = ((payload.get("Data") or {}).get("token") if isinstance(payload, Mapping) else None)
        if error or not token:
            raise SMMApiError(error or "SMM token 响应缺少 Data.token。")
        self.token = str(token)
        return self.token

    def fetch_ternary_precursor_exports(
        self,
        *,
        start_date: date | str | None = None,
        end_date: date | str | None = None,
    ) -> TradeFeed:
        token = self.token or self.authenticate()
        params: dict[str, str] = {"token": token}
        if start_date is not None:
            params["sdatetime"] = str(start_date)
        if end_date is not None:
            params["edatetime"] = str(end_date)
        response = self.client.post(
            SMM_TERNARY_EXPORTS_URL,
            json=params,
            headers={"Accept": "application/json", "Content-Type": "application/json"},
        )
        response.raise_for_status()
        return parse_ternary_precursor_exports(response.json())
