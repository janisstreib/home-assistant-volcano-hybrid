"""Climate platform for S&B Vaporizer."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from homeassistant.components.climate import (
    FAN_OFF,
    FAN_ON,
    ClimateEntity,
    ClimateEntityDescription,
    ClimateEntityFeature,
    HVACMode,
)
from homeassistant.const import ATTR_TEMPERATURE, UnitOfTemperature
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import SB_VAPORIZER_MAX_TEMP, SB_VAPORIZER_MIN_TEMP
from .coordinator import SBVaporizerConfigEntry
from .entity import SBVaporizerEntity
from .sb_ble.const import VENTY_MAX_TEMP, DeviceType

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
    async_add_entities: AddConfigEntryEntitiesCallback,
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
        self._has_fan = coordinator.device_type == DeviceType.VOLCANO
        self._has_heater_mode = coordinator.device_type in (
            DeviceType.VENTY,
            DeviceType.VEAZY,
        )
        if not self._has_fan:
            # Only the Volcano Hybrid reaches 230 °C.
            self._attr_max_temp = VENTY_MAX_TEMP
        if self._has_fan:
            self._attr_fan_modes = [FAN_OFF, FAN_ON]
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
                | ClimateEntityFeature.PRESET_MODE
                | ClimateEntityFeature.TURN_OFF
                | ClimateEntityFeature.TURN_ON
            )
        else:
            self._attr_supported_features = (
                ClimateEntityFeature.TARGET_TEMPERATURE
                | ClimateEntityFeature.TURN_OFF
                | ClimateEntityFeature.TURN_ON
            )
        # Seed from the coordinator instead of inventing values: the entity
        # writes its first state before the first coordinator update, so made
        # up defaults end up in the recorder as if they were readings.
        self._update_attrs()

    def _update_attrs(self) -> None:
        """Reflect the coordinator data on the entity attributes."""
        data = self.coordinator.data
        self._attr_current_temperature = data.current_temp
        self._attr_target_temperature = data.set_temp_state
        self._attr_assumed_state = data.is_assumed

        # None means "not read from the device yet", which is reported as
        # unknown rather than claiming the device is off.
        heater_state = data.heater_state
        if heater_state is None:
            self._attr_hvac_mode = None
        else:
            self._attr_hvac_mode = HVACMode.HEAT if heater_state else HVACMode.OFF

        if self._has_fan:
            fan_state = data.fan_state
            if fan_state is None:
                self._attr_fan_mode = None
            else:
                self._attr_fan_mode = FAN_ON if fan_state else FAN_OFF

        if self._has_heater_mode:
            mode = data.heater_mode
            self._attr_preset_mode = (
                _VENTY_MODE_TO_PRESET.get(mode, PRESET_NONE)
                if mode is not None
                else PRESET_NONE
            )

    def _handle_coordinator_update(self) -> None:
        """Update the climate state from coordinator data."""
        self._update_attrs()
        super()._handle_coordinator_update()

    async def async_set_temperature(self, **kwargs: Any) -> None:
        """Set the target temperature."""
        if (temp := kwargs.get(ATTR_TEMPERATURE)) is not None:
            await self.coordinator.set_target_temperature(int(temp))

    async def async_set_hvac_mode(self, hvac_mode: HVACMode) -> None:
        """Set the HVAC mode."""
        await self.coordinator.set_heater(hvac_mode == HVACMode.HEAT)

    async def async_set_fan_mode(self, fan_mode: str) -> None:
        """Set the fan mode (Volcano)."""
        await self.coordinator.set_fan(fan_mode == FAN_ON)

    async def async_set_preset_mode(self, preset_mode: str) -> None:
        """Set the preset mode (Venty/Veazy)."""
        if preset_mode in _VENTY_PRESET_TO_MODE:
            await self.coordinator.set_heater_mode(_VENTY_PRESET_TO_MODE[preset_mode])
