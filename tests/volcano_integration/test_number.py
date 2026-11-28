"""Tests for the S&B Vaporizer number entities."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from homeassistant.components.number import (
    ATTR_MAX,
    ATTR_MIN,
    ATTR_VALUE,
    SERVICE_SET_VALUE,
)
from homeassistant.components.number import (
    DOMAIN as NUMBER_DOMAIN,
)
from homeassistant.const import ATTR_ENTITY_ID

from . import VENTY_ADDRESS, FakeSBBLE, get_entity_id

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant
    from pytest_homeassistant_custom_component.common import MockConfigEntry


@pytest.mark.parametrize(
    ("key", "current", "target"),
    [
        ("shut_off", 30, 45),
        ("led_brightness", 70, 100),
    ],
)
async def test_number(
    hass: HomeAssistant,
    entity_registry_enabled_by_default: None,
    init_integration: MockConfigEntry,
    mock_sbb: FakeSBBLE,
    key: str,
    current: int,
    target: int,
) -> None:
    """The number reflects the device data and sends commands."""
    entity_id = get_entity_id(hass, "number", key)

    mock_sbb.connected = True
    setattr(mock_sbb.data, key, current)
    mock_sbb.data_updated()
    await hass.async_block_till_done()

    state = hass.states.get(entity_id)
    assert state is not None
    assert float(state.state) == current

    await hass.services.async_call(
        NUMBER_DOMAIN,
        SERVICE_SET_VALUE,
        {ATTR_ENTITY_ID: entity_id, ATTR_VALUE: target},
        blocking=True,
    )
    assert (key, target) in mock_sbb.commands


async def test_number_venty_boost_temp_is_offset(
    hass: HomeAssistant,
    entity_registry_enabled_by_default: None,
    init_integration_venty: MockConfigEntry,
    mock_sbb_venty: FakeSBBLE,
) -> None:
    """The Venty boost temperature is an offset clamped by the max temp."""
    entity_id = get_entity_id(hass, "number", "boost_temp", VENTY_ADDRESS)

    mock_sbb_venty.connected = True
    data = mock_sbb_venty.data
    data.set_temp = 180
    data.boost_temp = 15
    mock_sbb_venty.data_updated()
    await hass.async_block_till_done()

    state = hass.states.get(entity_id)
    assert state is not None
    assert float(state.state) == 15
    assert state.attributes[ATTR_MIN] == 1
    assert state.attributes[ATTR_MAX] == 30  # 210 - 180

    # Anything beyond 210 °C total is clamped away. The service call goes
    # through HA's own range check; the write path clamps defense-in-depth.
    entity = hass.data["entity_components"]["number"].get_entity(entity_id)
    await entity.async_set_native_value(50)
    assert ("boost_temp", 30) in mock_sbb_venty.commands


async def test_number_venty_super_boost_stacks_on_boost(
    hass: HomeAssistant,
    entity_registry_enabled_by_default: None,
    init_integration_venty: MockConfigEntry,
    mock_sbb_venty: FakeSBBLE,
) -> None:
    """Super boost stacks on boost, so its cap leaves room for both."""
    entity_id = get_entity_id(hass, "number", "super_boost_temp", VENTY_ADDRESS)

    mock_sbb_venty.connected = True
    data = mock_sbb_venty.data
    data.set_temp = 180
    data.boost_temp = 10
    data.super_boost_temp = 5
    mock_sbb_venty.data_updated()
    await hass.async_block_till_done()

    state = hass.states.get(entity_id)
    assert state is not None
    assert float(state.state) == 5
    assert state.attributes[ATTR_MIN] == 1
    assert state.attributes[ATTR_MAX] == 20  # 210 - 180 - 10

    entity = hass.data["entity_components"]["number"].get_entity(entity_id)
    await entity.async_set_native_value(50)
    assert ("super_boost_temp", 20) in mock_sbb_venty.commands


async def test_number_venty_boost_cap_falls_back_to_99(
    hass: HomeAssistant,
    entity_registry_enabled_by_default: None,
    init_integration_venty: MockConfigEntry,
    mock_sbb_venty: FakeSBBLE,
) -> None:
    """Without a known setpoint the boost offset is capped at 99."""
    entity_id = get_entity_id(hass, "number", "boost_temp", VENTY_ADDRESS)

    mock_sbb_venty.connected = True
    mock_sbb_venty.data.boost_temp = 15
    mock_sbb_venty.data_updated()
    await hass.async_block_till_done()

    state = hass.states.get(entity_id)
    assert state is not None
    assert state.attributes[ATTR_MIN] == 1
    assert state.attributes[ATTR_MAX] == 99
