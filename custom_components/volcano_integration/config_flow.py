"""Config flow for the S&B Vaporizer integration."""

from __future__ import annotations

from typing import Any

import voluptuous as vol
from homeassistant.components.bluetooth import (
    BluetoothServiceInfoBleak,
    async_discovered_service_info,
)
from homeassistant.config_entries import ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.const import CONF_ADDRESS
from homeassistant.core import callback
from homeassistant.helpers.selector import (
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
)

from .const import (
    CONF_AUTO_CONNECT_DELAY,
    CONF_DELAYED_RECONNECT_DELAY,
    CONF_DEVICE_TYPE,
    DEFAULT_AUTO_CONNECT_DELAY,
    DEFAULT_DELAYED_RECONNECT_DELAY,
    DOMAIN,
)
from .sb_ble import CraftyBLE, VentyBLE, VolcanoBLE
from .sb_ble.const import VEAZY_NAME_PREFIX, DeviceType


def _detect_device_type(
    service_info: BluetoothServiceInfoBleak,
) -> DeviceType | None:
    """Detect device type from a BluetoothServiceInfoBleak."""
    if VolcanoBLE.is_supported(service_info):
        return DeviceType.VOLCANO
    if VentyBLE.is_supported(service_info):
        name = service_info.name or ""
        if name.startswith(VEAZY_NAME_PREFIX):
            return DeviceType.VEAZY
        return DeviceType.VENTY
    if CraftyBLE.is_supported(service_info):
        return DeviceType.CRAFTY
    return None


class SBVaporizerConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow for S&B Vaporizer."""

    VERSION = 1

    def __init__(self) -> None:
        """Initialize the config flow."""
        self._discovered_device: BluetoothServiceInfoBleak | None = None
        self._discovered_devices: dict[str, str] = {}

    @staticmethod
    @callback
    def async_get_options_flow(
        config_entry: Any,
    ) -> SBVaporizerOptionsFlow:
        """Get the options flow."""
        return SBVaporizerOptionsFlow()

    async def _async_discover_devices(self, allowed_address: str | None = None) -> None:
        """Discover supported devices."""
        current_addresses: set[str] = {
            entry.data[CONF_ADDRESS] for entry in self._async_current_entries()
        }
        for service_info in async_discovered_service_info(self.hass, connectable=True):
            address = service_info.address
            if address in current_addresses:
                continue
            if allowed_address is not None and address != allowed_address:
                continue
            if _detect_device_type(service_info) is None:
                continue
            self._discovered_devices[address] = service_info.name or address

    @property
    def _device_selection_schema(self) -> SelectSelector:
        """Schema for device selection."""
        return SelectSelector(
            SelectSelectorConfig(
                options=[
                    SelectOptionDict(value=address, label=name)
                    for address, name in self._discovered_devices.items()
                ],
                mode=SelectSelectorMode.DROPDOWN,
            )
        )

    async def async_step_bluetooth(
        self, discovery_info: BluetoothServiceInfoBleak
    ) -> ConfigFlowResult:
        """Handle a discovered Bluetooth device."""
        device_type = _detect_device_type(discovery_info)
        if device_type is None:
            return self.async_abort(reason="not_supported")
        await self.async_set_unique_id(discovery_info.address)
        self._abort_if_unique_id_configured()
        self._discovered_device = discovery_info
        self.context["title_placeholders"] = {
            "name": discovery_info.name or "S&B Vaporizer"
        }
        return await self.async_step_bluetooth_confirm()

    async def async_step_bluetooth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Confirm setup of a discovered device."""
        if user_input is not None:
            if self._discovered_device is None:
                return self.async_abort(reason="no_devices_found")
            device_type = _detect_device_type(self._discovered_device)
            if device_type is None:
                return self.async_abort(reason="not_supported")
            return self.async_create_entry(
                title=self._discovered_device.name or "S&B Vaporizer",
                data={
                    CONF_ADDRESS: self._discovered_device.address,
                    CONF_DEVICE_TYPE: device_type.value,
                },
            )
        self._set_confirm_only()
        name = self._discovered_device.name if self._discovered_device else None
        return self.async_show_form(
            step_id="bluetooth_confirm",
            description_placeholders={"name": name or "S&B Vaporizer"},
        )

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle manual device selection."""
        if user_input is not None:
            address = user_input[CONF_ADDRESS]
            await self.async_set_unique_id(address, raise_on_progress=False)
            self._abort_if_unique_id_configured()
            name = self._discovered_devices.get(address, "S&B Vaporizer")
            device_type = DeviceType.VOLCANO
            for service_info in async_discovered_service_info(
                self.hass, connectable=True
            ):
                if service_info.address == address:
                    detected = _detect_device_type(service_info)
                    if detected is not None:
                        device_type = detected
                    break
            return self.async_create_entry(
                title=name,
                data={
                    CONF_ADDRESS: address,
                    CONF_DEVICE_TYPE: device_type.value,
                },
            )
        await self._async_discover_devices()
        if not self._discovered_devices:
            return self.async_abort(reason="no_devices_found")
        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema(
                {vol.Required(CONF_ADDRESS): self._device_selection_schema}
            ),
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Reconfigure an existing entry."""
        entry = self._get_reconfigure_entry()
        if user_input is not None:
            return self.async_update_reload_and_abort(
                entry, data_updates={CONF_ADDRESS: entry.data[CONF_ADDRESS]}
            )
        await self._async_discover_devices(allowed_address=entry.data[CONF_ADDRESS])
        return self.async_show_form(step_id="reconfigure")


class SBVaporizerOptionsFlow(OptionsFlow):
    """Handle options for S&B Vaporizer."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Manage the options."""
        if user_input is not None:
            return self.async_create_entry(data=user_input)
        options = self.config_entry.options
        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(
                {
                    vol.Optional(
                        CONF_AUTO_CONNECT_DELAY,
                        default=options.get(
                            CONF_AUTO_CONNECT_DELAY, DEFAULT_AUTO_CONNECT_DELAY
                        ),
                    ): NumberSelector(
                        NumberSelectorConfig(
                            min=0,
                            step=0.5,
                            unit_of_measurement="s",
                            mode=NumberSelectorMode.BOX,
                        )
                    ),
                    vol.Optional(
                        CONF_DELAYED_RECONNECT_DELAY,
                        default=options.get(
                            CONF_DELAYED_RECONNECT_DELAY,
                            DEFAULT_DELAYED_RECONNECT_DELAY,
                        ),
                    ): NumberSelector(
                        NumberSelectorConfig(
                            min=0,
                            step=0.5,
                            unit_of_measurement="s",
                            mode=NumberSelectorMode.BOX,
                        )
                    ),
                }
            ),
        )
