"""One Ring Alarm connection per location. Never log transport exceptions."""

import asyncio
from collections.abc import Callable
import logging
import re
from typing import Any
from urllib.parse import urlencode

_LOGGER = logging.getLogger(__name__)
TICKETS = "https://prd-api-us.prd.rings.solutions/api/v1/clap/tickets"
LIST = "DeviceInfoDocGetList"


class AlarmError(Exception):
    """No confirmed result."""


def alarm_locations(devices_data):
    """Include alarm-only locations, even without any cameras."""
    return sorted({
        str(station["location_id"])
        for station in devices_data.get("base_stations", {}).values()
        if station.get("location_id")
    })


class AlarmClient:
    """Only the receive loop reconnects. Commands never queue across sessions."""

    def __init__(self, auth, location: str):
        self.auth = auth
        self.location = location
        self.devices: dict[str, dict[str, Any]] = {}
        self.sources: dict[str, str] = {}
        self.listeners: set[Callable] = set()
        self._assets = set()
        self._offline = set()
        self._listed = set()
        self._socket = None
        self._seq = 0
        self._pending = None

    def _notify(self):
        for listener in tuple(self.listeners):
            listener()

    def available(self, zid):
        return self._socket is not None and self.sources.get(zid) in self._listed

    def _invalidate(self, asset=None):
        if asset is None:
            self._listed.clear()
            self._socket = None
        else:
            self._listed.discard(asset)
        if self._pending:
            zid, _, future = self._pending
            if not self.available(zid) and not future.done():
                future.set_result(False)
        self._notify()

    async def run(self):
        delay = 1
        while True:
            try:
                await self._connect()
            except Exception as err:
                # The exception text can include a URL with the ticket.
                _LOGGER.debug("Alarm reconnect after %s", type(err).__name__)
            finally:
                if self._listed:
                    delay = 1
                self._invalidate()
            await asyncio.sleep(delay)
            delay = min(delay * 2, 60)

    async def _connect(self):
        response = await self.auth.async_query(
            TICKETS,
            extra_params={
                "locationID": self.location,
                "enableExtendedEmergencyCellUsage": "true",
                "requestedTransport": "ws",
            },
        )
        data = response.json()
        self._assets = {
            a["uuid"] for a in data["assets"] if a["kind"].startswith("base_station")
        }
        if not self._assets:
            raise AlarmError
        host = data["host"]
        if not re.fullmatch(r"[a-zA-Z0-9.-]+(:[0-9]+)?", host) or not data["ticket"]:
            raise AlarmError
        query = urlencode({"authcode": data["ticket"], "ack": "false"})
        self._offline = {
            a["uuid"] for a in data["assets"] if a.get("status") == "offline"
        }
        self.sources.clear()
        self.devices.clear()
        async with self.auth.session.ws_connect(
            f"wss://{host}/ws?{query}", heartbeat=30
        ) as socket:
            self._socket = socket
            try:
                for asset in self._assets:
                    await self._send(asset, LIST)
                # A healthy heartbeat alone does not guarantee a snapshot.
                missing = self._assets - self._offline
                async with asyncio.timeout(30 if missing else None) as deadline:
                    async for frame in socket:
                        try:
                            packet = frame.json()
                        except (ValueError, TypeError):
                            continue
                        await self._receive(packet)
                        pending = self._assets - self._offline - self._listed
                        if pending != missing:
                            missing = pending
                            now = asyncio.get_running_loop().time()
                            deadline.reschedule(now + 30 if missing else None)
            finally:
                self._socket = None

    async def _send(self, asset, name, **kwargs):
        self._seq += 1
        await self._socket.send_json({
            "channel": "message",
            "msg": {"msg": name, "dst": asset, "seq": self._seq, **kwargs},
        })

    async def _receive(self, packet):
        if not isinstance(packet, dict):
            return
        message = packet.get("msg")
        if not isinstance(message, dict):
            return
        kind = message.get("datatype")
        if kind == "HubDisconnectionEventType":
            raise AlarmError
        body = message.get("body")
        if not isinstance(body, list):
            return
        asset = message.get("src")
        if message.get("msg") == LIST:
            if asset not in self._assets or asset in self._offline:
                return
            for zid, source in list(self.sources.items()):
                if source == asset:
                    del self.sources[zid]
                    del self.devices[zid]
            self._listed.add(asset)
            self._apply(asset, body, snapshot=True)
            if self._pending:
                zid, _, future = self._pending
                if not self.available(zid) and not future.done():
                    future.set_result(False)
        elif packet.get("channel") == "DataUpdate":
            if message.get("msg") == "SessionInfo" or kind == "SessionInfoType":
                for session in body:
                    source = session.get("assetUuid")
                    if source not in self._assets:
                        continue
                    if session.get("connectionStatus") != "online":
                        self._offline.add(source)
                        self._invalidate(source)
                    elif source in self._offline:
                        self._offline.remove(source)
                        await self._send(source, LIST)
            elif kind == "DeviceInfoDocType":
                self._apply(asset, body, snapshot=False)

    def _apply(self, asset, body, *, snapshot):
        for item in body:
            if not isinstance(item, dict):
                continue
            fields = {
                **((item.get("general") or {}).get("v2") or {}),
                **((item.get("device") or {}).get("v1") or {}),
            }
            zid = fields.get("zid")
            if not isinstance(zid, str) or not zid:
                continue
            if snapshot:
                self.sources[zid] = asset
                self.devices[zid] = fields
                continue
            if not self.available(zid) or (asset and asset != self.sources[zid]):
                continue
            self.devices[zid].update(fields)
            if self._pending:
                target, mode, future = self._pending
                if zid == target and fields.get("mode") == mode and not future.done():
                    future.set_result(True)
        self._notify()

    async def set_mode(self, zid, mode, timeout=15):
        """Called only by the explicit HA panel methods."""
        if (
            mode not in ("none", "some", "all")
            or self._pending
            or not self.available(zid)
            or self.devices[zid].get("deviceType") != "security-panel"
        ):
            raise AlarmError
        future = asyncio.get_running_loop().create_future()
        self._pending = (zid, mode, future)
        try:
            async with asyncio.timeout(timeout):
                await self._send(
                    self.sources[zid], "DeviceInfoSet", datatype="DeviceInfoSetType",
                    body=[{"zid": zid, "command": {"v1": [{
                        "commandType": "security-panel.switch-mode",
                        "data": {"mode": mode},
                    }]}}],
                )
                if not await future:
                    raise AlarmError
        except Exception:
            raise AlarmError from None
        finally:
            self._pending = None
            future.cancel()
