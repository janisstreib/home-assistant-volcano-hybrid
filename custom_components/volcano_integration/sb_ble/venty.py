"""Venty / Veazy BLE protocol implementation."""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from typing import TYPE_CHECKING, cast

from bleak.exc import BleakError

from .const import (
    _TEMP_SENTINEL_VENTY_CRAFTY,
    VEAZY_NAME_PREFIX,
    VENTY_CMD_BRIGHTNESS_VIBRATION,
    VENTY_CMD_DEVICE_DATA,
    VENTY_CMD_EXTENDED_DATA,
    VENTY_CMD_FIRMWARE,
    VENTY_CMD_STATUS,
    VENTY_CONTROL_CHARACTERISTIC_UUID,
    VENTY_HEATER_NORMAL,
    VENTY_HEATER_OFF,
    VENTY_MASK_AUTO_SHUTDOWN,
    VENTY_MASK_BOOST_TEMP,
    VENTY_MASK_BOOST_TIMEOUT,
    VENTY_MASK_BRIGHTNESS,
    VENTY_MASK_HEATER_MODE,
    VENTY_MASK_SETTINGS,
    VENTY_MASK_SUPER_BOOST_TEMP,
    VENTY_MASK_TARGET_TEMP,
    VENTY_MASK_VIBRATION,
    VENTY_NAME_PREFIX,
    VENTY_SERVICE_UUID,
    VENTY_SETTING_CHARGE_CURRENT_OPT,
    VENTY_SETTING_CHARGE_VOLTAGE_LIMIT,
    VENTY_SETTING_FACTORY_RESET,
    VENTY_SETTING_FAHRENHEIT,
    VENTY_SETTING_PERMANENT_BLUETOOTH,
    VENTY_SETTING_SETPOINT_REACHED,
    VENTY_SETTING_VIBRATION_BOOST_VIS,
    DeviceType,
)
from .sb_ble import SBBLE, SBData

if TYPE_CHECKING:
    from collections.abc import Callable

    from bleak import BleakGATTCharacteristic
    from habluetooth import BluetoothServiceInfoBleak

_LOGGER = logging.getLogger(__name__)

# Minimum notification lengths
_STATUS_LEN = 15
_FIRMWARE_LEN = 19
_EXTENDED_DATA_LEN = 7
_DEVICE_DATA_LEN = 19
_BRIGHTNESS_VIBRATION_LEN = 7
_PERMANENT_BT_BYTE = 16

# Poll intervals (seconds)
_STATUS_POLL_INTERVAL = 2.0
_SLOW_POLL_INTERVAL = 60.0


