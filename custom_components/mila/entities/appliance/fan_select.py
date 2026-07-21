"""Dedicated select entities for Mila fan control.

The native fan card doesn't reliably surface the Automagic/Manual preset or the
speed slider for this integration, so these selects provide guaranteed-visible
controls. They read the room performanceConfig and write through the verified
room-scoped performance mutation.
"""
import logging
from typing import Optional

from ...const import DOMAIN
from ...devices import MilaAppliance
from ...smart_modes import PERFORMANCE_MODE_MANUAL, fan_speed_to_percentage
from ..common import MilaSelect
from .const import PRESET_MODE_AUTOMAGIC, PRESET_MODE_MANUAL

_LOGGER = logging.getLogger(__name__)

FAN_SPEED_OFF_LABEL = "Off"
FAN_SPEED_OPTIONS = [FAN_SPEED_OFF_LABEL] + [f"{p}%" for p in range(10, 101, 10)]


def _performance_config(device: MilaAppliance) -> dict:
    try:
        room = device.get_value("room")
        return (room or {}).get("performanceConfig") or {}
    except Exception:
        return {}


class MilaFanModeSelect(MilaSelect):
    """Select the fan mode: Automagic (automatic) or Manual."""

    def __init__(self, device: MilaAppliance):
        super().__init__(device, "Fan Mode", "mdi:fan-auto")

    @property
    def unique_id(self) -> str:
        return f"{DOMAIN}_{self.device.id}_fanmode".lower()

    @property
    def device(self) -> MilaAppliance:
        return self._device

    @property
    def options(self) -> list[str]:
        return [PRESET_MODE_AUTOMAGIC, PRESET_MODE_MANUAL]

    @property
    def current_option(self) -> Optional[str]:
        mode = _performance_config(self.device).get("mode")
        if mode is None:
            return None
        return PRESET_MODE_MANUAL if mode == PERFORMANCE_MODE_MANUAL else PRESET_MODE_AUTOMAGIC

    async def async_select_option(self, option: str) -> None:
        if option not in self.options:
            _LOGGER.warning("'%s' is not a valid fan mode", option)
            return
        await self.device.set_fan_mode(option)


class MilaFanSpeedSelect(MilaSelect):
    """Select the manual fan speed (Off / 10%..100%). Selecting a speed implies Manual."""

    def __init__(self, device: MilaAppliance):
        super().__init__(device, "Fan Speed", "mdi:fan")

    @property
    def unique_id(self) -> str:
        return f"{DOMAIN}_{self.device.id}_fanspeed_select".lower()

    @property
    def device(self) -> MilaAppliance:
        return self._device

    @property
    def options(self) -> list[str]:
        return FAN_SPEED_OPTIONS

    @property
    def current_option(self) -> Optional[str]:
        pct = fan_speed_to_percentage(_performance_config(self.device).get("fanSpeed"))
        if pct is None:
            return None
        return FAN_SPEED_OFF_LABEL if pct == 0 else f"{pct}%"

    async def async_select_option(self, option: str) -> None:
        if option not in self.options:
            _LOGGER.warning("'%s' is not a valid fan speed", option)
            return
        percentage = 0 if option == FAN_SPEED_OFF_LABEL else int(option.rstrip("%"))
        await self.device.set_fan_speed(percentage)
