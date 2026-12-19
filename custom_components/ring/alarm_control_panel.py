"""Ring security panel. Only explicit service calls send commands."""

from homeassistant.components.alarm_control_panel import (
    AlarmControlPanelEntity,
    AlarmControlPanelEntityFeature,
    AlarmControlPanelState,
)
from homeassistant.exceptions import HomeAssistantError

from .alarm_client import AlarmError
from .alarm_entities import AlarmEntity, discover

PARALLEL_UPDATES = 0


async def async_setup_entry(hass, entry, async_add_entities):
    discover(hass, entry, async_add_entities, "panel", RingPanel)


class RingPanel(AlarmEntity, AlarmControlPanelEntity):
    _attr_code_arm_required = False
    _attr_supported_features = (
        AlarmControlPanelEntityFeature.ARM_HOME | AlarmControlPanelEntityFeature.ARM_AWAY
    )

    @property
    def alarm_state(self):
        return {
            "none": AlarmControlPanelState.DISARMED,
            "some": AlarmControlPanelState.ARMED_HOME,
            "all": AlarmControlPanelState.ARMED_AWAY,
        }.get(self.data.get("mode"))

    async def _change(self, mode):
        try:
            await self.client.set_mode(self.zid, mode)
        except AlarmError:
            raise HomeAssistantError("Ring alarm mode was not confirmed") from None

    async def async_alarm_disarm(self, code=None):
        await self._change("none")

    async def async_alarm_arm_home(self, code=None):
        await self._change("some")

    async def async_alarm_arm_away(self, code=None):
        await self._change("all")
