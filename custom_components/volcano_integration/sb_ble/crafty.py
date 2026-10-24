"""Crafty / Crafty+ BLE protocol implementation."""

from __future__ import annotations

import asyncio
import inspect
import logging
import re
from typing import TYPE_CHECKING, Any

from bleak.exc import BleakError

from .const import (
    _TEMP_SENTINEL_VENTY_CRAFTY,
    CRAFTY_AUTO_OFF_COUNTDOWN_UUID,
    CRAFTY_AUTO_OFF_CURRENT_UUID,
    CRAFTY_CURRENT_TEMP_UUID,
    CRAFTY_FACTORY_RESET_UUID,
    CRAFTY_FIRMWARE_BLE_VERSION_UUID,
    CRAFTY_FIRMWARE_VERSION_UUID,
    CRAFTY_HEATER_OFF_UUID,
    CRAFTY_HEATER_ON_UUID,
    CRAFTY_LED_BRIGHTNESS_UUID,
    CRAFTY_NAME_PREFIX,
    CRAFTY_POWER_CHANGED_UUID,
    CRAFTY_PRJSTAT2_DISABLE_VIBRATION,
    CRAFTY_PRJSTAT2_ENABLE_AUTOBLESHUTDOWN,
    CRAFTY_PRJSTAT2_SET_TEMP_REACHED,
    CRAFTY_PRJSTAT_BOOST_MODE,
    CRAFTY_PRJSTAT_CRAFTY_ACTIVE,
    CRAFTY_PRJSTAT_SUPERBOOST_MODE,
    CRAFTY_PROJECT_REGISTER_UUID,
    CRAFTY_SECURITY_CODE_AUTO_OFF,
    CRAFTY_SECURITY_CODE_UUID,
    CRAFTY_SERVICE_UUIDS,
    CRAFTY_STATUS_REGISTER2_UUID,
    CRAFTY_USE_HOURS_UUID,
    CRAFTY_USE_MINUTES_UUID,
    CRAFTY_WRITE_BOOST_TEMP_UUID,
    CRAFTY_WRITE_TEMP_UUID,
)
from .sb_ble import SBBLE, SBData

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from bleak import BleakGATTCharacteristic
    from habluetooth import BluetoothServiceInfoBleak

_LOGGER = logging.getLogger(__name__)

# Old Crafty firmware threshold (firmware < 2.51)
_OLD_CRAFTY_MAJOR = 2
_OLD_CRAFTY_MINOR = 51
_BLE_VERSION_LEN = 3


def _confirm_write(data: SBData, field_name: str, write_name: str, value: Any) -> None:
    """Set a state field and clear its pending write if values match."""
    setattr(data, field_name, value)
    write = getattr(data, write_name, None)
    if write is not None and getattr(data, field_name) == write:
        setattr(data, write_name, None)


def _record_write(data: SBData, write_name: str, field_name: str, value: Any) -> None:
    """Record a pending write, dropping it if already confirmed."""
    current = getattr(data, field_name)
    setattr(data, write_name, None if current == value else value)


