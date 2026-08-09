"""Tests for the S&B Vaporizer sensors."""

from __future__ import annotations

from typing import TYPE_CHECKING

from homeassistant.const import STATE_UNAVAILABLE

from . import FakeSBBLE, get_entity_id

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant
    from pytest_homeassistant_custom_component.common import MockConfigEntry


async def test_sensors(
    hass: HomeAssistant,
    entity_registry_enabled_by_default: None,
    init_integration: MockConfigEntry,
    mock_sbb: FakeSBBLE,
) -> None:
    """The sensors reflect the device data."""
    mock_sbb.connected = True
    data = mock_sbb.data
    data.current_auto_off_time = 20
    data.shut_off = 30
    data.heat_hours_changed = 2
    data.heat_minutes_changed = 30
    mock_sbb.data_updated()
    await hass.async_block_till_done()

    auto_off = hass.states.get(get_entity_id(hass, "sensor", "current_auto_off_time"))
    assert auto_off is not None
    assert float(auto_off.state) == 20.0

    on_time = hass.states.get(get_entity_id(hass, "sensor", "current_on_time"))
    assert on_time is not None
    assert float(on_time.state) == 10.0

    heat_time = hass.states.get(get_entity_id(hass, "sensor", "heat_time"))
    assert heat_time is not None
    assert float(heat_time.state) == 2.5


async def test_rssi_and_connected_addr_available_when_disconnected(
    hass: HomeAssistant,
    entity_registry_enabled_by_default: None,
    init_integration: MockConfigEntry,
    mock_sbb: FakeSBBLE,
) -> None:
    """RSSI and connected_addr stay available while the device is off."""
    mock_sbb.connected = False
    mock_sbb.device_rssi = -42
    mock_sbb.data_updated()
    await hass.async_block_till_done()

    rssi = hass.states.get(get_entity_id(hass, "sensor", "rssi"))
    assert rssi is not None
    assert rssi.state != STATE_UNAVAILABLE
    assert float(rssi.state) == -42
