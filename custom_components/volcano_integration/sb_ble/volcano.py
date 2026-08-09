"""Volcano Hybrid BLE protocol implementation."""

from __future__ import annotations

import asyncio
import inspect
import logging
from typing import TYPE_CHECKING, Any

from bleak.exc import BleakError

from .const import (
    VOLCANO_BOOTLOADER_VERSION_UUID,
    VOLCANO_CURRENT_AUTO_OFF_TIME_UUID,
    VOLCANO_CURRENT_TEMP_UUID,
    VOLCANO_FAN_OFF_UUID,
    VOLCANO_FAN_ON_UUID,
    VOLCANO_FIRMWARE_BLE_VERSION_UUID,
    VOLCANO_FIRMWARE_UUID,
    VOLCANO_FIRMWARE_VERSION_UUID,
    VOLCANO_HEAT_HOURS_CHANGED_UUID,
    VOLCANO_HEAT_MINUTES_CHANGED_UUID,
    VOLCANO_HEATER_OFF_UUID,
    VOLCANO_HEATER_ON_UUID,
    VOLCANO_HIST1_UUID,
    VOLCANO_HIST2_UUID,
    VOLCANO_LED_BRIGHTNESS_UUID,
    VOLCANO_MANUFACTURER_ID,
    VOLCANO_MASK_PRJSTAT1_VOLCANO_ENABLE_AUTOBLESHUTDOWN,
    VOLCANO_MASK_PRJSTAT1_VOLCANO_ERR,
    VOLCANO_MASK_PRJSTAT1_VOLCANO_HEIZUNG_ENA,
    VOLCANO_MASK_PRJSTAT1_VOLCANO_PUMPE_FET_ENABLE,
    VOLCANO_MASK_PRJSTAT2_VOLCANO_DISPLAY_ON_COOLING,
    VOLCANO_MASK_PRJSTAT2_VOLCANO_ERR,
    VOLCANO_MASK_PRJSTAT2_VOLCANO_FAHRENHEIT_ENA,
    VOLCANO_MASK_PRJSTAT3_VOLCANO_VIBRATION,
    VOLCANO_NAME_CONTAINS,
    VOLCANO_PRJ1V_UUID,
    VOLCANO_PRJ2V_UUID,
    VOLCANO_PRJ3V_UUID,
    VOLCANO_SERIAL_NUMBER_UUID,
    VOLCANO_SET_TEMP_UUID,
    VOLCANO_SHUT_OFF_UUID,
)
from .sb_ble import SBBLE, SBData

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from bleak import BleakGATTCharacteristic
    from habluetooth import BluetoothServiceInfoBleak

_LOGGER = logging.getLogger(__name__)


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


