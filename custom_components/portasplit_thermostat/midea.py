"""Read and control Midea Smart AC through Home Assistant entities."""

from asyncio import Lock
from collections.abc import Callable, Mapping
from math import isfinite
from typing import Any

from homeassistant.components.climate import (
    ATTR_CURRENT_TEMPERATURE,
    ATTR_MAX_TEMP,
    ATTR_MIN_TEMP,
    ClimateEntityStateAttribute,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import (
    ATTR_ENTITY_ID,
    ATTR_UNIT_OF_MEASUREMENT,
    SERVICE_TURN_OFF,
    SERVICE_TURN_ON,
    STATE_OFF,
    STATE_ON,
    STATE_UNAVAILABLE,
    STATE_UNKNOWN,
    UnitOfPower,
    UnitOfTemperature,
)
from homeassistant.core import HomeAssistant, State, callback, valid_entity_id
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.event import async_track_state_change_event
from homeassistant.util.unit_conversion import PowerConverter, TemperatureConverter

from .const import (
    CONF_DISPLAY,
    CONF_INDOOR,
    CONF_KEEP_ION,
    CONF_MIDEA,
    CONF_NIGHT_SILENT,
    CONF_OUTDOOR,
    CONF_PRESENCE_ENTITY,
    CONF_WINDOWS,
    DISPLAY_FOLLOW,
    DOMAIN,
    MAX_TEMP,
    MIDEA_DOMAIN,
    MIN_TEMP,
)

CELSIUS = UnitOfTemperature.CELSIUS


def finite_number(value: Any) -> float | None:
    """Parse a state value, ignoring unknown and non-finite readings."""
    try:
        number = float(value)
    except (ValueError, TypeError):
        return None
    return number if isfinite(number) else None


def temperature_c(value: Any, unit: str | None) -> float | None:
    """Return a valid temperature in Celsius."""
    number = finite_number(value)
    if number is None or unit not in UnitOfTemperature:
        return None
    return TemperatureConverter.convert(number, unit, CELSIUS)


class Midea:
    """Adapt the selected Midea and temperature sources to the thermostat."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.hass = hass
        self.registry = er.async_get(hass)
        self.unique_id = entry.data[CONF_MIDEA]
        self.options = entry.options
        self.presence_reference: str | None = self.options.get(CONF_PRESENCE_ENTITY)
        self.window_references: tuple[str, ...] = tuple(
            sorted(self.options.get(CONF_WINDOWS, ()))
        )
        self.lock = Lock()
        self.device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=entry.title,
            model="PortaSplit Thermostat",
        )

    @property
    def entity_id(self) -> str | None:
        """Find the source even if the user renamed it."""
        return self.registry.async_get_entity_id(
            "climate", MIDEA_DOMAIN, self.unique_id
        )

    @property
    def driver_entry(self) -> ConfigEntry | None:
        """Find the config entry for the selected Midea Smart AC appliance."""
        entity_id = self.entity_id
        source = self.registry.async_get(entity_id) if entity_id else None
        if source and source.config_entry_id:
            entry = self.hass.config_entries.async_get_entry(source.config_entry_id)
            if entry and entry.domain == MIDEA_DOMAIN:
                return entry
        return None

    def switch_id(self, feature: str) -> str | None:
        """Find a Midea Smart AC switch by its stable ID."""
        return self.registry.async_get_entity_id(
            "switch", MIDEA_DOMAIN, f"{self.unique_id}-{feature}"
        )

    @property
    def power_sensor_id(self) -> str | None:
        """Find Midea Smart AC's instantaneous power sensor."""
        return self.registry.async_get_entity_id(
            "sensor", MIDEA_DOMAIN, f"{self.unique_id}-real_time_power_usage"
        )

    @property
    def power_watts(self) -> float | None:
        """Read a valid instantaneous power measurement in watts."""
        if state := self.state(self.power_sensor_id):
            value = finite_number(state.state)
            unit = state.attributes.get(ATTR_UNIT_OF_MEASUREMENT)
            if value is not None and value >= 0 and unit in UnitOfPower:
                return finite_number(
                    PowerConverter.convert(value, unit, UnitOfPower.WATT)
                )
        return None

    def switch_state(self, feature: str) -> str | None:
        state = self.state(self.switch_id(feature))
        return state.state if state and state.state in (STATE_ON, STATE_OFF) else None

    async def async_set_switch(self, feature: str, value: str) -> None:
        """Apply a preference when the driver exposes a responsive switch."""
        if (entity_id := self.switch_id(feature)) and self.switch_state(
            feature
        ) not in (
            None,
            value,
        ):
            await self.hass.services.async_call(
                "switch",
                SERVICE_TURN_ON if value == STATE_ON else SERVICE_TURN_OFF,
                {ATTR_ENTITY_ID: entity_id},
                blocking=True,
            )

    @property
    def attrs(self) -> Mapping[str, Any]:
        """Return the capabilities and state attributes of the source."""
        entity_id = self.entity_id
        state = self.hass.states.get(entity_id) if entity_id else None
        return state.attributes if state else {}

    def state(self, entity_id: str | None) -> State | None:
        """Return a usable state."""
        state = self.hass.states.get(entity_id) if entity_id else None
        if state and state.state not in (STATE_UNAVAILABLE, STATE_UNKNOWN):
            return state
        return None

    @property
    def climate_state(self) -> State | None:
        """Return the current source climate state."""
        return self.state(self.entity_id)

    def sensor_id(self, key: str) -> str | None:
        """Resolve the chosen sensor or the default outdoor entity."""
        if reference := self.options.get(key):
            return self.resolve_entity_id(reference)
        if key == CONF_OUTDOOR:
            return self.registry.async_get_entity_id(
                "sensor", MIDEA_DOMAIN, f"{self.unique_id}-outdoor_temperature"
            )
        return None

    def resolve_entity_id(self, reference: str) -> str | None:
        """Resolve a stable reference or a plain entity ID."""
        if registered := self.registry.async_get(reference):
            return registered.entity_id
        return reference if valid_entity_id(reference) else None

    @property
    def presence_detected(self) -> bool | None:
        """Read a switch, toggle helper or presence sensor."""
        if (
            self.presence_reference
            and (state := self.state(self.resolve_entity_id(self.presence_reference)))
            and state.state in (STATE_ON, STATE_OFF)
        ):
            return state.state == STATE_ON
        return None

    @property
    def window_open(self) -> bool | None:
        """An opening is confirmed by any contact and closure requires all contacts."""
        if not self.window_references:
            return None
        states = [
            self.state(self.resolve_entity_id(reference))
            for reference in self.window_references
        ]
        if any(state and state.state == STATE_ON for state in states):
            return True
        if all(state and state.state == STATE_OFF for state in states):
            return False
        return None

    def sensor_temperature(self, key: str) -> float | None:
        """Read a temperature sensor in Celsius."""
        if state := self.state(self.sensor_id(key)):
            return temperature_c(
                state.state, state.attributes.get(ATTR_UNIT_OF_MEASUREMENT)
            )
        return None

    def climate_temperature(self, attribute: str) -> float | None:
        """Read a Midea temperature or limit in Celsius."""
        attrs = self.attrs
        unit = attrs.get(
            ClimateEntityStateAttribute.TEMPERATURE_UNIT,
            self.hass.config.units.temperature_unit,
        )
        return temperature_c(attrs.get(attribute), unit)

    @property
    def room_temperature(self) -> float | None:
        """Prefer the external room sensor and fall back to the appliance."""
        room = self.sensor_temperature(CONF_INDOOR)
        return (
            room
            if room is not None
            else self.climate_temperature(ATTR_CURRENT_TEMPERATURE)
        )

    @property
    def limits(self) -> tuple[float, float]:
        """Return the supported temperature range in Celsius."""
        low = self.climate_temperature(ATTR_MIN_TEMP)
        high = self.climate_temperature(ATTR_MAX_TEMP)
        if low is not None and high is not None and low < high:
            return round(low, 2), round(high, 2)
        return MIN_TEMP, MAX_TEMP

    async def async_call(self, service: str, **data: Any) -> None:
        """Call a public climate action on the underlying device."""
        if not (source := self.climate_state):
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="midea_unavailable"
            )
        await self.hass.services.async_call(
            "climate",
            service,
            {ATTR_ENTITY_ID: source.entity_id, **data},
            blocking=True,
        )

    @callback
    def async_watch(
        self,
        notify: Callable[[], None],
        *,
        sensors: bool = False,
        extra_entities: Callable[[], tuple[str | None, ...]] | None = None,
    ) -> Callable[[], None]:
        """Watch source state changes and follow registry renames."""
        watched: set[str] = set()
        unsubscribe: Callable[[], None] | None = None

        @callback
        def state_changed(_event) -> None:
            notify()

        @callback
        def bind(_event=None) -> None:
            nonlocal unsubscribe, watched
            ids = [self.entity_id]
            if sensors:
                ids += [self.sensor_id(CONF_INDOOR), self.sensor_id(CONF_OUTDOOR)]
                if self.options.get(CONF_DISPLAY, DISPLAY_FOLLOW) != DISPLAY_FOLLOW:
                    ids.append(self.switch_id("display"))
                if self.options.get(CONF_NIGHT_SILENT):
                    ids.append(self.switch_id("out_silent"))
                if self.options.get(CONF_KEEP_ION):
                    ids.append(self.switch_id("purifier"))
                if self.presence_reference:
                    ids.append(self.resolve_entity_id(self.presence_reference))
                ids.extend(
                    self.resolve_entity_id(reference)
                    for reference in self.window_references
                )
            if extra_entities:
                ids.extend(extra_entities())
            current = {entity_id for entity_id in ids if entity_id}
            if current == watched:
                return
            if unsubscribe:
                unsubscribe()
            watched = current
            unsubscribe = (
                async_track_state_change_event(self.hass, current, state_changed)
                if current
                else None
            )
            notify()

        stop_registry = self.hass.bus.async_listen(
            er.EVENT_ENTITY_REGISTRY_UPDATED, bind
        )
        bind()

        @callback
        def stop() -> None:
            stop_registry()
            if unsubscribe:
                unsubscribe()

        return stop
