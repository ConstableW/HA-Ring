"""The Ring constants."""

from datetime import timedelta
from typing import Final

from homeassistant.const import Platform

ATTRIBUTION = "Data provided by Ring.com"

NOTIFICATION_ID = "ring_notification"
NOTIFICATION_TITLE = "Ring Setup"

DOMAIN = "ring"
DEFAULT_ENTITY_NAMESPACE = "ring"

CONF_DOMAINS = "domains"

PLATFORMS = [
    Platform.ALARM_CONTROL_PANEL,
    Platform.BINARY_SENSOR,
    Platform.BUTTON,
    Platform.CAMERA,
    Platform.EVENT,
    Platform.LIGHT,
    Platform.NUMBER,
    Platform.SENSOR,
    Platform.SIREN,
    Platform.SWITCH,
]


SCAN_INTERVAL = timedelta(minutes=1)

CONF_2FA = "2fa"
CONF_LISTEN_CREDENTIALS = "listen_token"

CONF_CONFIG_ENTRY_MINOR_VERSION: Final = 3

CONF_BINARY_SENSOR_RESET = "binary_sensor_reset_seconds"
DEFAULT_BINARY_SENSOR_RESET = 180


def reset_seconds(options, device_id: int) -> int:
    """Resolve the current motion/ding delay for both sensor and number."""
    default = options.get(CONF_BINARY_SENSOR_RESET, DEFAULT_BINARY_SENSOR_RESET)
    return int(options.get("device_reset_seconds", {}).get(str(device_id), default))
