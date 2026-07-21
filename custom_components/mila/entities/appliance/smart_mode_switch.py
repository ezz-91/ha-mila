import logging
from typing import Any, Optional
from milasdk import SmartModeKind

from ...const import DOMAIN
from ...devices import MilaAppliance
from ...smart_modes import SMART_MODE_FIELD
from ..common import MilaSwitch

_LOGGER = logging.getLogger(__name__)


class MilaSmartModeSwitch(MilaSwitch):
    def __init__(
        self,
        device: MilaAppliance,
        name: str,
        smartmode_kind: SmartModeKind,
        icon: Optional[str] = None
    ):
        super().__init__(device, name, icon)
        self._smartmode_kind = smartmode_kind

    @property
    def unique_id(self) -> str:
        return f"{DOMAIN}_{self.device.id}_smartmode_{self._smartmode_kind}".lower()

    @property
    def device(self) -> MilaAppliance:
        return self._device

    @property
    def is_on(self) -> Optional[bool]:
        try:
            # Smart mode state lives on the room in the current API; the
            # coordinator merges it in under the appliance's room data. Navigate
            # defensively so a missing smartModes block just reads as unknown.
            room = self.device.get_value("room") or {}
            smart_modes: Optional[dict[str, Any]] = room.get("smartModes")
            if not smart_modes:
                return None
            mode = smart_modes.get(SMART_MODE_FIELD[self._smartmode_kind])
            if isinstance(mode, dict) and "isEnabled" in mode:
                return bool(mode["isEnabled"])
            return None
        except Exception as ex:
            _LOGGER.error(f"Error getting switch state for {self.name}", exc_info=ex)
            return None

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self.device.set_smart_mode(self._smartmode_kind, True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.device.set_smart_mode(self._smartmode_kind, False)
