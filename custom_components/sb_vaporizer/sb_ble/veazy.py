"""
Veazy BLE protocol implementation.

Veazy is nearly identical to Venty; the only difference is that the
boost-visualization setting bit is inverted when writing.
"""

from __future__ import annotations

from .const import (
    VENTY_CMD_STATUS,
    VENTY_MASK_SETTINGS,
    VENTY_SETTING_VIBRATION_BOOST_VIS,
)
from .venty import VentyBLE, VentyData


class VeazyBLE(VentyBLE):
    """Veazy BLE protocol (boost visualization bit is inverted)."""

    def _create_data(self) -> VentyData:
        """Create the Veazy data object with device_type=veazy."""
        data = super()._create_data()
        data.device_type = "veazy"
        return data

    async def async_set_boost_visualization(self, on: bool) -> bool:
        """
        Set boost visualization with inverted bit for Veazy.

        For Veazy: bit CLEARED = enabled (opposite of Venty).
        """
        self.data.boost_visualization_write = on
        payload = bytearray(20)
        payload[1] = VENTY_MASK_SETTINGS
        payload[14] = 0x00 if on else VENTY_SETTING_VIBRATION_BOOST_VIS
        payload[15] = VENTY_SETTING_VIBRATION_BOOST_VIS
        return await self._async_send_command(VENTY_CMD_STATUS, bytes(payload[1:]))