@dataclass
class VentyData(SBData):
    """State object for the Venty / Veazy."""

    device_type: str = "venty"

    # --- Battery / charging ---
    battery_level: int | None = None
    charging: bool | None = None
    charger_connected: bool | None = None
    heater_runtime: int | None = None
    charging_time: int | None = None

    # Current chamber temperature (shadows SBData.current_temp property)
    current_temp: int | None = None

    # --- Heater mode (overrides base capability property) ---
    _heater_mode: int | None = None
    heater_mode_write: int | None = None

    # --- Boost temperatures ---
    boost_temp: int | None = None
    boost_temp_write: int | None = None

    super_boost_temp: int | None = None
    super_boost_temp_write: int | None = None

    # --- Status flags ---
    setpoint_reached: bool | None = None

    # --- Settings (CMD 0x01 byte 14) ---
    permanent_bluetooth: bool | None = None
    permanent_bluetooth_write: bool | None = None

    charge_current_opt: bool | None = None
    charge_current_opt_write: bool | None = None

    charge_voltage_limit: bool | None = None
    charge_voltage_limit_write: bool | None = None

    boost_visualization: bool | None = None
    boost_visualization_write: bool | None = None

    # --- CMD 0x06 fields ---
    boost_timeout: bool | None = None
    boost_timeout_write: bool | None = None

    # ------------------------------------------------------------------
    # heater_mode property (backing field + pending-write accessor)
    # ------------------------------------------------------------------

    @property
    def heater_mode(self) -> int | None:
        """Heater mode, returning pending write if unconfirmed."""
        if self.heater_mode_write is not None:
            return self.heater_mode_write
        return self._heater_mode

    @heater_mode.setter
    def heater_mode(self, value: int) -> None:
        """Set heater mode and clear pending write."""
        self._heater_mode = value
        self.heater_mode_write = None

    # ------------------------------------------------------------------
    # State accessors
    # ------------------------------------------------------------------

    @property
    def heater_state(self) -> bool | None:
        """Heater is on when confirmed mode is not OFF."""
        if self._heater_mode is None:
            return None
        return self._heater_mode != VENTY_HEATER_OFF

    @property
    def is_on(self) -> bool:
        """Whether the device is actively heating (confirmed state)."""
        return self._heater_mode is not None and self._heater_mode != VENTY_HEATER_OFF

    @property
    def is_assumed(self) -> bool:
        """True if any write is unconfirmed."""
        return super().is_assumed or any(
            getattr(self, w) is not None
            for w in (
                "heater_mode_write",
                "boost_temp_write",
                "super_boost_temp_write",
                "permanent_bluetooth_write",
                "charge_current_opt_write",
                "charge_voltage_limit_write",
                "boost_visualization_write",
                "boost_timeout_write",
            )
        )

    def clear_open_writes(self) -> None:
        """Drop all pending writes."""
        super().clear_open_writes()
        self.heater_mode_write = None
        self.boost_temp_write = None
        self.super_boost_temp_write = None
        self.permanent_bluetooth_write = None
        self.charge_current_opt_write = None
        self.charge_voltage_limit_write = None
        self.boost_visualization_write = None
        self.boost_timeout_write = None


