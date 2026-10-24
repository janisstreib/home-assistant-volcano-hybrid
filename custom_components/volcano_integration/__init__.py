"""The S&B Vaporizer integration."""

from __future__ import annotations

from typing import TYPE_CHECKING

from homeassistant.const import CONF_ADDRESS
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr

from .const import CONF_DEVICE_TYPE, DOMAIN, PLATFORMS
from .coordinator import SBVaporizerCoordinator
from .sb_ble.const import DeviceType

if TYPE_CHECKING:
    from homeassistant.helpers.device_registry import DeviceEntry

    from .coordinator import SBVaporizerConfigEntry


async def async_setup_entry(hass: HomeAssistant, entry: SBVaporizerConfigEntry) -> bool:
    """Set up S&B Vaporizer from a config entry."""
    address = entry.data[CONF_ADDRESS]
    device_type = DeviceType(entry.data[CONF_DEVICE_TYPE])
    coordinator = SBVaporizerCoordinator(hass, entry, address, device_type)
    entry.runtime_data = coordinator

    # Register the advertisement callback without blocking on a connect. The
    # connect below can stall at cold boot until the Bluetooth transport is
    # ready; awaiting it here would gate the whole HA startup on this entry.
    await coordinator.async_register_callbacks()

    # Entities read coordinator.data, which is already initialised in the
    # coordinator's __init__, so bring them up immediately.
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    # Do the first connect in the background so startup is never gated on BLE.
    entry.async_create_background_task(
        hass, coordinator.async_refresh(), f"{DOMAIN}_first_refresh"
    )
    return True


async def async_unload_entry(
    hass: HomeAssistant, entry: SBVaporizerConfigEntry
) -> bool:
    """Unload a config entry."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def async_remove_config_entry_device(
    hass: HomeAssistant, entry: SBVaporizerConfigEntry, device: DeviceEntry
) -> bool:
    """
    Remove a config entry from a device.

    The entry serves exactly one device, so any device matching the entry is
    removable. When the device itself is deleted, remove the config entry with
    it so a stale entry without device or entities is not left behind.
    """
    address = entry.data[CONF_ADDRESS]
    is_entry_device = (DOMAIN, address) in device.identifiers or (
        dr.CONNECTION_BLUETOOTH,
        address,
    ) in device.connections
    if is_entry_device:
        hass.async_create_task(hass.config_entries.async_remove(entry.entry_id))
    return True
