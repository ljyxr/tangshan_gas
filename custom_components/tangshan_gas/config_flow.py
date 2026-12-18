"""Config flow for 唐山燃气 integration."""
from __future__ import annotations

import logging
from typing import Any

import aiohttp
import voluptuous as vol
from homeassistant import config_entries
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import TangshanGasAPI, TangshanGasAPIError
from .const import (
    CONF_OPENID,
    CONF_REFRESH_INTERVAL,
    CONF_USER_TYPE,
    DEFAULT_REFRESH_INTERVAL,
    DEFAULT_USER_TYPE,
    DOMAIN,
)

_LOGGER = logging.getLogger(__name__)


async def _validate(hass, openid: str, user_type: int) -> tuple[bool, str, str]:
    """通过抓取账户列表校验 openId，返回 (是否成功, 账户描述, 错误键)。"""
    if not openid:
        return False, "", "openid_required"
    session = async_get_clientsession(hass)
    api = TangshanGasAPI(session, openid, user_type=user_type)
    try:
        accounts = await api.get_accounts()
    except TangshanGasAPIError as err:
        _LOGGER.warning("唐山燃气 validation failed: %s", err)
        return False, "", "cannot_connect"
    if not accounts:
        return False, "", "no_account"
    acc = accounts[0]
    desc = f"{acc.get('userName') or ''} {acc.get('accountNumber') or ''}".strip()
    return True, desc, ""


class TangshanGasConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Handle a config flow for 唐山燃气."""

    VERSION = 1

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.FlowResult:
        """用户手动添加集成的步骤：校验输入、去重、创建配置条目。"""
        errors: dict[str, str] = {}
        account_desc = ""
        if user_input is not None:
            openid = str(user_input[CONF_OPENID]).strip()
            user_type = int(user_input.get(CONF_USER_TYPE, DEFAULT_USER_TYPE))
            ok, desc, err_key = await _validate(self.hass, openid, user_type)
            if ok:
                account_desc = desc
                await self.async_set_unique_id(f"{DOMAIN}_{openid}")
                self._abort_if_unique_id_configured()
                return self.async_create_entry(
                    title=f"唐山燃气 {desc}".strip(),
                    data={
                        CONF_OPENID: openid,
                        CONF_REFRESH_INTERVAL: user_input.get(
                            CONF_REFRESH_INTERVAL, DEFAULT_REFRESH_INTERVAL
                        ),
                        CONF_USER_TYPE: user_type,
                    },
                )
            errors["base"] = err_key

        data_schema = vol.Schema(
            {
                vol.Required(CONF_OPENID): str,
                vol.Required(
                    CONF_REFRESH_INTERVAL, default=DEFAULT_REFRESH_INTERVAL
                ): vol.All(vol.Coerce(int), vol.Range(min=1, max=720)),
                vol.Optional(CONF_USER_TYPE, default=DEFAULT_USER_TYPE): vol.All(
                    vol.Coerce(int), vol.In([1, 2])
                ),
            }
        )
        return self.async_show_form(
            step_id="user", data_schema=data_schema, errors=errors
        )

    @staticmethod
    @callback
    def async_get_options_flow(
        config_entry: config_entries.ConfigEntry,
    ) -> TangshanGasOptionsFlow:
        """返回该集成的选项流程处理器实例。"""
        return TangshanGasOptionsFlow(config_entry)


class TangshanGasOptionsFlow(config_entries.OptionsFlowWithConfigEntry):
    """Options flow for 唐山燃气."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.FlowResult:
        """选项配置步骤：校验后更新 openId/刷新间隔并重载集成。"""
        errors: dict[str, str] = {}
        if user_input is not None:
            openid = str(user_input[CONF_OPENID]).strip()
            user_type = int(user_input.get(CONF_USER_TYPE, DEFAULT_USER_TYPE))
            ok, _desc, err_key = await _validate(self.hass, openid, user_type)
            if ok:
                self.hass.config_entries.async_update_entry(
                    self.config_entry,
                    data={**self.config_entry.data, **user_input, CONF_OPENID: openid},
                )
                await self.hass.config_entries.async_reload(self.config_entry.entry_id)
                return self.async_create_entry(title="", data={})
            errors["base"] = err_key

        options_schema = vol.Schema(
            {
                vol.Required(
                    CONF_OPENID, default=self.config_entry.data.get(CONF_OPENID)
                ): str,
                vol.Required(
                    CONF_REFRESH_INTERVAL,
                    default=self.config_entry.data.get(
                        CONF_REFRESH_INTERVAL, DEFAULT_REFRESH_INTERVAL
                    ),
                ): vol.All(vol.Coerce(int), vol.Range(min=1, max=720)),
                vol.Optional(
                    CONF_USER_TYPE,
                    default=self.config_entry.data.get(CONF_USER_TYPE, DEFAULT_USER_TYPE),
                ): vol.All(vol.Coerce(int), vol.In([1, 2])),
            }
        )
        return self.async_show_form(
            step_id="init", data_schema=options_schema, errors=errors
        )
