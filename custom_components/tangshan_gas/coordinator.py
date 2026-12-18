"""DataUpdateCoordinator for 唐山燃气."""
from __future__ import annotations

import logging
from datetime import timedelta
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import TangshanGasAPI, TangshanGasAPIError
from .const import DEFAULT_REFRESH_INTERVAL, DOMAIN

_LOGGER = logging.getLogger(__name__)


class TangshanGasCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Coordinator for 唐山燃气 data."""

    def __init__(
        self,
        hass: HomeAssistant,
        api: TangshanGasAPI,
        refresh_interval: int = DEFAULT_REFRESH_INTERVAL,
    ) -> None:
        """初始化协调器，设置刷新间隔（分钟）并保存 API 客户端。"""
        super().__init__(
            hass,
            _LOGGER,
            name=DOMAIN,
            update_interval=timedelta(minutes=refresh_interval),
        )
        self.api = api

    def __init_after(self) -> None:
        """标记首次刷新已完成。"""
        self._first_done = True

    async def async_fetch_usage(self) -> None:
        """后台尽力抓取用量数据并合并进当前数据，失败只记日志不影响主流程。"""
        try:
            _LOGGER.info("唐山燃气 background usage fetch started")
            data = await self.api.fetch_all_data(include_usage=True)
            _LOGGER.info("唐山燃气 background usage got monthly=%d daily=%d",
                         len(data.get("monthly") or []), len(data.get("daily") or []))
            if data and self.data:
                merged = dict(self.data)
                merged["monthly"] = data.get("monthly") or self.data.get("monthly") or []
                merged["daily"] = data.get("daily") or self.data.get("daily") or []
                merged["user"] = data.get("user") or self.data.get("user") or {}
                # update balance too
                merged["primary"] = data.get("primary") or self.data.get("primary")
                merged["accounts"] = data.get("accounts") or self.data.get("accounts")
                self.async_set_updated_data(merged)
                _LOGGER.info(
                    "唐山燃气 usage refreshed: monthly=%d, daily=%d",
                    len(merged["monthly"]), len(merged["daily"]),
                )
        except Exception as err:
            _LOGGER.debug("唐山燃气 background usage fetch failed: %s", err)

    async def _async_update_data(self) -> dict[str, Any]:
        """定时刷新入口：只取快速的余额数据，保留后台已合并的用量数据。

        用量接口慢且不稳定，交由独立后台轮询处理，不能拖累常规刷新。
        """
        # Periodic refresh stays balance-only (fast & reliable). Usage data is
        # handled by a separate background poller (see __init__.py) because the
        # usage endpoints are slow and flaky and must not fail normal updates.
        try:
            data = await self.api.fetch_all_data(include_usage=False)
            if not data or not data.get("accounts"):
                raise UpdateFailed("No account data received from 唐山燃气 API")
            self._first_done = True
            # Preserve usage data previously merged by the background poller;
            # this refresh only updates the (fast) balance.
            if self.data:
                data["monthly"] = self.data.get("monthly") or []
                data["daily"] = self.data.get("daily") or []
                data["user"] = self.data.get("user") or {}
            _LOGGER.info(
                "唐山燃气 data updated: accounts=%d, balance=%s, monthly=%d",
                len(data.get("accounts", [])),
                data.get("primary", {}).get("balance"),
                len(data.get("monthly", [])),
            )
            return data
        except TangshanGasAPIError as err:
            raise UpdateFailed(f"唐山燃气 API error: {err}") from err
        except Exception as err:
            raise UpdateFailed(f"Unexpected error: {err}") from err
