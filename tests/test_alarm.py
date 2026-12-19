"""Run the actual alarm modules against synthetic frames and HA boundaries."""

import asyncio
from dataclasses import dataclass, field, replace
import importlib
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, MagicMock, Mock, patch

from test_binary_sensor import boundary_modules, Entity, fake_subentries, collect


@dataclass(frozen=True, slots=True)
class BaseDeviceEntry:
    id: str
    config_entry_id: str
    config_subentry_id: str | None = None
    identifiers: set = field(default_factory=set)


@dataclass(frozen=True, slots=True)
class DeviceEntry(BaseDeviceEntry):
    via_device_id: str | None = None
    manufacturer: str = "Ring"
    model: str | None = "Gerätegruppe"
    composite_device_id: str | None = None
    connections: set = field(default_factory=set)


@dataclass(frozen=True, slots=True, kw_only=True)
class ChildDeviceEntry(BaseDeviceEntry):
    parent_device_id: str


class DeviceView:
    """HA 2026.12.2 iterates main entries directly, with children indexed separately."""

    def __init__(self, devices):
        self._devices = devices

    def __iter__(self):
        return iter(self._devices.values())


def record(zid="p", **data):
    return {"general": {"v2": {"zid": zid}}, "device": {"v1": data}}


def update(*body, src="hub", datatype="DeviceInfoDocType", name=None):
    return {"channel": "DataUpdate", "msg": {
        "msg": name, "src": src, "datatype": datatype, "body": list(body)
    }}


def snapshot(*body):
    return {"channel": "message", "msg": {
        "msg": "DeviceInfoDocGetList", "src": "hub", "body": list(body)
    }}


