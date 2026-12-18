"""传感器平台：唐山燃气。

余额传感器设计成水费/燃气卡片（xiaoshi-state-grid-button）现有余额实体的直接替代品：
纯数值 state、state_class=total、单位“元”、图标 mdi:cash，这样手机 UI 卡片
无需任何卡片层改动即可正常工作。
"""
from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .api import _safe_float
from .const import (
    ATTR_ACCOUNT,
    ATTR_ACCOUNT_LABEL,
    ATTR_ACCOUNT_NUMBER,
    ATTR_ABBREVIATION,
    ATTR_BY_TIME,
    ATTR_USER_ADDR,
    ATTR_USER_NAME,
    ATTR_USER_PHONE,
    DOMAIN,
)
from .coordinator import TangshanGasCoordinator

_LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True, kw_only=True)
class GasSensorEntityDescription(SensorEntityDescription):
    """燃气传感器描述：在标准传感器描述上增加取值函数与属性函数。"""

    value_fn: Callable[[dict[str, Any]], Any]
    attributes_fn: Callable[[dict[str, Any]], dict[str, Any]] | None = None


def _primary(data: dict[str, Any]) -> dict[str, Any]:
    """从汇总数据里取出主账户（绑定账户列表的第一项）。"""
    return data.get("primary") or {}


def _build_daylist(data: dict[str, Any]) -> list[dict[str, Any]]:
    """构造日历日列表，供 xiaoshi-state-grid-button 的燃气版本使用。

    卡片会把 f_gas/e_gas 归一化为 dayEleNum/dayEleCost（utility_type=gas）。
    """
    daily = data.get("daily") or []
    result: list[dict[str, Any]] = []
    for row in daily:
        items = row.get("list") or []
        day = (items[0].get("stairStrName") if items else None) or (row.get("time") or "")[:10]
        if not day:
            continue
        usage = 0.0
        for it in items:
            usage += _safe_float(it.get("thisUse"))
        if usage == 0:
            usage = _safe_float(row.get("thisUse"))
        fee = _safe_float(row.get("gasfee"))
        if fee == 0 and items:
            for it in items:
                fee += _safe_float(it.get("price")) * _safe_float(it.get("thisUse"))
        result.append({
            "day": str(day)[:10],
            "f_gas": round(usage, 2),
            "e_gas": round(fee, 2),
        })
    result.sort(key=lambda x: x["day"], reverse=True)
    return result


def _build_monthlist(data: dict[str, Any]) -> list[dict[str, Any]]:
    """构造日历月列表（燃气字段：f_gas_total / e_gas_total）。"""
    monthly = data.get("monthly") or []
    result: list[dict[str, Any]] = []
    for m in monthly:
        ym = m.get("timeAll") or ""
        if not ym:
            continue
        result.append({
            "month": str(ym)[:7],
            "f_gas_total": _safe_float(m.get("gasTotal")),
            "e_gas_total": _safe_float(m.get("gasfee")),
        })
    result.sort(key=lambda x: x["month"], reverse=True)
    return result


def _build_yearlist(data: dict[str, Any]) -> list[dict[str, Any]]:
    """把月列表按年份汇总，生成日历的年度汇总列表。"""
    years: dict[str, dict[str, Any]] = {}
    for m in _build_monthlist(data):
        y = m["month"][:4]
        if not y:
            continue
        entry = years.setdefault(y, {"year": y, "yearEleNum": 0.0, "yearEleCost": 0.0})
        entry["yearEleNum"] += m["f_gas_total"]
        entry["yearEleCost"] += m["e_gas_total"]
    result = []
    for y in sorted(years, reverse=True):
        entry = years[y]
        entry["yearEleNum"] = round(entry["yearEleNum"], 2)
        entry["yearEleCost"] = round(entry["yearEleCost"], 2)
        result.append(entry)
    return result


def _remain_days(data: dict[str, Any]) -> int | None:
    """根据余额与近期日均气费估算余额可用天数，数据不足时返回 None。"""
    balance = _safe_float(_primary(data).get("balance"))
    if balance <= 0:
        return None
    charged = [d for d in _build_daylist(data) if d["e_gas"] > 0]
    if not charged:
        return None
    avg = sum(d["e_gas"] for d in charged) / len(charged)
    if avg <= 0:
        return None
    return max(0, int(balance / avg))


def _account_attrs(data: dict[str, Any]) -> dict[str, Any]:
    """生成余额传感器的额外属性：账户信息 + 日历日/月/年列表 + 计费标准。

    卡片只有检测到“计费标准”存在才会显示右上角分析面板，燃气采用单一
    平均单价作为计费标准。
    """
    acc = _primary(data)
    # xiaoshi-state-grid-button renders the right-hand analysis panel only when
    # 计费标准 exists. Gas uses a single flat tariff (平均单价).
    price = _gas_price(data)
    billing = {
        "计费标准": "平均单价",
        "平均单价": price if price is not None else 0,
    }
    return {
        ATTR_ACCOUNT_NUMBER: acc.get("accountNumber"),
        ATTR_ACCOUNT: acc.get("account"),
        ATTR_USER_NAME: acc.get("userName"),
        ATTR_USER_ADDR: acc.get("userAddr"),
        ATTR_USER_PHONE: acc.get("userPhone"),
        ATTR_ACCOUNT_LABEL: acc.get("accountLabel"),
        ATTR_ABBREVIATION: acc.get("abbreviation"),
        ATTR_BY_TIME: acc.get("byTime"),
        # Calendar detail consumed by xiaoshi-state-grid-button (utility_type: gas)
        "daylist": _build_daylist(data),
        "monthlist": _build_monthlist(data),
        "yearlist": _build_yearlist(data),
        "剩余天数": _remain_days(data),
        "计费标准": billing,
    }


