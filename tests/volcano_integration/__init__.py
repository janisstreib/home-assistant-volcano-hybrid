"""Tests for the S&B Vaporizer integration."""

from __future__ import annotations

import time
from typing import TYPE_CHECKING, Any

from bleak.backends.device import BLEDevice
from bleak.backends.scanner import AdvertisementData
from habluetooth.models import BluetoothServiceInfoBleak
from homeassistant.helpers import entity_registry as er

from custom_components.volcano_integration.const import DOMAIN
from custom_components.volcano_integration.sb_ble.const import DeviceType
from custom_components.volcano_integration.sb_ble.crafty import CraftyData
from custom_components.volcano_integration.sb_ble.sb_ble import (
    SBData,
    SBDataStatusProvider,
)
from custom_components.volcano_integration.sb_ble.venty import VentyData
from custom_components.volcano_integration.sb_ble.volcano import VolcanoData

if TYPE_CHECKING:
    from collections.abc import Callable

    from homeassistant.core import HomeAssistant

VOLCANO_ADDRESS = "AA:BB:CC:DD:EE:FF"
VOLCANO_NAME = "S&B VOLCANO H 123456"
VENTY_ADDRESS = "BB:BB:CC:DD:EE:FF"
VENTY_NAME = "S&B VY123456"
VEAZY_ADDRESS = "CC:BB:CC:DD:EE:FF"
VEAZY_NAME = "S&B VZ123456"
CRAFTY_ADDRESS = "DD:BB:CC:DD:EE:FF"
CRAFTY_NAME = "STORZ&BICKEL"

STORZ_BICKEL_MANUFACTURER_ID = 1736
VENTY_SERVICE_UUID = "00000000-5354-4f52-5a26-4249434b454c"
CRAFTY_SERVICE_UUID = "00000001-4c45-4b43-4942-265a524f5453"


def make_service_info(
    address: str = VOLCANO_ADDRESS,
    name: str = VOLCANO_NAME,
    manufacturer_id: int = STORZ_BICKEL_MANUFACTURER_ID,
    service_uuids: list[str] | None = None,
) -> BluetoothServiceInfoBleak:
    """Build the discovery info for a BLE device."""
    device = make_ble_device(address=address, name=name)
    if service_uuids is None:
        if "S&B VY" in name or "S&B VZ" in name:
            service_uuids = [VENTY_SERVICE_UUID]
        elif "STORZ" in name.upper():
            service_uuids = [CRAFTY_SERVICE_UUID]
        else:
            service_uuids = []
    advertisement = AdvertisementData(
        local_name=name,
        manufacturer_data={manufacturer_id: b""},
        service_data={},
        service_uuids=service_uuids,
        tx_power=None,
        rssi=-60,
        platform_data=(),
    )
    return BluetoothServiceInfoBleak(
        name=name,
        address=address,
        rssi=-60,
        manufacturer_data={manufacturer_id: b""},
        service_data={},
        service_uuids=service_uuids,
        source="local",
        device=device,
        advertisement=advertisement,
        connectable=True,
        time=time.monotonic(),
        tx_power=None,
    )


def make_volcano_service_info(
    address: str = VOLCANO_ADDRESS,
) -> BluetoothServiceInfoBleak:
    """Build a Volcano discovery info."""
    return make_service_info(address=address, name=VOLCANO_NAME)


def make_venty_service_info(
    address: str = VENTY_ADDRESS,
) -> BluetoothServiceInfoBleak:
    """Build a Venty discovery info."""
    return make_service_info(address=address, name=VENTY_NAME)


def make_veazy_service_info(
    address: str = VEAZY_ADDRESS,
) -> BluetoothServiceInfoBleak:
    """Build a Veazy discovery info."""
    return make_service_info(address=address, name=VEAZY_NAME)


def make_crafty_service_info(
    address: str = CRAFTY_ADDRESS,
) -> BluetoothServiceInfoBleak:
    """Build a Crafty discovery info."""
    return make_service_info(address=address, name=CRAFTY_NAME)


def make_ble_device(
    address: str = VOLCANO_ADDRESS, name: str = VOLCANO_NAME
) -> BLEDevice:
    """Build a BLE device."""
    return BLEDevice(address=address, name=name, details={"source": "hci0"})


def get_entity_id(hass: HomeAssistant, platform: str, key: str) -> str:
    """Look up the entity id of one of the S&B Vaporizer entities."""
    registry = er.async_get(hass)
    entity_id = registry.async_get_entity_id(
        platform, DOMAIN, f"{VOLCANO_ADDRESS}-{key}"
    )
    assert entity_id is not None, f"Entity {platform}/{key} not registered"
    return entity_id


