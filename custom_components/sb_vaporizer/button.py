"""Button platform for S&B Vaporizer."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

from homeassistant.components.button import ButtonEntity, ButtonEntityDescription
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import SBVaporizerConfigEntry, SBVaporizerCoordinator
from .entity import SBVaporizerEntity, SBVaporizerEntityDescriptionMixin
from .sb_ble.const import DeviceType

PARALLEL_UPDATES = 0

_ALL = frozenset(DeviceType)
_VENTY_VEAZY_CRAFTY = frozenset({DeviceType.VENTY, DeviceType.VEAZY, DeviceType.CRAFTY})

PressFn = Callable[[SBVaporizerCoordinator], Awaitable[Any]]


@dataclass(frozen=True, kw_only=True)
class SBVaporizerButtonEntityDescription(
    SBVaporizerEntityDescriptionMixin, ButtonEntityDescription
):
    """Button entity description with device-type filtering."""

    device_types: frozenset[DeviceType] = field(default_factory=lambda: _ALL)
    press_fn: PressFn


DESCRIPTIONS: list[SBVaporizerButtonEntityDescription] = [
    SBVaporizerButtonEntityDescription(
        key="reconnect",
        translation_key="reconnect",
        entity_category=EntityCategory.DIAGNOSTIC,
        device_types=_ALL,
        press_fn=lambda c: c.reconnect(),
    ),
    SBVaporizerButtonEntityDescription(
        key="delayed_reconnect",
        translation_key="delayed_reconnect",
        entity_category=EntityCategory.DIAGNOSTIC,
        device_types=_ALL,
        press_fn=lambda c: c.delayed_reconnect(),
    ),
    SBVaporizerButtonEntityDescription(
        key="factory_reset",
        translation_key="factory_reset",
        entity_category=EntityCategory.DIAGNOSTIC,
        device_types=_VENTY_VEAZY_CRAFTY,
        press_fn=lambda c: c.factory_reset(),
    ),
]


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SBVaporizerConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up buttons from a config entry."""
    coordinator = entry.runtime_data
    async_add_entities(
        SBVaporizerButtonEntity(coordinator, description)
        for description in DESCRIPTIONS
        if coordinator.device_type in description.device_types
    )


class SBVaporizerButtonEntity(SBVaporizerEntity, ButtonEntity):
    """Button entity for S&B Vaporizer."""

    def __init__(
        self,
        coordinator: SBVaporizerCoordinator,
        description: SBVaporizerButtonEntityDescription,
    ) -> None:
        """Initialize the button."""
        super().__init__(coordinator, description, always_available=True)
        self._press_fn = description.press_fn

    async def async_press(self) -> None:
        """Press the button."""
        await self._press_fn(self.coordinator)
