"""Push-only Ring Alarm entities shared by three HA platforms."""

from homeassistant.components.binary_sensor import BinarySensorEntity
from homeassistant.components.sensor import SensorEntity
from homeassistant.helpers.device_registry import DeviceInfo

from .const import DOMAIN
from .subentries import add_by_class


def fields(data):
    """Yield platform, key, and binary device class."""
    kind = data.get("deviceType")
    if kind == "security-panel":
        yield "panel", "mode", None
    if kind in ("hub.redsky", "hub.kili"):
        yield "sensor", "acStatus", None
        yield "sensor", "batteryBackup", None
    if kind == "security-keypad":
        yield "sensor", "batteryStatus", None
        yield "sensor", "batteryLevel", None
        yield "binary", "tamper", "tamper"
    if kind == "sensor.contact":
        yield "binary", "contact", "opening"
    if kind == "sensor.motion":
        yield "binary", "motion", "motion"
    if kind in ("sensor.water", "sensor.flood-freeze"):
        yield "binary", "water", "moisture"
    if kind in ("alarm.smoke", "listener.smoke-co", "comp.bluejay.sensor_bluejay_wsc") or "alarm.smoke" in (data.get("components") or {}):
        yield "binary", "smoke", "smoke"
    if kind == "security-panel" or "siren" in data:
        yield "binary", "siren", "sound"


def binary_value(data, key):
    """Preserve unknown readings, including omitted alarm flags."""
    if key == "tamper":
        return {"ok": False, "tamper": True}.get(data.get("tamperStatus"))
    if key == "siren":
        return {"on": True, "off": False}.get((data.get("siren") or {}).get("state"))
    if key == "smoke":
        component = (data.get("components") or {}).get("alarm.smoke") or {}
        status = (data.get("smoke") or {}).get("alarmStatus", component.get("alarmStatus"))
        if status is None and data.get("deviceType") == "alarm.smoke":
            status = data.get("alarmStatus")
        return {"active": True, "inactive": False}.get(status)
    if key == "motion" and "motionStatus" in data:
        return {"clear": False, "faulted": True}.get(data["motionStatus"])
    value = data.get("faulted")
    if key == "water":
        fallback = value if data.get("deviceType") == "sensor.water" else None
        value = (data.get("flood") or {}).get("faulted", fallback)
    return value if isinstance(value, bool) else None


class AlarmEntity:
    _attr_should_poll = False
    _attr_has_entity_name = True

    def __init__(self, client, zid, key, device_class):
        self.client = client
        self.zid = zid
        self.key = key
        self.ring_kind = self.data.get("deviceType")
        identifier = f"alarm:{client.location}:{zid}"
        self._attr_unique_id = f"{identifier}:{key}"
        self.ring_device_name = self.data.get("name") or self.data.get("deviceType") or "Ring"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, identifier)},
            name=self.ring_device_name,
            manufacturer="Ring",
            model=self.data.get("deviceType"),
        )
        self._attr_name = {
            "mode": None, "batteryLevel": "Batteriestand", "batteryStatus": "Batteriestatus",
            "batteryBackup": "Notstrom", "acStatus": "Netzversorgung",
            "motion": "Bewegung", "contact": "Kontakt", "water": "Wasser",
            "smoke": "Rauch", "siren": "Sirene", "tamper": "Sabotage",
        }.get(key, key.capitalize())
        self._attr_device_class = device_class
        if key == "batteryLevel":
            self._attr_device_class = "battery"
            self._attr_native_unit_of_measurement = "%"

    @property
    def data(self):
        return self.client.devices.get(self.zid, {})

    @property
    def available(self):
        return self.client.available(self.zid)

    async def async_added_to_hass(self):
        await super().async_added_to_hass()
        self.client.listeners.add(self.async_write_ha_state)
        self.async_on_remove(lambda: self.client.listeners.discard(self.async_write_ha_state))


class AlarmBinary(AlarmEntity, BinarySensorEntity):
    @property
    def is_on(self):
        return binary_value(self.data, self.key)


class AlarmSensor(AlarmEntity, SensorEntity):
    @property
    def native_value(self):
        value = self.data.get(self.key)
        if self.key == "batteryLevel":
            return value if type(value) in (float, int) else None
        choices = {
            "batteryStatus": ("full", "charged", "ok", "low", "none", "charging"),
            "acStatus": ("error", "ok"),
            "batteryBackup": ("charged", "charging", "inUse"),
        }
        return value if value in choices[self.key] else None


def discover(hass, entry, add, platform, entity_type):
    """Register once per platform, including devices added after reconnection."""
    seen = set()

    def update():
        new = []
        for client in entry.runtime_data.alarms:
            for zid, data in client.devices.items():
                if not client.available(zid):
                    continue
                for target, key, device_class in fields(data):
                    identity = (client.location, zid, key)
                    if platform == target and identity not in seen:
                        new.append(entity_type(client, zid, key, device_class))
                        seen.add(identity)
        if new:
            add_by_class(hass, entry, add, new)

    for client in entry.runtime_data.alarms:
        client.listeners.add(update)
        entry.async_on_unload(lambda c=client: c.listeners.discard(update))
    update()
