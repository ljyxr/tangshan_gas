"""API 客户端：唐山燃气网上营业厅（微信小程序后端）。"""
from __future__ import annotations

import asyncio
import json
import logging
import time
from typing import Any
from urllib.parse import urlencode

import aiohttp
from aiohttp import ClientSession

from .const import (
    API_BASE,
    EP_ACCOUNT_BINDING_LIST,
    EP_GAS_CONSUMPTION,
    EP_GAS_CONSUMPTION_LIST,
    EP_MESSAGE_COUNT,
    EP_SELECT_USER,
    EP_SELECT_USER_COUNT,
    HEADERS,
)

_LOGGER = logging.getLogger(__name__)


class TangshanGasAPIError(Exception):
    """唐山燃气 API 的基础异常。"""


class TangshanGasAuthError(TangshanGasAPIError):
    """鉴权 / openId 相关异常。"""


def _safe_float(value: Any, default: float = 0.0) -> float:
    """把任意值安全地转换为浮点数，失败时返回默认值。

    会先去掉千分位逗号，以及“元 / m³ / m3 / 度”等单位后缀。
    """
    if value is None:
        return default
    try:
        # handle thousand separators / trailing units
        s = str(value).strip().replace(",", "")
        for suffix in ("元", "m³", "m3", "度"):
            s = s.replace(suffix, "")
        return float(s)
    except (ValueError, TypeError):
        return default


