"""Tests for the S&B Vaporizer integration setup."""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING
from unittest.mock import patch

from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import CONF_ADDRESS
from homeassistant.helpers import device_registry as dr
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.volcano_integration import async_remove_config_entry_device
from custom_components.volcano_integration.const import CONF_DEVICE_TYPE, DOMAIN
from custom_components.volcano_integration.sb_ble.const import DeviceType

from . import (
    VOLCANO_ADDRESS,
    VOLCANO_NAME,
    FakeSBBLE,
    get_entity_id,
    make_ble_device,
    make_service_info,
)

if TYPE_CHECKING:
    from bleak.backends.device import BLEDevice
    from homeassistant.core import HomeAssistant
    from pytest_homeassistant_custom_component.websocket import (
        AbstractWebSocketClient,
    )

    from custom_components.volcano_integration.sb_ble.sb_ble import SBData

OTHER_ADDRESS = "11:22:33:44:55:66"

_DEVICE_PATCH = "homeassistant.components.bluetooth.async_ble_device_from_address"
_INFO_PATCH = "homeassistant.components.bluetooth.async_last_service_info"


async def test_setup_does_not_block_on_initial_connect(
    hass: HomeAssistant,
    mock_sbb: FakeSBBLE,
    enable_bluetooth: None,
) -> None:
    """Setup returns immediately instead of awaiting the initial BLE connect."""
    release = asyncio.Event()

    async def blocking_update(device: BLEDevice | None = None) -> SBData:
        await release.wait()
        mock_sbb.connected = True
        return mock_sbb.data

    mock_sbb.async_manual_update = blocking_update  # type: ignore[method-assign]

    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id=VOLCANO_ADDRESS,
        data={
            CONF_ADDRESS: VOLCANO_ADDRESS,
            CONF_DEVICE_TYPE: DeviceType.VOLCANO.value,
        },
        title=VOLCANO_NAME,
    )
    entry.add_to_hass(hass)

    with (
        patch(_DEVICE_PATCH, return_value=make_ble_device()),
        patch(_INFO_PATCH, return_value=make_service_info()),
    ):
        async with asyncio.timeout(5):
            assert await hass.config_entries.async_setup(entry.entry_id)

        assert entry.state is ConfigEntryState.LOADED
        assert not mock_sbb.connected
        assert hass.states.get(get_entity_id(hass, "climate", "climate")) is not None

        release.set()
        await hass.async_block_till_done()
        assert mock_sbb.connected


async def test_setup_and_unload_entry(
    hass: HomeAssistant,
    init_integration: MockConfigEntry,
    mock_sbb: FakeSBBLE,
) -> None:
    """The entry sets up, creates entities and disconnects on unload."""
    entry = init_integration
    assert entry.state is ConfigEntryState.LOADED
    assert hass.states.get(get_entity_id(hass, "climate", "climate")) is not None

    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()

    assert entry.state is ConfigEntryState.NOT_LOADED
    assert mock_sbb.disconnect_count == 1


async def test_device_registry_info(
    hass: HomeAssistant,
    init_integration: MockConfigEntry,
    mock_sbb: FakeSBBLE,
) -> None:
    """The device registry is updated with data read from the device."""
    device_registry = dr.async_get(hass)
    device = device_registry.async_get_device({(DOMAIN, VOLCANO_ADDRESS)})
    assert device is not None
    assert device.manufacturer == "Storz & Bickel"
    assert device.model == "Volcano Hybrid"
    assert device.serial_number is None

    mock_sbb.data.serial_number = "VH123456"
    mock_sbb.data.firmware_version = "V01.23"
    mock_sbb.data.firmware_bootloader = "V00.90"
    mock_sbb.device_updated()
    await hass.async_block_till_done()

    device = device_registry.async_get_device({(DOMAIN, VOLCANO_ADDRESS)})
    assert device is not None
    assert device.serial_number == "VH123456"
    assert device.sw_version == "V01.23"
    assert device.hw_version == "V00.90"


async def test_remove_config_entry_device_current(
    hass: HomeAssistant,
    init_integration: MockConfigEntry,
) -> None:
    """Deleting the device removes it together with its config entry."""
    entry = init_integration
    device_registry = dr.async_get(hass)

    device = device_registry.async_get_device({(DOMAIN, VOLCANO_ADDRESS)})
    assert device is not None
    assert await async_remove_config_entry_device(hass, entry, device)
    await hass.async_block_till_done()

    assert hass.config_entries.async_get_entry(entry.entry_id) is None
    assert device_registry.async_get_device({(DOMAIN, VOLCANO_ADDRESS)}) is None


async def test_remove_config_entry_device_stale(
    hass: HomeAssistant,
    init_integration: MockConfigEntry,
) -> None:
    """Devices that no longer match the configured address are removable."""
    entry = init_integration
    device_registry = dr.async_get(hass)

    stale = device_registry.async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers={(DOMAIN, OTHER_ADDRESS)},
    )
    assert await async_remove_config_entry_device(hass, entry, stale)
    await hass.async_block_till_done()

    assert hass.config_entries.async_get_entry(entry.entry_id) is entry


async def test_remove_device_via_websocket(
    hass: HomeAssistant,
    init_integration: MockConfigEntry,
    hass_ws_client: AbstractWebSocketClient,
) -> None:
    """The device page delete action succeeds and removes the entry."""
    assert await async_setup_component(hass, "config", {})
    device_registry = dr.async_get(hass)
    device = device_registry.async_get_device({(DOMAIN, VOLCANO_ADDRESS)})
    assert device is not None

    client = await hass_ws_client(hass)
    await client.send_json_auto_id(
        {
            "type": "config/device_registry/remove_config_entry",
            "config_entry_id": init_integration.entry_id,
            "device_id": device.id,
        }
    )
    response = await client.receive_json()
    assert response["success"]
    await hass.async_block_till_done()

    assert hass.config_entries.async_get_entry(init_integration.entry_id) is None
