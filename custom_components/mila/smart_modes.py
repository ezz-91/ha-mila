"""Room-scoped smart mode support for the current Mila API.

Mila moved smart modes off the Appliance and onto the Room:

  * READ  : Room.smartModes { quiet { isEnabled } sleep { isEnabled } ... }
  * WRITE : applyRoom<Mode>Mode(roomId, isEnabled [, fanMode])

The pinned milasdk (2026.1.3) still ships the old appliance-scoped schema
(Appliance.smartModes / applySleepMode(applianceId, ...)), which the live server
now rejects with "field undefined". Rather than depend on an SDK update, we talk
to the current API directly through milasdk's own authenticated transport, using
a schema-less gql client (server-side validation only).
"""
import logging
from typing import Any, Optional

from gql import Client, gql
from milasdk import API_BASE_URL, AuthenticatedAIOHTTPTransport, SmartModeKind
from milasdk.auth import AbstractAsyncSession

_LOGGER = logging.getLogger(__name__)

# SmartModeKind -> camelCase field on the SmartModes type (also the read key).
SMART_MODE_FIELD = {kind: kind.value[0].lower() + kind.value[1:] for kind in SmartModeKind}

# SmartModeKind -> (room mutation name, fanMode enum literal or None).
# Quarantine and PowerSaver are readable but have no room mutation on the current
# API, so they cannot be toggled and are intentionally absent here.
ROOM_MODE_MUTATIONS = {
    SmartModeKind.Quiet: ("applyRoomQuietMode", None),
    SmartModeKind.Housekeeper: ("applyRoomHousekeeperMode", None),
    SmartModeKind.Sleep: ("applyRoomSleepMode", "Lowest"),
    SmartModeKind.Turndown: ("applyRoomTurndownMode", "Highest"),
    SmartModeKind.Whitenoise: ("applyRoomWhitenoiseMode", "Medium"),
    SmartModeKind.ChildLock: ("applyRoomChildLockMode", None),
}

# Modes we expose as switches (those we can both read and write).
TOGGLEABLE_SMART_MODES = tuple(ROOM_MODE_MUTATIONS.keys())

_SMARTMODES_SELECTION = " ".join(f"{field} {{ isEnabled }}" for field in SMART_MODE_FIELD.values())

_ROOM_SMARTMODES_QUERY = gql(
    """
    query {
      owner {
        appliances {
          id
          room { id smartModes { %s } }
        }
      }
    }
    """
    % _SMARTMODES_SELECTION
)


class MilaRoomModes:
    """Reads/writes room-scoped smart modes against the current Mila API."""

    def __init__(self, auth: AbstractAsyncSession) -> None:
        self._auth = auth

    def _client(self) -> Client:
        # A fresh client (and transport) per call keeps read and write operations
        # independent and safe if they ever overlap.
        return Client(transport=AuthenticatedAIOHTTPTransport(API_BASE_URL, self._auth))

    async def async_get_appliance_smart_modes(self) -> dict[str, dict[str, Any]]:
        """Return {appliance_id: {field: {"isEnabled": bool}}} for every appliance."""
        async with self._client() as session:
            data = await session.execute(_ROOM_SMARTMODES_QUERY)

        result: dict[str, dict[str, Any]] = {}
        for appliance in data.get("owner", {}).get("appliances", []):
            room = appliance.get("room") or {}
            smart_modes = room.get("smartModes")
            if smart_modes is not None:
                result[appliance["id"]] = smart_modes
        return result

    async def async_set_smart_mode(
        self, room_id: Any, mode: SmartModeKind, is_enabled: bool
    ) -> None:
        """Enable/disable a smart mode for a room via the room-scoped mutation."""
        if mode not in ROOM_MODE_MUTATIONS:
            raise ValueError(f"Smart mode '{mode}' cannot be toggled via the Mila API")

        mutation_name, fan_mode = ROOM_MODE_MUTATIONS[mode]
        fan_arg = f", fanMode: {fan_mode}" if fan_mode else ""
        mutation = gql(
            f"mutation($rid: ID!, $en: Boolean!) {{ "
            f"{mutation_name}(roomId: $rid, isEnabled: $en{fan_arg}) {{ id }} }}"
        )
        async with self._client() as session:
            await session.execute(mutation, variable_values={"rid": room_id, "en": is_enabled})
