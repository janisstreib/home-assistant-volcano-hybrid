"""Tests for the S&B Vaporizer switches."""

from __future__ import annotations

from typing import TYPE_CHECKING

from homeassistant.components.switch import (
    DOMAIN as SWITCH_DOMAIN,
)
from homeassistant.components.switch import (
    SERVICE_TURN_OFF,
    SERVICE_TURN_ON,
)
from homeassistant.const import ATTR_ENTITY_ID, STATE_OFF, STATE_ON

from . import FakeSBBLE, get_entity_id

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant
    from pytest_homeassistant_custom_component.common import MockConfigEntry


async def test_switches(
    hass: HomeAssistant,
    entity_registry_enabled_by_default: None,
    init_integration: MockConfigEntry,
    mock_sbb: FakeSBBLE,
) -> None:
    """The switches reflect the device data and send commands."""
    mock_sbb.connected = True
    data = mock_sbb.data
    data.showing_celsius = True
    data.vibration = False
    mock_sbb.data_updated()
    await hass.async_block_till_done()

    celsius_id = get_entity_id(hass, "switch", "showing_celsius")
    state = hass.states.get(celsius_id)
    assert state is not None
    assert state.state == STATE_ON

    await hass.services.async_call(
        SWITCH_DOMAIN,
        SERVICE_TURN_OFF,
        {ATTR_ENTITY_ID: celsius_id},
        blocking=True,
    )
    assert ("showing_celsius", False) in mock_sbb.commands

    vibration_id = get_entity_id(hass, "switch", "vibration")
    state = hass.states.get(vibration_id)
    assert state is not None
    assert state.state == STATE_OFF

    await hass.services.async_call(
        SWITCH_DOMAIN,
        SERVICE_TURN_ON,
        {ATTR_ENTITY_ID: vibration_id},
        blocking=True,
    )
    assert ("vibration", True) in mock_sbb.commands


async def test_auto_connect_switch(
    hass: HomeAssistant,
    entity_registry_enabled_by_default: None,
    init_integration: MockConfigEntry,
    mock_sbb: FakeSBBLE,
) -> None:
    """The auto-connect switch toggles coordinator auto-connect."""
    entity_id = get_entity_id(hass, "switch", "auto_connect")
    coordinator = init_integration.runtime_data

    state = hass.states.get(entity_id)
    assert state is not None
    assert state.state == STATE_ON

    await hass.services.async_call(
        SWITCH_DOMAIN,
        SERVICE_TURN_OFF,
        {ATTR_ENTITY_ID: entity_id},
        blocking=True,
    )
    assert coordinator.auto_connect is False

    await hass.services.async_call(
        SWITCH_DOMAIN,
        SERVICE_TURN_ON,
        {ATTR_ENTITY_ID: entity_id},
        blocking=True,
    )
    assert coordinator.auto_connect is True