class TangshanGasAPI:
    """唐山燃气小程序 API 客户端。

    鉴权只需要一个微信 openId 作为查询参数，无需 token / cookie / 证书。
    请求会带上小程序固定的 Referer 与 User-Agent。
    """

    def __init__(
        self,
        session: ClientSession,
        openid: str,
        user_type: int = 1,
        verify_ssl: bool = True,
        cache_path: str | None = None,
    ) -> None:
        """初始化客户端，保存会话、openId、用户类型、SSL 开关与缓存路径。"""
        self.session = session
        self.openid = openid.strip()
        self.user_type = int(user_type)
        self.verify_ssl = verify_ssl
        self.cache_path = cache_path

    def _read_cache(self) -> dict[str, Any]:
        """读取本地用量缓存；未配置路径或读取失败时返回空字典。"""
        if not self.cache_path:
            return {}
        try:
            with open(self.cache_path, encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return {}

    def _write_cache(self, monthly, daily, user) -> None:
        """把月/日/用户信息写入缓存，并按日期合并历史数据。

        日数据按日期键、月数据按 timeAll 合并，避免只抓当月时
        覆盖掉此前缓存的历史月份；写入先落临时文件再原子替换。
        """
        if not self.cache_path:
            return
        try:
            # Merge daily by date key so that a fetch of only the current month
            # never wipes out previously cached historical months.
            old_daily = self._read_cache().get("daily") or []

            def _day_key(row):
                """生成某条日明细的日期键，优先用阶梯名称，其次用 time 前 10 位。"""
                items = row.get("list") or []
                return (items[0].get("stairStrName") if items else None) or (row.get("time") or "")[:10]

            merged = {_day_key(r): r for r in old_daily if _day_key(r)}
            for r in daily or []:
                k = _day_key(r)
                if k:
                    merged[k] = r
            all_daily = sorted(merged.values(), key=lambda r: (r.get("time") or ""), reverse=True)

            # Merge monthly by timeAll key as well.
            old_monthly = self._read_cache().get("monthly") or []
            mmap = {m.get("timeAll"): m for m in old_monthly if m.get("timeAll")}
            for m in monthly or []:
                if m.get("timeAll"):
                    mmap[m["timeAll"]] = m
            all_monthly = sorted(mmap.values(), key=lambda m: m.get("timeAll") or "", reverse=True)

            tmp = self.cache_path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump({"monthly": all_monthly, "daily": all_daily, "user": user}, f, ensure_ascii=False)
            import os
            os.replace(tmp, self.cache_path)
        except Exception as err:
            _LOGGER.debug("Cache write failed: %s", err)

    def _url(self, endpoint: str, params: dict[str, Any]) -> str:
        """拼接接口完整 URL：基础地址 + 端点 + URL 编码后的查询参数。"""
        return f"{API_BASE}{endpoint}?{urlencode(params)}"

    async def _get(self, endpoint: str, params: dict[str, Any], timeout: int = 20) -> dict[str, Any]:
        """请求 JSON 接口并解包标准的 {code,msg,data} 响应结构。

        非 200/0 的业务码会区分鉴权失败与一般错误，抛出对应异常。
        """
        url = self._url(endpoint, params)
        try:
            async with self.session.get(
                url, headers=HEADERS, ssl=self.verify_ssl,
                timeout=aiohttp.ClientTimeout(total=timeout)
            ) as resp:
                text = await resp.text()
                if resp.status != 200:
                    raise TangshanGasAPIError(f"HTTP {resp.status} from {endpoint}: {text[:200]}")
                data = json.loads(text)
        except TangshanGasAPIError:
            raise
        except Exception as err:
            raise TangshanGasAPIError(f"Request failed for {endpoint}: {err}") from err

        code = data.get("code")
        if code not in (200, "200", 0, "0"):
            msg = data.get("msg") or data.get("message") or ""
            # common auth failures
            if code in (1001, 401, "1001") or "openid" in str(msg).lower():
                raise TangshanGasAuthError(f"Auth error (code={code}): {msg}")
            raise TangshanGasAPIError(f"API error (code={code}): {msg}")
        return data.get("data") or {}

    async def get_accounts(self) -> list[dict[str, Any]]:
        """返回该 openId 绑定的燃气账户列表（含余额）。"""
        params = {"openId": self.openid, "userType": self.user_type}
        data = await self._get(EP_ACCOUNT_BINDING_LIST, params)
        # endpoint returns a list
        if isinstance(data, dict):
            return [data]
        if isinstance(data, list):
            return data
        return []

    async def get_user(self) -> dict[str, Any]:
        """获取当前 openId 对应的用户信息。"""
        params = {"openId": self.openid}
        data = await self._get(EP_SELECT_USER, params, timeout=10)
        return data if isinstance(data, dict) else {}

    async def get_user_count(self) -> Any:
        """查询用户数量统计。"""
        params = {"openId": self.openid}
        return await self._get(EP_SELECT_USER_COUNT, params)

    async def get_message_count(self) -> Any:
        """查询未读消息数量。"""
        params = {"openId": self.openid}
        return await self._get(EP_MESSAGE_COUNT, params)

    @staticmethod
    def _flow_params(account: dict[str, Any]) -> tuple[str, str, str]:
        """从账户信息构造 icList / posFlow / wlwFlow 三个查询参数值。"""
        ic_list = account.get("icList") or []
        if isinstance(ic_list, list):
            ic_str = ",".join(str(x) for x in ic_list)
        else:
            ic_str = str(ic_list)
        pos_flow = json.dumps(account.get("posFlow") or [], separators=(",", ":"))
        wlw_flow = json.dumps(account.get("wlwFlow") or [], separators=(",", ":"))
        return ic_str, pos_flow, wlw_flow

    async def get_monthly_consumption(self, account: dict[str, Any], year: int | None = None) -> list[dict[str, Any]]:
        """返回指定年份（默认今年）每月的用气量与气费。"""
        if year is None:
            year = time.localtime().tm_year
        ic_str, pos_flow, wlw_flow = self._flow_params(account)
        params = {
            "openId": self.openid,
            "time": str(year),
            "userType": self.user_type,
            "year": str(year),
            "openTime": "null",
            "icList": ic_str,
            "posFlow": pos_flow,
            "wlwFlow": wlw_flow,
        }
        data = await self._get(EP_GAS_CONSUMPTION, params, timeout=45)
        return data if isinstance(data, list) else []

    async def get_daily_consumption(
        self,
        account: dict[str, Any],
        month_summary: dict[str, Any] | None = None,
        year_month: str | None = None,
    ) -> list[dict[str, Any]]:
        """返回某个月（YYYY-MM）的每日用量明细。

        小程序会把月汇总里的 gasfee / gasTotal 回显到该请求，
        传入真实值才能拿到当月的日明细；失败则返回空列表。
        """
        month_summary = month_summary or {}
        if year_month is None:
            year_month = month_summary.get("timeAll") or time.strftime("%Y-%m")
        parts = year_month.split("-")
        mon = str(int(parts[1]))
        ic_str, pos_flow, wlw_flow = self._flow_params(account)
        gasfee = month_summary.get("gasfee", 0)
        gas_total = month_summary.get("gasTotal", 0)
        params = {
            "openId": self.openid,
            "time": year_month,
            "userType": self.user_type,
            "mon": mon,
            "gasfee": gasfee,
            "gasTotal": gas_total,
            "openTime": "null",
            "icList": ic_str,
            "posFlow": pos_flow,
            "wlwFlow": wlw_flow,
        }
        try:
            data = await self._get(EP_GAS_CONSUMPTION_LIST, params, timeout=45)
            return data if isinstance(data, list) else []
        except TangshanGasAPIError as err:
            _LOGGER.debug("Daily consumption fetch skipped: %s", err)
            return []

    async def fetch_all_data(self, include_usage: bool = True) -> dict[str, Any]:
        """抓取传感器所需的全部数据。

        余额接口（accountBindingList）是关键且很快（约 1 秒）；用量接口较慢且
        不稳定。include_usage=False 时只取余额，保证配置流程 / 首次刷新不超时。
        """
        accounts = await self.get_accounts()
        if not accounts:
            raise TangshanGasAuthError("No bound gas account found for this openId")

        primary = accounts[0]

        if not include_usage:
            cache = self._read_cache()
            return {
                "accounts": accounts,
                "primary": primary,
                "monthly": cache.get("monthly") or [],
                "daily": cache.get("daily") or [],
                "user": cache.get("user") or {},
            }

        # Best-effort optional data, fetched concurrently with short timeouts.
        monthly: list[dict[str, Any]] = []
        daily: list[dict[str, Any]] = []
        user: dict[str, Any] = {}

        async def _monthly():
            """尽力抓取月度用量，失败时记录日志并返回空列表。"""
            try:
                return await self.get_monthly_consumption(primary)
            except Exception as err:
                _LOGGER.debug("Monthly consumption fetch failed: %s", err)
                return []

        async def _user():
            """尽力抓取用户信息，失败时记录日志并返回空字典。"""
            try:
                return await self.get_user()
            except Exception as err:
                _LOGGER.debug("User info fetch failed: %s", err)
                return {}

        # Monthly + user in parallel (both short). Daily depends on the monthly
        # summary, so it runs after monthly but still with a short timeout.
        results = await asyncio.gather(_monthly(), _user(), return_exceptions=True)
        monthly = results[0] if isinstance(results[0], list) else []
        user = results[1] if isinstance(results[1], dict) else {}

        if monthly:
            try:
                daily = await self.get_daily_consumption(primary, monthly[0])
            except Exception as err:
                _LOGGER.debug("Daily consumption fetch failed: %s", err)
                daily = []

        # If live usage fetch came back empty, fall back to the last good cache.
        if not monthly or not daily:
            cache = self._read_cache()
            monthly = monthly or cache.get("monthly") or []
            daily = daily or cache.get("daily") or []
            user = user or cache.get("user") or {}
        else:
            self._write_cache(monthly, daily, user)
            # _write_cache merges the freshly fetched month into all historical
            # months. Read the merged result back so callers receive the FULL
            # dataset, not just the single month that was fetched live.
            cache = self._read_cache()
            monthly = cache.get("monthly") or monthly
            daily = cache.get("daily") or daily

        return {
            "accounts": accounts,
            "primary": primary,
            "monthly": monthly,
            "daily": daily,
            "user": user,
        }
