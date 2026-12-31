"""水表传感器。"""
from __future__ import annotations

from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import UnitOfVolume
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceEntryType
from homeassistant.helpers.entity import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .api import CONF_ARCHIVE_LABEL, CONF_ARCHIVE_NO, DOMAIN
from .coordinator import WatergddCoordinator

SENSOR_TYPES: tuple[SensorEntityDescription, ...] = (
    SensorEntityDescription(
        key="this_month_read",
        translation_key="this_month_read",
        native_unit_of_measurement=UnitOfVolume.CUBIC_METERS,
        device_class=SensorDeviceClass.WATER,
        state_class=SensorStateClass.TOTAL_INCREASING,
        suggested_display_precision=2,
    ),
    SensorEntityDescription(
        key="really_use",
        translation_key="really_use",
        native_unit_of_measurement=UnitOfVolume.CUBIC_METERS,
        device_class=SensorDeviceClass.WATER,
        state_class=SensorStateClass.TOTAL_INCREASING,
        suggested_display_precision=2,
    ),
    SensorEntityDescription(
        key="total_water_fee",
        translation_key="total_water_fee",
        native_unit_of_measurement="CNY",
        device_class=SensorDeviceClass.MONETARY,
        state_class=SensorStateClass.TOTAL,
        suggested_display_precision=2,
    ),
    SensorEntityDescription(
        key="sewage_fee",
        translation_key="sewage_fee",
        native_unit_of_measurement="CNY",
        device_class=SensorDeviceClass.MONETARY,
        state_class=SensorStateClass.TOTAL,
        suggested_display_precision=2,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator: WatergddCoordinator = entry.runtime_data
    async_add_entities(
        WatergddSensor(coordinator, entry, description)
        for description in SENSOR_TYPES
    )


class WatergddSensor(CoordinatorEntity[WatergddCoordinator], SensorEntity):
    """单个抄表字段；附加月份、缴费状态等只读属性。"""

    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: WatergddCoordinator,
        entry: ConfigEntry,
        description: SensorEntityDescription,
    ) -> None:
        super().__init__(coordinator)
        self.entity_description = description
        self._attr_unique_id = f"{entry.entry_id}_{description.key}"
        label = entry.data.get(CONF_ARCHIVE_LABEL) or "水表"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.data[CONF_ARCHIVE_NO])},
            manufacturer="Water Utility",
            model="Water Meter",
            name=f"Water Meter {label}",
            entry_type=DeviceEntryType.SERVICE,
        )

    @property
    def native_value(self) -> Any:
        return (self.coordinator.data or {}).get(self.entity_description.key)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        data = self.coordinator.data or {}
        attributes = {
            "read_meter_month": data.get("read_meter_month"),
            "last_month_read": data.get("last_month_read"),
            "collection_status": data.get("collection_status"),
            "water_use_type": data.get("water_use_type"),
        }
        return {key: value for key, value in attributes.items() if value is not None}
