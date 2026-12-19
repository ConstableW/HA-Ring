"""Deterministic contracts using real fork modules and small HA/Ring boundary fakes.

These are isolated behavior tests, not a Home Assistant runtime/import test.
No network, sleeps, account data or installed dependencies are needed.
"""

import asyncio
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
import importlib
import os
from pathlib import Path
import sys
from types import ModuleType, SimpleNamespace
from typing import Any, Callable, Generic, TypeVar
import unittest
from unittest.mock import Mock, patch

COMPONENT = Path(
    os.environ.get(
        "RING_COMPONENT_DIR",
        Path(__file__).resolve().parents[1] / "custom_components/ring",
    )
)
T = TypeVar("T")


class Platform(StrEnum):
    ALARM_CONTROL_PANEL = "alarm_control_panel"
    BINARY_SENSOR = "binary_sensor"
    BUTTON = "button"
    CAMERA = "camera"
    EVENT = "event"
    LIGHT = "light"
    NUMBER = "number"
    SENSOR = "sensor"
    SIREN = "siren"
    SWITCH = "switch"


@dataclass(frozen=True, kw_only=True)
class Description:
    key: str
    translation_key: str | None = None
    device_class: str | None = None


@dataclass(frozen=True, kw_only=True)
class EventDescription(Description):
    event_types: list[str]


class Entity:
    """Only the HA entity boundary used by the restored code."""

    @property
    def extra_state_attributes(self):
        return dict(self._attr_extra_state_attributes)

    @property
    def is_on(self):
        return self._attr_is_on

    def async_write_ha_state(self):
        self.writes = getattr(self, "writes", 0) + 1


class BaseCoordinatorEntity(Entity, Generic[T]):
    def __init__(self, coordinator, context=None):
        self.coordinator = coordinator
        self.coordinator_context = context
        self.hass = coordinator.hass

    def _handle_coordinator_update(self):
        self.async_write_ha_state()


class CoordinatorEntity(BaseCoordinatorEntity[T]):
    pass


class EventEntity(Entity):
    def _trigger_event(self, event):
        self.events = [*getattr(self, "events", []), event]


class RingCapability(StrEnum):
    DING = "ding"
    MOTION_DETECTION = "motion_detection"
    OPEN = "open"


@dataclass
class Alert:
    doorbot_id: int = 101
    kind: str = "ding"
    now: float = 1_000
    expires_in: float = 180
    state: str | None = "ringing"
    is_update: bool = False


class Device:
    family = "doorbots"

    def __init__(self, device_id=101, api_id=None, capabilities=None):
        self.id = device_id
        self.device_api_id = device_id if api_id is None else api_id
        self.device_id = "00:00:00:00:00:00"
        self.name = "Test device"
        self.model = "Test doorbell"
        self.capabilities = (
            set(RingCapability) if capabilities is None else capabilities
        )

    def has_capability(self, capability):
        return capability in self.capabilities


class Listener:
    def __init__(self, *args):
        self.started = False

    async def start(self, **kwargs):
        self.started = True

    async def stop(self):
        self.started = False

    def add_notification_callback(self, callback):
        self.notification = callback
        return 1


@dataclass
class Timer:
    when: float
    callback: Callable
    cancelled: bool = False
    fired: bool = False

    def cancel(self):
        self.cancelled = True


class Clock:
    def __init__(self):
        self.now = 10_000.0
        self.timers = []

    def time(self):
        return self.now

    def schedule(self, hass, callback, when):
        timer = Timer(when, callback)
        self.timers.append(timer)
        return timer.cancel

    def advance(self, seconds):
        self.now += seconds
        for timer in sorted(self.timers, key=lambda timer: timer.when):
            if timer.when <= self.now and not timer.cancelled and not timer.fired:
                timer.fired = True
                timer.callback(None)


def fake_subentries(hass, entry):
    entry.subentries = {}

    def add(owner, sub):
        assert owner is entry
        assert sub.unique_id not in {s.unique_id for s in entry.subentries.values()}
        entry.subentries[sub.subentry_id] = sub
        return True

    hass.config_entries.async_add_subentry = Mock(side_effect=add)


