"""Constants for the Tangshan Gas (唐山燃气网上营业厅) integration."""
from __future__ import annotations

from homeassistant.const import Platform

DOMAIN = "tangshan_gas"
NAME = "唐山燃气"

PLATFORMS = [Platform.SENSOR]

# Configuration keys
CONF_OPENID = "openid"
CONF_REFRESH_INTERVAL = "refresh_interval"
CONF_USER_TYPE = "user_type"

# Defaults
DEFAULT_REFRESH_INTERVAL = 30  # minutes
DEFAULT_USER_TYPE = 1

# API base — 唐山燃气网上营业厅小程序后端 ( rqkf.tangshangas.net )
API_BASE = "https://rqkf.tangshangas.net:4430/apis/business-gas-rqjt-wkf//wkf/"

# Endpoints (relative to API_BASE)
EP_ACCOUNT_BINDING_LIST = "account/accountBindingList"
EP_GAS_CONSUMPTION = "account/gasConsumption"
EP_GAS_CONSUMPTION_LIST = "account/gasConsumptionList"
EP_SELECT_USER = "wechat/selectUser"
EP_SELECT_USER_COUNT = "account/selectUserCount"
EP_MESSAGE_COUNT = "message/messageCount"

# WeChat mini-program request headers
WX_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/144.0.0.0 Safari/537.36 "
    "MicroMessenger/7.0.20.1781(0x6700143B) NetType/WIFI "
    "MiniProgramEnv/Windows WindowsWechat/WMPF "
    "WindowsWechat(0x63090a13) UnifiedPCWindowsWechat(0xf254210b) XWEB/26318"
)
REFERER = "https://servicewechat.com/wx80feddd7be8dc195/14/page-frame.html"

HEADERS = {
    "User-Agent": WX_USER_AGENT,
    "Content-Type": "application/json",
    "Accept": "*/*",
    "Referer": REFERER,
    "xweb_xhr": "1",
}

ATTR_ACCOUNT_NUMBER = "account_number"
ATTR_ACCOUNT = "account"
ATTR_USER_NAME = "user_name"
ATTR_USER_ADDR = "user_addr"
ATTR_USER_PHONE = "user_phone"
ATTR_ACCOUNT_LABEL = "account_label"
ATTR_ABBREVIATION = "abbreviation"
ATTR_BY_TIME = "by_time"