class CraftyData(SBData):
    """
    State object for the Crafty / Crafty+.

    Adds current_temp (shadows base None property), battery_level,
    boost_temp/boost_temp_write (pending-write tracked), use_hours/use_minutes
    for heat-time computation, and is_old_crafty flag.
    """

    # Current chamber temperature (shadows SBData.current_temp property)
    current_temp: int | None = None

    # Battery level (from powerChanged characteristic)
    battery_level: int | None = None

    # Boost temperature (writeBoostTemp characteristic, range 0-30)
    boost_temp: int | None = None
    boost_temp_write: int | None = None

    # Usage time components
    use_hours: int | None = None
    use_minutes: int | None = None

    # Firmware version string (e.g. "V2.48")
    firmware_ble_version: str | None = None

    # Old Crafty flag (firmware < 2.51)
    is_old_crafty: bool = False

    # Status register 2 parsed fields
    setpoint_reached: bool | None = None
    permanent_bluetooth: bool | None = None
    permanent_bluetooth_write: bool | None = None

    # Heater mode (set from project register: 0=off,1=normal,2=boost,3=superboost)
    heater_mode: int | None = None

    # ------------------------------------------------------------------
    # Pending-write helpers
    # ------------------------------------------------------------------

    def confirm_write(self, field_name: str, write_name: str, value: Any) -> None:
        """Set a state field and clear its pending write if values match."""
        _confirm_write(self, field_name, write_name, value)

    def record_write(self, write_name: str, field_name: str, value: Any) -> None:
        """Record a pending write, dropping it if already confirmed."""
        _record_write(self, write_name, field_name, value)

    # ------------------------------------------------------------------
    # State accessors
    # ------------------------------------------------------------------

    @property
    def is_on(self) -> bool:
        """Whether the device is actively heating."""
        return bool(self.heater)

    @property
    def heat_time(self) -> int | None:
        """Total usage time in minutes."""
        if self.use_hours is None or self.use_minutes is None:
            return None
        return self.use_hours * 60 + self.use_minutes

    @heat_time.setter
    def heat_time(self, value: int | None) -> None:
        """Ignore base dataclass init; heat_time is computed."""

    @property
    def set_temp_needs_write(self) -> bool:
        """Whether a set_temp write is pending and differs from current."""
        return self.set_temp_write is not None and self.set_temp != self.set_temp_write

    @property
    def heater_needs_write(self) -> bool:
        """Whether a heater write is pending and differs from current."""
        return self.heater_write is not None and self.heater != self.heater_write

    @property
    def boost_temp_needs_write(self) -> bool:
        """Whether a boost_temp write is pending and differs from current."""
        return (
            self.boost_temp_write is not None
            and self.boost_temp != self.boost_temp_write
        )

    @property
    def is_assumed(self) -> bool:
        """True if any write is unconfirmed."""
        return super().is_assumed or self.boost_temp_write is not None

    def clear_open_writes(self) -> None:
        """Drop all pending writes."""
        super().clear_open_writes()
        self.boost_temp_write = None


