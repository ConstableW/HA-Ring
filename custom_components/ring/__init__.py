"""Support for Ring Doorbell/Chimes."""

import logging
from typing import Any, cast
import uuid

from ring_doorbell import Auth, Ring

from homeassistant.components.camera import DOMAIN as CAMERA_DOMAIN
from homeassistant.const import APPLICATION_NAME, CONF_DEVICE_ID, CONF_TOKEN
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .alarm_client import AlarmClient, alarm_locations
from .const import CONF_DOMAINS, CONF_LISTEN_CREDENTIALS, DOMAIN, PLATFORMS
from .coordinator import (
    RingConfigEntry,
    RingData,
    RingDataCoordinator,
    RingListenCoordinator,
)
from .groups import remove_legacy_groups
from .subentries import migrate_devices

_LOGGER = logging.getLogger(__name__)


def get_auth_user_agent() -> str:
    """Return user-agent for Auth instantiation.

    user_agent will be the display name in the ring.com authorised devices.
    """
    return f"{APPLICATION_NAME}/{DOMAIN}-integration"


def _reload_options(entry: RingConfigEntry) -> dict[str, Any]:
    """Per-device timers read their overrides on the next alert."""
    return {k: v for k, v in entry.options.items() if k != "device_reset_seconds"}


async def async_setup_entry(hass: HomeAssistant, entry: RingConfigEntry) -> None:
    """Set up a config entry."""

    def token_updater(token: dict[str, Any]) -> None:
        """Handle from async context when token is updated."""
        hass.config_entries.async_update_entry(
            entry,
            data={**entry.data, CONF_TOKEN: token},
        )

    def listen_credentials_updater(token: dict[str, Any]) -> None:
        """Handle from async context when token is updated."""
        hass.config_entries.async_update_entry(
            entry,
            data={**entry.data, CONF_LISTEN_CREDENTIALS: token},
        )

    user_agent = get_auth_user_agent()
    client_session = async_get_clientsession(hass)
    auth = Auth(
        user_agent,
        entry.data[CONF_TOKEN],
        token_updater,
        hardware_id=entry.data[CONF_DEVICE_ID],
        http_client_session=client_session,
    )
    ring = Ring(auth)

    devices_coordinator = RingDataCoordinator(hass, entry, ring)
    listen_credentials = entry.data.get(CONF_LISTEN_CREDENTIALS)
    listen_coordinator = RingListenCoordinator(
        hass, entry, ring, listen_credentials, listen_credentials_updater
    )

    await devices_coordinator.async_config_entry_first_refresh()

    remove_legacy_groups(hass, entry.entry_id)

    selected = entry.options.get(CONF_DOMAINS, PLATFORMS)
    platforms = [platform for platform in PLATFORMS if platform in selected]
    alarms = []
    if {"alarm_control_panel", "binary_sensor", "sensor"}.intersection(platforms):
        alarms = [AlarmClient(auth, loc) for loc in alarm_locations(ring.devices_data)]

    entry.runtime_data = RingData(
        alarms=alarms,
        platforms=platforms,
        options=_reload_options(entry),
        api=ring,
        devices=ring.devices(),
        devices_coordinator=devices_coordinator,
        listen_coordinator=listen_coordinator,
    )

    migrate_devices(hass, entry)

    if platforms:
        await hass.config_entries.async_forward_entry_setups(entry, platforms)
    for client in alarms:
        entry.async_create_background_task(hass, client.run(), "Ring Alarm")
    entry.async_on_unload(entry.add_update_listener(async_reload_options))


async def async_unload_entry(hass: HomeAssistant, entry: RingConfigEntry) -> None:
    """Unload Ring entry."""
    if platforms := entry.runtime_data.platforms:
        await hass.config_entries.async_unload_platforms_or_raise(entry, platforms)


async def async_remove_config_entry_device(
    hass: HomeAssistant, entry: RingConfigEntry, device_entry: dr.AnyDeviceEntry
) -> bool:
    """Remove a config entry from a device."""
    return True


async def async_migrate_entry(hass: HomeAssistant, entry: RingConfigEntry) -> None:
    """Migrate old config entry."""
    entry_version = entry.version
    entry_minor_version = entry.minor_version
    entry_id = entry.entry_id

    new_minor_version = 2
    if entry_version == 1 and entry_minor_version == 1:
        _LOGGER.debug(
            "Migrating from version %s.%s", entry_version, entry_minor_version
        )
        # Migrate non-str unique ids
        # This step used to run unconditionally from async_setup_entry
        entity_registry = er.async_get(hass)

        @callback
        def _async_str_unique_id_migrator(
            entity_entry: er.RegistryEntry,
        ) -> dict[str, str] | None:
            # Old format for camera and light was int
            unique_id = cast(str | int, entity_entry.unique_id)
            if isinstance(unique_id, int):
                new_unique_id = str(unique_id)
                if existing_entity_id := entity_registry.async_get_entity_id(
                    entity_entry.domain, entity_entry.platform, new_unique_id
                ):
                    _LOGGER.error(
                        "Cannot migrate to unique_id '%s', already exists for '%s', "
                        "You may have to delete unavailable ring entities",
                        new_unique_id,
                        existing_entity_id,
                    )
                    return None
                _LOGGER.debug("Fixing non string unique id %s", entity_entry.unique_id)
                return {"new_unique_id": new_unique_id}
            return None

        await er.async_migrate_entries(hass, entry_id, _async_str_unique_id_migrator)

        # Migrate the hardware id
        hardware_id = str(uuid.uuid4())
        hass.config_entries.async_update_entry(
            entry,
            data={**entry.data, CONF_DEVICE_ID: hardware_id},
            minor_version=new_minor_version,
        )
        _LOGGER.debug(
            "Migration to version %s.%s complete", entry_version, new_minor_version
        )

    entry_minor_version = entry.minor_version
    new_minor_version = 3
    if entry_version == 1 and entry_minor_version == 2:
        _LOGGER.debug(
            "Migrating from version %s.%s", entry_version, entry_minor_version
        )

        @callback
        def _async_camera_unique_id_migrator(
            entity_entry: er.RegistryEntry,
        ) -> dict[str, str] | None:
            # Migrate camera unique ids to append -last
            if entity_entry.domain == CAMERA_DOMAIN and not isinstance(
                cast(str | int, entity_entry.unique_id), int
            ):
                new_unique_id = f"{entity_entry.unique_id}-last_recording"
                return {"new_unique_id": new_unique_id}
            return None

        await er.async_migrate_entries(hass, entry_id, _async_camera_unique_id_migrator)

        hass.config_entries.async_update_entry(
            entry,
            minor_version=new_minor_version,
        )
        _LOGGER.debug(
            "Migration to version %s.%s complete", entry_version, new_minor_version
        )


async def async_reload_options(hass: HomeAssistant, entry: RingConfigEntry) -> None:
    """Apply changed options by reloading the Ring entry."""
    if entry.runtime_data.options != _reload_options(entry):
        await hass.config_entries.async_reload(entry.entry_id)
