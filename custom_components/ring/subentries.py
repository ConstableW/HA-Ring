"""Automatic device-class subentries for Ring."""

from collections import defaultdict
from types import MappingProxyType

from homeassistant.config_entries import ConfigSubentry
from homeassistant.helpers import device_registry as dr, entity_registry as er

from .const import DOMAIN

CLASSES = {
    "camera": ("Kameras", ("doorbots", "authorized_doorbots", "stickup_cams")),
    "chime": ("Chimes", ("chimes",)),
    "intercom": ("Gegensprechanlagen", ("other",)),
    "contact": ("Kontaktsensoren", ("sensor.contact",)),
    "motion": ("Bewegungsmelder", ("sensor.motion",)),
    "water": ("Wassermelder", ("sensor.water", "sensor.flood-freeze")),
    "smoke": ("Rauchmelder", ("alarm.smoke", "listener.smoke-co",
                              "comp.bluejay.sensor_bluejay_wsc")),
    "keypad": ("Keypads", ("security-keypad",)),
    "alarm": ("Basisstation / Alarm", ("security-panel", "hub.redsky", "hub.kili")),
    "other": ("Weitere Geräte", ()),
}
BY_KIND = {kind: key for key, (_, kinds) in CLASSES.items() for kind in kinds}


def prefix_fields(entry):
    """Offer only existing classes, independent of user-edited titles."""
    ids = {sub.unique_id for sub in entry.subentries.values()}
    return [f"prefix_{key}" for key in CLASSES if f"ring_class:{key}" in ids]


def updated_options(entry, submitted):
    """HA can omit an optional text field when it is cleared."""
    options = dict(entry.options)
    options.update(submitted)
    for field in prefix_fields(entry):
        if not submitted.get(field):
            options.pop(field, None)
    return options


def class_id(hass, entry, kind):
    """Reuse the HA id even after the user renames a class."""
    key = BY_KIND.get(kind, "other")
    unique_id = f"ring_class:{key}"
    for sub in entry.subentries.values():
        if sub.unique_id == unique_id:
            return sub.subentry_id
    sub = ConfigSubentry(
        data=MappingProxyType({}), subentry_type="device_class",
        title=CLASSES[key][0], unique_id=unique_id,
    )
    hass.config_entries.async_add_subentry(entry, sub)
    return sub.subentry_id


def migrate_devices(hass, entry):
    """Move even disabled entities before HA processes the device move."""
    registry = dr.async_get(hass)
    targets = {
        device.device_id: class_id(hass, entry, device.family)
        for device in entry.runtime_data.devices.all_devices
    }
    for device in dr.async_entries_for_config_entry(registry, entry.entry_id):
        matches = set()
        for domain, identifier in device.identifiers:
            if domain != DOMAIN:
                continue
            if identifier in targets:
                matches.add(targets[identifier])
            elif identifier.startswith("alarm:") and device.model in BY_KIND:
                matches.add(class_id(hass, entry, device.model))
        for connection, address in device.connections:
            if connection == dr.CONNECTION_NETWORK_MAC and address in targets:
                matches.add(targets[address])
        if len(matches) != 1:
            continue
        _move(hass, entry, device, matches.pop())


def _move(hass, entry, device, target):
    """The device event removes any entities still assigned to the old subentry."""
    registry = dr.async_get(hass)
    # Core forbids moving a parent independently of its ChildDeviceEntry records.
    if dr.async_entries_for_parent_device(registry, device.id):
        return
    entities = er.async_get(hass)
    for entity in er.async_entries_for_device(
        entities, device.id, include_disabled_entities=True
    ):
        if entity.config_entry_id == entry.entry_id and entity.config_subentry_id != target:
            entities.async_update_entity(entity.entity_id, config_subentry_id=target)
    if device.config_subentry_id != target:
        registry.async_update_device(device.id, new_config_subentry_id=target)


def add_by_class(hass, entry, add, entities):
    """Submit one batch per physical device class, including camera events."""
    registry = dr.async_get(hass)
    devices = dr.async_entries_for_config_entry(registry, entry.entry_id)
    by_identifier = {key: device for device in devices for key in device.identifiers}
    by_connection = {key: device for device in devices for key in device.connections}
    moved = set()
    batches = defaultdict(list)
    for entity in entities:
        info = entity._attr_device_info
        key = BY_KIND.get(entity.ring_kind, "other")
        # Always start with the Ring name, never a registry or user override.
        info["name"] = entry.options.get(f"prefix_{key}", "") + entity.ring_device_name
        device = next(
            (by_identifier[key] for key in info["identifiers"] if key in by_identifier),
            None,
        )
        if device is None:
            device = next(
                (by_connection[key] for key in info.get("connections", ()) if key in by_connection),
                None,
            )
        if device and dr.async_entries_for_parent_device(registry, device.id):
            # Registration under a new ID would also attempt an implicit move.
            target = device.config_subentry_id
        else:
            target = class_id(hass, entry, entity.ring_kind)
            if device and device.id not in moved and device.config_subentry_id != target:
                # A late alarm snapshot may supply a missing or corrected model.
                _move(hass, entry, device, target)
                moved.add(device.id)
        batches[target].append(entity)
    for subentry_id, batch in batches.items():
        add(batch, config_subentry_id=subentry_id)
