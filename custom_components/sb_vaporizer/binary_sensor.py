"""Binary sensor platform for S&B Vaporizer."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
    BinarySensorEntityDescription,
)
from homeassistant.const import EntityCategory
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


@dataclass(frozen=True, kw_only=True)
class SBVaporizerBinarySensorEntityDescription(
    SBVaporizerEntityDescriptionMixin, BinarySensorEntityDescription
):
    """Binary sensor entity description with device-type filtering."""

    device_types: frozenset[DeviceType] = field(default_factory=lambda: _ALL)


DESCRIPTIONS: list[SBVaporizerBinarySensorEntityDescription] = [
    SBVaporizerBinarySensorEntityDescription(
        key="connected",
        translation_key="connected",
        device_class=BinarySensorDeviceClass.CONNECTIVITY,
        entity_category=EntityCategory.DIAGNOSTIC,
        device_types=_ALL,
    ),
    SBVaporizerBinarySensorEntityDescription(
        key="auto_shutdown",
        translation_key="auto_shutdown",
        device_class=BinarySensorDeviceClass.PROBLEM,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        device_types=_ALL,
    ),
    SBVaporizerBinarySensorEntityDescription(
        key="prv1_error",
        translation_key="prv1_error",
        device_class=BinarySensorDeviceClass.PROBLEM,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        device_types=frozenset({DeviceType.VOLCANO}),
    ),
    SBVaporizerBinarySensorEntityDescription(
        key="prv2_error",
        translation_key="prv2_error",
        device_class=BinarySensorDeviceClass.PROBLEM,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        device_types=frozenset({DeviceType.VOLCANO}),
    ),
    SBVaporizerBinarySensorEntityDescription(
        key="charging",
        translation_key="charging",
        device_class=BinarySensorDeviceClass.BATTERY_CHARGING,
        device_types=_VENTY_VEAZY,
    ),
    SBVaporizerBinarySensorEntityDescription(
        key="setpoint_reached",
        translation_key="setpoint_reached",
        device_class=BinarySensorDeviceClass.RUNNING,
        device_types=_VENTY_VEAZY,
    ),
]


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SBVaporizerConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up binary sensors from a config entry."""
    coordinator = entry.runtime_data
    entities: list[SBVaporizerBinarySensorEntity] = []
    for description in DESCRIPTIONS:
        if coordinator.device_type in description.device_types:
            always_available = description.key == "connected"
            entities.append(
                SBVaporizerBinarySensorEntity(
                    coordinator, description, always_available=always_available
                )
            )
    async_add_entities(entities)


class SBVaporizerBinarySensorEntity(SBVaporizerEntity, BinarySensorEntity):
    """Binary sensor entity for S&B Vaporizer."""

    def __init__(
        self,
        coordinator: SBVaporizerCoordinator,
        description: SBVaporizerBinarySensorEntityDescription,
        *,
        always_available: bool = False,
    ) -> None:
        """Initialize the binary sensor."""
        super().__init__(coordinator, description, always_available=always_available)
        if description.key == "connected":
            self._attr_is_on = False

    def _handle_coordinator_update(self) -> None:
        """Update the binary sensor state."""
        self._attr_is_on = self.coordinator.data.get(self._key)
        self.async_write_ha_state()