class CraftyBLE(SBBLE):
    """Crafty / Crafty+ BLE protocol."""

    @property
    def data(self) -> CraftyData:
        """The Crafty data object."""
        return self._data  # type: ignore[return-value]

    def _create_data(self) -> CraftyData:
        """Create the Crafty data object."""
        return CraftyData(device=self)

    @staticmethod
    def is_supported(service_info: BluetoothServiceInfoBleak) -> bool:
        """Check if the discovered device is a Crafty."""
        name = service_info.name or ""
        return bool(CRAFTY_SERVICE_UUIDS.intersection(service_info.service_uuids)) or (
            name.upper().startswith(CRAFTY_NAME_PREFIX)
        )

    # ------------------------------------------------------------------
    # Notification dispatch
    # ------------------------------------------------------------------

    async def _handle_notification(
        self, characteristic: BleakGATTCharacteristic, data: bytearray
    ) -> None:
        """Handle a Crafty notification by characteristic UUID."""
        uuid = str(characteristic.uuid)
        if uuid == CRAFTY_CURRENT_TEMP_UUID:
            self._process_current_temp(data)
        elif uuid == CRAFTY_POWER_CHANGED_UUID:
            self._process_power_changed(data)
        elif uuid == CRAFTY_AUTO_OFF_CURRENT_UUID:
            self._process_auto_off_current(data)
        elif uuid == CRAFTY_STATUS_REGISTER2_UUID:
            self._process_status_register2(data)
        elif uuid == CRAFTY_PROJECT_REGISTER_UUID:
            self._process_project_register(data)

    # ------------------------------------------------------------------
    # Value processors
    # ------------------------------------------------------------------

    def _process_current_temp(self, data: bytearray) -> None:
        """Process current temperature (uint16 LE / 10)."""
        raw = int.from_bytes(data, "little")
        self.data.current_temp = (
            raw // 10 if raw <= _TEMP_SENTINEL_VENTY_CRAFTY else None
        )

    def _process_power_changed(self, data: bytearray) -> None:
        """
        Process battery level (uint16).

        Heater state comes from the project register, not this characteristic.
        """
        value = int.from_bytes(data, "little")
        self.data.battery_level = max(0, value)

    def _process_set_temp(self, data: bytearray) -> None:
        """Process target temperature (uint16 LE / 10)."""
        self.data.confirm_write(
            "set_temp", "set_temp_write", int.from_bytes(data, "little") // 10
        )

    def _process_boost_temp(self, data: bytearray) -> None:
        """Process boost temperature (uint16 LE / 10)."""
        self.data.confirm_write(
            "boost_temp", "boost_temp_write", int.from_bytes(data, "little") // 10
        )

    def _process_led_brightness(self, data: bytearray) -> None:
        """Process LED brightness (uint16)."""
        self.data.led_brightness = int.from_bytes(data, "little")

    def _process_auto_off_countdown(self, data: bytearray) -> None:
        """Process auto-off setpoint (uint16, seconds)."""
        seconds = int.from_bytes(data, "little")
        self.data.shut_off = seconds
        self.data.auto_shutdown = seconds
        self.data.auto_shutdown_write = None

    def _process_auto_off_current(self, data: bytearray) -> None:
        """Process current auto-off remaining (uint16, seconds)."""
        self.data.current_auto_off_time = int.from_bytes(data, "little")

    def _process_firmware_version(self, data: bytearray) -> None:
        """Process firmware version (UTF-8 string like 'V2.48')."""
        version_str = data.decode("utf-8").strip()
        self.data.firmware_version = version_str
        self._check_old_crafty(version_str)

    def _check_old_crafty(self, version_str: str) -> None:
        """Determine if this is an old Crafty (firmware < 2.51)."""
        match = re.search(r"V?(\d+)\.(\d+)", version_str)
        if match:
            major = int(match.group(1))
            minor = int(match.group(2))
            self.data.is_old_crafty = major < _OLD_CRAFTY_MAJOR or (
                major == _OLD_CRAFTY_MAJOR and minor < _OLD_CRAFTY_MINOR
            )

    def _process_firmware_ble_version(self, data: bytearray) -> None:
        """Process BLE firmware version (3 bytes: major.minor.patch)."""
        if len(data) >= _BLE_VERSION_LEN:
            self.data.firmware_ble_version = f"{data[0]}.{data[1]}.{data[2]}"
        self.data.firmware_bootloader = self.data.firmware_ble_version
        self._update_device()

    def _process_use_hours(self, data: bytearray) -> None:
        """Process usage hours (uint16)."""
        self.data.use_hours = int.from_bytes(data, "little")

    def _process_use_minutes(self, data: bytearray) -> None:
        """Process usage minutes (uint16, Crafty+ only)."""
        self.data.use_minutes = int.from_bytes(data, "little")

    def _process_status_register2(self, data: bytearray) -> None:
        """Process status register 2 (uint16)."""
        val = int.from_bytes(data, "little")
        d = self.data
        d.setpoint_reached = bool(val & CRAFTY_PRJSTAT2_SET_TEMP_REACHED)
        d.vibration = not (val & CRAFTY_PRJSTAT2_DISABLE_VIBRATION)
        d.vibration_write = None
        d.permanent_bluetooth = bool(val & CRAFTY_PRJSTAT2_ENABLE_AUTOBLESHUTDOWN)
        d.permanent_bluetooth_write = None

    def _process_project_register(self, data: bytearray) -> None:
        """Process project register (uint16) — heater active, boost modes."""
        val = int.from_bytes(data, "little")
        d = self.data
        d.confirm_write(
            "heater",
            "heater_write",
            bool(val & CRAFTY_PRJSTAT_CRAFTY_ACTIVE),
        )
        if val & CRAFTY_PRJSTAT_SUPERBOOST_MODE:
            d.heater_mode = 3
        elif val & CRAFTY_PRJSTAT_BOOST_MODE:
            d.heater_mode = 2
        elif val & CRAFTY_PRJSTAT_CRAFTY_ACTIVE:
            d.heater_mode = 1
        else:
            d.heater_mode = 0

    # ------------------------------------------------------------------
    # Read helpers
    # ------------------------------------------------------------------

    async def _async_read_and_subscribe(
        self,
        char_uuid: str,
        callback: Callable[[bytearray], Awaitable[None] | None],
        *,
        subscribe: bool = False,
    ) -> None:
        """Read a characteristic and optionally subscribe to notifications."""
        if self._client is None or not self._client.is_connected:
            return
        char = self._get_characteristic(char_uuid)
        if char is None:
            return
        try:
            current_value = await self._client.read_gatt_char(char)
        except BleakError:
            _LOGGER.debug("Failed to read characteristic %s", char_uuid)
            return
        result = callback(current_value)
        if inspect.isawaitable(result):
            await result
        if subscribe and self._client.is_connected:
            try:
                await self._async_start_notify(char_uuid)
            except BleakError:
                _LOGGER.debug("Failed to subscribe to %s", char_uuid)

    async def _async_read_set_temp(self) -> None:
        """Read the set temperature."""
        await self._async_read_and_subscribe(
            CRAFTY_WRITE_TEMP_UUID, self._process_set_temp, subscribe=False
        )

    async def _async_read_power_changed(self) -> None:
        """Read the power/battery characteristic."""
        await self._async_read_and_subscribe(
            CRAFTY_POWER_CHANGED_UUID, self._process_power_changed, subscribe=False
        )

    async def _async_read_boost_temp(self) -> None:
        """Read the boost temperature."""
        await self._async_read_and_subscribe(
            CRAFTY_WRITE_BOOST_TEMP_UUID, self._process_boost_temp, subscribe=False
        )

    # ------------------------------------------------------------------
    # Abstract method implementations
    # ------------------------------------------------------------------

    async def _async_read_initial_characteristics(self) -> None:
        """Read and subscribe to all Crafty characteristics."""
        try:
            # Subscribe to notifying characteristics first
            await self._async_read_and_subscribe(
                CRAFTY_CURRENT_TEMP_UUID,
                self._process_current_temp,
                subscribe=True,
            )
            await self._async_read_and_subscribe(
                CRAFTY_POWER_CHANGED_UUID,
                self._process_power_changed,
                subscribe=True,
            )
            await self._async_read_and_subscribe(
                CRAFTY_STATUS_REGISTER2_UUID,
                self._process_status_register2,
                subscribe=True,
            )
            # Non-notifying characteristics
            await asyncio.gather(
                self._async_read_and_subscribe(
                    CRAFTY_WRITE_TEMP_UUID, self._process_set_temp, subscribe=False
                ),
                self._async_read_and_subscribe(
                    CRAFTY_WRITE_BOOST_TEMP_UUID,
                    self._process_boost_temp,
                    subscribe=False,
                ),
                self._async_read_and_subscribe(
                    CRAFTY_LED_BRIGHTNESS_UUID,
                    self._process_led_brightness,
                    subscribe=False,
                ),
                self._async_read_and_subscribe(
                    CRAFTY_FIRMWARE_VERSION_UUID,
                    self._process_firmware_version,
                    subscribe=False,
                ),
                self._async_read_and_subscribe(
                    CRAFTY_USE_HOURS_UUID,
                    self._process_use_hours,
                    subscribe=False,
                ),
            )
            # Crafty+ only characteristics (may not exist on old Crafty)
            await asyncio.gather(
                self._async_read_and_subscribe(
                    CRAFTY_AUTO_OFF_COUNTDOWN_UUID,
                    self._process_auto_off_countdown,
                    subscribe=False,
                ),
                self._async_read_and_subscribe(
                    CRAFTY_AUTO_OFF_CURRENT_UUID,
                    self._process_auto_off_current,
                    subscribe=True,
                ),
                self._async_read_and_subscribe(
                    CRAFTY_FIRMWARE_BLE_VERSION_UUID,
                    self._process_firmware_ble_version,
                    subscribe=False,
                ),
                self._async_read_and_subscribe(
                    CRAFTY_USE_MINUTES_UUID,
                    self._process_use_minutes,
                    subscribe=False,
                ),
                self._async_read_and_subscribe(
                    CRAFTY_PROJECT_REGISTER_UUID,
                    self._process_project_register,
                    subscribe=True,
                ),
            )
        except BleakError:
            _LOGGER.exception("Error reading initial characteristics")
            await self.disconnect()
            return
        _LOGGER.debug("Initial characteristics read complete")
        self._update_listeners()
        self._update_device()

    async def _async_poll(self) -> None:
        """Poll non-notifying characteristics for current state."""
        if self._client is None or not self._client.is_connected:
            return
        await asyncio.gather(
            self._async_read_and_subscribe(
                CRAFTY_WRITE_TEMP_UUID, self._process_set_temp, subscribe=False
            ),
            self._async_read_and_subscribe(
                CRAFTY_WRITE_BOOST_TEMP_UUID,
                self._process_boost_temp,
                subscribe=False,
            ),
            self._async_read_and_subscribe(
                CRAFTY_LED_BRIGHTNESS_UUID,
                self._process_led_brightness,
                subscribe=False,
            ),
            self._async_read_and_subscribe(
                CRAFTY_AUTO_OFF_COUNTDOWN_UUID,
                self._process_auto_off_countdown,
                subscribe=False,
            ),
            self._async_read_and_subscribe(
                CRAFTY_USE_HOURS_UUID,
                self._process_use_hours,
                subscribe=False,
            ),
            self._async_read_and_subscribe(
                CRAFTY_USE_MINUTES_UUID,
                self._process_use_minutes,
                subscribe=False,
            ),
        )

    async def _async_try_ensure_written_values(self) -> None:
        """Replay unconfirmed writes; drop all pending if device is off."""
        await self._async_read_set_temp()
        await self._async_read_power_changed()
        await self._async_read_boost_temp()
        if (
            self.data.set_temp_needs_write
            or self.data.heater_needs_write
            or self.data.boost_temp_needs_write
        ) and not self.data.is_on:
            # Don't turn the device on replaying queued commands
            self.data.clear_open_writes()

        if (
            self.data.set_temp_needs_write
            and (set_temp_write := self.data.set_temp_write) is not None
        ):
            await self.async_set_target_temperature(set_temp_write)

        if (
            self.data.heater_needs_write
            and (heater_write := self.data.heater_write) is not None
        ):
            await self.async_set_heater(heater_write)

        if (
            self.data.boost_temp_needs_write
            and (boost_temp_write := self.data.boost_temp_write) is not None
        ):
            await self.async_set_boost_temp(boost_temp_write)

    # ------------------------------------------------------------------
    # GATT write helper
    # ------------------------------------------------------------------

    async def _write_gatt(self, char_uuid: str, value: bytearray) -> bool:
        """Write to a GATT characteristic, returns whether it was written."""
        if self._client is None or not self._client.is_connected:
            return False
        char = self._get_characteristic(char_uuid)
        if char is None:
            msg = f"Characteristic {char_uuid} not found"
            raise BleakError(msg)
        await self._client.write_gatt_char(char, value)
        return True

    # ------------------------------------------------------------------
    # Setters (record write BEFORE GATT write)
    # ------------------------------------------------------------------

    async def async_set_target_temperature(self, temperature: int) -> bool:
        """Set the target temperature."""
        _LOGGER.debug("Setting temperature to %s", temperature)
        self.data.record_write("set_temp_write", "set_temp", temperature)
        written = await self._write_gatt(
            CRAFTY_WRITE_TEMP_UUID,
            bytearray(int.to_bytes(temperature * 10, 2, "little")),
        )
        if written:
            await self._async_read_set_temp()
        self._update_listeners()
        return written

    async def async_set_heater(self, on: bool) -> bool:
        """Set the heater on or off (Crafty+ only)."""
        _LOGGER.debug("Setting heater to %s", on)
        self.data.record_write("heater_write", "heater", on)
        written = await self._write_gatt(
            CRAFTY_HEATER_ON_UUID if on else CRAFTY_HEATER_OFF_UUID,
            bytearray(2),
        )
        self._update_listeners()
        return written

    async def async_set_boost_temp(self, temperature: int) -> bool:
        """Set the boost temperature."""
        _LOGGER.debug("Setting boost temperature to %s", temperature)
        self.data.record_write("boost_temp_write", "boost_temp", temperature)
        written = await self._write_gatt(
            CRAFTY_WRITE_BOOST_TEMP_UUID,
            bytearray(int.to_bytes(temperature * 10, 2, "little")),
        )
        if written:
            await self._async_read_boost_temp()
        self._update_listeners()
        return written

    async def async_set_led_brightness(self, brightness: int) -> bool:
        """Set the LED brightness."""
        written = await self._write_gatt(
            CRAFTY_LED_BRIGHTNESS_UUID,
            bytearray(int.to_bytes(brightness, 2, "little")),
        )
        if written:
            self.data.led_brightness = brightness
            self._update_listeners()
        return written

    async def async_set_auto_shutdown(self, seconds: int) -> bool:
        """Set the auto-off countdown in seconds (Crafty+ only)."""
        # The device requires a security code write before protected writes.
        await self._write_gatt(
            CRAFTY_SECURITY_CODE_UUID,
            bytearray(int.to_bytes(CRAFTY_SECURITY_CODE_AUTO_OFF, 2, "little")),
        )
        written = await self._write_gatt(
            CRAFTY_AUTO_OFF_COUNTDOWN_UUID,
            bytearray(int.to_bytes(seconds, 2, "little")),
        )
        if written:
            self.data.shut_off = seconds
            self.data.auto_shutdown = seconds
            self.data.auto_shutdown_write = None
            self._update_listeners()
        return written

    async def async_factory_reset(self) -> bool:
        """Reset to factory settings (Crafty+ only)."""
        return await self._write_gatt(
            CRAFTY_FACTORY_RESET_UUID,
            bytearray([0]),
        )