def collect(target):
    def add(batch, *, config_subentry_id):
        assert config_subentry_id
        for entity in batch:
            entity.test_subentry = config_subentry_id
        target.extend(batch)
    return add


def boundary_modules():
    """Stub external boundaries; load actual const/coordinator/entity/event/binary code."""
    modules = {}

    def module(name, **attributes):
        result = ModuleType(name)
        result.__dict__.update(attributes)
        result.__path__ = []
        modules[name] = result
        return result

    for name in ("homeassistant", "homeassistant.components", "homeassistant.helpers"):
        module(name)
    module("homeassistant.components.sensor", SensorEntity=Entity)
    module("homeassistant.const", Platform=Platform)
    module(
        "homeassistant.core",
        CALLBACK_TYPE=Callable,
        HomeAssistant=Any,
        callback=lambda fn: fn,
    )
    module("homeassistant.config_entries", ConfigEntry=BaseCoordinatorEntity,
           ConfigSubentry=lambda **kw: SimpleNamespace(subentry_id=str(id(kw["data"])), **kw))
    module(
        "homeassistant.exceptions",
        ConfigEntryAuthFailed=RuntimeError,
        HomeAssistantError=RuntimeError,
    )
    module(
        "homeassistant.helpers.device_registry",
        CONNECTION_NETWORK_MAC="mac",
        DeviceInfo=dict,
        async_entries_for_config_entry=lambda reg, entry: [],
        DeviceEntryType=SimpleNamespace(SERVICE="service"),
        async_get=lambda hass: hass.devices,
    )
    module(
        "homeassistant.helpers.entity_platform", AddConfigEntryEntitiesCallback=Callable
    )
    module(
        "homeassistant.helpers.entity_registry",
        EntityRegistry=Any,
        async_get=lambda hass: hass.registry,
    )
    module("homeassistant.helpers.event", async_call_at=None)
    module(
        "homeassistant.helpers.update_coordinator",
        BaseDataUpdateCoordinatorProtocol=object,
        BaseCoordinatorEntity=BaseCoordinatorEntity,
        CoordinatorEntity=CoordinatorEntity,
        DataUpdateCoordinator=BaseCoordinatorEntity,
        UpdateFailed=RuntimeError,
    )
    module(
        "homeassistant.components.binary_sensor",
        BinarySensorDeviceClass=SimpleNamespace(OCCUPANCY="occupancy", MOTION="motion"),
        BinarySensorEntity=Entity,
        BinarySensorEntityDescription=Description,
    )
    module(
        "homeassistant.components.event",
        DoorbellEventType=SimpleNamespace(RING="ring"),
        EventDeviceClass=SimpleNamespace(
            DOORBELL="doorbell", MOTION="motion", BUTTON="button"
        ),
        EventEntity=EventEntity,
        EventEntityDescription=EventDescription,
    )
    module(
        "ring_doorbell",
        RingCapability=RingCapability,
        RingEvent=Alert,
        Ring=Any,
        RingDevices=Any,
        RingGeneric=Device,
        AuthenticationError=RuntimeError,
        RingError=RuntimeError,
        RingTimeout=RuntimeError,
    )
    module(
        "ring_doorbell.const",
        KIND_DING="ding",
        KIND_MOTION="motion",
        KIND_INTERCOM_UNLOCK="intercom_unlock",
    )
    module("ring_doorbell.listen", RingEventListener=Listener)
    package = module("_ring_under_test")
    package.__path__ = [str(COMPONENT)]
    return modules


