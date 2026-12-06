"""Configure sources and separate heating and cooling presets."""

from typing import Any

import voluptuous as vol
from homeassistant.components.climate import ATTR_HVAC_MODES
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlowWithReload,
)
from homeassistant.const import CONF_NAME, STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import callback
from homeassistant.data_entry_flow import section
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.selector import (
    BooleanSelector,
    EntitySelector,
    EntitySelectorConfig,
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectSelector,
    SelectSelectorConfig,
    TextSelector,
    TimeSelector,
)

from .const import (
    CONF_BEEP,
    CONF_BOOST_MINUTES,
    CONF_COOL,
    CONF_CORRECTION,
    CONF_DISPLAY,
    CONF_HEAT,
    CONF_INDOOR,
    CONF_LOCK,
    CONF_MIDEA,
    CONF_OUTDOOR,
    CONF_PAUSE_ENABLED,
    CONF_PAUSE_END,
    CONF_PAUSE_START,
    CONF_WINDOW_CLOSE_SECONDS,
    CONF_WINDOW_OPEN_SECONDS,
    CONF_WINDOWS,
    DEFAULT_BOOST_MINUTES,
    DEFAULT_CORRECTION,
    DEFAULT_PAUSE_END,
    DEFAULT_PAUSE_START,
    DEFAULT_PRESETS,
    DEFAULT_WINDOW_CLOSE_SECONDS,
    DEFAULT_WINDOW_OPEN_SECONDS,
    DISPLAY_FOLLOW,
    DOMAIN,
    MIDEA_BEEP_OPTION,
    MIDEA_DOMAIN,
    TEMP_STEP,
    THERMAL_MODES,
)
from .midea import Midea

_TEMP_SENSOR = EntitySelector(
    EntitySelectorConfig(filter={"domain": "sensor", "device_class": "temperature"})
)
_SENSORS = {vol.Optional(key): _TEMP_SENSOR for key in (CONF_INDOOR, CONF_OUTDOOR)}
_PRESET_SECTIONS = dict(zip(THERMAL_MODES, (CONF_HEAT, CONF_COOL), strict=True))
_WINDOW_SENSORS = EntitySelector(
    EntitySelectorConfig(filter={"domain": "binary_sensor"}, multiple=True)
)
_CONTROLS_SECTION = "device_controls"
_PAUSE_SECTION = "daily_pause"


