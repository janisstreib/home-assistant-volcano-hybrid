"""The S&B Vaporizer integration."""

from __future__ import annotations

from typing import TYPE_CHECKING

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_ADDRESS
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr

from .const import CONF_DEVICE_TYPE, DOMAIN, PLATFORMS
from .coordinator import SBVaporizerCoordinator
from .sb_ble.const import DeviceType

if TYPE_CHECKING:
    from homeassistant.helpers.device_registry import DeviceEntry

type SBVaporizerConfigEntry = ConfigEntry[SBVaporizerCoordinator]


async def async_setup_entry(hass: HomeAssistant, entry: SBVaporizerConfigEntry) -> bool:
    """Set up S&B Vaporizer from a config entry."""
    address = entry.data[CONF_ADDRESS]
    device_type = DeviceType(entry.data[CONF_DEVICE_TYPE])
    coordinator = SBVaporizerCoordinator(hass, entry, address, device_type)
    entry.runtime_data = coordinator
    await coordinator.async_config_entry_first_refresh()
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(
    hass: HomeAssistant, entry: SBVaporizerConfigEntry
) -> bool:
    """Unload a config entry."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def async_remove_config_entry_device(
    hass: HomeAssistant, entry: SBVaporizerConfigEntry, device: DeviceEntry
) -> bool:
    """Remove a config entry from a device."""
    address = entry.data[CONF_ADDRESS]
    return (DOMAIN, address) not in device.identifiers and (
        dr.CONNECTION_BLUETOOTH,
        address,
    ) not in device.connections