class BinarySensorContracts(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        cls.modules_patch = patch.dict(sys.modules, boundary_modules())
        cls.modules_patch.start()
        cls.addClassCleanup(cls.modules_patch.stop)
        cls.binary = importlib.import_module("_ring_under_test.binary_sensor")
        cls.event = importlib.import_module("_ring_under_test.event")
        cls.coordinator_module = importlib.import_module("_ring_under_test.coordinator")

    async def asyncSetUp(self):
        self.clock = Clock()
        self.binary.async_call_at = self.clock.schedule
        self.hass = SimpleNamespace(loop=self.clock, devices=Mock(), config_entries=Mock())
        self.alerts = []
        self.api = Mock()
        self.api.active_alerts.side_effect = lambda: self.alerts
        self.tasks = []

        def create_task(hass, coroutine, name, **kwargs):
            task = asyncio.create_task(coroutine, name=name)
            self.tasks.append(task)
            return task

        self.entry = SimpleNamespace(
            entry_id="test", options={}, async_on_unload=Mock(), async_create_task=create_task
        )
        fake_subentries(self.hass, self.entry)
        self.coordinator = self.coordinator_module.RingListenCoordinator(
            self.hass, self.entry, self.api, None, Mock()
        )

    async def asyncTearDown(self):
        if self.tasks:
            await asyncio.gather(*self.tasks)

    def sensor(self, kind="ding", device=None, duration=None):
        if duration is not None:
            self.entry.options["binary_sensor_reset_seconds"] = duration
        description = next(d for d in self.binary.BINARY_SENSOR_TYPES if d.key == kind)
        return self.binary.RingBinarySensor(
            device or Device(), self.coordinator, description
        )

    def event_entity(self):
        description = next(d for d in self.event.EVENT_DESCRIPTIONS if d.key == "ding")
        return self.event.RingEvent(Device(), self.coordinator, description)

    async def connect(self, entity):
        remove = self.coordinator.async_add_listener(
            entity._handle_coordinator_update, context=entity.coordinator_context
        )
        await asyncio.gather(*self.tasks)
        return remove

    def push(self, alert):
        self.alerts = [alert]
        self.coordinator.event_listener.notification(alert)

    async def test_push_routes_by_device_and_kind_and_keeps_events(self):
        ding, motion, other = (
            self.sensor(),
            self.sensor("motion"),
            self.sensor(device=Device(202)),
        )
        event = self.event_entity()
        for entity in (ding, motion, other, event):
            await self.connect(entity)
        self.assertFalse(ding.is_on)
        self.assertEqual(ding._attr_unique_id, "101-ding")
        self.push(Alert())
        self.assertTrue(ding.is_on)
        self.assertFalse(motion.is_on)
        self.assertFalse(other.is_on)
        self.assertEqual(event.events, ["ring"])
        self.assertEqual(len(self.clock.timers), 1)

    async def test_expiry_starts_at_processing_time_and_uses_supplied_duration(self):
        sensor = self.sensor(duration=30)
        await self.connect(sensor)
        self.push(Alert(now=1, expires_in=7.25))
        self.assertEqual(self.clock.timers[-1].when, 10_030)
        self.clock.advance(29.99)
        self.assertTrue(sensor.is_on)
        writes = sensor.writes
        self.clock.advance(0.01)
        self.assertFalse(sensor.is_on)
        self.assertIsNone(sensor._active_alert)
        self.assertIsNone(sensor._cancel_callback)
        self.assertEqual(sensor.writes, writes + 1)

    async def test_repeated_hit_cancels_old_timer_and_replaces_deadline(self):
        sensor = self.sensor()
        await self.connect(sensor)
        self.push(Alert(expires_in=180))
        original = self.clock.timers[-1]
        self.clock.advance(60)
        self.push(Alert(now=1060, expires_in=180))
        self.assertTrue(original.cancelled)
        self.assertEqual(self.clock.timers[-1].when, 10_240)
        self.clock.advance(120)
        self.assertTrue(sensor.is_on)
        self.clock.advance(60)
        self.assertFalse(sensor.is_on)

    async def test_same_alert_does_not_extend_timer_or_duplicate_event(self):
        sensor, event = self.sensor(duration=30), self.event_entity()
        await self.connect(sensor)
        await self.connect(event)
        self.push(Alert(expires_in=10))
        self.clock.advance(5)
        self.push(Alert(expires_in=20, is_update=True))
        self.clock.advance(5)
        self.assertTrue(sensor.is_on)
        self.assertEqual(event.events, ["ring"])
        self.clock.advance(20)
        self.assertFalse(sensor.is_on)

    async def test_missing_index_entry_does_not_turn_off_before_callback(self):
        sensor = self.sensor()
        await self.connect(sensor)
        self.push(Alert(expires_in=12))
        self.alerts = []
        self.coordinator.event_listener.notification(Alert())
        self.assertTrue(sensor.is_on)
        self.assertEqual(len(self.clock.timers), 1)
        self.clock.advance(180)
        self.assertFalse(sensor.is_on)

    async def test_other_kind_does_not_reset_matching_sensor_timer(self):
        sensor = self.sensor()
        await self.connect(sensor)
        self.push(Alert(expires_in=10))
        self.clock.advance(5)
        self.push(Alert(kind="motion", expires_in=999))
        self.assertEqual(len(self.clock.timers), 1)
        self.clock.advance(175)
        self.assertFalse(sensor.is_on)

    async def test_configured_reset_ignores_invalid_alert_expiry(self):
        sensor = self.sensor()
        await self.connect(sensor)
        for duration in (0, -2):
            with self.subTest(duration=duration):
                self.push(Alert(now=1000+duration, expires_in=duration))
                self.assertEqual(self.clock.timers[-1].when, self.clock.now + 180)
                self.assertTrue(sensor.is_on)
                self.clock.advance(180)
                self.assertFalse(sensor.is_on)

    async def test_alert_lookup_uses_api_id_while_unique_id_uses_device_id(self):
        sensor = self.sensor(device=Device(101, api_id=303))
        alert = Alert(doorbot_id=303)
        self.alerts = [alert]
        self.coordinator.index_alerts()
        self.assertEqual(sensor._attr_unique_id, "101-ding")
        self.assertIs(sensor._get_coordinator_alert(), alert)
        sensor._handle_coordinator_update()
        self.assertTrue(sensor.is_on)

    async def test_availability_and_passive_update(self):
        sensor = self.sensor()
        self.assertFalse(sensor.available)
        remove = await self.connect(sensor)
        self.assertTrue(sensor.available)
        self.api.reset_mock()
        await sensor.async_update()
        self.assertEqual(self.api.mock_calls, [])
        remove()
        await asyncio.gather(*self.tasks)
        self.assertFalse(sensor.available)

    async def test_per_device_override_is_read_on_next_alert(self):
        sensor = self.sensor()
        await self.connect(sensor)
        self.entry.options["device_reset_seconds"] = {"101": 45}
        self.push(Alert())
        self.assertEqual(self.clock.timers[-1].when, 10_045)

    async def test_historical_attributes(self):
        sensor = self.sensor()
        await self.connect(sensor)
        self.assertEqual(sensor.extra_state_attributes, {})
        self.push(Alert(now=1_000, expires_in=5, state="ringing"))
        self.assertEqual(
            sensor.extra_state_attributes,
            {
                "state": "ringing",
                "expires_at": datetime.fromtimestamp(1_005).isoformat(),
            },
        )
        self.clock.advance(180)
        self.assertEqual(sensor.extra_state_attributes, {})

    async def test_setup_creates_all_capable_entities(self):
        registry = Mock()
        entries = {
            "101-ding": SimpleNamespace(
                entity_id="binary_sensor.existing_ding", disabled=False
            ),
            "101-motion": SimpleNamespace(
                entity_id="binary_sensor.disabled_motion", disabled=True
            ),
            "202-ding": SimpleNamespace(
                entity_id="binary_sensor.unsupported_ding", disabled=False
            ),
        }
        registry.async_get_entity_id.side_effect = lambda platform, domain, uid: (
            entries[uid].entity_id
            if platform == "binary_sensor" and domain == "ring" and uid in entries
            else None
        )
        registry.async_get.side_effect = lambda eid: next(
            e for e in entries.values() if e.entity_id == eid
        )
        self.hass.registry = registry
        self.entry.runtime_data = SimpleNamespace(
            alarms=[], listen_coordinator=self.coordinator,
            devices=SimpleNamespace(
                all_devices=[
                    Device(),
                    Device(202, capabilities={RingCapability.MOTION_DETECTION}),
                ]
            ),
        )
        added = []
        await self.binary.async_setup_entry(self.hass, self.entry, collect(added))
        self.assertCountEqual([entity._attr_unique_id for entity in added],
                              ["101-ding", "101-motion", "202-motion"])
        registry.async_remove.assert_not_called()
        registry.async_update_entity.assert_not_called()

    async def test_real_reset_number_uses_same_camera_subentry(self):
        @dataclass(frozen=True, kw_only=True)
        class NumberDescription(Description):
            mode: str
            native_min_value: int
            native_max_value: int
            native_step: int

        lib = sys.modules["ring_doorbell"]
        lib.RingOther = lib.RingChime = lib.RingDoorBell = type("Other", (), {})
        lib.const = Mock()
        sys.modules["homeassistant.const"].EntityCategory = SimpleNamespace(CONFIG="config")
        sys.modules["homeassistant.helpers.typing"] = SimpleNamespace(StateType=Any)
        sys.modules["homeassistant.components.number"] = SimpleNamespace(
            NumberEntity=Entity, NumberEntityDescription=NumberDescription,
            NumberMode=SimpleNamespace(SLIDER="slider"),
        )
        numbers = importlib.import_module("_ring_under_test.number")
        self.entry.options = {"device_reset_seconds": {"101": 65}}
        self.entry.runtime_data = SimpleNamespace(
            alarms=[], devices_coordinator=self.coordinator, listen_coordinator=self.coordinator,
            devices=SimpleNamespace(all_devices=[Device()]),
        )
        added = []
        await numbers.async_setup_entry(self.hass, self.entry, collect(added))
        await self.binary.async_setup_entry(self.hass, self.entry, collect(added))
        self.assertIsInstance(added[0], numbers.RingResetNumber)
        self.assertEqual(added[0]._attr_unique_id, "101-binary_sensor_reset_seconds")
        sensor = self.sensor()
        await self.connect(sensor)
        for index, (options, expected) in enumerate([
            (self.entry.options, 65),
            ({"binary_sensor_reset_seconds": 55}, 55),
            ({"binary_sensor_reset_seconds": 90, "device_reset_seconds": {"101": 30}}, 30),
            ({"device_reset_seconds": {"102": 45}}, 180),
        ]):
            self.entry.options = options
            self.assertEqual(added[0].native_value, expected)
            self.push(Alert(now=1000 + index))
            self.assertEqual(self.clock.timers[-1].when, self.clock.now + expected)
        self.assertEqual(len({e.test_subentry for e in added}), 1)

    def test_prefix_roundtrip_preserves_identity_and_unrelated_options(self):
        classes = importlib.import_module("_ring_under_test.subentries")
        entity = self.sensor()
        entity.entity_id = "binary_sensor.custom"
        self.entry.options = {"domains": ["binary_sensor"], "device_reset_seconds": {"101": 45}}
        saved = self.entry.options.copy()
        for submitted, prefix in [({}, ""), ({"prefix_camera": " Tür - "}, " Tür - "),
                                  ({"prefix_camera": "cam_"}, "cam_"),
                                  ({"prefix_camera": ""}, ""), ({"prefix_camera": "x"}, "x"),
                                  ({}, "")]:
            self.entry.options = classes.updated_options(self.entry, submitted)
            for _ in range(2):
                classes.add_by_class(self.hass, self.entry, collect([]), [entity])
                self.assertEqual(entity._attr_device_info["name"], prefix + "Test device")
                self.assertEqual(entity.entity_id, "binary_sensor.custom")
                self.assertEqual(entity._attr_unique_id, "101-ding")
                self.assertEqual(classes.prefix_fields(self.entry), ["prefix_camera"])
        self.assertEqual(self.entry.options, saved)

    async def test_empty_registry_creates_events_and_binary_sensors(
        self,
    ):
        self.hass.registry = Mock()
        self.hass.registry.async_get_entity_id.return_value = None
        self.entry.runtime_data = SimpleNamespace(
            alarms=[], listen_coordinator=self.coordinator,
            devices=SimpleNamespace(all_devices=[Device()]),
        )
        binary, events = [], []
        await self.binary.async_setup_entry(self.hass, self.entry, collect(binary))
        await self.event.async_setup_entry(self.hass, self.entry, collect(events))
        self.assertEqual(len(binary), 2)
        self.assertEqual(len(events), 3)
        self.assertEqual(len(self.entry.subentries), 1)
        sub = next(iter(self.entry.subentries.values()))
        self.assertEqual(sub.unique_id, "ring_class:camera")
        self.assertEqual({e.test_subentry for e in binary + events}, {sub.subentry_id})


if __name__ == "__main__":
    unittest.main()
