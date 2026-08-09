"""S&B BLE protocol base classes."""

from __future__ import annotations

import logging
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from bleak import BleakClient
from bleak.backends.device import BLEDevice
from bleak.exc import BleakError
from bleak_retry_connector import establish_connection

if TYPE_CHECKING:
    from collections.abc import Callable

    from bleak import BleakGATTCharacteristic

_LOGGER = logging.getLogger(__name__)


class SBDataStatusProvider:
    """Abstract base providing connection state to SBData."""

    @property
    def rssi(self) -> int:
        """Received signal strength."""
        raise NotImplementedError

    @property
    def is_connected(self) -> bool:
        """Whether the BLE device is connected."""
        raise NotImplementedError

    @property
    def connected_addr(self) -> str:
        """The connected device address."""
        raise NotImplementedError


@dataclass
class SBData:
    """
    Base state object for all S&B vaporizers.

    Fields common to all devices live here. Device-specific fields are added
    by subclasses (VolcanoData, VentyData).

    Writable state fields have a companion <field>_write that records a
    pending unconfirmed write. The state setter clears the pending write
    when the device confirms the value. is_assumed is true while any write
    is unconfirmed.
    """

    device: SBDataStatusProvider = field(repr=False)

    # --- Connection state (proxied to device) ---
    @property
    def connected(self) -> bool:
        """Whether the BLE device is connected."""
        return self.device.is_connected

    @property
    def rssi(self) -> int:
        """Received signal strength."""
        return self.device.rssi

    @property
    def connected_addr(self) -> str:
        """The connected device address."""
        return self.device.connected_addr

    # --- Device info ---
    serial_number: str | None = None
    firmware_version: str | None = None
    firmware_bootloader: str | None = None

    # --- Writable state with pending-write tracking ---
    set_temp: int | None = None
    set_temp_write: int | None = None

    heater: bool | None = None
    heater_write: bool | None = None

    showing_celsius: bool | None = None
    showing_celsius_write: bool | None = None

    vibration: bool | None = None
    vibration_write: bool | None = None

    led_brightness: int | None = None
    led_brightness_write: int | None = None

    auto_shutdown: int | None = None
    auto_shutdown_write: int | None = None

    # --- Read-only timed state ---
    shut_off: int | None = None
    current_auto_off_time: float | None = None
    heat_time: int | None = None

    # --- Pending-write management ---

    def _set_state(self, field_name: str, write_name: str, value: Any) -> None:
        """Set a state field and clear its matching pending write."""
        setattr(self, field_name, value)
        setattr(self, write_name, None)

    @property
    def is_assumed(self) -> bool:
        """True if any write is unconfirmed by the device."""
        return any(
            getattr(self, w) is not None
            for w in (
                "set_temp_write",
                "heater_write",
                "showing_celsius_write",
                "vibration_write",
                "led_brightness_write",
                "auto_shutdown_write",
            )
        )

    def clear_open_writes(self) -> None:
        """Drop all pending writes (e.g. when the device turns off)."""
        self.set_temp_write = None
        self.heater_write = None
        self.showing_celsius_write = None
        self.vibration_write = None
        self.led_brightness_write = None
        self.auto_shutdown_write = None

    # --- State accessors (return pending write value if set) ---

    @property
    def set_temp_state(self) -> int | None:
        """Target temperature, returning pending write if unconfirmed."""
        if self.set_temp_write is not None:
            return self.set_temp_write
        return self.set_temp

    @property
    def heater_state(self) -> bool | None:
        """Heater on/off, returning pending write if unconfirmed."""
        if self.heater_write is not None:
            return self.heater_write
        return self.heater

    @property
    def current_on_time(self) -> int | None:
        """Minutes the device has been on in the current session."""
        if self.shut_off is None or self.current_auto_off_time is None:
            return None
        return int(max(0, self.shut_off - self.current_auto_off_time))

    # --- Optional capability properties (overridden by subclasses) ---

    @property
    def current_temp(self) -> int | None:
        """Current chamber temperature. None if device has no temp sensor."""
        return None

    @property
    def fan(self) -> bool | None:
        """Fan state. None if device has no fan."""
        return None

    @property
    def fan_state(self) -> bool | None:
        """Fan state with pending write. None if device has no fan."""
        return None

    @property
    def heater_mode(self) -> int | None:
        """Heater mode (0=off,1=normal,2=boost,3=superboost). None if N/A."""
        return None

    # --- Generic accessor ---

    def get(self, key: str) -> Any:
        """Get a field value by name (used by platform entities)."""
        return getattr(self, key, None)