class AlarmTests(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        modules = boundary_modules()
        modules["homeassistant.components.alarm_control_panel"] = SimpleNamespace(
            AlarmControlPanelEntity=Entity,
            AlarmControlPanelEntityFeature=SimpleNamespace(ARM_HOME=1, ARM_AWAY=2),
            AlarmControlPanelState=SimpleNamespace(
                DISARMED="off", ARMED_HOME="home", ARMED_AWAY="away"
            ),
        )
        dr = modules["homeassistant.helpers.device_registry"]
        dr.async_entries_for_config_entry = lambda reg, entry: [
            d for d in reg.devices if d.config_entry_id == entry
        ]
        dr.async_entries_for_parent_device = lambda reg, key: reg.children.get(key, [])
        er = modules["homeassistant.helpers.entity_registry"]
        er.async_entries_for_device = lambda reg, key, include_disabled_entities: (
            reg.get(key, []) if include_disabled_entities else []
        )
        context = patch.dict(sys.modules, modules)
        context.start()
        cls.addClassCleanup(context.stop)
        cls.api = importlib.import_module("_ring_under_test.alarm_client")
        cls.entities = importlib.import_module("_ring_under_test.alarm_entities")
        cls.panel = importlib.import_module("_ring_under_test.alarm_control_panel")

    async def asyncSetUp(self):
        self.socket = MagicMock()
        self.socket.send_json = AsyncMock()
        self.auth = MagicMock()
        self.client = self.api.AlarmClient(self.auth, "place")
        self.client._assets = {"hub"}
        self.client._socket = self.socket
        self.listing = snapshot(record(deviceType="security-panel", mode="none"))
        await self.client._receive(self.listing)
        self.entry = Mock(entry_id="entry", options={})
        self.hass = Mock()
        self.hass.devices.devices = DeviceView({})
        fake_subentries(self.hass, self.entry)
        self.entry.runtime_data.alarms = [self.client]

    def registry_fixture(self):
        hass = self.hass
        reg = hass.devices
        reg.children = {}
        hass.registry = {}

        def device(key, identifier, via=None, owner="entry"):
            return DeviceEntry(
                id=key, identifiers={("ring", identifier)}, config_entry_id=owner,
                via_device_id=via,
            )

        devices = {
            "group": device("group", "group:entry:Basisstationen"),
            "hub": device("hub", "alarm:place:hub", "group"),
            "sensor": device("sensor", "alarm:place:sensor", "hub"),
            "other": device("other", "group:other:Kameras", owner="other"),
            "foreign": device("foreign", "cam", "other", "other"),
            "unknown": device("unknown", "group:entry:Kameras-extra"),
        }
        devices["sensor"] = replace(devices["sensor"], model="sensor.contact")
        devices["hub"] = replace(devices["hub"], model="hub.redsky")
        devices["camera"] = device("camera", "cam")
        reg.devices = DeviceView(devices)

        def remove(key):
            self.assertFalse(any(d.via_device_id == key for d in reg.devices))
            reg.children.pop(key, None)  # HA cascades removal.
            devices.pop(key)

        reg.async_remove_device.side_effect = remove

        def update_device(key, **kwargs):
            if "via_device_id" in kwargs:
                devices[key] = replace(devices[key], via_device_id=kwargs["via_device_id"])
                return
            old = devices[key].config_subentry_id
            if reg.children.get(key):
                raise ValueError("HA cannot move a parent with child devices")
            devices[key] = replace(devices[key], config_subentry_id=kwargs["new_config_subentry_id"])
            for entity in hass.registry.get(key, []):
                if entity.config_entry_id == "entry":
                    self.assertNotEqual(entity.config_subentry_id, old, "HA would delete entity")

        reg.async_update_device.side_effect = update_device
        return hass, devices

    def test_skip_ambiguous_or_occupied_groups(self):
        groups = importlib.import_module("_ring_under_test.groups")
        for reason in ("entity", "child", "foreign", "identifiers", "owner", "composite"):
            with self.subTest(reason=reason):
                hass, devices = self.registry_fixture()
                group = devices["group"]
                if reason == "entity":
                    hass.registry[group.id] = ["disabled"]
                elif reason == "child":
                    hass.devices.children[group.id] = [
                        ChildDeviceEntry("physical", "entry", parent_device_id=group.id)
                    ]
                elif reason == "foreign":
                    devices["foreign"] = replace(devices["foreign"], via_device_id=group.id)
                elif reason == "identifiers":
                    group.identifiers.add(("ring", "real"))
                elif reason == "owner":
                    devices[group.id] = replace(group, config_entry_id="other")
                else:
                    devices[group.id] = replace(group, composite_device_id="merged")
                groups.remove_legacy_groups(hass, "entry")
                hass.devices.async_remove_device.assert_not_called()
                hass.devices.async_update_device.assert_not_called()

    def test_parent_with_children_keeps_assignment_during_setup_and_discovery(self):
        classes = importlib.import_module("_ring_under_test.subentries")
        groups = importlib.import_module("_ring_under_test.groups")
        for old in (None, "existing"):
            with self.subTest(old=old):
                hass, devices = self.registry_fixture()
                devices["hub"] = replace(devices["hub"], config_subentry_id=old)
                child = ChildDeviceEntry("real", "entry", old, parent_device_id="hub")
                hass.devices.children["hub"] = [child]
                hass.registry = Mock()
                hass.registry.get.side_effect = {
                    "hub": [SimpleNamespace(entity_id="sensor.hub", config_entry_id="entry",
                                            config_subentry_id=old)]
                }.get
                self.entry.runtime_data.devices.all_devices = []
                groups.remove_legacy_groups(hass, "entry")
                classes.migrate_devices(hass, self.entry)
                add = Mock()
                hub = SimpleNamespace(
                    ring_kind="hub.redsky", ring_device_name="Hub",
                    _attr_device_info={"identifiers": devices["hub"].identifiers},
                )
                classes.add_by_class(hass, self.entry, add, [hub])
                add.assert_called_once_with([hub], config_subentry_id=old)
                hass.registry.async_update_entity.assert_not_called()
                self.assertEqual(hass.devices.children["hub"], [child])
                self.assertNotIn("group", devices)
                self.assertIsNone(devices["hub"].via_device_id)
                self.assertEqual(devices["hub"].config_subentry_id, old)
                self.assertEqual(devices["sensor"].via_device_id, "hub")

    async def test_selected_domains_and_unload(self):
        modules = sys.modules
        const = modules["homeassistant.const"]
        const.APPLICATION_NAME = "HA"
        const.CONF_DEVICE_ID = "device_id"
        const.CONF_TOKEN = "token"
        modules["homeassistant.components.camera"] = SimpleNamespace(DOMAIN="camera")
        modules["homeassistant.helpers.aiohttp_client"] = SimpleNamespace(
            async_get_clientsession=Mock()
        )
        lib = modules["ring_doorbell"]
        lib.Auth = Mock()
        lib.Ring = Mock()
        lib.Ring.return_value.devices.return_value.all_devices = [
            SimpleNamespace(device_id="cam", family="stickup_cams"),
            SimpleNamespace(device_id="bell", family="chimes"),
        ]
        lib.Ring.return_value.active_alerts.return_value = []
        lib.Ring.return_value.devices_data = {"base_stations": {1: {"location_id": "a"}}}
        integration = importlib.import_module("_ring_under_test.__init__")
        hass, devices = self.registry_fixture()
        class Registry(dict):
            def async_update_entity(self, entity_id, *, config_subentry_id):
                entity = next(e for e in self["camera"] if e.entity_id == entity_id)
                entity.config_subentry_id = config_subentry_id

        ids = [("number.custom", "1-binary_sensor_reset_seconds"),
               ("camera.custom", "1-last_recording")]
        hass.registry = Registry(camera=[
            SimpleNamespace(entity_id=eid, unique_id=uid, config_entry_id="entry",
                            config_subentry_id=None) for eid, uid in ids
        ])
        hass.config_entries.async_forward_entry_setups = AsyncMock()
        hass.config_entries.async_unload_platforms_or_raise = AsyncMock()
        entry = self.entry
        entry.data = {"device_id": "fake", "token": {}}
        entry.options = {"domains": ["camera"]}
        with patch.object(integration, "RingDataCoordinator") as coordinator:
            coordinator.return_value.async_config_entry_first_refresh = AsyncMock()
            await integration.async_setup_entry(hass, entry)
            first = dict(entry.subentries)
            self.assertEqual({s.unique_id for s in first.values()}, {
                "ring_class:alarm", "ring_class:contact", "ring_class:camera", "ring_class:chime"
            })
            camera_id = devices["camera"].config_subentry_id
            self.assertEqual(first[camera_id].unique_id, "ring_class:camera")
            self.assertIsNone(devices["foreign"].config_subentry_id)
            self.assertNotIn("group", devices)
            self.assertIsNone(devices["hub"].via_device_id)
            self.assertEqual(devices["sensor"].via_device_id, "hub")
            self.assertEqual(devices["foreign"].via_device_id, "other")
            entry.async_create_background_task.assert_not_called()
            self.assertEqual(entry.runtime_data.platforms, ["camera"])
            hass.config_entries.async_reload = AsyncMock()
            entry.options["device_reset_seconds"] = {"1": 60}
            await integration.async_reload_options(hass, entry)
            hass.config_entries.async_reload.assert_not_awaited()
            entry.options["prefix_camera"] = "cam_"
            await integration.async_reload_options(hass, entry)
            hass.config_entries.async_reload.assert_awaited_once_with(entry.entry_id)
            entry.options["domains"] = ["sensor"]
            await integration.async_unload_entry(hass, entry)
            hass.config_entries.async_unload_platforms_or_raise.assert_awaited_once_with(
                entry, ["camera"]
            )
            entry.async_create_background_task.side_effect = lambda h, coro, n: coro.close()
            await integration.async_setup_entry(hass, entry)
            await integration.async_reload_options(hass, entry)
            hass.config_entries.async_reload.assert_awaited_once()
            self.assertEqual(entry.runtime_data.platforms, ["sensor"])
            self.assertEqual(len(entry.runtime_data.alarms), 1)
            entry.async_create_background_task.assert_called_once()
            hass.devices.async_remove_device.assert_called_once_with("group")
            self.assertEqual(first, entry.subentries)
            self.assertEqual(hass.devices.async_update_device.call_count, 4)
            self.assertEqual([(e.entity_id, e.unique_id) for e in hass.registry["camera"]], ids)
            self.assertEqual({e.config_subentry_id for e in hass.registry["camera"]}, {camera_id})
            hass.devices.async_get_or_create.assert_not_called()

    async def test_ticket_reconnect_and_cancellation(self):
        self.assertEqual(self.api.alarm_locations({
            "base_stations": {1: {"location_id": "a"}, 2: {"location_id": "a"}},
            "doorbots": {3: {"location_id": "b"}},
        }), ["a"])
        self.auth.async_query = AsyncMock(return_value=Mock())
        self.auth.async_query.return_value.json.side_effect = [
            {"assets": [{"kind": "base_station_v1", "uuid": "hub"}],
             "host": "example.invalid", "ticket": ticket}
            for ticket in ("one+", "two")
        ]
        ws = self.auth.session.ws_connect
        ws.return_value.__aenter__.return_value = self.socket
        self.socket.__aiter__.return_value = [
            Mock(json=lambda: self.listing),
            Mock(json=lambda: update(datatype="HubDisconnectionEventType")),
        ]
        with patch.object(asyncio, "sleep", side_effect=[None, asyncio.CancelledError]):
            with self.assertRaises(asyncio.CancelledError):
                await self.client.run()
        self.assertEqual(self.auth.async_query.await_count, 2)
        self.assertEqual(self.auth.async_query.await_args.kwargs["extra_params"],
                         {"locationID": "place", "requestedTransport": "ws",
                          "enableExtendedEmergencyCellUsage": "true"})
        self.assertIn("authcode=one%2B&ack=false", ws.call_args_list[0].args[0])
        self.assertIn("authcode=two&ack=false", ws.call_args.args[0])
        self.assertEqual([c.args[0]["msg"]["msg"] for c in self.socket.send_json.await_args_list],
                         ["DeviceInfoDocGetList"] * 2)
        self.assertFalse(self.client.available("p"))

    async def test_modes_require_matching_update(self):
        added = []
        await self.panel.async_setup_entry(self.hass, self.entry, collect(added))
        panel, = added
        self.assertEqual(panel.alarm_state, "off")
        for method, mode, state in (
            (panel.async_alarm_arm_home, "some", "home"),
            (panel.async_alarm_arm_away, "all", "away"),
            (panel.async_alarm_disarm, "none", "off"),
        ):
            task = asyncio.create_task(method())
            await asyncio.sleep(0)
            sent = self.socket.send_json.await_args.args[0]["msg"]
            self.assertEqual(sent["dst"], "hub")
            self.assertEqual(sent["body"], [{"zid": "p", "command": {"v1": [{
                "commandType": "security-panel.switch-mode", "data": {"mode": mode}
            }]}}])
            await self.client._receive(update(record(mode=mode), src="wrong"))
            await self.client._receive(update(record(siren={"state": "off"})))
            self.assertFalse(task.done())
            self.assertNotEqual(panel.alarm_state, state)
            await self.client._receive(update(record(mode=mode)))
            await task
            self.assertEqual(panel.alarm_state, state)

    async def test_timeout_offline_and_rediscovery(self):
        with self.assertRaises(self.api.AlarmError):
            await self.client.set_mode("p", "some", timeout=0.001)
        pending = asyncio.create_task(self.client.set_mode("p", "all"))
        await asyncio.sleep(0)
        for status in ("cell-backup", "online"):
            await self.client._receive(update(
                {"assetUuid": "hub", "connectionStatus": status},
                name="SessionInfo", datatype=None,
            ))
            self.assertFalse(self.client.available("p"))
        with self.assertRaises(self.api.AlarmError):
            await pending
        self.assertEqual(self.socket.send_json.await_args.args[0]["msg"]["msg"],
                         "DeviceInfoDocGetList")
        await self.client._receive(self.listing)
        self.assertTrue(self.client.available("p"))
        await self.client._receive(snapshot())
        self.assertFalse(self.client.available("p"))

    async def test_late_alarm_model_moves_existing_device(self):
        hass, devices = self.registry_fixture()
        devices["sensor"] = replace(devices["sensor"], model=None)
        added = []
        self.entities.discover(hass, self.entry, collect(added), "binary", self.entities.AlarmBinary)
        await self.client._receive(snapshot(record("sensor", deviceType="sensor.motion")))
        target = devices["sensor"].config_subentry_id
        self.assertEqual(self.entry.subentries[target].unique_id, "ring_class:motion")
        self.assertEqual(added[-1].test_subentry, target)
        self.assertEqual(devices["sensor"].via_device_id, "hub")

    def test_prefix_per_class(self):
        classes = importlib.import_module("_ring_under_test.subentries")
        for kind, key in [("doorbots", "camera"), ("stickup_cams", "camera"),
                          ("chimes", "chime"), ("sensor.contact", "contact"),
                          ("sensor.motion", "motion"), ("security-keypad", "keypad"),
                          ("hub.redsky", "alarm"), ("security-panel", "alarm"),
                          ("other", "intercom"), ("sensor.water", "water"),
                          ("listener.smoke-co", "smoke"), ("unknown", "other")]:
            self.entry.options = {"prefix_" + key: "kontakt_"}
            entity = SimpleNamespace(ring_device_name="Tür", ring_kind=kind,
                                     _attr_device_info={"identifiers": set()})
            classes.add_by_class(self.hass, self.entry, collect([]), [entity])
            self.assertEqual(entity._attr_device_info["name"], "kontakt_Tür")
            self.assertIn("prefix_" + key, classes.prefix_fields(self.entry))
        self.assertEqual(len(self.entry.subentries), len(classes.CLASSES))

    async def test_dynamic_entities_without_groups_and_missing_values(self):
        added = []
        hass = self.hass
        for target, cls in (("binary", self.entities.AlarmBinary),
                            ("sensor", self.entities.AlarmSensor)):
            self.entities.discover(hass, self.entry, collect(added), target, cls)
        data = snapshot(
            record("a", deviceType="sensor.contact", faulted=False),
            record("b", deviceType="sensor.motion", motionStatus="faulted"),
            record("c", deviceType="listener.smoke-co", smoke={"alarmStatus": "active"}),
            record("d", deviceType="sensor.flood-freeze", freeze={"faulted": True}),
            record("e", deviceType="security-keypad", tamperStatus="ok", batteryLevel=72),
            record("p", deviceType="security-panel", siren={"state": "off"}),
        )
        await self.client._receive(data)
        await self.client._receive(data)
        self.assertEqual(len(added), 8)
        self.assertEqual(len(self.entry.subentries), 6)
        for entity in added:
            self.assertIn(entity.test_subentry, self.entry.subentries)
        by_key = {entity.key: entity for entity in added}
        hass.devices.async_get_or_create.assert_not_called()
        for entity in added:
            self.assertNotIn("via_device_id", entity._attr_device_info)
        self.assertEqual(by_key["batteryLevel"].native_value, 72)
        self.assertIsNone(by_key["batteryStatus"].native_value)
        for key, value in {"contact": False, "motion": True, "smoke": True,
                           "water": None, "tamper": False, "siren": False}.items():
            self.assertIs(by_key[key].is_on, value)
        await self.client._receive(update(
            record("a", faulted=True), record("b", motionStatus="clear"),
            record("c", smoke={"alarmStatus": "inactive"}),
            record("d", flood={"faulted": True}), record("p", siren={"state": "on"}),
        ))
        for key, value in {"contact": True, "motion": False, "smoke": False,
                           "water": True, "siren": True}.items():
            self.assertIs(by_key[key].is_on, value)


if __name__ == "__main__":
    unittest.main()
