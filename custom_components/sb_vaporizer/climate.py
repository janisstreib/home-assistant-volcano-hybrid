"""Climate platform for S&B Vaporizer."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from homeassistant.components.climate import (
    ClimateEntity,
    ClimateEntityDescription,
    ClimateEntityFeature,
    HVACMode,
)
from homeassistant.const import ATTR_TEMPERATURE, UnitOfTemperature
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import SB_VAPORIZER_MAX_TEMP, SB_VAPORIZER_MIN_TEMP
from .coordinator import SBVaporizerConfigEntry
from .entity import SBVaporizerEntity

if TYPE_CHECKING:
    from .coordinator import SBVaporizerCoordinator

PARALLEL_UPDATES = 0

PRESET_NONE = "none"
PRESET_BOOST = "boost"
PRESET_SUPER_BOOST = "super_boost"

_VENTY_PRESET_TO_MODE: dict[str, int] = {
    PRESET_NONE: 1,
    PRESET_BOOST: 2,
    PRESET_SUPER_BOOST: 3,
}
_VENTY_MODE_TO_PRESET: dict[int, str] = {v: k for k, v in _VENTY_PRESET_TO_MODE.items()}


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SBVaporizerConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up the climate entity from a config entry."""
    coordinator = entry.runtime_data
    async_add_entities([SBVaporizerClimate(coordinator)])


class SBVaporizerClimate(SBVaporizerEntity, ClimateEntity):
    """
    Unified climate entity for all S&B vaporizers.

    Probes capabilities from the data object — never branches on device type.
    """

    _attr_temperature_unit = UnitOfTemperature.CELSIUS
    _attr_hvac_modes = [HVACMode.OFF, HVACMode.HEAT]
    _attr_min_temp = SB_VAPORIZER_MIN_TEMP
    _attr_max_temp = SB_VAPORIZER_MAX_TEMP
    _attr_target_temperature_step = 1

    def __init__(self, coordinator: SBVaporizerCoordinator) -> None:
        """Initialize the climate entity."""
        description = ClimateEntityDescription(key="climate", name=None)
        super().__init__(coordinator, description)
        data = coordinator.data
        self._has_fan = data.fan is not None
        self._has_heater_mode = data.heater_mode is not None
        if self._has_fan:
            self._attr_fan_modes = ["off", "on"]
            self._attr_supported_features = (
                ClimateEntityFeature.TARGET_TEMPERATURE
                | ClimateEntityFeature.FAN_MODE
                | ClimateEntityFeature.TURN_OFF
                | ClimateEntityFeature.TURN_ON
            )
        elif self._has_heater_mode:
            self._attr_preset_modes = [PRESET_NONE, PRESET_BOOST, PRESET_SUPER_BOOST]
            self._attr_supported_features = (
                ClimateEntityFeature.TARGET_TEMPERATURE
                | ClimateEntityFeature.PRESET
                | ClimateEntityFeature.TURN_OFF
                | ClimateEntityFeature.TURN_ON
            )
        else:
            self._attr_supported_features = (
                ClimateEntityFeature.TARGET_TEMPERATURE
                | ClimateEntityFeature.TURN_OFF
                | ClimateEntityFeature.TURN_ON
            )

    def _handle_coordinator_update(self) -> None:
        """Update the climate state from coordinator data."""
        data = self.coordinator.data
        self._attr_current_temperature = data.current_temp
        self._attr_target_temperature = data.set_temp_state
        self._attr_hvac_mode = HVACMode.HEAT if data.heater_state else HVACMode.OFF
        if self._has_fan:
            self._attr_fan_mode = "on" if data.fan else "off"
        if self._has_heater_mode:
            mode = data.heater_mode
            self._attr_preset_mode = (
                _VENTY_MODE_TO_PRESET.get(mode, PRESET_NONE)
                if mode is not None
                else PRESET_NONE
            )
        self._attr_assumed_state = data.is_assumed
        self.async_write_ha_state()

    async def async_set_temperature(self, **kwargs: Any) -> None:
        """Set the target temperature."""
        if (temp := kwargs.get(ATTR_TEMPERATURE)) is not None:
            await self.coordinator.set_target_temperature(int(temp))

    async def async_set_hvac_mode(self, hvac_mode: HVACMode) -> None:
        """Set the HVAC mode."""
        await self.coordinator.set_heater(hvac_mode == HVACMode.HEAT)

    async def async_set_fan_mode(self, fan_mode: str) -> None:
        """Set the fan mode (Volcano)."""
        await self.coordinator.set_fan(fan_mode == "on")

    async def async_set_preset_mode(self, preset_mode: str) -> None:
        """Set the preset mode (Venty/Veazy)."""
        if preset_mode in _VENTY_PRESET_TO_MODE:
            await self.coordinator.set_heater_mode(_VENTY_PRESET_TO_MODE[preset_mode])