class VentyBLE(SBBLE):
    """
    Venty BLE protocol.

    All commands are 20-byte buffers written to a single control
    characteristic.  Notifications come back on the same characteristic,
    identified by byte 0 (the CMD id).
    """

    def __init__(
        self,
        update_listeners: Callable[[], None],
        update_device: Callable[[], None],
    ) -> None:
        """Initialize the Venty protocol layer."""
        super().__init__(update_listeners, update_device)
        self._last_status_poll: float = 0.0
        self._last_slow_poll: float = 0.0

    def _create_data(self) -> VentyData:
        """Create the Venty data object."""
        return VentyData(device=self)

    @property
    def data(self) -> VentyData:
        """The Venty state object."""
        return cast("VentyData", self._data)

    @staticmethod
    def is_supported(service_info: BluetoothServiceInfoBleak) -> bool:
        """Check if the discovered device is a Venty or Veazy."""
        if VENTY_SERVICE_UUID in service_info.service_uuids:
            return True
        name = service_info.name or ""
        return name.startswith((VENTY_NAME_PREFIX, VEAZY_NAME_PREFIX))

    @staticmethod
    def detect_device_type(name: str) -> str:
        """Distinguish Venty vs Veazy by name prefix."""
        if name.startswith(VEAZY_NAME_PREFIX):
            return DeviceType.VEAZY
        return DeviceType.VENTY

    # ------------------------------------------------------------------
    # Connection / initial read
    # ------------------------------------------------------------------

    async def _async_read_initial_characteristics(self) -> None:
        """Subscribe to the control characteristic and poll initial state."""
        try:
            await self._async_start_notify(VENTY_CONTROL_CHARACTERISTIC_UUID)
        except BleakError:
            _LOGGER.exception("Failed to subscribe to Venty control characteristic")
            await self.disconnect()
            return
        await self._async_send_command(VENTY_CMD_FIRMWARE)
        await self._async_send_command(VENTY_CMD_STATUS)
        await self._async_send_command(VENTY_CMD_EXTENDED_DATA)
        await self._async_send_command(VENTY_CMD_DEVICE_DATA)
        await self._async_send_command(VENTY_CMD_BRIGHTNESS_VIBRATION)
        self._update_listeners()
        self._update_device()

    # ------------------------------------------------------------------
    # Command sending
    # ------------------------------------------------------------------

    async def _async_send_command(self, cmd: int, payload: bytes | None = None) -> bool:
        """Write a 20-byte command buffer to the control characteristic."""
        if self._client is None:
            return False
        buf = bytearray(20)
        buf[0] = cmd
        if payload is not None:
            for i, b in enumerate(payload):
                if i + 1 < len(buf):
                    buf[i + 1] = b
        char = self._get_characteristic(VENTY_CONTROL_CHARACTERISTIC_UUID)
        if char is None:
            return False
        try:
            await self._client.write_gatt_char(char, buf, response=True)
        except BleakError:
            _LOGGER.debug("Failed to write command 0x%02x", cmd)
            return False
        return True

    # ------------------------------------------------------------------
    # Notification dispatch
    # ------------------------------------------------------------------

    async def _handle_notification(
        self, characteristic: BleakGATTCharacteristic, data: bytearray
    ) -> None:
        """Handle a Venty notification by CMD id (byte 0)."""
        if len(data) < 1:
            return
        cmd = data[0]
        if cmd == VENTY_CMD_STATUS:
            self._parse_status(data)
        elif cmd == VENTY_CMD_FIRMWARE:
            self._parse_firmware(data)
        elif cmd == VENTY_CMD_EXTENDED_DATA:
            self._parse_extended_data(data)
        elif cmd == VENTY_CMD_DEVICE_DATA:
            self._parse_device_data(data)
        elif cmd == VENTY_CMD_BRIGHTNESS_VIBRATION:
            self._parse_brightness_vibration(data)

    # ------------------------------------------------------------------
    # Notification parsers
    # ------------------------------------------------------------------

    def _parse_status(self, data: bytearray) -> None:
        """Parse CMD 0x01 (status) notification."""
        d = self.data
        if len(data) < _STATUS_LEN:
            return
        # Current temperature (bytes 2-3, uint16 LE / 10). The device sends
        # a sentinel (~3276 °C) when the heater is off; report None instead.
        raw_current = int.from_bytes(data[2:4], "little")
        d.current_temp = (
            raw_current // 10 if raw_current <= _TEMP_SENTINEL_VENTY_CRAFTY else None
        )

        # Target temperature (bytes 4-5, uint16 LE / 10)
        d.set_temp = int.from_bytes(data[4:6], "little") // 10
        d.set_temp_write = None

        # Boost / super-boost temperatures
        d.boost_temp = data[6]
        d.boost_temp_write = None
        d.super_boost_temp = data[7]
        d.super_boost_temp_write = None

        # Battery level
        d.battery_level = data[8]

        # Auto-shutdown timer (bytes 9-10, seconds)
        d.auto_shutdown = int.from_bytes(data[9:11], "little")
        d.auto_shutdown_write = None

        # Heater mode (byte 11)
        d.heater_mode = data[11]

        # Charger connected (byte 13)
        d.charger_connected = data[13] > 0
        d.charging = d.charger_connected

        # Settings flags (byte 14)
        settings = data[14]
        d.showing_celsius = not (settings & VENTY_SETTING_FAHRENHEIT)
        d.showing_celsius_write = None
        d.setpoint_reached = bool(settings & VENTY_SETTING_SETPOINT_REACHED)
        d.charge_current_opt = bool(settings & VENTY_SETTING_CHARGE_CURRENT_OPT)
        d.charge_current_opt_write = None
        d.charge_voltage_limit = bool(settings & VENTY_SETTING_CHARGE_VOLTAGE_LIMIT)
        d.charge_voltage_limit_write = None
        # Vibration + boost visualization share bit 6 (0x40) on read.
        # Vibration is written via CMD 0x06; boost_visualization via CMD 0x01.
        d.vibration = bool(settings & VENTY_SETTING_VIBRATION_BOOST_VIS)
        d.vibration_write = None
        d.boost_visualization = bool(settings & VENTY_SETTING_VIBRATION_BOOST_VIS)
        d.boost_visualization_write = None

        # Permanent Bluetooth (byte 16, bit 0) — may not exist on all devices
        if len(data) > _PERMANENT_BT_BYTE:
            d.permanent_bluetooth = bool(data[16] & VENTY_SETTING_PERMANENT_BLUETOOTH)
            d.permanent_bluetooth_write = None

    def _parse_firmware(self, data: bytearray) -> None:
        """Parse CMD 0x02 (firmware) notification."""
        d = self.data
        if len(data) < _FIRMWARE_LEN:
            return
        # Byte 1 is a flags byte (applicationFirmwareQvap); the version and
        # bootloader strings are 6-byte ASCII at bytes 2-7 and 11-16.
        d.firmware_version = data[2:8].decode("utf-8", errors="replace").strip()
        d.firmware_bootloader = data[11:17].decode("utf-8", errors="replace").strip()
        self._update_device()

    def _parse_extended_data(self, data: bytearray) -> None:
        """Parse CMD 0x04 (extended data) notification."""
        d = self.data
        if len(data) < _EXTENDED_DATA_LEN:
            return
        d.heater_runtime = int.from_bytes(data[1:4], "little")
        d.charging_time = int.from_bytes(data[4:7], "little")

    def _parse_device_data(self, data: bytearray) -> None:
        """Parse CMD 0x05 (device data) notification."""
        d = self.data
        if len(data) < _DEVICE_DATA_LEN:
            return
        prefix = data[15:17].hex().upper()
        name = data[9:15].decode("utf-8", errors="replace").rstrip("\x00")
        d.serial_number = f"{prefix}-{name}" if name else prefix
        self._update_device()

    def _parse_brightness_vibration(self, data: bytearray) -> None:
        """Parse CMD 0x06 (brightness / vibration) notification."""
        d = self.data
        if len(data) < _BRIGHTNESS_VIBRATION_LEN:
            return
        d.led_brightness = data[2]
        d.led_brightness_write = None
        d.vibration = bool(data[5])
        d.vibration_write = None
        d.boost_timeout = bool(data[6])
        d.boost_timeout_write = None

    # ------------------------------------------------------------------
    # Polling
    # ------------------------------------------------------------------

    async def _async_poll(self) -> None:
        """Poll status every ~2 s, slow data every ~60 s."""
        now = time.monotonic()
        if now - self._last_status_poll >= _STATUS_POLL_INTERVAL:
            self._last_status_poll = now
            await self._async_send_command(VENTY_CMD_STATUS)
        if now - self._last_slow_poll >= _SLOW_POLL_INTERVAL:
            self._last_slow_poll = now
            await self._async_send_command(VENTY_CMD_FIRMWARE)
            await self._async_send_command(VENTY_CMD_DEVICE_DATA)
            await self._async_send_command(VENTY_CMD_EXTENDED_DATA)
            await self._async_send_command(VENTY_CMD_BRIGHTNESS_VIBRATION)

    async def _async_try_ensure_written_values(self) -> None:
        """Replay unconfirmed writes; drop all pending if device is off."""
        d = self.data
        if not d.is_on:
            d.clear_open_writes()
            return
        await self._async_replay_pending_writes(d)

    async def _async_replay_pending_writes(self, d: VentyData) -> None:
        """Replay all unconfirmed writes to the device."""
        # CMD 0x01 (status) writes: (write_field, setter)
        status_writes: list[tuple[str, str]] = [
            ("set_temp_write", "async_set_target_temperature"),
            ("heater_mode_write", "async_set_heater_mode"),
            ("boost_temp_write", "async_set_boost_temp"),
            ("super_boost_temp_write", "async_set_super_boost_temp"),
            ("auto_shutdown_write", "async_set_auto_shutdown"),
            ("showing_celsius_write", "async_set_showing_celsius"),
            ("permanent_bluetooth_write", "async_set_permanent_bluetooth"),
            ("charge_current_opt_write", "async_set_charge_current_opt"),
            ("charge_voltage_limit_write", "async_set_charge_voltage_limit"),
            ("boost_visualization_write", "async_set_boost_visualization"),
        ]
        for write_field, setter_name in status_writes:
            value = getattr(d, write_field)
            if value is not None:
                await getattr(self, setter_name)(value)
        # CMD 0x06 (brightness/vibration) writes
        if d.vibration_write is not None:
            await self.async_set_vibration(d.vibration_write)
        if d.led_brightness_write is not None:
            await self.async_set_led_brightness(d.led_brightness_write)
        if d.boost_timeout_write is not None:
            await self.async_set_boost_timeout(d.boost_timeout_write)

    # ------------------------------------------------------------------
    # CMD 0x01 setters
    # ------------------------------------------------------------------

    async def async_set_target_temperature(self, temperature: int) -> bool:
        """Set the target temperature (mask 2, bytes 4-5)."""
        self.data.set_temp_write = temperature
        payload = bytearray(20)
        payload[1] = VENTY_MASK_TARGET_TEMP
        val = temperature * 10
        payload[4] = val & 0xFF
        payload[5] = (val >> 8) & 0xFF
        return await self._async_send_command(VENTY_CMD_STATUS, bytes(payload[1:]))

    async def async_set_heater_mode(self, mode: int) -> bool:
        """Set heater mode (mask 32, byte 11)."""
        self.data.heater_mode_write = mode
        payload = bytearray(20)
        payload[1] = VENTY_MASK_HEATER_MODE
        payload[11] = mode
        return await self._async_send_command(VENTY_CMD_STATUS, bytes(payload[1:]))

    async def async_set_heater(self, on: bool) -> bool:
        """Turn heater on (normal mode) or off."""
        return await self.async_set_heater_mode(
            VENTY_HEATER_NORMAL if on else VENTY_HEATER_OFF
        )

    async def async_set_boost_temp(self, temperature: int) -> bool:
        """Set boost temperature (mask 4, byte 6)."""
        self.data.boost_temp_write = temperature
        payload = bytearray(20)
        payload[1] = VENTY_MASK_BOOST_TEMP
        payload[6] = temperature
        return await self._async_send_command(VENTY_CMD_STATUS, bytes(payload[1:]))

    async def async_set_super_boost_temp(self, temperature: int) -> bool:
        """Set super-boost temperature (mask 8, byte 7)."""
        self.data.super_boost_temp_write = temperature
        payload = bytearray(20)
        payload[1] = VENTY_MASK_SUPER_BOOST_TEMP
        payload[7] = temperature
        return await self._async_send_command(VENTY_CMD_STATUS, bytes(payload[1:]))

    async def async_set_auto_shutdown(self, seconds: int) -> bool:
        """Set auto-shutdown timer in seconds (mask 16, bytes 9-10)."""
        self.data.auto_shutdown_write = seconds
        payload = bytearray(20)
        payload[1] = VENTY_MASK_AUTO_SHUTDOWN
        payload[9] = seconds & 0xFF
        payload[10] = (seconds >> 8) & 0xFF
        return await self._async_send_command(VENTY_CMD_STATUS, bytes(payload[1:]))

    async def async_set_showing_celsius(self, celsius: bool) -> bool:
        """Set temperature unit (mask 128, byte 14 bit 0, byte 15 = 1)."""
        self.data.showing_celsius_write = celsius
        payload = bytearray(20)
        payload[1] = VENTY_MASK_SETTINGS
        payload[14] = 0x00 if celsius else VENTY_SETTING_FAHRENHEIT
        payload[15] = VENTY_SETTING_FAHRENHEIT
        return await self._async_send_command(VENTY_CMD_STATUS, bytes(payload[1:]))

    async def async_set_charge_current_opt(self, on: bool) -> bool:
        """Set charge current optimization (mask 128, byte 14 bit 3, byte 15 = 8)."""
        self.data.charge_current_opt_write = on
        payload = bytearray(20)
        payload[1] = VENTY_MASK_SETTINGS
        payload[14] = VENTY_SETTING_CHARGE_CURRENT_OPT if on else 0x00
        payload[15] = VENTY_SETTING_CHARGE_CURRENT_OPT
        return await self._async_send_command(VENTY_CMD_STATUS, bytes(payload[1:]))

    async def async_set_charge_voltage_limit(self, on: bool) -> bool:
        """Set charge voltage limit (mask 128, byte 14 bit 5, byte 15 = 32)."""
        self.data.charge_voltage_limit_write = on
        payload = bytearray(20)
        payload[1] = VENTY_MASK_SETTINGS
        payload[14] = VENTY_SETTING_CHARGE_VOLTAGE_LIMIT if on else 0x00
        payload[15] = VENTY_SETTING_CHARGE_VOLTAGE_LIMIT
        return await self._async_send_command(VENTY_CMD_STATUS, bytes(payload[1:]))

    async def async_set_permanent_bluetooth(self, on: bool) -> bool:
        """Set permanent Bluetooth (mask 128, byte 16 bit 0, byte 17 = 1)."""
        self.data.permanent_bluetooth_write = on
        payload = bytearray(20)
        payload[1] = VENTY_MASK_SETTINGS
        payload[16] = VENTY_SETTING_PERMANENT_BLUETOOTH if on else 0x00
        payload[17] = VENTY_SETTING_PERMANENT_BLUETOOTH
        return await self._async_send_command(VENTY_CMD_STATUS, bytes(payload[1:]))

    async def async_set_boost_visualization(self, on: bool) -> bool:
        """
        Set boost visualization (mask 128, byte 14 bit 6, byte 15 = 64).

        For Venty: bit set = enabled.  Veazy overrides to invert.
        """
        self.data.boost_visualization_write = on
        payload = bytearray(20)
        payload[1] = VENTY_MASK_SETTINGS
        payload[14] = VENTY_SETTING_VIBRATION_BOOST_VIS if on else 0x00
        payload[15] = VENTY_SETTING_VIBRATION_BOOST_VIS
        return await self._async_send_command(VENTY_CMD_STATUS, bytes(payload[1:]))

    async def async_factory_reset(self) -> bool:
        """Reset to factory settings (mask 128, byte 14=0x04, byte 15=4)."""
        payload = bytearray(20)
        payload[1] = VENTY_MASK_SETTINGS
        payload[14] = VENTY_SETTING_FACTORY_RESET
        payload[15] = VENTY_SETTING_FACTORY_RESET
        return await self._async_send_command(VENTY_CMD_STATUS, bytes(payload[1:]))

    # ------------------------------------------------------------------
    # CMD 0x06 setters
    # ------------------------------------------------------------------

    async def async_set_led_brightness(self, brightness: int) -> bool:
        """Set LED brightness (mask 1, byte 2)."""
        self.data.led_brightness_write = brightness
        payload = bytearray(7)
        payload[1] = VENTY_MASK_BRIGHTNESS
        payload[2] = brightness
        return await self._async_send_command(
            VENTY_CMD_BRIGHTNESS_VIBRATION, bytes(payload[1:])
        )

    async def async_set_vibration(self, on: bool) -> bool:
        """Set vibration (mask 8, byte 5)."""
        self.data.vibration_write = on
        payload = bytearray(7)
        payload[1] = VENTY_MASK_VIBRATION
        payload[5] = 1 if on else 0
        return await self._async_send_command(
            VENTY_CMD_BRIGHTNESS_VIBRATION, bytes(payload[1:])
        )

    async def async_set_boost_timeout(self, on: bool) -> bool:
        """Set boost/superboost timeout = permanent (mask 16, byte 6)."""
        self.data.boost_timeout_write = on
        payload = bytearray(7)
        payload[1] = VENTY_MASK_BOOST_TIMEOUT
        payload[6] = 1 if on else 0
        return await self._async_send_command(
            VENTY_CMD_BRIGHTNESS_VIBRATION, bytes(payload[1:])
        )