class PortaSplitConfigFlow(ConfigFlow, domain=DOMAIN):
    """Set up one thermostat per Midea Smart AC climate entity."""

    VERSION = 1

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Select the Midea climate entity and optional temperature sensors."""
        if not any(
            entry.disabled_by is None
            for entry in self.hass.config_entries.async_entries(MIDEA_DOMAIN)
        ):
            return self.async_abort(reason="midea_not_configured")
        registry = er.async_get(self.hass)
        errors: dict[str, str] = {}
        if user_input is not None:
            selected = registry.async_get(user_input[CONF_MIDEA])
            if (
                not selected
                or selected.platform != MIDEA_DOMAIN
                or selected.domain != "climate"
            ):
                errors[CONF_MIDEA] = "invalid_midea"
            else:
                await self.async_set_unique_id(selected.unique_id)
                self._abort_if_unique_id_configured()
                state = self.hass.states.get(selected.entity_id)
                driver = (
                    self.hass.config_entries.async_get_entry(selected.config_entry_id)
                    if selected.config_entry_id
                    else None
                )
                if (
                    not driver
                    or driver.domain != MIDEA_DOMAIN
                    or driver.disabled_by is not None
                    or not state
                    or state.state in (STATE_UNAVAILABLE, STATE_UNKNOWN)
                    or not set(THERMAL_MODES).intersection(
                        state.attributes.get(ATTR_HVAC_MODES, ())
                    )
                ):
                    errors[CONF_MIDEA] = "midea_not_ready"
                else:
                    return self.async_create_entry(
                        title=user_input[CONF_NAME].strip() or "PortaSplit Thermostat",
                        data={CONF_MIDEA: selected.unique_id},
                        options=_sensor_references(registry, user_input),
                    )

        schema = vol.Schema(
            {
                vol.Required(
                    CONF_NAME, default="PortaSplit Thermostat"
                ): TextSelector(),
                vol.Required(CONF_MIDEA): EntitySelector(
                    EntitySelectorConfig(
                        filter={"domain": "climate", "integration": MIDEA_DOMAIN}
                    )
                ),
                **_SENSORS,
            }
        )
        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(schema, user_input or {}),
            errors=errors,
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlowWithReload:
        """Open the thermostat settings."""
        return PortaSplitOptionsFlow()


def _sensor_references(
    registry: er.EntityRegistry, data: dict[str, Any]
) -> dict[str, str]:
    """Keep registry IDs where available so entity renames are transparent."""
    references = {}
    for key in (CONF_INDOOR, CONF_OUTDOOR):
        if reference := data.get(key):
            references[key] = _stable_reference(registry, reference)
    return references


def _stable_reference(registry: er.EntityRegistry, reference: str) -> str:
    """Prefer a registry ID to a user-editable entity ID."""
    entity = registry.async_get(reference)
    return entity.id if entity else reference


class PortaSplitOptionsFlow(OptionsFlowWithReload):
    """Configure sensor sources, presets, correction and Midea's beep."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Edit temperatures in Celsius and the driver's beep option."""
        midea = Midea(self.hass, self.config_entry)
        registry = midea.registry
        driver = midea.driver_entry
        driver_has_beep = driver is not None and MIDEA_BEEP_OPTION in driver.options

        errors: dict[str, str] = {}
        if user_input is not None:
            options = user_input.copy()
            for key in (_CONTROLS_SECTION, _PAUSE_SECTION):
                options.update(options.pop(key, {}))
            for key in (CONF_PAUSE_START, CONF_PAUSE_END):
                if key in options:
                    options[key] = (
                        cv.time(options[key])
                        .replace(tzinfo=None, microsecond=0)
                        .isoformat()
                    )
            if (
                options.get(CONF_PAUSE_ENABLED)
                and options[CONF_PAUSE_START] == options[CONF_PAUSE_END]
            ):
                errors["base"] = "pause_same_time"
            else:
                options.update(_sensor_references(registry, options))
                if CONF_WINDOWS in options:
                    options[CONF_WINDOWS] = sorted(
                        {
                            _stable_reference(registry, reference)
                            for reference in options[CONF_WINDOWS]
                        }
                    )
                beep = options.pop(CONF_BEEP, None)
                if (
                    driver_has_beep
                    and beep is not None
                    and beep != driver.options[MIDEA_BEEP_OPTION]
                ):
                    self.hass.config_entries.async_update_entry(
                        driver, options={**driver.options, MIDEA_BEEP_OPTION: beep}
                    )
                    self.hass.config_entries.async_schedule_reload(driver.entry_id)
                return self.async_create_entry(title="", data=options)

        low, high = midea.limits
        temperature = NumberSelector(
            NumberSelectorConfig(
                min=low,
                max=high,
                step=TEMP_STEP,
                unit_of_measurement="°C",
                mode=NumberSelectorMode.BOX,
            )
        )
        fields = {
            **_SENSORS,
            vol.Optional(
                CONF_BOOST_MINUTES, default=DEFAULT_BOOST_MINUTES
            ): NumberSelector(
                NumberSelectorConfig(
                    min=1,
                    max=180,
                    step=1,
                    unit_of_measurement="min",
                    mode=NumberSelectorMode.BOX,
                )
            ),
            vol.Optional(CONF_WINDOWS): _WINDOW_SENSORS,
            vol.Optional(
                CONF_WINDOW_OPEN_SECONDS, default=DEFAULT_WINDOW_OPEN_SECONDS
            ): NumberSelector(
                NumberSelectorConfig(
                    min=0,
                    max=1800,
                    step=1,
                    unit_of_measurement="s",
                    mode=NumberSelectorMode.BOX,
                )
            ),
            vol.Optional(
                CONF_WINDOW_CLOSE_SECONDS, default=DEFAULT_WINDOW_CLOSE_SECONDS
            ): NumberSelector(
                NumberSelectorConfig(
                    min=0,
                    max=1800,
                    step=1,
                    unit_of_measurement="s",
                    mode=NumberSelectorMode.BOX,
                )
            ),
            vol.Required(CONF_CORRECTION): NumberSelector(
                NumberSelectorConfig(
                    min=0,
                    max=4,
                    step=TEMP_STEP,
                    unit_of_measurement="°C",
                    mode=NumberSelectorMode.BOX,
                )
            ),
        }
        stored = self.config_entry.options
        pause_suggestions = {
            CONF_PAUSE_ENABLED: stored.get(CONF_PAUSE_ENABLED, False),
            CONF_PAUSE_START: stored.get(CONF_PAUSE_START, DEFAULT_PAUSE_START),
            CONF_PAUSE_END: stored.get(CONF_PAUSE_END, DEFAULT_PAUSE_END),
        }
        control_suggestions = {
            CONF_LOCK: stored.get(CONF_LOCK, False),
            CONF_DISPLAY: stored.get(CONF_DISPLAY, DISPLAY_FOLLOW),
        }
        fields[vol.Optional(_CONTROLS_SECTION)] = section(
            self.add_suggested_values_to_schema(
                vol.Schema(
                    {
                        vol.Required(CONF_LOCK, default=False): BooleanSelector(),
                        vol.Required(
                            CONF_DISPLAY, default=DISPLAY_FOLLOW
                        ): SelectSelector(
                            SelectSelectorConfig(
                                options=[DISPLAY_FOLLOW, "on", "off"],
                                translation_key="display_mode",
                            )
                        ),
                    }
                ),
                control_suggestions | (user_input or {}).get(_CONTROLS_SECTION, {}),
            ),
            {"collapsed": False},
        )
        fields[vol.Optional(_PAUSE_SECTION)] = section(
            self.add_suggested_values_to_schema(
                vol.Schema(
                    {
                        vol.Required(
                            CONF_PAUSE_ENABLED, default=False
                        ): BooleanSelector(),
                        vol.Required(
                            CONF_PAUSE_START, default=DEFAULT_PAUSE_START
                        ): TimeSelector(),
                        vol.Required(
                            CONF_PAUSE_END, default=DEFAULT_PAUSE_END
                        ): TimeSelector(),
                    }
                ),
                pause_suggestions | (user_input or {}).get(_PAUSE_SECTION, {}),
            ),
            {"collapsed": True},
        )
        suggested: dict[str, Any] = {
            CONF_CORRECTION: stored.get(CONF_CORRECTION, DEFAULT_CORRECTION),
            CONF_BOOST_MINUTES: stored.get(CONF_BOOST_MINUTES, DEFAULT_BOOST_MINUTES),
            CONF_WINDOW_OPEN_SECONDS: stored.get(
                CONF_WINDOW_OPEN_SECONDS, DEFAULT_WINDOW_OPEN_SECONDS
            ),
            CONF_WINDOW_CLOSE_SECONDS: stored.get(
                CONF_WINDOW_CLOSE_SECONDS, DEFAULT_WINDOW_CLOSE_SECONDS
            ),
            CONF_WINDOWS: [
                entity_id
                for reference in stored.get(CONF_WINDOWS, ())
                if (entity_id := midea.resolve_entity_id(reference))
            ],
        }
        for key in (CONF_INDOOR, CONF_OUTDOOR):
            if reference := stored.get(key):
                if entity := registry.async_get(reference):
                    suggested[key] = entity.entity_id
                elif reference.startswith("sensor."):
                    suggested[key] = reference

        for mode, key in _PRESET_SECTIONS.items():
            defaults = DEFAULT_PRESETS[mode] | stored.get(key, {})
            fields[vol.Required(key)] = section(
                self.add_suggested_values_to_schema(
                    vol.Schema(
                        {vol.Required(preset): temperature for preset in defaults}
                    ),
                    {
                        preset: min(high, max(low, value))
                        for preset, value in defaults.items()
                    },
                ),
                {"collapsed": False},
            )
        if driver_has_beep:
            fields[vol.Optional(CONF_BEEP)] = BooleanSelector()
            suggested[CONF_BEEP] = driver.options[MIDEA_BEEP_OPTION]

        return self.async_show_form(
            step_id="init",
            data_schema=self.add_suggested_values_to_schema(
                vol.Schema(fields), suggested | (user_input or {})
            ),
            errors=errors,
        )
