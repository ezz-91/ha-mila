"""Support for MilaAir Purifier."""
import logging
from typing import Optional, List

from homeassistant.components.fan import (
    FanEntityFeature
)

from homeassistant.util.percentage import (
    ranged_value_to_percentage,
)

from milasdk import ApplianceSensorKind

_LOGGER = logging.getLogger(__name__)

from ...const import DOMAIN
from ...devices import MilaAppliance
from ...smart_modes import (
    fan_speed_to_percentage,
    PERFORMANCE_MODE_AUTOMATIC,
    PERFORMANCE_MODE_MANUAL,
    FAN_SPEED_OFF,
)
from ..common import MilaFan
from .const import (
    MIN_FAN_RPM,
    MAX_FAN_RPM,
    PRESET_MODE_AUTOMAGIC,
    PRESET_MODE_MANUAL,
    PRESET_MODES
)

class MilaApplianceFan(MilaFan):
    """Representation of the Mila Fan"""
    def __init__(
        self,
        device: MilaAppliance
    ):
        super().__init__(device, "Fan", "mdi:fan")
        self._attr_preset_modes = PRESET_MODES
        self._attr_supported_features = (
            FanEntityFeature.SET_SPEED |
            FanEntityFeature.PRESET_MODE |
            FanEntityFeature.TURN_ON |
            FanEntityFeature.TURN_OFF
        )
        # We report state ourselves; opt out of the turn_on/off compat shim.
        self._enable_turn_on_off_backwards_compatibility = False
        self._attr_speed_count = 10
        self._percentage_override: Optional[float] = None

        self.device.add_update_listener(self._update_listener)

    @property
    def unique_id(self) -> str:
        return f"{DOMAIN}_{self.device.id}_fan".lower()

    @property
    def device(self) -> MilaAppliance:
        return self._device

    @property
    def _performance_config(self) -> dict:
        """Room performanceConfig ({mode, profile, fanSpeed}); {} if unavailable."""
        try:
            room = self.device.get_value("room")
            return (room or {}).get("performanceConfig") or {}
        except Exception:
            return {}

    @property
    def _rpm(self) -> Optional[float]:
        """Live fan speed (rpm) from the sensor; None if unavailable."""
        try:
            sensors: List = self.device.get_value("sensors") or []
            sensor = next((i for i in sensors if i["kind"] == ApplianceSensorKind.FanSpeed), None)
            latest = sensor.get("latest") if sensor else None
            return latest.get("value") if latest else None
        except Exception:
            return None

    @property
    def preset_mode(self) -> str:
        """Automagic / Manual, from the room performance config."""
        return (
            PRESET_MODE_MANUAL
            if self._performance_config.get("mode") == PERFORMANCE_MODE_MANUAL
            else PRESET_MODE_AUTOMAGIC
        )

    @property
    def percentage(self) -> Optional[int]:
        """Return the percentage based speed of the fan."""
        if self._percentage_override is not None:
            return self._percentage_override

        config = self._performance_config
        # In manual mode the configured speed is authoritative.
        if config.get("mode") == PERFORMANCE_MODE_MANUAL:
            return fan_speed_to_percentage(config.get("fanSpeed"))

        # In automatic mode reflect the live rpm reading if we have one.
        rpm = self._rpm
        if rpm is None:
            return None
        return round(ranged_value_to_percentage([MIN_FAN_RPM, MAX_FAN_RPM], rpm), -1)

    @property
    def is_on(self) -> Optional[bool]:
        """Return true if the fan is running."""
        config = self._performance_config
        mode = config.get("mode")
        if mode == PERFORMANCE_MODE_MANUAL:
            return config.get("fanSpeed") not in (None, FAN_SPEED_OFF)
        if mode == PERFORMANCE_MODE_AUTOMATIC:
            # Automatic mode is actively managing the fan.
            return True
        rpm = self._rpm
        return rpm is not None and rpm > 0

    async def async_turn_on(
        self,
        speed: str = None,
        percentage: int = None,
        preset_mode: str = None,
        **kwargs,
    ) -> None:
        """Turn the device on."""
        if percentage:
            await self.async_set_percentage(percentage)
        elif preset_mode:
            await self.async_set_preset_mode(preset_mode)
        else:
            await self.async_set_preset_mode(PRESET_MODE_AUTOMAGIC)

    async def async_turn_off(self, **kwargs) -> None:
        """Turn the device off."""
        await self.async_set_percentage(0)

    async def async_set_percentage(self, percentage: int) -> None:
        """Set the percentage of the fan (implies manual mode)."""
        await self.device.set_fan_speed(percentage)
        self._percentage_override = percentage

    async def async_set_preset_mode(self, preset_mode: str) -> None:
        """Set the preset mode of the fan."""
        if preset_mode not in self.preset_modes:
            _LOGGER.warning("'%s' is not a valid preset mode", preset_mode)
            return

        _LOGGER.info("Setting the fan mode to %s", preset_mode)
        await self.device.set_fan_mode(preset_mode)

        if preset_mode == PRESET_MODE_AUTOMAGIC:
            self._percentage_override = None

    def _update_listener(self) -> None:
        if self._percentage_override is None:
            return
        current = self.percentage
        if current is not None and abs(current - self._percentage_override) < 10:
            self._percentage_override = None
