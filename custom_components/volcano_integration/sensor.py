"""Sensor platform for S&B Vaporizer."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import EntityCategory, UnitOfTemperature, UnitOfTime
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import SBVaporizerConfigEntry
from .entity import SBVaporizerEntity, SBVaporizerEntityDescriptionMixin
from .sb_ble.const import DeviceType

if TYPE_CHECKING:
    from .coordinator import SBVaporizerCoordinator

PARALLEL_UPDATES = 0

_ALL = frozenset(DeviceType)
_VENTY_VEAZY = frozenset({DeviceType.VENTY, DeviceType.VEAZY})
_VENTY_VEAZY_CRAFTY = frozenset({DeviceType.VENTY, DeviceType.VEAZY, DeviceType.CRAFTY})
_VOLCANO = frozenset({DeviceType.VOLCANO})
_VOLCANO_CRAFTY = frozenset({DeviceType.VOLCANO, DeviceType.CRAFTY})


@dataclass(frozen=True, kw_only=True)
class SBVaporizerSensorEntityDescription(
    SBVaporizerEntityDescriptionMixin, SensorEntityDescription
):
    """Sensor entity description with device-type filtering."""

    device_types: frozenset[DeviceType] = field(default_factory=lambda: _ALL)


DESCRIPTIONS: list[SBVaporizerSensorEntityDescription] = [
    SBVaporizerSensorEntityDescription(
        key="rssi",
        translation_key="rssi",
        device_class=SensorDeviceClass.SIGNAL_STRENGTH,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement="dBm",
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        device_types=_ALL,
    ),
    SBVaporizerSensorEntityDescription(
        key="connected_addr",
        translation_key="connected_addr",
        entity_category=EntityCategory.DIAGNOSTIC,
        device_types=_ALL,
    ),
    SBVaporizerSensorEntityDescription(
        key="current_auto_off_time",
        translation_key="current_auto_off_time",
        device_class=SensorDeviceClass.DURATION,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfTime.MINUTES,
        device_types=_ALL,
    ),
    SBVaporizerSensorEntityDescription(
        key="current_on_time",
        translation_key="current_on_time",
        device_class=SensorDeviceClass.DURATION,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfTime.MINUTES,
        entity_registry_enabled_default=False,
        device_types=_VOLCANO,
    ),
    SBVaporizerSensorEntityDescription(
        key="heat_time",
        translation_key="heat_time",
        device_class=SensorDeviceClass.DURATION,
        state_class=SensorStateClass.TOTAL_INCREASING,
        native_unit_of_measurement=UnitOfTime.MINUTES,
        suggested_unit_of_measurement=UnitOfTime.HOURS,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        device_types=_ALL,
    ),
    SBVaporizerSensorEntityDescription(
        key="current_temp",
        translation_key="current_temp",
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        device_types=_VOLCANO_CRAFTY,
    ),
    SBVaporizerSensorEntityDescription(
        key="battery_level",
        translation_key="battery_level",
        device_class=SensorDeviceClass.BATTERY,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement="%",
        device_types=_VENTY_VEAZY_CRAFTY,
    ),
    SBVaporizerSensorEntityDescription(
        key="heater_runtime",
        translation_key="heater_runtime",
        device_class=SensorDeviceClass.DURATION,
        state_class=SensorStateClass.TOTAL_INCREASING,
        native_unit_of_measurement=UnitOfTime.MINUTES,
        suggested_unit_of_measurement=UnitOfTime.HOURS,
        entity_category=EntityCategory.DIAGNOSTIC,
        device_types=_VENTY_VEAZY,
    ),
    SBVaporizerSensorEntityDescription(
        key="charging_time",
        translation_key="charging_time",
        device_class=SensorDeviceClass.DURATION,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfTime.MINUTES,
        suggested_unit_of_measurement=UnitOfTime.HOURS,
        entity_category=EntityCategory.DIAGNOSTIC,
        device_types=_VENTY_VEAZY,
    ),
    SBVaporizerSensorEntityDescription(
        key="firmware_version",
        translation_key="firmware_version",
        entity_category=EntityCategory.DIAGNOSTIC,
        device_types=_VENTY_VEAZY_CRAFTY,
    ),
    SBVaporizerSensorEntityDescription(
        key="firmware_bootloader",
        translation_key="firmware_bootloader",
        entity_category=EntityCategory.DIAGNOSTIC,
        device_types=_VENTY_VEAZY_CRAFTY,
    ),
    SBVaporizerSensorEntityDescription(
        key="serial_number",
        translation_key="serial_number",
        entity_category=EntityCategory.DIAGNOSTIC,
        device_types=_VENTY_VEAZY,
    ),
]


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SBVaporizerConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up sensors from a config entry."""
    coordinator = entry.runtime_data
    entities: list[SBVaporizerSensorEntity] = []
    for description in DESCRIPTIONS:
        if coordinator.device_type in description.device_types:
            always_available = description.key in ("rssi", "connected_addr")
            entities.append(
                SBVaporizerSensorEntity(
                    coordinator, description, always_available=always_available
                )
            )
    async_add_entities(entities)


class SBVaporizerSensorEntity(SBVaporizerEntity, SensorEntity):
    """Sensor entity for S&B Vaporizer."""

    def __init__(
        self,
        coordinator: SBVaporizerCoordinator,
        description: SBVaporizerSensorEntityDescription,
        *,
        always_available: bool = False,
    ) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator, description, always_available=always_available)
        # Crafty stores auto-off times in seconds; Volcano in minutes.
        if (
            description.key in ("current_auto_off_time", "current_on_time")
            and coordinator.device_type == DeviceType.CRAFTY
        ):
            self._attr_native_unit_of_measurement = UnitOfTime.SECONDS

    def _handle_coordinator_update(self) -> None:
        """Update the sensor value."""
        self._attr_native_value = self.coordinator.data.get(self._key)
        self.async_write_ha_state()
