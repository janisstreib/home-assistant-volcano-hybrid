"""Support for S&B Vaporizer switches."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from homeassistant.components.switch import (
    SwitchDeviceClass,
    SwitchEntity,
    SwitchEntityDescription,
)
from homeassistant.const import STATE_ON, EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity

from .coordinator import SBVaporizerConfigEntry, SBVaporizerCoordinator
from .entity import SBVaporizerEntity, SBVaporizerEntityDescriptionMixin
from .sb_ble.const import DeviceType

PARALLEL_UPDATES = 0

_ALL = frozenset(DeviceType)
_VENTY_VEAZY = frozenset({DeviceType.VENTY, DeviceType.VEAZY})
_VOLCANO_VENTY_VEAZY = frozenset(
    {DeviceType.VOLCANO, DeviceType.VENTY, DeviceType.VEAZY}
)


@dataclass(frozen=True, kw_only=True)
class SBVaporizerSwitchEntityDescription(
    SBVaporizerEntityDescriptionMixin, SwitchEntityDescription
):
    """Description for an S&B Vaporizer switch entity."""

    device_types: frozenset[DeviceType] = field(default_factory=lambda: _ALL)


AUTO_CONNECT_DESCRIPTION = SwitchEntityDescription(
    key="auto_connect",
    translation_key="auto_connect",
    device_class=SwitchDeviceClass.SWITCH,
    entity_category=EntityCategory.CONFIG,
)

DESCRIPTIONS: list[SBVaporizerSwitchEntityDescription] = [
    SBVaporizerSwitchEntityDescription(
        key="showing_celsius",
        translation_key="showing_celsius",
        device_class=SwitchDeviceClass.SWITCH,
        entity_category=EntityCategory.CONFIG,
        entity_registry_enabled_default=False,
        device_types=_VOLCANO_VENTY_VEAZY,
    ),
    SBVaporizerSwitchEntityDescription(
        key="display_on_cooling",
        translation_key="display_on_cooling",
        device_class=SwitchDeviceClass.SWITCH,
        entity_category=EntityCategory.CONFIG,
        entity_registry_enabled_default=False,
        device_types=frozenset({DeviceType.VOLCANO}),
    ),
    SBVaporizerSwitchEntityDescription(
        key="vibration",
        translation_key="vibration",
        device_class=SwitchDeviceClass.SWITCH,
        entity_category=EntityCategory.CONFIG,
        entity_registry_enabled_default=False,
        device_types=_VOLCANO_VENTY_VEAZY,
    ),
    SBVaporizerSwitchEntityDescription(
        key="permanent_bluetooth",
        translation_key="permanent_bluetooth",
        device_class=SwitchDeviceClass.SWITCH,
        entity_category=EntityCategory.CONFIG,
        entity_registry_enabled_default=False,
        device_types=frozenset({DeviceType.VEAZY}),
    ),
    SBVaporizerSwitchEntityDescription(
        key="charge_current_opt",
        translation_key="charge_current_opt",
        device_class=SwitchDeviceClass.SWITCH,
        entity_category=EntityCategory.CONFIG,
        entity_registry_enabled_default=False,
        device_types=_VENTY_VEAZY,
    ),
    SBVaporizerSwitchEntityDescription(
        key="charge_voltage_limit",
        translation_key="charge_voltage_limit",
        device_class=SwitchDeviceClass.SWITCH,
        entity_category=EntityCategory.CONFIG,
        entity_registry_enabled_default=False,
        device_types=_VENTY_VEAZY,
    ),
    SBVaporizerSwitchEntityDescription(
        key="boost_visualization",
        translation_key="boost_visualization",
        device_class=SwitchDeviceClass.SWITCH,
        entity_category=EntityCategory.CONFIG,
        entity_registry_enabled_default=False,
        device_types=_VENTY_VEAZY,
    ),
    SBVaporizerSwitchEntityDescription(
        key="boost_timeout",
        translation_key="boost_timeout",
        device_class=SwitchDeviceClass.SWITCH,
        entity_category=EntityCategory.CONFIG,
        entity_registry_enabled_default=False,
        device_types=_VENTY_VEAZY,
    ),
]


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SBVaporizerConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the S&B Vaporizer BLE switches."""
    coordinator = entry.runtime_data
    entities: list[SBVaporizerSwitchEntity | SBVaporizerAutoConnectSwitch] = [
        SBVaporizerSwitchEntity(coordinator, description)
        for description in DESCRIPTIONS
        if coordinator.device_type in description.device_types
    ]
    entities.append(SBVaporizerAutoConnectSwitch(coordinator))
    async_add_entities(entities)


class SBVaporizerSwitchEntity(SBVaporizerEntity, SwitchEntity):
    """Representation of an S&B Vaporizer switch."""

    def __init__(
        self,
        coordinator: SBVaporizerCoordinator,
        description: SBVaporizerSwitchEntityDescription,
    ) -> None:
        """Initialize the switch."""
        super().__init__(coordinator, description)

    def _handle_coordinator_update(self) -> None:
        """Handle updated data from the coordinator."""
        self._attr_is_on = bool(self.coordinator.data.get(self._key))
        self.async_write_ha_state()

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Turn the entity on."""
        await getattr(self.coordinator, "set_" + self._key)(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Turn the entity off."""
        await getattr(self.coordinator, "set_" + self._key)(False)


class SBVaporizerAutoConnectSwitch(SBVaporizerEntity, SwitchEntity, RestoreEntity):
    """Switch that controls whether the integration connects on its own."""

    def __init__(self, coordinator: SBVaporizerCoordinator) -> None:
        """Initialize the switch."""
        super().__init__(coordinator, AUTO_CONNECT_DESCRIPTION, always_available=True)

    async def async_added_to_hass(self) -> None:
        """Restore the last auto-connect setting and apply it."""
        await super().async_added_to_hass()
        last_state = await self.async_get_last_state()
        self.coordinator.auto_connect = (
            last_state is None or last_state.state == STATE_ON
        )
        self._attr_is_on = self.coordinator.auto_connect

    def _handle_coordinator_update(self) -> None:
        """Reflect the coordinator's auto-connect state."""
        self._attr_is_on = self.coordinator.auto_connect
        self.async_write_ha_state()

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Enable automatic connecting."""
        await self.coordinator.async_set_auto_connect(enabled=True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Disable automatic connecting."""
        await self.coordinator.async_set_auto_connect(enabled=False)
