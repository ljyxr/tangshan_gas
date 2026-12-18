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
        await coordinator.async_fetch_usage()
        # Reschedule next poll after this one completes.
        entry.async_on_unload(async_call_later(hass, poll_seconds, _usage_fetch))

    entry.async_on_unload(async_call_later(hass, 10, _usage_fetch))
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unload_ok:
        hass.data[DOMAIN].pop(entry.entry_id, None)
    return unload_ok


async def _async_update_listener(hass: HomeAssistant, entry: ConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)
