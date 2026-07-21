"""Room-scoped smart modes, fan (performance) control and occupancy for the
current Mila API.

Mila moved this functionality off the Appliance and onto the Room, and renamed
the mutations. milasdk 2026.1.3 still uses the old appliance-scoped fields
(Appliance.smartModes, applySleepMode, applyRoomManualMode, ...), which the live
server rejects as "undefined". We talk to the current API directly over
milasdk's authenticated transport using a schema-less gql client.

Current API used here:
  * read : Room { occupants, performanceConfig { mode profile fanSpeed },
                  smartModes { <mode> { isEnabled [fanMode] [schedule...] } } }
  * mode : applyRoom<Mode>Mode(roomId, isEnabled [, fanMode] [, schedule])
  * fan  : applyRoomPerformanceConfig(input: { roomId, mode, profile, fanSpeed })
"""
import logging
from dataclasses import dataclass
from typing import Any, Optional

from gql import Client, gql
from milasdk import API_BASE_URL, AuthenticatedAIOHTTPTransport
from milasdk.auth import AbstractAsyncSession

_LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True)
class SmartModeDef:
    """A room smart mode we expose as a switch."""
    field: str        # key on Room.smartModes
    name: str         # entity display name
    icon: str
    mutation: str     # applyRoom<Mode>Mode
    fan_mode: bool = False   # mode carries/requires a fanMode argument
    schedule: bool = False   # mode carries/requires a schedule argument (Couch Potato)


# The modes Mila exposes in the app (Quarantine/PowerSaver/Chronic are readable
# but not offered as user toggles, so they are intentionally excluded).
SMART_MODES = (
    SmartModeDef("quiet", "Quiet", "mdi:ear-hearing-off", "applyRoomQuietMode"),
    SmartModeDef("housekeeper", "Housekeeper", "mdi:broom", "applyRoomHousekeeperMode"),
    SmartModeDef("sleep", "Sleep", "mdi:sleep", "applyRoomSleepMode", fan_mode=True),
    SmartModeDef("turndown", "Turndown", "mdi:bed", "applyRoomTurndownMode", fan_mode=True),
    SmartModeDef("whitenoise", "White Noise", "mdi:waveform", "applyRoomWhitenoiseMode", fan_mode=True),
    SmartModeDef("childLock", "Child Lock", "mdi:lock", "applyRoomChildLockMode"),
    SmartModeDef("morningRoutine", "Morning Shift", "mdi:weather-sunset-up", "applyRoomMorningRoutineMode", fan_mode=True),
    SmartModeDef("couchPotato", "Couch Potato", "mdi:sofa", "applyRoomCouchPotatoMode", schedule=True),
)

DEFAULT_FAN_MODE = "Medium"
DEFAULT_SCHEDULE = {"localStart": "00:00", "localEnd": "23:59:59", "scheduleMode": "Everyday"}

# performanceConfig (fan) constants
PERFORMANCE_MODE_AUTOMATIC = "Automatic"
PERFORMANCE_MODE_MANUAL = "Manual"
DEFAULT_PROFILE = "Normal"
FAN_SPEED_OFF = "TurnedOff"


def fan_speed_enum(percentage: Optional[int]) -> str:
    """Map a Home Assistant percentage (0..100) to a Mila FanSpeed enum value."""
    if not percentage or percentage <= 0:
        return FAN_SPEED_OFF
    step = max(10, min(100, round(percentage / 10) * 10))
    return f"Speed{step}"


def fan_speed_to_percentage(fan_speed: Optional[str]) -> Optional[int]:
    """Map a Mila FanSpeed enum value ('Speed20'/'TurnedOff') to a percentage."""
    if not fan_speed or fan_speed == FAN_SPEED_OFF:
        return 0
    if fan_speed.startswith("Speed"):
        try:
            return int(fan_speed[len("Speed"):])
        except ValueError:
            return None
    return None


def _mode_selection(mode: SmartModeDef) -> str:
    fields = ["isEnabled"]
    if mode.fan_mode:
        fields.append("fanMode")
    if mode.schedule:
        fields += ["localStart", "localEnd", "scheduleMode"]
    return f"{mode.field} {{ {' '.join(fields)} }}"


_ROOM_QUERY = gql(
    "query { owner { appliances { id room { id occupants "
    "performanceConfig { mode profile fanSpeed } "
    "smartModes { %s } } } } }"
    % " ".join(_mode_selection(m) for m in SMART_MODES)
)


class MilaRoomModes:
    """Reads/writes room-scoped smart modes and fan config on the current API."""

    def __init__(self, auth: AbstractAsyncSession) -> None:
        self._auth = auth

    def _client(self) -> Client:
        # A fresh client (and transport) per call keeps overlapping read/write
        # operations independent.
        return Client(transport=AuthenticatedAIOHTTPTransport(API_BASE_URL, self._auth))

    async def async_get_room_data(self) -> dict[str, dict[str, Any]]:
        """Return {appliance_id: {smartModes, performanceConfig, occupants}}."""
        async with self._client() as session:
            data = await session.execute(_ROOM_QUERY)

        result: dict[str, dict[str, Any]] = {}
        for appliance in data.get("owner", {}).get("appliances", []):
            room = appliance.get("room") or {}
            extras: dict[str, Any] = {}
            for key in ("smartModes", "performanceConfig", "occupants"):
                if room.get(key) is not None:
                    extras[key] = room[key]
            if extras:
                result[appliance["id"]] = extras
        return result

    async def async_set_smart_mode(
        self,
        room_id: Any,
        mode: SmartModeDef,
        is_enabled: bool,
        current: Optional[dict[str, Any]] = None,
    ) -> None:
        """Enable/disable a smart mode, preserving its fanMode/schedule."""
        current = current or {}
        var_defs = ["$rid: ID!", "$en: Boolean!"]
        variables: dict[str, Any] = {"rid": room_id, "en": is_enabled}
        args = ["roomId: $rid", "isEnabled: $en"]

        if mode.fan_mode:
            fan_mode = current.get("fanMode") or DEFAULT_FAN_MODE
            args.append(f"fanMode: {fan_mode}")  # enum literal
        if mode.schedule:
            start = current.get("localStart") or DEFAULT_SCHEDULE["localStart"]
            end = current.get("localEnd") or DEFAULT_SCHEDULE["localEnd"]
            schedule_mode = current.get("scheduleMode") or DEFAULT_SCHEDULE["scheduleMode"]
            var_defs += ["$ls: LocalTime!", "$le: LocalTime!"]
            variables.update({"ls": start, "le": end})
            args.append(
                f"schedule: {{ localStart: $ls, localEnd: $le, scheduleMode: {schedule_mode} }}"
            )

        mutation = gql(
            f"mutation({', '.join(var_defs)}) {{ "
            f"{mode.mutation}({', '.join(args)}) {{ id }} }}"
        )
        async with self._client() as session:
            await session.execute(mutation, variable_values=variables)

    async def async_set_performance_config(
        self, room_id: Any, mode: str, profile: str, fan_speed: str
    ) -> None:
        """Set the fan performance config (Automatic/Manual + profile + speed)."""
        mutation = gql(
            "mutation($input: ApplyRoomPerformanceConfigInput!) { "
            "applyRoomPerformanceConfig(input: $input) { __typename } }"
        )
        payload = {"roomId": room_id, "mode": mode, "profile": profile, "fanSpeed": fan_speed}
        async with self._client() as session:
            await session.execute(mutation, variable_values={"input": payload})
