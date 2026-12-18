"""API client for 唐山燃气网上营业厅 (Tangshan Gas) mini-program."""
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
    """Base exception for Tangshan Gas API errors."""


class TangshanGasAuthError(TangshanGasAPIError):
    """Authentication / openId error."""


def _safe_float(value: Any, default: float = 0.0) -> float:
    """Safely convert a value to float."""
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
    """Tangshan Gas mini-program API client.

    Auth is a plain WeChat openId passed as a query parameter — no token,
    cookie or client certificate is required. The mini-program's requests use
    a fixed Referer and User-Agent, which we replicate.
    """

    def __init__(
        self,
        session: ClientSession,
        openid: str,
        user_type: int = 1,
        verify_ssl: bool = True,
        cache_path: str | None = None,
    ) -> None:
        self.session = session
        self.openid = openid.strip()
        self.user_type = int(user_type)
        self.verify_ssl = verify_ssl
        self.cache_path = cache_path

    def _read_cache(self) -> dict[str, Any]:
        if not self.cache_path:
            return {}
        try:
            with open(self.cache_path, encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return {}

    def _write_cache(self, monthly, daily, user) -> None:
        if not self.cache_path:
            return
        try:
            # Merge daily by date key so that a fetch of only the current month
            # never wipes out previously cached historical months.
            old_daily = self._read_cache().get("daily") or []

            def _day_key(row):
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
        return f"{API_BASE}{endpoint}?{urlencode(params)}"

    async def _get(self, endpoint: str, params: dict[str, Any], timeout: int = 20) -> dict[str, Any]:
        """GET a JSON endpoint and unwrap the standard {code,msg,data} envelope."""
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
        """Return the list of bound gas accounts (含余额)."""
        params = {"openId": self.openid, "userType": self.user_type}
        data = await self._get(EP_ACCOUNT_BINDING_LIST, params)
        # endpoint returns a list
        if isinstance(data, dict):
            return [data]
        if isinstance(data, list):
            return data
        return []

    async def get_user(self) -> dict[str, Any]:
        params = {"openId": self.openid}
        data = await self._get(EP_SELECT_USER, params, timeout=10)
        return data if isinstance(data, dict) else {}

    async def get_user_count(self) -> Any:
        params = {"openId": self.openid}
        return await self._get(EP_SELECT_USER_COUNT, params)

    async def get_message_count(self) -> Any:
        params = {"openId": self.openid}
        return await self._get(EP_MESSAGE_COUNT, params)

    @staticmethod
    def _flow_params(account: dict[str, Any]) -> tuple[str, str, str]:
        """Build icList / posFlow / wlwFlow query values from an account."""
        ic_list = account.get("icList") or []
        if isinstance(ic_list, list):
            ic_str = ",".join(str(x) for x in ic_list)
        else:
            ic_str = str(ic_list)
        pos_flow = json.dumps(account.get("posFlow") or [], separators=(",", ":"))
        wlw_flow = json.dumps(account.get("wlwFlow") or [], separators=(",", ":"))
        return ic_str, pos_flow, wlw_flow

    async def get_monthly_consumption(self, account: dict[str, Any], year: int | None = None) -> list[dict[str, Any]]:
        """Return per-month gas volume & fee for the current year."""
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
        """Return per-day usage detail for a month (YYYY-MM).

        The mini-program echoes gasfee/gasTotal from the month summary into
        this request; passing the real values yields the daily detail.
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
        """Fetch data needed by the sensors.

        The balance (accountBindingList) is the critical, fast call (~1s).
        Usage endpoints are slow/flaky; when include_usage=False only balance
        is fetched so config flow / first refresh never time out.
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
            try:
                return await self.get_monthly_consumption(primary)
            except Exception as err:
                _LOGGER.debug("Monthly consumption fetch failed: %s", err)
                return []

        async def _user():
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
