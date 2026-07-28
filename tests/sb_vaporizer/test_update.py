"""Tests for the S&B Vaporizer update entity."""

from __future__ import annotations

from typing import TYPE_CHECKING

from homeassistant.const import STATE_OFF, STATE_ON

from . import FakeSBBLE, get_entity_id

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant
    from pytest_homeassistant_custom_component.common import MockConfigEntry


async def test_update_entity_stays_available_when_disconnected(
    hass: HomeAssistant,
    entity_registry_enabled_by_default: None,
    init_integration: MockConfigEntry,
    mock_sbb: FakeSBBLE,
) -> None:
    """The update entity stays available while the vaporizer is off."""
    entity_id = get_entity_id(hass, "update", "firmware")
    state = hass.states.get(entity_id)
    assert state is not None
    assert state.state != "unavailable"


async def test_update_entity_reports_installed_version(
    hass: HomeAssistant,
    entity_registry_enabled_by_default: None,
    init_integration: MockConfigEntry,
    mock_sbb: FakeSBBLE,
) -> None:
    """The update entity reports the installed firmware version."""
    mock_sbb.data.firmware_version = "V01.03.00.00"
    mock_sbb.data_updated()
    await hass.async_block_till_done()

    entity_id = get_entity_id(hass, "update", "firmware")
    state = hass.states.get(entity_id)
    assert state is not None
    assert state.attributes.get("installed_version") == "V01.03"


async def test_update_entity_reports_latest_version(
    hass: HomeAssistant,
    entity_registry_enabled_by_default: None,
    init_integration: MockConfigEntry,
    mock_sbb: FakeSBBLE,
) -> None:
    """The update entity reports the latest known firmware version."""
    mock_sbb.data.firmware_version = "V01.03.00.00"
    mock_sbb.data_updated()
    await hass.async_block_till_done()

    entity_id = get_entity_id(hass, "update", "firmware")
    state = hass.states.get(entity_id)
    assert state is not None
    assert state.attributes.get("latest_version") == "V01.03"


async def test_update_entity_no_update_when_current(
    hass: HomeAssistant,
    entity_registry_enabled_by_default: None,
    init_integration: MockConfigEntry,
    mock_sbb: FakeSBBLE,
) -> None:
    """No update is reported when the device is on the latest firmware."""
    mock_sbb.data.firmware_version = "V01.03.00.00"
    mock_sbb.data_updated()
    await hass.async_block_till_done()

    entity_id = get_entity_id(hass, "update", "firmware")
    state = hass.states.get(entity_id)
    assert state is not None
    assert state.state == STATE_OFF


async def test_update_entity_update_available_when_behind(
    hass: HomeAssistant,
    entity_registry_enabled_by_default: None,
    init_integration: MockConfigEntry,
    mock_sbb: FakeSBBLE,
) -> None:
    """An update is reported when the device is on older firmware."""
    mock_sbb.data.firmware_version = "V01.02.00.00"
    mock_sbb.data_updated()
    await hass.async_block_till_done()

    entity_id = get_entity_id(hass, "update", "firmware")
    state = hass.states.get(entity_id)
    assert state is not None
    assert state.state == STATE_ON
