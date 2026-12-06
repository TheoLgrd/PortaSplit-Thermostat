"""Expose a room thermostat while letting the heat pump regulate its compressor."""

import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, time, timedelta
from math import isclose
from time import monotonic
from typing import Any
from zoneinfo import ZoneInfo

from homeassistant.components.climate import (
    ATTR_CURRENT_TEMPERATURE,
    ATTR_HVAC_ACTION,
    ATTR_HVAC_MODE,
    ATTR_HVAC_MODES,
    ATTR_PRESET_MODE,
    ATTR_SWING_MODE,
    ATTR_SWING_MODES,
    PRESET_BOOST,
    PRESET_NONE,
    SERVICE_SET_HVAC_MODE,
    SERVICE_SET_PRESET_MODE,
    SERVICE_SET_SWING_MODE,
    SERVICE_SET_TEMPERATURE,
    ClimateEntity,
    ClimateEntityFeature,
    HVACAction,
    HVACMode,
)
from homeassistant.const import ATTR_TEMPERATURE, PRECISION_TENTHS, UnitOfTemperature
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.event import (
    async_call_later,
    async_track_point_in_utc_time,
    async_track_time_change,
    async_track_time_interval,
)
from homeassistant.helpers.restore_state import ExtraStoredData, RestoreEntity
from homeassistant.util import dt as dt_util
from homeassistant.util.unit_conversion import TemperatureConverter

from . import PortaSplitConfigEntry
from .const import (
    CONF_BOOST_MINUTES,
    CONF_COOL,
    CONF_CORRECTION,
    CONF_DISPLAY,
    CONF_HEAT,
    CONF_INDOOR,
    CONF_LOCK,
    CONF_OUTDOOR,
    CONF_PAUSE_ENABLED,
    CONF_PAUSE_END,
    CONF_PAUSE_START,
    CONF_WINDOW_CLOSE_SECONDS,
    CONF_WINDOW_OPEN_SECONDS,
    CORRECTION_INTERVAL,
    DEFAULT_BOOST_MINUTES,
    DEFAULT_CORRECTION,
    DEFAULT_MANUAL,
    DEFAULT_PAUSE_END,
    DEFAULT_PAUSE_START,
    DEFAULT_PRESETS,
    DEFAULT_WINDOW_CLOSE_SECONDS,
    DEFAULT_WINDOW_OPEN_SECONDS,
    DISPLAY_FOLLOW,
    DOMAIN,
    HVAC_MODES,
    PRESET_IECO,
    PRESET_MODES,
    TEMP_STEP,
    THERMAL_MODES,
    WINDOW_PAUSE_MODES,
)
from .daily_pause import DailyPause
from .midea import CELSIUS, Midea, finite_number

_LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True)
class ThermostatPreferences(ExtraStoredData):
    """Keep the selections even when the underlying Midea is unavailable."""

    manual: dict[HVACMode, float]
    profile: str
    last_mode: HVACMode
    boost_until: datetime | None
    previous_profile: str
    window_resume_mode: HVACMode | None
    window_references: tuple[str, ...]
    locked_mode: HVACMode | None
    pause: dict[str, Any] | None

    def as_dict(self) -> dict[str, Any]:
        return {
            "manual": dict(self.manual),
            "profile": self.profile,
            "last_mode": self.last_mode,
            "boost_until": self.boost_until.isoformat() if self.boost_until else None,
            "previous_profile": self.previous_profile,
            "window_resume_mode": self.window_resume_mode,
            "window_references": list(self.window_references),
            "locked_mode": self.locked_mode,
            "pause": self.pause,
        }


