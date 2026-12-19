"""Remove only the virtual class parents created by earlier Ring setups."""

from homeassistant.helpers import device_registry as dr, entity_registry as er

from .const import DOMAIN

LEGACY_NAMES = (
    "Chimes", "Kameras", "Gegensprechanlagen", "Kontaktsensoren",
    "Bewegungsmelder", "Wassermelder", "Rauchmelder", "Keypads",
    "Alarmzentralen", "Basisstationen", "Weitere Geräte",
)


def remove_legacy_groups(hass, entry_id: str) -> None:
    """Detach via links before removal. Never cascade into HA child devices."""
    registry = dr.async_get(hass)
    identifiers = {(DOMAIN, f"group:{entry_id}:{name}") for name in LEGACY_NAMES}
    for group in dr.async_entries_for_config_entry(registry, entry_id):
        if (
            len(group.identifiers) != 1
            or not group.identifiers <= identifiers
            or group.connections
            or group.composite_device_id
            or group.via_device_id
            or group.manufacturer != "Ring"
            or group.model != "Gerätegruppe"
            or dr.async_entries_for_parent_device(registry, group.id)
            or er.async_entries_for_device(
                er.async_get(hass), group.id, include_disabled_entities=True
            )
        ):
            continue

        linked = [device for device in registry.devices if device.via_device_id == group.id]
        if any(device.config_entry_id != entry_id for device in linked):
            continue
        for device in linked:
            registry.async_update_device(device.id, via_device_id=None)
        if not any(device.via_device_id == group.id for device in registry.devices):
            registry.async_remove_device(group.id)
