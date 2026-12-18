"""The 唐山燃气 integration."""
from __future__ import annotations

import logging
from datetime import timedelta

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.event import async_call_later

from .api import TangshanGasAPI
from .const import (
    CONF_OPENID,
    CONF_REFRESH_INTERVAL,
    CONF_USER_TYPE,
    DEFAULT_REFRESH_INTERVAL,
    DEFAULT_USER_TYPE,
    DOMAIN,
    PLATFORMS,
)
from .coordinator import TangshanGasCoordinator

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """设置配置条目：创建 API 与协调器、首次刷新、转发平台并启动后台用量轮询。"""
    hass.data.setdefault(DOMAIN, {})

    api = TangshanGasAPI(
        session=async_get_clientsession(hass),
        openid=entry.data[CONF_OPENID],
        user_type=entry.data.get(CONF_USER_TYPE, DEFAULT_USER_TYPE),
        cache_path=hass.config.path("tangshan_gas_usage_cache.json"),
    )
    coordinator = TangshanGasCoordinator(
        hass,
        api,
        refresh_interval=entry.data.get(CONF_REFRESH_INTERVAL, DEFAULT_REFRESH_INTERVAL),
    )
    hass.data[DOMAIN][entry.entry_id] = coordinator

    await coordinator.async_config_entry_first_refresh()

    entry.async_on_unload(entry.add_update_listener(_async_update_listener))
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    # Usage endpoints are slow/flaky (~1-2 min). Schedule via async_call_later
    # so HA bootstrap is never blocked; each run reschedules itself.
    poll_seconds = max(entry.data.get(CONF_REFRESH_INTERVAL, 30), 10) * 60

    async def _usage_fetch(_now) -> None:
        """后台用量轮询回调：抓一次用量并在结束后重新排下一次。"""
        await coordinator.async_fetch_usage()
        # Reschedule next poll after this one completes.
        entry.async_on_unload(async_call_later(hass, poll_seconds, _usage_fetch))

    entry.async_on_unload(async_call_later(hass, 10, _usage_fetch))
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """卸载配置条目：卸载各平台并清理协调器缓存。"""
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unload_ok:
        hass.data[DOMAIN].pop(entry.entry_id, None)
    return unload_ok


async def _async_update_listener(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """配置选项变更监听器：重新加载该配置条目使改动生效。"""
    await hass.config_entries.async_reload(entry.entry_id)