def _current_month(data: dict[str, Any]) -> dict[str, Any]:
    """取出当前月（月列表第一项）的汇总数据，空则返回空字典。"""
    monthly = data.get("monthly") or []
    if not monthly:
        return {}
    # monthly entries look like {timeAll: '2026-12', gasTotal, gasfee, time}
    return monthly[0]


def _today_usage(data: dict[str, Any]) -> float:
    """计算当日（实为最近）用气量：优先日明细，其次日费用，最后回退月总量。"""
    daily = data.get("daily") or []
    total = 0.0
    for row in daily:
        for item in row.get("list") or []:
            total += _safe_float(item.get("thisUse"))
    if total == 0:
        for row in daily:
            total += _safe_float(row.get("gasfee"))
    # Fallback: month total when daily detail unavailable
    if total == 0:
        total = _safe_float(_current_month(data).get("gasTotal"))
    return round(total, 2)


def _gas_price(data: dict[str, Any]) -> float | None:
    """从日明细的 price 或月汇总的气费/气量推导单位气价，取不到返回 None。"""
    daily = data.get("daily") or []
    for row in daily:
        for item in row.get("list") or []:
            p = _safe_float(item.get("price"))
            if p > 0:
                return round(p, 2)
    month = _current_month(data)
    gas_total = _safe_float(month.get("gasTotal"))
    fee = _safe_float(month.get("gasfee"))
    if gas_total > 0 and fee > 0:
        return round(fee / gas_total, 2)
    return None


SENSOR_DESCRIPTIONS: list[GasSensorEntityDescription] = [
    # ---- Main balance sensor: matches the water/gas card format exactly ----
    GasSensorEntityDescription(
        key="balance",
        translation_key="balance",
        native_unit_of_measurement="元",
        state_class=SensorStateClass.TOTAL,
        icon="mdi:cash",
        value_fn=lambda data: _safe_float(_primary(data).get("balance")) or None,
        attributes_fn=_account_attrs,
    ),
    # ---- Usage / fee sensors ----
    GasSensorEntityDescription(
        key="monthly_fee",
        translation_key="monthly_fee",
        native_unit_of_measurement="元",
        state_class=SensorStateClass.TOTAL,
        icon="mdi:cash-clock",
        value_fn=lambda data: (
            _safe_float(_current_month(data).get("gasfee"))
            if _current_month(data)
            else None
        ),
    ),
    GasSensorEntityDescription(
        key="monthly_usage",
        translation_key="monthly_usage",
        device_class=SensorDeviceClass.GAS,
        native_unit_of_measurement="m³",
        state_class=SensorStateClass.TOTAL,
        icon="mdi:fire",
        value_fn=lambda data: (
            _safe_float(_current_month(data).get("gasTotal"))
            if _current_month(data)
            else None
        ),
    ),
    GasSensorEntityDescription(
        key="daily_usage",
        translation_key="daily_usage",
        device_class=SensorDeviceClass.GAS,
        native_unit_of_measurement="m³",
        state_class=SensorStateClass.TOTAL,
        icon="mdi:fire",
        value_fn=lambda data: _today_usage(data) or None,
    ),
    GasSensorEntityDescription(
        key="gas_price",
        translation_key="gas_price",
        native_unit_of_measurement="元/m³",
        icon="mdi:currency-cny",
        value_fn=_gas_price,
    ),
]


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """从配置条目加载协调器，按描述批量创建并添加全部燃气传感器。"""
    coordinator: TangshanGasCoordinator = hass.data[DOMAIN][entry.entry_id]
    entities = [
        TangshanGasSensor(coordinator, entry, desc) for desc in SENSOR_DESCRIPTIONS
    ]
    async_add_entities(entities)


class TangshanGasSensor(CoordinatorEntity[TangshanGasCoordinator], SensorEntity):
    """唐山燃气传感器实体。"""

    _attr_has_entity_name = True
    entity_description: GasSensorEntityDescription

    def __init__(
        self,
        coordinator: TangshanGasCoordinator,
        entry: ConfigEntry,
        description: GasSensorEntityDescription,
    ) -> None:
        """初始化传感器：绑定协调器、设置唯一 ID/设备信息/可预测的实体 ID。"""
        super().__init__(coordinator)
        self.entity_description = description
        self._entry = entry
        self._attr_unique_id = f"{entry.entry_id}_{description.key}"

        account_number = _primary(coordinator.data or {}).get("accountNumber") or ""
        device_name = f"唐山燃气 {account_number}".strip()

        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=device_name,
            manufacturer="唐山市燃气集团",
            model="网上营业厅",
        )

        # Explicit, predictable entity_id. The balance entity in particular is
        # referenced by the phone UI water/gas card.
        if account_number:
            self.entity_id = f"sensor.tangshan_gas_{account_number}_{description.key}"
        else:
            self.entity_id = f"sensor.{DOMAIN}_{description.key}"

    @property
    def native_value(self) -> Any:
        """返回传感器数值：把协调器数据交给描述里的取值函数计算。"""
        if not self.coordinator.data:
            return None
        return self.entity_description.value_fn(self.coordinator.data)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """返回额外属性：调用描述里的属性函数，无数据时返回空字典。"""
        if not self.coordinator.data or not self.entity_description.attributes_fn:
            return {}
        return self.entity_description.attributes_fn(self.coordinator.data)

    @property
    def available(self) -> bool:
        """实体是否可用：协调器可用且已有数据才可用。"""
        return super().available and bool(self.coordinator.data)
