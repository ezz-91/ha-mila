import logging
from typing import Any, Optional
from milasdk import SmartModeKind

from ...const import DOMAIN
from ...devices import MilaAppliance
from ..common import MilaSwitch

_LOGGER = logging.getLogger(__name__)

# Map SmartModeKind -> the camelCase key used by the `smartModes` object
# (Appliance.smartModes.<mode>.isEnabled). This is the authoritative source
# for a switch's on/off state.
MODE_MAPPING = {}
for m in SmartModeKind: # map to camelCase
    MODE_MAPPING[m] = ''.join([m.value[0].lower(), m.value[1:]])

# The pinned milasdk (2026.1.3) does not fetch the `smartModes` object; it only
# fetches `state.modes`, the list of currently active ApplianceMode values. We
# derive each switch's state from that list as a fallback. The ApplianceMode
# names differ slightly from SmartModeKind (e.g. "WhiteNoise" vs "Whitenoise"),
# and ChildLock has no ApplianceMode equivalent, so its live state is only
# available from the `smartModes` object above.
SMARTMODE_TO_APPLIANCEMODE = {
    SmartModeKind.Housekeeper: "Housekeeper",
    SmartModeKind.Quiet: "Quiet",
    SmartModeKind.Quarantine: "Quarantine",
    SmartModeKind.Sleep: "Sleep",
    SmartModeKind.Turndown: "Turndown",
    SmartModeKind.Whitenoise: "WhiteNoise",
    SmartModeKind.PowerSaver: "PowerSaver",
}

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
            # Preferred source: the full smartModes object with per-mode
            # isEnabled. milasdk 2026.1.3 doesn't fetch this, but honor it if a
            # future SDK provides it so all modes (incl. Child Lock) work.
            modes: Optional[dict[str, Any]] = self.device.get_value("smartModes")
            if modes:
                mode = modes.get(MODE_MAPPING[self._smartmode_kind])
                if isinstance(mode, dict) and "isEnabled" in mode:
                    return bool(mode["isEnabled"])

            # Fallback: derive on/off from the active mode list that milasdk
            # actually fetches (Appliance.state.modes).
            appliance_mode = SMARTMODE_TO_APPLIANCEMODE.get(self._smartmode_kind)
            if appliance_mode is None:
                # e.g. Child Lock - not represented in state.modes; unknown.
                return None
            active_modes = self.device.get_value("state.modes") or []
            return any(str(m) == appliance_mode for m in active_modes)
        except Exception as ex:
            _LOGGER.error(f"Error getting switch state for {self.name}", exc_info=ex)
            return None

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self.device.set_smart_mode(self._smartmode_kind, True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.device.set_smart_mode(self._smartmode_kind, False)
