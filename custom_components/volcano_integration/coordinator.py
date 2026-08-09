"""Coordinator for the S&B Vaporizer integration."""

from __future__ import annotations

import logging
from datetime import timedelta
from typing import TYPE_CHECKING, Any

from bleak.exc import BleakError
from homeassistant.components import bluetooth
from homeassistant.components.bluetooth import (
    BluetoothCallbackMatcher,
    BluetoothChange,
    BluetoothScanningMode,
    BluetoothServiceInfoBleak,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.device_registry import CONNECTION_BLUETOOTH, DeviceInfo
from homeassistant.helpers.event import async_call_later
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator

from .const import (
    CONF_AUTO_CONNECT_DELAY,
    CONF_DELAYED_RECONNECT_DELAY,
    DEFAULT_AUTO_CONNECT_DELAY,
    DEFAULT_DELAYED_RECONNECT_DELAY,
    DOMAIN,
)
from .sb_ble import SBBLE, CraftyBLE, SBData, VeazyBLE, VentyBLE, VolcanoBLE
from .sb_ble.const import DeviceType

if TYPE_CHECKING:
    from collections.abc import Awaitable

_LOGGER = logging.getLogger(__name__)


DEVICE_MODELS: dict[DeviceType, str] = {
    DeviceType.VOLCANO: "Volcano Hybrid",
    DeviceType.VENTY: "Venty",
    DeviceType.VEAZY: "Veazy",
    DeviceType.CRAFTY: "Crafty",
}

_DEVICE_FACTORIES: dict[DeviceType, type[SBBLE]] = {
    DeviceType.VOLCANO: VolcanoBLE,
    DeviceType.VENTY: VentyBLE,
    DeviceType.VEAZY: VeazyBLE,
    DeviceType.CRAFTY: CraftyBLE,
}


class SBVaporizerCoordinator(DataUpdateCoordinator[SBData]):
    """Device-agnostic coordinator for S&B vaporizers."""

    def __init__(
        self,
        hass: HomeAssistant,
        entry: SBVaporizerConfigEntry,
        address: str,
        device_type: DeviceType,
    ) -> None:
        """Initialize the coordinator."""
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=timedelta(seconds=10),
            always_update=True,
        )
        self.address = address
        self._device_type = device_type
        device_class = _DEVICE_FACTORIES[device_type]
        self._device: SBBLE = device_class(
            self.async_update_listeners, self.update_device
        )
        self.data = self._device.data
        self.auto_connect = True
        self._connect_timer: CALLBACK_TYPE | None = None
        self._config_entry = entry

    @property
    def device_type(self) -> DeviceType:
        """The device type."""
        return self._device_type

    @property
    def device_info(self) -> DeviceInfo:
        """Device info for the device registry."""
        model = DEVICE_MODELS[self._device_type]
        return DeviceInfo(
            identifiers={(DOMAIN, self.address)},
            name=model,
            manufacturer="Storz & Bickel",
            model=model,
            connections={(CONNECTION_BLUETOOTH, self.address)},
        )

    @property
    def auto_connect_delay(self) -> float:
        """Delay before auto-connecting."""
        return float(
            self._config_entry.options.get(
                CONF_AUTO_CONNECT_DELAY, DEFAULT_AUTO_CONNECT_DELAY
            )
        )

    @property
    def delayed_reconnect_delay(self) -> float:
        """Delay before a forced reconnect."""
        return float(
            self._config_entry.options.get(
                CONF_DELAYED_RECONNECT_DELAY, DEFAULT_DELAYED_RECONNECT_DELAY
            )
        )

    async def async_register_callbacks(self) -> None:
        """
        Install the advertisement callback without connecting.

        Called from setup instead of ``async_config_entry_first_refresh`` so a
        slow cold-boot connect never blocks Home Assistant startup; the first
        connect runs in a background task.
        """
        await self._async_setup()

    async def _async_setup(self) -> None:
        """Register the advertisement callback that drives auto-connect."""

        @callback
        def _async_bluetooth_callback(
            service_info: BluetoothServiceInfoBleak,
            change: BluetoothChange,
        ) -> None:
            if service_info.address != self.address:
                return
            self._device.rssi = service_info.rssi
            if not self.auto_connect or self._device.is_connected:
                return
            self._schedule_connect(self.auto_connect_delay)

        self._config_entry.async_on_unload(
            bluetooth.async_register_callback(
                self.hass,
                _async_bluetooth_callback,
                BluetoothCallbackMatcher(address=self.address, connectable=True),
                BluetoothScanningMode.ACTIVE,
            )
        )

    def _schedule_connect(self, delay: float, *, force: bool = False) -> None:
        """Schedule a connection attempt."""
        if self._connect_timer is not None and not force:
            return
        self._cancel_connect_timer()

        @callback
        def _async_connect(_now: Any) -> None:
            self._connect_timer = None
            if not force and (not self.auto_connect or self._device.is_connected):
                return
            self.hass.async_create_background_task(
                self._async_refresh_device(connect=True), "volcano_integration_connect"
            )

        self._connect_timer = async_call_later(self.hass, delay, _async_connect)

    def _cancel_connect_timer(self) -> None:
        """Cancel a pending connect timer."""
        if self._connect_timer is not None:
            self._connect_timer()
            self._connect_timer = None

    async def async_shutdown(self) -> None:
        """Shutdown the coordinator."""
        self._cancel_connect_timer()
        await self._device.disconnect()
        await super().async_shutdown()

    async def _async_update_data(self) -> SBData:
        """Fetch data; reconnect if needed."""
        await self._async_refresh_device(connect=self.auto_connect)
        return self._device.data

    async def _async_refresh_device(self, *, connect: bool) -> None:
        """
        Refresh the device, optionally connecting.

        An established connection is enough to refresh over. The vaporizer
        stops advertising once something is connected to it, so it drops out
        of the Bluetooth address cache and ``ble_device`` becomes None;
        requiring one here silently skipped every poll for as long as the
        connection lasted. Only a connect still needs a device to connect to.
        """
        service_info = bluetooth.async_last_service_info(
            self.hass, self.address, connectable=True
        )
        if service_info is not None:
            self._device.rssi = service_info.rssi
        ble_device = bluetooth.async_ble_device_from_address(self.hass, self.address)
        if self._device.is_connected or (ble_device is not None and connect):
            await self._device.async_manual_update(ble_device)

    @callback
    def async_update_listeners(self) -> None:
        """Notify listeners; availability = connection state."""
        was_connected = self.last_update_success
        is_connected = self._device.is_connected
        if was_connected != is_connected:
            if is_connected:
                _LOGGER.info("Device %s connected", self.address)
            else:
                _LOGGER.info("Device %s disconnected", self.address)
        self.last_update_success = is_connected
        super().async_update_listeners()

    @callback
    def update_device(self) -> None:
        """Update the device registry with serial / firmware info."""
        data = self.data
        if not data.serial_number:
            return
        dev_reg = dr.async_get(self.hass)
        device = dev_reg.async_get_device(self.device_info.get("identifiers"))
        if device is None:
            return
        dev_reg.async_update_device(
            device_id=device.id,
            serial_number=data.serial_number,
            sw_version=data.firmware_version or "",
            hw_version=data.firmware_bootloader or "",
        )

    async def _async_command(
        self, command: Awaitable[bool], translation_key: str
    ) -> None:
        """Execute a command, converting failures to HomeAssistantError."""
        try:
            written = await command
        except BleakError as exc:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key=translation_key,
            ) from exc
        if not written:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="not_connected",
            )

    # --- Volcano + Venty shared setters ---

    async def set_fan(self, on: bool) -> None:
        """Set the fan on or off."""
        await self._async_command(self._device.async_set_fan(on), "set_fan_failed")

    async def set_heater(self, on: bool) -> None:
        """Set the heater on or off."""
        await self._async_command(
            self._device.async_set_heater(on), "set_heater_failed"
        )

    async def set_target_temperature(self, temperature: int) -> None:
        """Set the target temperature."""
        await self._async_command(
            self._device.async_set_target_temperature(temperature),
            "set_target_temperature_failed",
        )

    async def set_showing_celsius(self, on: bool) -> None:
        """Set the toggle for showing Celsius."""
        await self._async_command(
            self._device.async_set_showing_celsius(on),
            "set_showing_celsius_failed",
        )

    async def set_vibration(self, on: bool) -> None:
        """Set the toggle for vibration."""
        await self._async_command(
            self._device.async_set_vibration(on), "set_vibration_failed"
        )

    async def set_shut_off(self, minutes: int) -> None:
        """Set the shut off time in minutes."""
        await self._async_command(
            self._device.async_set_shut_off(minutes), "set_shut_off_failed"
        )

    async def set_led_brightness(self, brightness: int) -> None:
        """Set the LED brightness."""
        await self._async_command(
            self._device.async_set_led_brightness(brightness),
            "set_led_brightness_failed",
        )

    async def set_display_on_cooling(self, on: bool) -> None:
        """Set the toggle for display on cooling."""
        await self._async_command(
            self._device.async_set_display_on_cooling(on),
            "set_display_on_cooling_failed",
        )

    # --- Venty/Veazy-only setters ---

    async def set_heater_mode(self, mode: int) -> None:
        """Set the heater mode."""
        await self._async_command(
            self._device.async_set_heater_mode(mode), "set_heater_mode_failed"
        )

    async def set_boost_temp(self, temperature: int) -> None:
        """Set the boost temperature."""
        await self._async_command(
            self._device.async_set_boost_temp(temperature), "set_boost_temp_failed"
        )

    async def set_super_boost_temp(self, temperature: int) -> None:
        """Set the super-boost temperature."""
        await self._async_command(
            self._device.async_set_super_boost_temp(temperature),
            "set_super_boost_temp_failed",
        )

    async def set_auto_shutdown(self, seconds: int) -> None:
        """Set the auto-shutdown timer in seconds."""
        await self._async_command(
            self._device.async_set_auto_shutdown(seconds),
            "set_auto_shutdown_failed",
        )

    async def set_permanent_bluetooth(self, on: bool) -> None:
        """Set the toggle for permanent Bluetooth."""
        await self._async_command(
            self._device.async_set_permanent_bluetooth(on),
            "set_permanent_bluetooth_failed",
        )

    async def set_charge_current_opt(self, on: bool) -> None:
        """Set the toggle for charge current optimization."""
        await self._async_command(
            self._device.async_set_charge_current_opt(on),
            "set_charge_current_opt_failed",
        )

    async def set_charge_voltage_limit(self, on: bool) -> None:
        """Set the toggle for charge voltage limit."""
        await self._async_command(
            self._device.async_set_charge_voltage_limit(on),
            "set_charge_voltage_limit_failed",
        )

    async def set_boost_visualization(self, on: bool) -> None:
        """Set the toggle for boost visualization."""
        await self._async_command(
            self._device.async_set_boost_visualization(on),
            "set_boost_visualization_failed",
        )

    async def set_boost_timeout(self, on: bool) -> None:
        """Set the toggle for boost timeout."""
        await self._async_command(
            self._device.async_set_boost_timeout(on), "set_boost_timeout_failed"
        )

    async def factory_reset(self) -> None:
        """Reset the device to factory settings."""
        await self._async_command(
            self._device.async_factory_reset(), "factory_reset_failed"
        )

    # --- Reconnect / auto-connect ---

    async def reconnect(self) -> None:
        """Reconnect immediately."""
        self._cancel_connect_timer()
        await self._device.disconnect()
        await self._async_refresh_device(connect=True)

    async def delayed_reconnect(self) -> None:
        """Reconnect after a delay."""
        await self._device.disconnect()
        self._schedule_connect(self.delayed_reconnect_delay, force=True)

    async def async_set_auto_connect(self, enabled: bool) -> None:
        """Enable/disable auto-connect."""
        self.auto_connect = enabled
        if enabled:
            self._schedule_connect(self.auto_connect_delay)
        else:
            self._cancel_connect_timer()
            await self._device.disconnect()
        self.async_update_listeners()


type SBVaporizerConfigEntry = ConfigEntry[SBVaporizerCoordinator]