class VolcanoData(SBData):
    """
    State object for the Volcano Hybrid.

    Adds fan/fan_write (pending-write tracked), display_on_cooling, prv1/prv2
    error flags, current_temp (shadows base None property), heat-time
    components, and extra firmware fields.  Inherited set_temp/heater fields
    use the ``_confirm_write``/``_record_write`` helpers for pending-write
    clearing since the base declares them as plain dataclass attributes.
    """

    # Volcano-specific writable state (fan has pending-write tracking)
    fan: bool | None = None
    fan_write: bool | None = None

    # Read-only flags
    display_on_cooling: bool | None = None
    prv1_error: bool | None = None
    prv2_error: bool | None = None

    # Current chamber temperature (shadows SBData.current_temp property)
    current_temp: int | None = None  # type: ignore[assignment]

    # Heat-time components (read from separate characteristics)
    heat_hours_changed: int | None = None
    heat_minutes_changed: int | None = None

    # Extra firmware fields (not in base)
    firmware_ble_version: str | None = None
    firmware: str | None = None

    # Raw status registers and error history, kept purely for diagnostics.
    # The vendor app reads exactly these five when building the report it
    # asks users to send to support.
    prj1: int | None = None
    prj2: int | None = None
    prj3: int | None = None
    hist1: str | None = None
    hist2: str | None = None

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
    def fan_state(self) -> bool | None:
        """Fan state, returning pending write if unconfirmed."""
        if self.fan_write is not None:
            return self.fan_write
        return self.fan

    @property
    def is_on(self) -> bool:
        """Whether the device is actively heating or fanning."""
        return bool(self.fan or self.heater)

    @property
    def heat_time(self) -> int | None:  # type: ignore[override]
        """Total heat time in minutes."""
        if self.heat_hours_changed is None or self.heat_minutes_changed is None:
            return None
        return self.heat_hours_changed * 60 + self.heat_minutes_changed

    @heat_time.setter
    def heat_time(self, value: int) -> None:
        """Ignore base dataclass init; heat_time is computed."""
        # Called by SBData.__init__ via dataclass field default.

    @property
    def fan_needs_write(self) -> bool:
        """Whether a fan write is pending and differs from current state."""
        return self.fan_write is not None and self.fan != self.fan_write

    @property
    def heater_needs_write(self) -> bool:
        """Whether a heater write is pending and differs from current state."""
        return self.heater_write is not None and self.heater != self.heater_write

    @property
    def set_temp_needs_write(self) -> bool:
        """Whether a set_temp write is pending and differs from current state."""
        return self.set_temp_write is not None and self.set_temp != self.set_temp_write

    @property
    def is_assumed(self) -> bool:  # type: ignore[override]
        """True if any write is unconfirmed."""
        return super().is_assumed or self.fan_write is not None

    def clear_open_writes(self) -> None:  # type: ignore[override]
        """Drop all pending writes."""
        super().clear_open_writes()
        self.fan_write = None


