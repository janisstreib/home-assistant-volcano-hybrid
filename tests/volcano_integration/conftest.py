"""Fixtures for the S&B Vaporizer tests."""

from __future__ import annotations

from typing import TYPE_CHECKING
from unittest.mock import AsyncMock, PropertyMock, patch

import pytest
from habluetooth import get_manager
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import CONF_ADDRESS
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.volcano_integration.const import CONF_DEVICE_TYPE, DOMAIN
from custom_components.volcano_integration.sb_ble.const import DeviceType

from . import (
    VENTY_ADDRESS,
    VENTY_NAME,
    VOLCANO_ADDRESS,
    VOLCANO_NAME,
    FakeSBBLE,
)

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator, Generator

    from homeassistant.core import HomeAssistant


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations: None) -> None:
    """Enable loading custom integrations in all tests."""


@pytest.fixture
async def enable_bluetooth(enable_bluetooth: None) -> AsyncGenerator[None]:
    """Augment the upstream fixture to cancel the device-expiry timer."""
    yield
    for scanner in get_manager().async_current_scanners():
        scanner._unsetup()  # noqa: SLF001


@pytest.fixture
def mock_setup_entry() -> Generator[AsyncMock]:
    """Prevent the integration from actually being set up."""
    with patch(
        "custom_components.volcano_integration.async_setup_entry", return_value=True
    ) as mock:
        yield mock


@pytest.fixture
def mock_sbb() -> Generator[FakeSBBLE]:
    """Replace the SBBLE device factory with an in-memory fake."""
    fake = FakeSBBLE()

    def factory(_update_listeners: object, _update_device: object) -> FakeSBBLE:
        return fake.attach(_update_listeners, _update_device)  # type: ignore[arg-type]

    with patch.dict(
        "custom_components.volcano_integration.coordinator._DEVICE_FACTORIES",
        {DeviceType.VOLCANO: factory},
    ):
        yield fake


@pytest.fixture
def mock_sbb_venty() -> Generator[FakeSBBLE]:
    """Replace the SBBLE device factory with an in-memory Venty fake."""
    fake = FakeSBBLE(DeviceType.VENTY)

    def factory(_update_listeners: object, _update_device: object) -> FakeSBBLE:
        return fake.attach(_update_listeners, _update_device)  # type: ignore[arg-type]

    with patch.dict(
        "custom_components.volcano_integration.coordinator._DEVICE_FACTORIES",
        {DeviceType.VENTY: factory},
    ):
        yield fake


@pytest.fixture
def entity_registry_enabled_by_default() -> Generator[None]:
    """Ensure all entities are enabled in the entity registry."""
    with patch(
        "homeassistant.helpers.entity.Entity.entity_registry_enabled_default",
        return_value=True,
        new_callable=PropertyMock,
    ):
        yield


@pytest.fixture
async def init_integration(
    hass: HomeAssistant,
    mock_sbb: FakeSBBLE,
    enable_bluetooth: None,
) -> AsyncGenerator[MockConfigEntry]:
    """Set up the integration with a mocked Volcano device."""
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
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    yield entry

    if entry.state is ConfigEntryState.LOADED:
        await hass.config_entries.async_unload(entry.entry_id)
        await hass.async_block_till_done()


@pytest.fixture
async def init_integration_venty(
    hass: HomeAssistant,
    mock_sbb_venty: FakeSBBLE,
    enable_bluetooth: None,
) -> AsyncGenerator[MockConfigEntry]:
    """Set up the integration with a mocked Venty device."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id=VENTY_ADDRESS,
        data={
            CONF_ADDRESS: VENTY_ADDRESS,
            CONF_DEVICE_TYPE: DeviceType.VENTY.value,
        },
        title=VENTY_NAME,
    )
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    yield entry

    if entry.state is ConfigEntryState.LOADED:
        await hass.config_entries.async_unload(entry.entry_id)
        await hass.async_block_till_done()
