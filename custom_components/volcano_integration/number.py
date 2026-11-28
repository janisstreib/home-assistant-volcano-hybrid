"""Number platform for S&B Vaporizer."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from homeassistant.components.number import (
    NumberEntity,
    NumberEntityDescription,
    NumberMode,
)
from homeassistant.const import EntityCategory, UnitOfTemperature, UnitOfTime
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import SBVaporizerConfigEntry
from .entity import SBVaporizerEntity, SBVaporizerEntityDescriptionMixin
from .sb_ble.const import (
    CRAFTY_AUTO_OFF_MAX,
    CRAFTY_AUTO_OFF_STEP,
    CRAFTY_BOOST_TEMP_MAX,
    CRAFTY_BOOST_TEMP_MIN,
    VENTY_AUTO_SHUTDOWN_MAX,
    VENTY_BOOST_TEMP_MAX,
    VENTY_BOOST_TEMP_MIN,
    VENTY_LED_BRIGHTNESS_MAX,
    VENTY_LED_BRIGHTNESS_MIN,
    VENTY_MAX_TEMP,
    DeviceType,
)

if TYPE_CHECKING:
    from .coordinator import SBVaporizerCoordinator

PARALLEL_UPDATES = 0

_ALL = frozenset(DeviceType)
_VOLCANO = frozenset({DeviceType.VOLCANO})
_VENTY_VEAZY = frozenset({DeviceType.VENTY, DeviceType.VEAZY})
_VENTY_VEAZY_CRAFTY = frozenset({DeviceType.VENTY, DeviceType.VEAZY, DeviceType.CRAFTY})

# Venty/Veazy boost temperatures are offsets stacked on the setpoint, so their
# entities get a dynamic upper bound instead of a fixed range.
_BOOST_OFFSET_KEYS = frozenset({"boost_temp", "super_boost_temp"})


@dataclass(frozen=True, kw_only=True)
class SBVaporizerNumberEntityDescription(
    SBVaporizerEntityDescriptionMixin, NumberEntityDescription
):
    """Number entity description with device-type filtering."""

    device_types: frozenset[DeviceType] = field(default_factory=lambda: _ALL)


DESCRIPTIONS: list[SBVaporizerNumberEntityDescription] = [
    SBVaporizerNumberEntityDescription(
        key="shut_off",
        translation_key="shut_off",
        native_min_value=0,
        native_max_value=360,
        native_step=30,
        native_unit_of_measurement=UnitOfTime.MINUTES,
        mode=NumberMode.BOX,
        entity_category=EntityCategory.CONFIG,
        entity_registry_enabled_default=False,
        device_types=_VOLCANO,
    ),
    SBVaporizerNumberEntityDescription(
        key="led_brightness",
        translation_key="led_brightness",
        native_min_value=0,
        native_max_value=100,
        native_step=1,
        mode=NumberMode.SLIDER,
        entity_category=EntityCategory.CONFIG,
        entity_registry_enabled_default=False,
        device_types=_ALL,
    ),
    SBVaporizerNumberEntityDescription(
        key="auto_shutdown",
        translation_key="auto_shutdown",
        native_min_value=0,
        native_max_value=VENTY_AUTO_SHUTDOWN_MAX,
        native_step=1,
        native_unit_of_measurement=UnitOfTime.SECONDS,
        mode=NumberMode.BOX,
        entity_category=EntityCategory.CONFIG,
        device_types=frozenset({DeviceType.CRAFTY}),
    ),
    SBVaporizerNumberEntityDescription(
        key="boost_temp",
        translation_key="boost_temp",
        native_min_value=VENTY_BOOST_TEMP_MIN,
        native_max_value=VENTY_BOOST_TEMP_MAX,
        native_step=1,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        mode=NumberMode.SLIDER,
        device_types=_VENTY_VEAZY_CRAFTY,
    ),
    SBVaporizerNumberEntityDescription(
        key="super_boost_temp",
        translation_key="super_boost_temp",
        native_min_value=VENTY_BOOST_TEMP_MIN,
        native_max_value=VENTY_BOOST_TEMP_MAX,
        native_step=1,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        mode=NumberMode.SLIDER,
        device_types=frozenset({DeviceType.VENTY, DeviceType.VEAZY}),
    ),
]


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SBVaporizerConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up number entities from a config entry."""
    coordinator = entry.runtime_data
    async_add_entities(
        SBVaporizerNumberEntity(coordinator, description)
        for description in DESCRIPTIONS
        if coordinator.device_type in description.device_types
    )


class SBVaporizerNumberEntity(SBVaporizerEntity, NumberEntity):
    """Number entity for S&B Vaporizer."""

    def __init__(
        self,
        coordinator: SBVaporizerCoordinator,
        description: SBVaporizerNumberEntityDescription,
    ) -> None:
        """Initialize the number entity."""
        super().__init__(coordinator, description)
        device_type = coordinator.device_type
        if description.key == "led_brightness":
            if device_type in (DeviceType.VOLCANO, DeviceType.CRAFTY):
                self._attr_native_min_value = 0
                self._attr_native_max_value = 100
            else:
                self._attr_native_min_value = VENTY_LED_BRIGHTNESS_MIN
                self._attr_native_max_value = VENTY_LED_BRIGHTNESS_MAX
        elif description.key == "auto_shutdown":
            if device_type == DeviceType.CRAFTY:
                self._attr_native_max_value = CRAFTY_AUTO_OFF_MAX
                self._attr_native_step = CRAFTY_AUTO_OFF_STEP
        elif description.key == "boost_temp" and device_type == DeviceType.CRAFTY:
            self._attr_native_min_value = CRAFTY_BOOST_TEMP_MIN
            self._attr_native_max_value = CRAFTY_BOOST_TEMP_MAX
        self._is_boost_offset = (
            description.key in _BOOST_OFFSET_KEYS and device_type in _VENTY_VEAZY
        )

    def _boost_offset_cap(self) -> int | None:
        """Largest offset that keeps setpoint + boosts within the device range."""
        set_temp = self.coordinator.data.set_temp_state
        if set_temp is None:
            return None
        lower_offsets = 0
        if self._key == "super_boost_temp":
            boost = self.coordinator.data.get("boost_temp")
            lower_offsets = boost if boost is not None else 0
        return max(VENTY_BOOST_TEMP_MIN, VENTY_MAX_TEMP - set_temp - lower_offsets)

    def _handle_coordinator_update(self) -> None:
        """Update the number value."""
        value = self.coordinator.data.get(self._key)
        if self._is_boost_offset and (cap := self._boost_offset_cap()) is not None:
            self._attr_native_max_value = cap
            if value is not None:
                value = min(value, cap)
        self._attr_native_value = value
        self.async_write_ha_state()

    async def async_set_native_value(self, value: float) -> None:
        """Set the number value."""
        if self._is_boost_offset:
            if (cap := self._boost_offset_cap()) is not None:
                value = min(value, cap)
            value = max(value, VENTY_BOOST_TEMP_MIN)
        setter = getattr(self.coordinator, f"set_{self._key}")
        await setter(int(value))