class FakeSBBLE(SBDataStatusProvider):
    """In-memory stand-in for any SBBLE device used by the coordinator."""

    def __init__(self, device_type: DeviceType = DeviceType.VOLCANO) -> None:
        """Initialize the fake device."""
        self._device_type = device_type
        data_cls = {
            DeviceType.VOLCANO: VolcanoData,
            DeviceType.VENTY: VentyData,
            DeviceType.VEAZY: VentyData,
            DeviceType.CRAFTY: CraftyData,
        }[device_type]
        self.data: SBData = data_cls(self)
        self.data_updated: Callable[[], None] = lambda: None
        self.device_updated: Callable[[], None] = lambda: None
        self._rssi: int | None = -60
        self.connected = False
        self.write_result = True
        self.error: Exception | None = None
        self.commands: list[tuple[str, Any]] = []
        self.disconnect_count = 0
        self.manual_update_count = 0

    def attach(
        self,
        data_updated: Callable[[], None],
        device_updated: Callable[[], None],
    ) -> FakeSBBLE:
        """Attach the coordinator callbacks, mimicking the constructor."""
        self.data_updated = data_updated
        self.device_updated = device_updated
        return self

    @property
    def rssi(self) -> int | None:
        """Get the device rssi."""
        return self._rssi

    @rssi.setter
    def rssi(self, value: int) -> None:
        """Set the device rssi."""
        self._rssi = value

    @property
    def device_rssi(self) -> int | None:
        """Get the device rssi."""
        return self._rssi

    @device_rssi.setter
    def device_rssi(self, value: int) -> None:
        """Set the device rssi."""
        self._rssi = value

    @property
    def is_connected(self) -> bool:
        """Determine whether the device is connected."""
        return self.connected

    @property
    def connected_addr(self) -> str | None:
        """Get the connected adapter address."""
        return "hci0" if self.connected else None

    async def async_manual_update(self, device: BLEDevice | None = None) -> SBData:
        """Record a manual update."""
        self.manual_update_count += 1
        return self.data

    async def disconnect(self) -> None:
        """Record a disconnect."""
        self.disconnect_count += 1
        self.connected = False

    def _command(self, name: str, value: Any) -> bool:
        """Record a command, raising or failing when configured to."""
        if self.error is not None:
            raise self.error
        self.commands.append((name, value))
        return self.write_result

    async def async_set_fan(self, on: bool) -> bool:
        """Set the fan on or off."""
        return self._command("fan", on)

    async def async_set_heater(self, on: bool) -> bool:
        """Set the heater on or off."""
        return self._command("heater", on)

    async def async_set_target_temperature(self, temperature: int) -> bool:
        """Set the target temperature."""
        return self._command("target_temperature", temperature)

    async def async_set_showing_celsius(self, on: bool) -> bool:
        """Set the toggle for showing Celsius."""
        return self._command("showing_celsius", on)

    async def async_set_display_on_cooling(self, on: bool) -> bool:
        """Set the toggle for display on cooling."""
        return self._command("display_on_cooling", on)

    async def async_set_vibration(self, on: bool) -> bool:
        """Set the toggle for vibration."""
        return self._command("vibration", on)

    async def async_set_shut_off(self, minutes: int) -> bool:
        """Set the shut off time in minutes."""
        return self._command("shut_off", minutes)

    async def async_set_led_brightness(self, brightness: int) -> bool:
        """Set the LED brightness."""
        return self._command("led_brightness", brightness)

    async def async_set_heater_mode(self, mode: int) -> bool:
        """Set the heater mode."""
        return self._command("heater_mode", mode)

    async def async_set_boost_temp(self, temperature: int) -> bool:
        """Set the boost temperature."""
        return self._command("boost_temp", temperature)

    async def async_set_super_boost_temp(self, temperature: int) -> bool:
        """Set the super-boost temperature."""
        return self._command("super_boost_temp", temperature)

    async def async_set_auto_shutdown(self, seconds: int) -> bool:
        """Set the auto-shutdown timer."""
        return self._command("auto_shutdown", seconds)

    async def async_set_permanent_bluetooth(self, on: bool) -> bool:
        """Set permanent Bluetooth."""
        return self._command("permanent_bluetooth", on)

    async def async_set_charge_current_opt(self, on: bool) -> bool:
        """Set charge current optimization."""
        return self._command("charge_current_opt", on)

    async def async_set_charge_voltage_limit(self, on: bool) -> bool:
        """Set charge voltage limit."""
        return self._command("charge_voltage_limit", on)

    async def async_set_boost_visualization(self, on: bool) -> bool:
        """Set boost visualization."""
        return self._command("boost_visualization", on)

    async def async_set_boost_timeout(self, on: bool) -> bool:
        """Set boost timeout."""
        return self._command("boost_timeout", on)

    async def async_factory_reset(self) -> bool:
        """Reset the device to factory settings."""
        return self._command("factory_reset", True)