class VolcanoBLE(SBBLE):
    """Volcano Hybrid BLE protocol."""

    @property
    def data(self) -> VolcanoData:  # type: ignore[override]
        """The Volcano data object."""
        return self._data  # type: ignore[return-value]

    def _create_data(self) -> VolcanoData:
        """Create the Volcano data object."""
        return VolcanoData(device=self)

    @staticmethod
    def is_supported(service_info: BluetoothServiceInfoBleak) -> bool:
        """Check if the discovered device is a Volcano Hybrid."""
        return (
            service_info.manufacturer_id == VOLCANO_MANUFACTURER_ID
            and service_info.name is not None
            and VOLCANO_NAME_CONTAINS in service_info.name
        )

    # ------------------------------------------------------------------
    # Notification dispatch
    # ------------------------------------------------------------------

    async def _handle_notification(
        self, characteristic: BleakGATTCharacteristic, data: bytearray
    ) -> None:
        """Handle a Volcano notification by characteristic UUID."""
        uuid = str(characteristic.uuid)
        if uuid == VOLCANO_SET_TEMP_UUID:
            self._process_set_temp(data)
        elif uuid == VOLCANO_PRJ1V_UUID:
            self._process_prj1v(data)
        elif uuid == VOLCANO_CURRENT_TEMP_UUID:
            self._process_current_temp(data)
        elif uuid == VOLCANO_PRJ2V_UUID:
            self._process_prj2v(data)
        elif uuid == VOLCANO_PRJ3V_UUID:
            self._process_prj3v(data)
        elif uuid == VOLCANO_CURRENT_AUTO_OFF_TIME_UUID:
            await self._process_current_auto_off_time(data)
        elif uuid == VOLCANO_HEAT_HOURS_CHANGED_UUID:
            self._process_heat_hours_changed(data)
        elif uuid == VOLCANO_HEAT_MINUTES_CHANGED_UUID:
            self._process_heat_minutes_changed(data)

    # ------------------------------------------------------------------
    # Value processors (called from both initial read and notifications)
    # ------------------------------------------------------------------

    def _process_set_temp(self, data: bytearray) -> None:
        self.data.confirm_write(
            "set_temp", "set_temp_write", int.from_bytes(data, "little") // 10
        )

    def _process_prj1v(self, data: bytearray) -> None:
        prj1v = int.from_bytes(data, "little")
        self.data.prj1 = prj1v
        self.data.confirm_write(
            "heater",
            "heater_write",
            bool(prj1v & VOLCANO_MASK_PRJSTAT1_VOLCANO_HEIZUNG_ENA),
        )
        self.data.confirm_write(
            "fan",
            "fan_write",
            bool(prj1v & VOLCANO_MASK_PRJSTAT1_VOLCANO_PUMPE_FET_ENABLE),
        )
        self.data.auto_shutdown = bool(
            prj1v & VOLCANO_MASK_PRJSTAT1_VOLCANO_ENABLE_AUTOBLESHUTDOWN
        )
        self.data.prv1_error = bool(prj1v & VOLCANO_MASK_PRJSTAT1_VOLCANO_ERR)

    def _process_current_temp(self, data: bytearray) -> None:
        self.data.current_temp = int.from_bytes(data, "little") // 10

    def _process_prj2v(self, data: bytearray) -> None:
        prj2v = int.from_bytes(data, "little")
        self.data.prj2 = prj2v
        self.data.showing_celsius = bool(
            prj2v & VOLCANO_MASK_PRJSTAT2_VOLCANO_FAHRENHEIT_ENA == 0
        )
        self.data.display_on_cooling = bool(
            prj2v & VOLCANO_MASK_PRJSTAT2_VOLCANO_DISPLAY_ON_COOLING == 0
        )
        self.data.prv2_error = bool(prj2v & VOLCANO_MASK_PRJSTAT2_VOLCANO_ERR)

    def _process_prj3v(self, data: bytearray) -> None:
        prj3v = int.from_bytes(data, "little")
        self.data.prj3 = prj3v
        self.data.vibration = bool(prj3v & VOLCANO_MASK_PRJSTAT3_VOLCANO_VIBRATION == 0)

    def _process_hist1(self, data: bytearray) -> None:
        self.data.hist1 = data.hex()

    def _process_hist2(self, data: bytearray) -> None:
        self.data.hist2 = data.hex()

    def _process_serial_number(self, data: bytearray) -> None:
        self.data.serial_number = data.decode("utf-8").strip()

    def _process_firmware_version(self, data: bytearray) -> None:
        self.data.firmware_version = data.decode("utf-8").strip()

    def _process_firmware_ble_version(self, data: bytearray) -> None:
        self.data.firmware_ble_version = data.decode("utf-8").strip()

    def _process_bootloader_version(self, data: bytearray) -> None:
        self.data.firmware_bootloader = data.decode("utf-8").strip()

    def _process_firmware(self, data: bytearray) -> None:
        self.data.firmware = data.decode("utf-8").strip()

    def _process_heat_hours_changed(self, data: bytearray) -> None:
        self.data.heat_hours_changed = int.from_bytes(data, "little")

    def _process_heat_minutes_changed(self, data: bytearray) -> None:
        self.data.heat_minutes_changed = int.from_bytes(data, "little")

    def _process_shut_off(self, data: bytearray) -> None:
        self.data.shut_off = int.from_bytes(data, "little") // 60

    def _process_led_brightness(self, data: bytearray) -> None:
        self.data.led_brightness = int.from_bytes(data, "little")

    async def _process_current_auto_off_time(self, data: bytearray) -> None:
        self.data.current_auto_off_time = int.from_bytes(data, "little") / 60
        await self._async_try_ensure_written_values()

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
        current_value = await self._client.read_gatt_char(char)
        result = callback(current_value)
        if inspect.isawaitable(result):
            await result
        if subscribe and self._client.is_connected:
            try:
                await self._async_start_notify(char_uuid)
            except BleakError:
                await self.disconnect()

    async def _async_read_set_temp(self) -> None:
        await self._async_read_and_subscribe(
            VOLCANO_SET_TEMP_UUID, self._process_set_temp, subscribe=False
        )

    async def _async_read_prj1v(self) -> None:
        await self._async_read_and_subscribe(
            VOLCANO_PRJ1V_UUID, self._process_prj1v, subscribe=False
        )

    # ------------------------------------------------------------------
    # Abstract method implementations
    # ------------------------------------------------------------------

    async def _async_read_initial_characteristics(self) -> None:
        """Read and subscribe to all Volcano characteristics."""
        try:
            # Subscribe to PRJ1V first (for on-state)
            await self._async_read_and_subscribe(
                VOLCANO_PRJ1V_UUID, self._process_prj1v, subscribe=True
            )
            await asyncio.gather(
                self._async_read_and_subscribe(
                    VOLCANO_CURRENT_TEMP_UUID,
                    self._process_current_temp,
                    subscribe=True,
                ),
                self._async_read_and_subscribe(
                    VOLCANO_SET_TEMP_UUID, self._process_set_temp, subscribe=True
                ),
                self._async_read_and_subscribe(
                    VOLCANO_SERIAL_NUMBER_UUID,
                    self._process_serial_number,
                    subscribe=False,
                ),
                self._async_read_and_subscribe(
                    VOLCANO_FIRMWARE_VERSION_UUID,
                    self._process_firmware_version,
                    subscribe=False,
                ),
                self._async_read_and_subscribe(
                    VOLCANO_FIRMWARE_BLE_VERSION_UUID,
                    self._process_firmware_ble_version,
                    subscribe=False,
                ),
                self._async_read_and_subscribe(
                    VOLCANO_BOOTLOADER_VERSION_UUID,
                    self._process_bootloader_version,
                    subscribe=False,
                ),
                self._async_read_and_subscribe(
                    VOLCANO_FIRMWARE_UUID, self._process_firmware, subscribe=False
                ),
                self._async_read_and_subscribe(
                    VOLCANO_PRJ2V_UUID, self._process_prj2v, subscribe=True
                ),
                self._async_read_and_subscribe(
                    VOLCANO_PRJ3V_UUID, self._process_prj3v, subscribe=True
                ),
                self._async_read_and_subscribe(
                    VOLCANO_CURRENT_AUTO_OFF_TIME_UUID,
                    self._process_current_auto_off_time,
                    subscribe=True,
                ),
                self._async_read_and_subscribe(
                    VOLCANO_HEAT_HOURS_CHANGED_UUID,
                    self._process_heat_hours_changed,
                    subscribe=True,
                ),
                self._async_read_and_subscribe(
                    VOLCANO_HEAT_MINUTES_CHANGED_UUID,
                    self._process_heat_minutes_changed,
                    subscribe=True,
                ),
                self._async_read_and_subscribe(
                    VOLCANO_SHUT_OFF_UUID, self._process_shut_off, subscribe=False
                ),
                self._async_read_and_subscribe(
                    VOLCANO_LED_BRIGHTNESS_UUID,
                    self._process_led_brightness,
                    subscribe=False,
                ),
                self._async_read_and_subscribe(
                    VOLCANO_HIST1_UUID, self._process_hist1, subscribe=False
                ),
                self._async_read_and_subscribe(
                    VOLCANO_HIST2_UUID, self._process_hist2, subscribe=False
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
        """
        Poll the device for current state.

        Re-read the current temperature rather than trusting the subscription.
        Notifications are unacknowledged, so a dropped one leaves a stale
        reading that nothing else corrects: the device only notifies when the
        value changes, and while it holds a temperature it barely changes.
        This poll is the fallback that repairs that.
        """
        await self._async_read_and_subscribe(
            VOLCANO_CURRENT_TEMP_UUID, self._process_current_temp, subscribe=False
        )

    async def _async_try_ensure_written_values(self) -> None:
        """Replay unconfirmed writes; drop all pending if device is off."""
        await self._async_read_set_temp()
        await self._async_read_prj1v()
        if (
            self.data.fan_needs_write
            or self.data.heater_needs_write
            or self.data.set_temp_needs_write
        ) and not self.data.is_on:
            # Don't turn the device on replaying queued commands
            self.data.clear_open_writes()

        if self.data.fan_needs_write and (fan_write := self.data.fan_write) is not None:
            await self.async_set_fan(fan_write)

        if (
            self.data.heater_needs_write
            and (heater_write := self.data.heater_write) is not None
        ):
            await self.async_set_heater(heater_write)

        if (
            self.data.set_temp_needs_write
            and (set_temp_write := self.data.set_temp_write) is not None
        ):
            await self.async_set_target_temperature(set_temp_write)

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

    async def async_set_fan(self, on: bool) -> bool:
        """Set the fan on or off."""
        _LOGGER.debug("Setting fan to %s", on)
        # Track the write before sending it, so the device notification that
        # confirms it cannot race ahead and leave the write pending forever.
        self.data.record_write("fan_write", "fan", on)
        written = await self._write_gatt(
            VOLCANO_FAN_ON_UUID if on else VOLCANO_FAN_OFF_UUID,
            bytearray([int(on)]),
        )
        self._update_listeners()
        return written

    async def async_set_heater(self, on: bool) -> bool:
        """Set the heater on or off."""
        _LOGGER.debug("Setting heater to %s", on)
        self.data.record_write("heater_write", "heater", on)
        written = await self._write_gatt(
            VOLCANO_HEATER_ON_UUID if on else VOLCANO_HEATER_OFF_UUID,
            bytearray([int(on)]),
        )
        self._update_listeners()
        return written

    async def async_set_target_temperature(self, temperature: int) -> bool:
        """Set the target temperature."""
        _LOGGER.debug("Setting temperature to %s", temperature)
        self.data.record_write("set_temp_write", "set_temp", temperature)
        written = await self._write_gatt(
            VOLCANO_SET_TEMP_UUID,
            bytearray(int.to_bytes(temperature * 10, 2, "little")),
        )
        if written:
            await self._async_read_set_temp()
        self._update_listeners()
        return written

    async def async_set_showing_celsius(self, on: bool) -> bool:
        """Set the toggle for showing Celsius."""
        if on:
            return await self._write_register_2(
                VOLCANO_MASK_PRJSTAT2_VOLCANO_FAHRENHEIT_ENA
            )
        return await self._write_register_2(
            65536 + VOLCANO_MASK_PRJSTAT2_VOLCANO_FAHRENHEIT_ENA
        )

    async def async_set_display_on_cooling(self, on: bool) -> bool:
        """Set the toggle for display on cooling."""
        if on:
            return await self._write_register_2(
                VOLCANO_MASK_PRJSTAT2_VOLCANO_DISPLAY_ON_COOLING
            )
        return await self._write_register_2(
            65536 + VOLCANO_MASK_PRJSTAT2_VOLCANO_DISPLAY_ON_COOLING
        )

    async def _write_register_2(self, mask: int) -> bool:
        """Write to register 2."""
        return await self._write_gatt(
            VOLCANO_PRJ2V_UUID,
            bytearray(int.to_bytes(mask, 4, "little")),
        )

    async def async_set_vibration(self, on: bool) -> bool:
        """Set the toggle for vibration."""
        mask = VOLCANO_MASK_PRJSTAT3_VOLCANO_VIBRATION
        if on:
            return await self._write_register_3(mask)
        return await self._write_register_3(65536 + mask)

    async def _write_register_3(self, mask: int) -> bool:
        """Write to register 3."""
        return await self._write_gatt(
            VOLCANO_PRJ3V_UUID,
            bytearray(int.to_bytes(mask, 4, "little")),
        )

    async def async_set_shut_off(self, minutes: int) -> bool:
        """Set the shut off time in minutes."""
        written = await self._write_gatt(
            VOLCANO_SHUT_OFF_UUID,
            bytearray(int.to_bytes(minutes * 60, 2, "little")),
        )
        if written:
            self.data.shut_off = minutes
            self._update_listeners()
        return written

    async def async_set_led_brightness(self, brightness: int) -> bool:
        """Set the LED brightness."""
        written = await self._write_gatt(
            VOLCANO_LED_BRIGHTNESS_UUID,
            bytearray(int.to_bytes(brightness, 2, "little")),
        )
        if written:
            self.data.led_brightness = brightness
            self._update_listeners()
        return written
