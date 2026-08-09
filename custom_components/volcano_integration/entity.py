"""Base entity for the S&B Vaporizer integration."""

from __future__ import annotations

from typing import TYPE_CHECKING

from homeassistant.helpers.entity import EntityDescription
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .sb_ble.const import DeviceType

if TYPE_CHECKING:
    from .coordinator import SBVaporizerCoordinator


class SBVaporizerEntityDescriptionMixin:
    """Mixin adding device-type filtering to entity descriptions."""

    device_types: frozenset[DeviceType]


class SBVaporizerEntity(CoordinatorEntity["SBVaporizerCoordinator"]):
    """Base entity for S&B Vaporizer devices."""

    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: SBVaporizerCoordinator,
        description: EntityDescription,
        *,
        always_available: bool = False,
    ) -> None:
        """Initialize the entity."""
        super().__init__(coordinator)
        self._always_available = always_available
        self.entity_description = description
        self._key = description.key
        address = coordinator.address
        self._attr_unique_id = f"{address}-{self._key}"
        self._attr_device_info = coordinator.device_info

    @property
    def available(self) -> bool:
        """Return if entity is available."""
        return self._always_available or super().available