class SBBLE(SBDataStatusProvider, ABC):
    """
    Abstract base for Storz & Bickel BLE protocol implementations.

    Owns the GATT connection, notification handling, and the SBData state
    object. Subclasses implement device-specific notification parsing,
    polling, and command writing.
    """

    def __init__(
        self,
        update_listeners: Callable[[], None],
        update_device: Callable[[], None],
    ) -> None:
        """Initialize the protocol layer."""
        self._update_listeners = update_listeners
        self._update_device = update_device
        self._client: BleakClient | None = None
        self._rssi: int = 0
        self._data: SBData = self._create_data()

    @property
    def data(self) -> SBData:
        """The current state object."""
        return self._data

    @property
    def is_connected(self) -> bool:
        """Whether the BLE client is connected."""
        return self._client is not None and self._client.is_connected

    @property
    def connected_addr(self) -> str:
        """The connected device address."""
        if self._client is not None:
            return str(self._client.address)
        return ""

    @property
    def rssi(self) -> int:
        """Received signal strength (last known)."""
        return self._rssi

    @rssi.setter
    def rssi(self, value: int) -> None:
        """Set the received signal strength from an advertisement."""
        self._rssi = value

    @property
    def device_rssi(self) -> int:
        """Received signal strength (last known), settable from coordinator."""
        return self._rssi

    @device_rssi.setter
    def device_rssi(self, value: int) -> None:
        """Set the received signal strength."""
        self._rssi = value

    @abstractmethod
    def _create_data(self) -> SBData:
        """Create the device-specific data object."""

    @abstractmethod
    async def _handle_notification(
        self, characteristic: BleakGATTCharacteristic, data: bytearray
    ) -> None:
        """Handle a notification from the device."""

    @abstractmethod
    async def _async_poll(self) -> None:
        """Poll the device for current state."""

    @abstractmethod
    async def _async_try_ensure_written_values(self) -> None:
        """Replay unconfirmed writes to the device."""

    @abstractmethod
    async def _async_read_initial_characteristics(self) -> None:
        """Read and subscribe to initial characteristics after connecting."""

    async def async_set_fan(self, on: bool) -> bool:
        """Set the fan on or off. Override in subclass if supported."""
        raise NotImplementedError

    async def async_set_heater(self, on: bool) -> bool:
        """Set the heater on or off. Override in subclass if supported."""
        raise NotImplementedError

    async def async_set_target_temperature(self, temperature: int) -> bool:
        """Set the target temperature. Override in subclass if supported."""
        raise NotImplementedError

    async def async_set_showing_celsius(self, on: bool) -> bool:
        """Set Celsius display. Override in subclass if supported."""
        raise NotImplementedError

    async def async_set_display_on_cooling(self, on: bool) -> bool:
        """Set display-on-cooling. Override in subclass if supported."""
        raise NotImplementedError

    async def async_set_vibration(self, on: bool) -> bool:
        """Set vibration. Override in subclass if supported."""
        raise NotImplementedError

    async def async_set_shut_off(self, minutes: int) -> bool:
        """Set shut-off time. Override in subclass if supported."""
        raise NotImplementedError

    async def async_set_led_brightness(self, brightness: int) -> bool:
        """Set LED brightness. Override in subclass if supported."""
        raise NotImplementedError

    async def async_set_heater_mode(self, mode: int) -> bool:
        """Set heater mode. Override in subclass if supported."""
        raise NotImplementedError

    async def async_set_boost_temp(self, temperature: int) -> bool:
        """Set boost temperature. Override in subclass if supported."""
        raise NotImplementedError

    async def async_set_super_boost_temp(self, temperature: int) -> bool:
        """Set super-boost temperature. Override in subclass if supported."""
        raise NotImplementedError

    async def async_set_auto_shutdown(self, seconds: int) -> bool:
        """Set auto-shutdown timer. Override in subclass if supported."""
        raise NotImplementedError

    async def async_set_permanent_bluetooth(self, on: bool) -> bool:
        """Set permanent Bluetooth. Override in subclass if supported."""
        raise NotImplementedError

    async def async_set_charge_current_opt(self, on: bool) -> bool:
        """Set charge current optimization. Override in subclass if supported."""
        raise NotImplementedError

    async def async_set_charge_voltage_limit(self, on: bool) -> bool:
        """Set charge voltage limit. Override in subclass if supported."""
        raise NotImplementedError

    async def async_set_boost_visualization(self, on: bool) -> bool:
        """Set boost visualization. Override in subclass if supported."""
        raise NotImplementedError

    async def async_set_boost_timeout(self, on: bool) -> bool:
        """Set boost timeout. Override in subclass if supported."""
        raise NotImplementedError

    async def async_factory_reset(self) -> bool:
        """Reset the device to factory settings. Override in subclass if supported."""
        raise NotImplementedError

    async def connect(self, device: BLEDevice) -> None:
        """Connect to the BLE device."""
        self._client = await establish_connection(
            BleakClient,
            device,
            str(device.address),
            disconnected_callback=self._on_disconnect,
        )
        await self._async_read_initial_characteristics()
        self._update_listeners()

    def _on_disconnect(self, client: BleakClient) -> None:
        """Handle BLE client disconnection."""
        _LOGGER.debug("Device %s disconnected", client.address)
        self._client = None
        self._update_listeners()

    async def disconnect(self) -> None:
        """Disconnect from the BLE device."""
        if self._client is not None:
            await self._client.disconnect()
        self._client = None

    async def async_manual_update(self, device: BLEDevice | None = None) -> None:
        """
        Refresh device state, connecting if necessary.

        ``device`` is optional because a device that is already connected has
        stopped advertising, so Home Assistant no longer has a ``BLEDevice``
        for it. The established connection is all this needs.
        """
        if self.is_connected:
            await self._async_poll()
            await self._async_try_ensure_written_values()
        elif device is not None:
            try:
                await self.connect(device)
            except BleakError:
                _LOGGER.debug("Failed to connect to %s", device.address)

    async def _async_start_notify(self, characteristic_uuid: str) -> None:
        """Subscribe to notifications on a characteristic."""
        if self._client is None:
            return
        char = self._get_characteristic(characteristic_uuid)
        if char is None:
            return
        await self._client.start_notify(char, self._notification_handler)

    async def _notification_handler(
        self, characteristic: BleakGATTCharacteristic, data: bytearray
    ) -> None:
        """Forward notifications to the device-specific handler."""
        try:
            await self._handle_notification(characteristic, data)
        except Exception:
            _LOGGER.exception("Error handling notification")
        self._update_listeners()

    def _get_characteristic(self, uuid: str) -> BleakGATTCharacteristic | None:
        """Get a GATT characteristic by UUID."""
        if self._client is None:
            return None
        try:
            return self._client.services.get_characteristic(uuid)
        except KeyError:
            return None