async def async_setup_entry(
    hass: HomeAssistant,
    entry: PortaSplitConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the native climate entity."""
    async_add_entities([PortaSplitThermostat(entry.runtime_data, entry.entry_id)])


class PortaSplitThermostat(ClimateEntity, RestoreEntity):
    """Translate room setpoints into bounded Midea setpoint adjustments."""

    _attr_has_entity_name = True
    _attr_name = None
    _attr_translation_key = "thermostat"
    _attr_should_poll = False
    _attr_native_temperature_unit = CELSIUS
    _attr_target_temperature_step = TEMP_STEP
    _attr_precision = PRECISION_TENTHS
    _attr_preset_modes = PRESET_MODES

    def __init__(self, midea: Midea, unique_id: str) -> None:
        self._midea = midea
        self._attr_unique_id = unique_id
        self._attr_device_info = midea.device_info
        self._last_thermal_mode = HVACMode.HEAT
        self._manual = DEFAULT_MANUAL.copy()
        self._profile = PRESET_NONE
        self._previous_profile = PRESET_NONE
        self._boost_until: datetime | None = None
        self._boost_timer: Callable[[], None] | None = None
        self._boost_duration = timedelta(
            minutes=midea.options.get(CONF_BOOST_MINUTES, DEFAULT_BOOST_MINUTES)
        )
        self._window_resume_mode: HVACMode | None = None
        self._window_open: bool | None = None
        self._window_due: float | None = None
        self._window_timer: Callable[[], None] | None = None
        self._window_delays = {
            True: midea.options.get(
                CONF_WINDOW_OPEN_SECONDS, DEFAULT_WINDOW_OPEN_SECONDS
            ),
            False: midea.options.get(
                CONF_WINDOW_CLOSE_SECONDS, DEFAULT_WINDOW_CLOSE_SECONDS
            ),
        }
        self._awaiting_initial_target = True
        self._running = False
        self._last_write = float("-inf")
        self._last_mode_write = float("-inf")
        self._last_display_write = float("-inf")
        self._lock_controls = midea.options.get(CONF_LOCK, False)
        self._locked_mode: HVACMode | None = None
        self._expected_target: float | None = None
        self._observed: tuple[HVACMode | None, float | None, str | None] = (
            None,
            None,
            None,
        )
        self._observed_display: str | None = None
        self._sync_timer: Callable[[], None] | None = None
        self._display_mode = midea.options.get(CONF_DISPLAY, DISPLAY_FOLLOW)
        self._daily_pause = (
            DailyPause(
                time.fromisoformat(
                    midea.options.get(CONF_PAUSE_START, DEFAULT_PAUSE_START)
                ),
                time.fromisoformat(
                    midea.options.get(CONF_PAUSE_END, DEFAULT_PAUSE_END)
                ),
            )
            if midea.options.get(CONF_PAUSE_ENABLED)
            else None
        )
        self._schedule_active = False
        self._schedule_resume_mode: HVACMode | None = None
        self._presets = {
            HVACMode.HEAT: DEFAULT_PRESETS[HVACMode.HEAT]
            | midea.options.get(CONF_HEAT, {}),
            HVACMode.COOL: DEFAULT_PRESETS[HVACMode.COOL]
            | midea.options.get(CONF_COOL, {}),
        }
        self._max_correction = midea.options.get(CONF_CORRECTION, DEFAULT_CORRECTION)

    @property
    def available(self) -> bool:
        return self.hvac_mode is not None

    @property
    def hvac_mode(self) -> HVACMode | None:
        source = self._midea.climate_state
        return HVACMode(source.state) if source and source.state in HVACMode else None

    @property
    def hvac_modes(self) -> list[HVACMode]:
        supported = self._midea.attrs.get(ATTR_HVAC_MODES, ())
        return [
            mode for mode in HVAC_MODES if mode in supported or mode == HVACMode.OFF
        ]

    @property
    def hvac_action(self) -> HVACAction | None:
        action = self._midea.attrs.get(ATTR_HVAC_ACTION)
        if action in HVACAction:
            return HVACAction(action)
        return HVACAction.OFF if self.hvac_mode == HVACMode.OFF else None

    @property
    def supported_features(self) -> ClimateEntityFeature:
        features = ClimateEntityFeature.TURN_ON | ClimateEntityFeature.TURN_OFF
        if self.hvac_mode in (*THERMAL_MODES, HVACMode.OFF, None):
            features |= (
                ClimateEntityFeature.TARGET_TEMPERATURE
                | ClimateEntityFeature.PRESET_MODE
            )
        if len(self.swing_modes) > 1:
            features |= ClimateEntityFeature.SWING_MODE
        return features

    @property
    def preset_mode(self) -> str:
        return self._profile

    @property
    def swing_modes(self) -> list[str]:
        return self._midea.attrs.get(ATTR_SWING_MODES, [])

    @property
    def swing_mode(self) -> str | None:
        return self._midea.attrs.get(ATTR_SWING_MODE)

    @property
    def min_temp(self) -> float:
        return self._midea.limits[0]

    @property
    def max_temp(self) -> float:
        return self._midea.limits[1]

    @property
    def native_current_temperature(self) -> float | None:
        return self._midea.room_temperature

    @property
    def native_target_temperature(self) -> float:
        return self._room_target(self._preference_mode())

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        attributes = {
            "midea_entity": self._midea.entity_id,
            "outdoor_temperature_c": self._midea.sensor_temperature(CONF_OUTDOOR),
            "indoor_sensor_in_use": (
                self._midea.sensor_id(CONF_INDOOR)
                if self._midea.sensor_temperature(CONF_INDOOR) is not None
                else self._midea.entity_id
            ),
            "midea_target_temperature_c": self._midea.climate_temperature(
                ATTR_TEMPERATURE
            ),
        }
        if self._boost_until:
            attributes["boost_until"] = self._boost_until.isoformat()
        if self._midea.window_references:
            attributes["window_open"] = self._window_open
            attributes["window_paused"] = (
                self._window_resume_mode is not None and self.hvac_mode == HVACMode.OFF
            )
            attributes["window_resume_mode"] = self._window_resume_mode
        if self._lock_controls:
            attributes["requested_hvac_mode"] = self._locked_mode
        if self._daily_pause:
            attributes["scheduled_pause_active"] = self._during_schedule()
            attributes["scheduled_resume_mode"] = self._schedule_resume_mode
        return attributes

    @property
    def extra_restore_state_data(self) -> ThermostatPreferences:
        return ThermostatPreferences(
            self._manual.copy(),
            self._profile,
            self._last_thermal_mode,
            self._boost_until,
            self._previous_profile,
            self._window_resume_mode,
            self._midea.window_references,
            self._locked_mode if self._lock_controls else None,
            {
                "settings": self._daily_pause.settings,
                "active": self._schedule_active,
                "resume_mode": self._schedule_resume_mode,
            }
            if self._daily_pause
            else None,
        )

    async def async_added_to_hass(self) -> None:
        """Restore preferences, then listen to the actual mode and sensor readings."""
        await super().async_added_to_hass()
        if previous := await self.async_get_last_extra_data():
            saved = previous.as_dict()
            if saved.get("profile") in PRESET_MODES:
                self._profile = saved["profile"]
            if saved.get("last_mode") in THERMAL_MODES:
                self._last_thermal_mode = HVACMode(saved["last_mode"])
            for mode in THERMAL_MODES:
                if (
                    value := finite_number(saved.get("manual", {}).get(mode))
                ) is not None:
                    self._manual[mode] = value
                    self._awaiting_initial_target = False
            self._restore_timed_controls(saved)
            if self._lock_controls and saved.get("locked_mode") in HVAC_MODES:
                self._locked_mode = HVACMode(saved["locked_mode"])

        self._running = True
        self._async_schedule_boost()
        self.async_on_remove(
            self._midea.async_watch(self._async_source_changed, sensors=True)
        )
        self.async_on_remove(
            async_track_time_interval(
                self.hass, self._async_regulate, timedelta(seconds=30)
            )
        )
        if self._daily_pause:
            for boundary in (self._daily_pause.start, self._daily_pause.end):
                self.async_on_remove(
                    async_track_time_change(
                        self.hass,
                        self._async_regulate,
                        hour=boundary.hour,
                        minute=boundary.minute,
                        second=boundary.second,
                    )
                )
        if (
            self._daily_pause
            or self._lock_controls
            or self._display_mode != DISPLAY_FOLLOW
        ):
            self._async_request_sync()

    async def async_will_remove_from_hass(self) -> None:
        self._running = False
        if self._boost_timer:
            self._boost_timer()
        if self._window_timer:
            self._window_timer()
        if self._sync_timer:
            self._sync_timer()
        await super().async_will_remove_from_hass()

    def _restore_timed_controls(self, saved: dict[str, Any]) -> None:
        if self._profile == PRESET_BOOST:
            previous = saved.get("previous_profile")
            if previous in PRESET_MODES and previous != PRESET_BOOST:
                self._previous_profile = previous
            deadline = saved.get("boost_until")
            parsed = (
                dt_util.parse_datetime(deadline) if isinstance(deadline, str) else None
            )
            self._boost_until = (
                dt_util.as_utc(parsed)
                if parsed
                else dt_util.utcnow() + self._boost_duration
            )
        resume_mode = saved.get("window_resume_mode")
        if resume_mode in WINDOW_PAUSE_MODES and list(
            self._midea.window_references
        ) == saved.get("window_references"):
            self._window_resume_mode = HVACMode(resume_mode)
        if (
            self._daily_pause
            and (pause := saved.get("pause"))
            and pause.get("settings") == self._daily_pause.settings
        ):
            self._schedule_active = bool(pause.get("active"))
            resume_mode = pause.get("resume_mode")
            if resume_mode in HVAC_MODES and resume_mode != HVACMode.OFF:
                self._schedule_resume_mode = HVACMode(resume_mode)

    def _during_schedule(self) -> bool:
        if not self._daily_pause:
            return False
        local = dt_util.utcnow().astimezone(ZoneInfo(self.hass.config.time_zone))
        return self._daily_pause.contains(local)

    @callback
    def _async_request_sync(self) -> None:
        if self._running and self._sync_timer is None:
            self._sync_timer = async_call_later(self.hass, 1, self._async_sync)

    async def _async_sync(self, now: datetime) -> None:
        self._sync_timer = None
        await self._async_regulate(now)

    @callback
    def _async_schedule_boost(self) -> None:
        if self._boost_timer:
            self._boost_timer()
        self._boost_timer = (
            async_track_point_in_utc_time(
                self.hass, self._async_regulate, self._boost_until
            )
            if self._boost_until
            else None
        )

    def _expire_boost(self) -> bool:
        if self._boost_until is None or dt_util.utcnow() < self._boost_until:
            return False
        self._profile = self._previous_profile
        self._boost_until = None
        return True

    @callback
    def _async_select_profile(self, preset_mode: str) -> None:
        if preset_mode == PRESET_BOOST:
            if self._profile != PRESET_BOOST:
                self._previous_profile = self._profile
            self._boost_until = dt_util.utcnow() + self._boost_duration
        else:
            self._boost_until = None
        self._profile = preset_mode
        self._async_schedule_boost()

    @callback
    def _async_source_changed(self) -> None:
        window_open = self._midea.window_open
        if window_open is not self._window_open:
            self._window_open = window_open
            if self._window_timer:
                self._window_timer()
                self._window_timer = None
            self._window_due = None
            if window_open is not None:
                delay = self._window_delays[window_open]
                self._window_due = monotonic() + delay
                self._window_timer = async_call_later(
                    self.hass, delay, self._async_regulate
                )
        mode = self.hvac_mode
        if self._lock_controls and self._locked_mode is None and mode is not None:
            self._locked_mode = (
                self._schedule_resume_mode or self._window_resume_mode or mode
            )
        preferred = self._locked_mode if self._lock_controls else mode
        if preferred in THERMAL_MODES:
            self._last_thermal_mode = preferred
        target = self._midea.climate_temperature(ATTR_TEMPERATURE)
        if self._awaiting_initial_target and self.available:
            if mode in THERMAL_MODES and target is not None:
                self._manual[mode] = target
            self._awaiting_initial_target = False
        self._async_observe_controls(mode, target)
        self.async_write_ha_state()

    @callback
    def _async_observe_controls(
        self, mode: HVACMode | None, target: float | None
    ) -> None:
        old_mode, old_target, old_preset = self._observed
        preset = self._midea.attrs.get(ATTR_PRESET_MODE)
        self._observed = (mode, target, preset)
        echo = (
            target is not None
            and self._expected_target is not None
            and self._same_target(target, self._expected_target)
        )
        if echo or mode != old_mode:
            self._expected_target = None
        if (
            mode in THERMAL_MODES
            and mode == old_mode
            and target is not None
            and (
                old_target is not None
                and not self._same_target(target, old_target)
                and not echo
                and not self._midea.lock.locked()
                and preset in (None, PRESET_NONE)
                and old_preset in (None, PRESET_NONE)
                and not self._during_schedule()
                and not self._window_blocks_start()
            )
        ):
            if self._lock_controls:
                self._last_write = float("-inf")
                self._async_request_sync()
            else:
                self._manual[mode] = self._bounded_target(target - self._correction())
                self._async_select_profile(PRESET_NONE)
        if mode != old_mode and (self._lock_controls or self._daily_pause):
            self._async_request_sync()
        if self._display_mode != DISPLAY_FOLLOW:
            display = self._midea.display_state
            if display != self._observed_display or mode != old_mode:
                self._observed_display = display
                self._async_request_sync()

    def _preference_mode(self) -> HVACMode:
        for mode in (
            self._schedule_resume_mode,
            self._window_resume_mode,
            self._locked_mode,
            self.hvac_mode,
        ):
            if mode in THERMAL_MODES:
                return mode
        modes = self.hvac_modes
        last = self._last_thermal_mode
        return (
            last
            if last in modes
            else next((m for m in THERMAL_MODES if m in modes), last)
        )

    def _bounded_target(self, value: float) -> float:
        low, high = self._midea.limits
        return min(high, max(low, round(value / TEMP_STEP) * TEMP_STEP))

    def _room_target(self, mode: HVACMode) -> float:
        value = self._presets[mode].get(self._profile, self._manual[mode])
        return self._bounded_target(value)

    def _same_target(self, first: float, second: float) -> bool:
        unit = self.hass.config.units.temperature_unit
        # HA may round the Midea state to whole degrees in Fahrenheit installations.
        return isclose(
            first, second, abs_tol=0.28 if unit == UnitOfTemperature.FAHRENHEIT else 0.1
        )

    def _correction(self) -> float:
        room = self._midea.sensor_temperature(CONF_INDOOR)
        internal = self._midea.climate_temperature(ATTR_CURRENT_TEMPERATURE)
        if room is None or internal is None:
            return 0.0
        limit = self._max_correction
        return min(limit, max(-limit, internal - room))

    async def _async_send_target(self, *, automatic: bool = False) -> None:
        mode = self.hvac_mode
        if (
            not self._running
            or mode not in THERMAL_MODES
            or self._window_blocks_start()
            or self._during_schedule()
            or (self._locked_mode is not None and mode != self._locked_mode)
        ):
            return
        # Native presets such as iECO or freeze protection can own the setpoint.
        if self._midea.attrs.get(ATTR_PRESET_MODE) not in (PRESET_NONE, None):
            return
        now = monotonic()
        if automatic and now - self._last_write < CORRECTION_INTERVAL:
            return

        target = self._bounded_target(self._room_target(mode) + self._correction())
        current = self._midea.climate_temperature(ATTR_TEMPERATURE)
        if current is not None and self._same_target(target, current):
            return
        self._last_write = now
        self._expected_target = target
        await self._midea.async_call(
            SERVICE_SET_TEMPERATURE,
            temperature=TemperatureConverter.convert(
                target, CELSIUS, self.hass.config.units.temperature_unit
            ),
        )

    async def _async_regulate(self, _now: datetime) -> None:
        async with self._midea.lock:
            if not self._running:
                return
            expired = self._expire_boost()
            if expired:
                self._async_schedule_boost()
            previous = (
                self._window_resume_mode,
                self._schedule_active,
                self._schedule_resume_mode,
            )
            try:
                paused, schedule_resumed = await self._async_reconcile_schedule()
                if not paused:
                    window_resumed = await self._async_reconcile_window()
                    reconciled = await self._async_reconcile_lock()
                    await self._async_send_target(
                        automatic=not (
                            expired or schedule_resumed or window_resumed or reconciled
                        )
                    )
                    await self._async_apply_display()
            except HomeAssistantError as error:
                _LOGGER.debug("Could not adjust %s: %s", self._midea.entity_id, error)
            finally:
                if self._running and (
                    expired
                    or previous
                    != (
                        self._window_resume_mode,
                        self._schedule_active,
                        self._schedule_resume_mode,
                    )
                ):
                    self.async_write_ha_state()

    async def _async_reconcile_schedule(self) -> tuple[bool, bool]:
        mode = self.hvac_mode
        if self._during_schedule():
            if not self._schedule_active and mode is not None:
                wanted = self._locked_mode or self._window_resume_mode or mode
                self._schedule_resume_mode = wanted if wanted != HVACMode.OFF else None
                self._schedule_active = True
            if mode not in (None, HVACMode.OFF):
                await self._async_change_mode(HVACMode.OFF)
            return True, False
        self._schedule_active = False
        if (resume := self._schedule_resume_mode) is None or mode is None:
            return False, False
        if resume in WINDOW_PAUSE_MODES and self._window_blocks_start():
            self._window_resume_mode = resume
            self._schedule_resume_mode = None
            return False, False
        if resume in self.hvac_modes:
            await self._async_change_mode(resume)
            if self.hvac_mode != resume:
                return False, False
        self._schedule_resume_mode = None
        self._window_resume_mode = None
        return False, self.hvac_mode == resume

    async def _async_reconcile_lock(self) -> bool:
        wanted = self._locked_mode
        actual = self.hvac_mode
        if (
            actual is None
            or wanted is None
            or wanted == actual
            or wanted not in self.hvac_modes
        ):
            return False
        if wanted in WINDOW_PAUSE_MODES and self._window_blocks_start():
            return False
        now = monotonic()
        if now - self._last_mode_write < 10:
            return False
        self._last_mode_write = now
        await self._async_change_mode(wanted)
        return self.hvac_mode == wanted

    async def _async_apply_display(self) -> None:
        if (
            self._display_mode == DISPLAY_FOLLOW
            or self.hvac_mode in (None, HVACMode.OFF)
            or self._midea.display_state in (None, self._display_mode)
        ):
            return
        now = monotonic()
        if now - self._last_display_write >= 10:
            self._last_display_write = now
            await self._midea.async_set_display(self._display_mode)

    def _confirmed_window(self) -> bool | None:
        if (
            self._window_due is not None
            and monotonic() >= self._window_due
            and self._midea.window_open is self._window_open
        ):
            return self._window_open
        return None

    def _window_blocks_start(self) -> bool:
        confirmed = self._confirmed_window()
        return confirmed is True or (
            self._window_resume_mode is not None and confirmed is not False
        )

    async def _async_reconcile_window(self) -> bool:
        """Stop an active appliance or restore the queued mode after closure."""
        mode = self.hvac_mode
        if mode is None:
            return False
        if self._window_blocks_start():
            if self._locked_mode in WINDOW_PAUSE_MODES:
                self._window_resume_mode = self._locked_mode
            if mode in WINDOW_PAUSE_MODES:
                if self._locked_mode is None or self._locked_mode in WINDOW_PAUSE_MODES:
                    self._window_resume_mode = self._window_resume_mode or mode
                await self._async_change_mode(HVACMode.OFF)
            elif mode != HVACMode.OFF and self._locked_mode not in WINDOW_PAUSE_MODES:
                self._window_resume_mode = None
            return False
        if (resume := self._window_resume_mode) is None:
            return False
        resumed = False
        if mode == HVACMode.OFF and resume in self.hvac_modes:
            await self._async_change_mode(resume)
            if self.hvac_mode != resume:
                return False
            resumed = True
        self._window_resume_mode = None
        return resumed

    def _validate_mode(self, mode: HVACMode) -> None:
        if mode not in self.hvac_modes:
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="unsupported_mode"
            )

    async def _async_change_mode(self, mode: HVACMode) -> None:
        if mode == self.hvac_mode:
            return
        if mode not in (HVACMode.OFF, HVACMode.COOL) and (
            self._midea.attrs.get(ATTR_PRESET_MODE) == PRESET_IECO
        ):
            await self._midea.async_call(
                SERVICE_SET_PRESET_MODE, preset_mode=PRESET_NONE
            )
        await self._midea.async_call(SERVICE_SET_HVAC_MODE, hvac_mode=mode)

    async def _async_user_mode(self, mode: HVACMode) -> None:
        """Accept explicit off during a pause and queue active thermal requests."""
        self._validate_mode(mode)
        if self._lock_controls:
            self._locked_mode = mode
            if mode in THERMAL_MODES:
                self._last_thermal_mode = mode
        scheduled = self._during_schedule()
        window_blocked = mode in WINDOW_PAUSE_MODES and self._window_blocks_start()
        self._schedule_active = scheduled
        self._schedule_resume_mode = (
            mode if scheduled and mode != HVACMode.OFF else None
        )
        self._window_resume_mode = mode if window_blocked else None
        blocked = scheduled or window_blocked
        self.async_write_ha_state()
        await self._async_change_mode(HVACMode.OFF if blocked else mode)

    async def async_set_hvac_mode(self, hvac_mode: HVACMode) -> None:
        async with self._midea.lock:
            await self._async_user_mode(hvac_mode)
            if hvac_mode in THERMAL_MODES:
                await self._async_send_target()

    async def async_turn_on(self) -> None:
        async with self._midea.lock:
            if self.hvac_mode == HVACMode.OFF:
                await self._async_user_mode(
                    self._schedule_resume_mode
                    or self._window_resume_mode
                    or self._preference_mode()
                )
                await self._async_send_target()

    async def async_turn_off(self) -> None:
        await self.async_set_hvac_mode(HVACMode.OFF)

    async def async_set_temperature(self, **kwargs: Any) -> None:
        async with self._midea.lock:
            mode = kwargs.get(ATTR_HVAC_MODE)
            if mode is not None:
                await self._async_user_mode(mode)
            if (value := finite_number(kwargs.get(ATTR_TEMPERATURE))) is not None:
                preference_mode = (
                    mode if mode in THERMAL_MODES else self._preference_mode()
                )
                self._manual[preference_mode] = self._bounded_target(value)
                self._async_select_profile(PRESET_NONE)
                self.async_write_ha_state()
            if mode is None or mode in THERMAL_MODES:
                await self._async_send_target()

    async def async_set_preset_mode(self, preset_mode: str) -> None:
        async with self._midea.lock:
            self._async_select_profile(preset_mode)
            self.async_write_ha_state()
            await self._async_send_target()

    async def async_set_swing_mode(self, swing_mode: str) -> None:
        async with self._midea.lock:
            if swing_mode != self.swing_mode:
                await self._midea.async_call(
                    SERVICE_SET_SWING_MODE, swing_mode=swing_mode
                )
