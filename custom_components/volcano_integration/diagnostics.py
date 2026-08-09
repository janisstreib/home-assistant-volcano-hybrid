"""Diagnostics support for the S&B Vaporizer integration."""

from __future__ import annotations

from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.const import CONF_ADDRESS
from homeassistant.core import HomeAssistant

from .coordinator import SBVaporizerConfigEntry

TO_REDACT = {CONF_ADDRESS, "connected_addr", "serial_number"}


def _as_hex(value: int | None) -> str | None:
    """Format a status register the way the vendor app's report does."""
    if value is None:
        return None
    return f"0x{value:04x}"


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: SBVaporizerConfigEntry
) -> dict[str, Any]:
    """Return diagnostics for a config entry."""
    coordinator = entry.runtime_data
    data = coordinator.data
    return async_redact_data(
        {
            "entry_data": dict(entry.data),
            "device_type": coordinator.device_type,
            "device": {
                "serial_number": data.serial_number,
                "firmware_version": data.firmware_version,
                "firmware_bootloader": data.firmware_bootloader,
            },
            "connection": {
                "connected": data.connected,
                "connected_addr": data.connected_addr,
                "rssi": data.rssi,
            },
            "state": {
                "current_temp": data.current_temp,
                "set_temp": data.set_temp,
                "set_temp_state": data.set_temp_state,
                "heater": data.heater,
                "heater_state": data.heater_state,
                "fan": data.fan,
                "fan_state": getattr(data, "fan_state", None),
                "heater_mode": data.heater_mode,
                "is_assumed": data.is_assumed,
                "showing_celsius": data.showing_celsius,
                "display_on_cooling": getattr(data, "display_on_cooling", None),
                "vibration": data.vibration,
                "shut_off": data.shut_off,
                "led_brightness": data.led_brightness,
                "auto_shutdown": data.auto_shutdown,
                "boost_temp": getattr(data, "boost_temp", None),
                "super_boost_temp": getattr(data, "super_boost_temp", None),
                "permanent_bluetooth": getattr(data, "permanent_bluetooth", None),
                "charge_current_opt": getattr(data, "charge_current_opt", None),
                "charge_voltage_limit": getattr(data, "charge_voltage_limit", None),
                "boost_visualization": getattr(data, "boost_visualization", None),
                "boost_timeout": getattr(data, "boost_timeout", None),
                "battery_level": getattr(data, "battery_level", None),
                "charging": getattr(data, "charging", None),
                "charger_connected": getattr(data, "charger_connected", None),
                "setpoint_reached": getattr(data, "setpoint_reached", None),
                "prv1_error": getattr(data, "prv1_error", None),
                "prv2_error": getattr(data, "prv2_error", None),
                "heater_runtime": getattr(data, "heater_runtime", None),
                "charging_time": getattr(data, "charging_time", None),
                "is_old_crafty": getattr(data, "is_old_crafty", None),
                "current_auto_off_time": data.current_auto_off_time,
                "current_on_time": data.current_on_time,
                "heat_time": data.heat_time,
            },
            # The raw status registers and error history, as read by the vendor
            # app's "Analysis" report. Undecoded on purpose: these carry the
            # bits the integration does not interpret, which is exactly what
            # makes them worth attaching to a bug report.
            "registers": {
                "prj1": _as_hex(getattr(data, "prj1", None)),
                "prj2": _as_hex(getattr(data, "prj2", None)),
                "prj3": _as_hex(getattr(data, "prj3", None)),
                "hist1": getattr(data, "hist1", None),
                "hist2": getattr(data, "hist2", None),
            },
        },
        TO_REDACT,
    )
