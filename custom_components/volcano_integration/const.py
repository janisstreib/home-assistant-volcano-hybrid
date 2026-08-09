"""Constants for the S&B Vaporizer integration."""

from homeassistant.const import Platform

DOMAIN = "volcano_integration"

PLATFORMS: list[Platform] = [
    Platform.BINARY_SENSOR,
    Platform.BUTTON,
    Platform.CLIMATE,
    Platform.NUMBER,
    Platform.SENSOR,
    Platform.SWITCH,
    Platform.UPDATE,
]

SB_VAPORIZER_MIN_TEMP = 40
SB_VAPORIZER_MAX_TEMP = 230

CONF_AUTO_CONNECT_DELAY = "auto_connect_delay"
CONF_DELAYED_RECONNECT_DELAY = "delayed_reconnect_delay"
CONF_DEVICE_TYPE = "device_type"

DEFAULT_AUTO_CONNECT_DELAY = 1.0
DEFAULT_DELAYED_RECONNECT_DELAY = 11.0
