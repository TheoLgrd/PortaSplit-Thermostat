"""Configure sources and separate heating and cooling presets."""

from typing import Any

import voluptuous as vol
from homeassistant.components.climate import ATTR_FAN_MODES, ATTR_HVAC_MODES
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
    ABSENCE_ACTIONS,
    ABSENCE_TURN_OFF,
    CONF_BEEP,
    CONF_BOOST_MINUTES,
    CONF_COOL,
    CONF_CORRECTION,
    CONF_DISPLAY,
    CONF_ENERGY_PRICE,
    CONF_HEAT,
    CONF_INDOOR,
    CONF_KEEP_ION,
    CONF_KEEP_SWING,
    CONF_LOCK,
    CONF_MIDEA,
    CONF_NIGHT_FAN_MODE,
    CONF_NIGHT_SILENT,
    CONF_OUTDOOR,
    CONF_PAUSE_ENABLED,
    CONF_PAUSE_END,
    CONF_PAUSE_START,
    CONF_PRESENCE_ACTION,
    CONF_PRESENCE_ENTITY,
    CONF_WINDOW_CLOSE_SECONDS,
    CONF_WINDOW_OPEN_SECONDS,
    CONF_WINDOWS,
    DEFAULT_BOOST_MINUTES,
    DEFAULT_CORRECTION,
    DEFAULT_NIGHT_FAN_MODE,
    DEFAULT_PAUSE_END,
    DEFAULT_PAUSE_START,
    DEFAULT_PRESETS,
    DEFAULT_WINDOW_CLOSE_SECONDS,
    DEFAULT_WINDOW_OPEN_SECONDS,
    DISPLAY_FOLLOW,
    DOMAIN,
    MIDEA_BEEP_OPTION,
    MIDEA_DOMAIN,
    NIGHT_FAN_MODES,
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
_PRESENCE_DOMAINS = ("switch", "input_boolean", "binary_sensor")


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


def _number(low: float, high: float, unit: str, step: float = 1) -> NumberSelector:
    return NumberSelector(
        NumberSelectorConfig(
            min=low,
            max=high,
            step=step,
            unit_of_measurement=unit,
            mode=NumberSelectorMode.BOX,
        )
    )


class PortaSplitOptionsFlow(OptionsFlowWithReload):
    """Edit one category of options without replacing the others."""

    async def async_step_init(self, _user_input=None) -> ConfigFlowResult:
        return self.async_show_menu(
            step_id="init",
            menu_options=[
                "sensors",
                "presets",
                "device_controls",
                "energy",
                "daily_pause",
                "windows",
                "presence",
            ],
        )

    def _save(
        self, updates: dict[str, Any], *, remove: tuple[str, ...] = ()
    ) -> ConfigFlowResult:
        options = dict(self.config_entry.options)
        for key in remove:
            options.pop(key, None)
        return self.async_create_entry(title="", data=options | updates)

    def _form(
        self,
        step_id: str,
        fields: dict,
        suggested: dict[str, Any] | None = None,
        *,
        errors: dict[str, str] | None = None,
    ) -> ConfigFlowResult:
        return self.async_show_form(
            step_id=step_id,
            data_schema=self.add_suggested_values_to_schema(
                vol.Schema(fields),
                dict(self.config_entry.options) | (suggested or {}),
            ),
            errors=errors,
        )

    async def async_step_sensors(self, user_input=None) -> ConfigFlowResult:
        """Edit the temperature sources and the correction limit."""
        midea = Midea(self.hass, self.config_entry)
        keys = (CONF_INDOOR, CONF_OUTDOOR)
        if user_input is not None:
            return self._save(
                _sensor_references(midea.registry, user_input)
                | {CONF_CORRECTION: user_input[CONF_CORRECTION]},
                remove=keys,
            )
        return self._form(
            "sensors",
            {
                **_SENSORS,
                vol.Required(CONF_CORRECTION, default=DEFAULT_CORRECTION): _number(
                    0, 4, "°C", TEMP_STEP
                ),
            },
            {
                key: midea.resolve_entity_id(reference)
                if (reference := midea.options.get(key))
                else None
                for key in keys
            },
        )

    async def async_step_presets(self, user_input=None) -> ConfigFlowResult:
        """Edit the heating and cooling profiles and the Night and Boost options."""
        if user_input is not None:
            return self._save(user_input)
        midea = Midea(self.hass, self.config_entry)
        low, high = midea.limits
        fields = {}
        for mode, key in _PRESET_SECTIONS.items():
            defaults = DEFAULT_PRESETS[mode] | midea.options.get(key, {})
            fields[vol.Required(key)] = section(
                self.add_suggested_values_to_schema(
                    vol.Schema(
                        {
                            vol.Required(preset): _number(low, high, "°C", TEMP_STEP)
                            for preset in DEFAULT_PRESETS[mode]
                        }
                    ),
                    {
                        preset: min(high, max(low, value))
                        for preset, value in defaults.items()
                    },
                ),
                {"collapsed": False},
            )
        fields[vol.Required(CONF_BOOST_MINUTES, default=DEFAULT_BOOST_MINUTES)] = (
            _number(1, 180, "min")
        )
        fan_modes = midea.attrs.get(ATTR_FAN_MODES) or ()
        selected_fan_mode = midea.options.get(CONF_NIGHT_FAN_MODE)
        night_fan_modes = [
            mode
            for mode in NIGHT_FAN_MODES
            if mode in fan_modes or mode == selected_fan_mode
        ]
        fields[vol.Required(CONF_NIGHT_FAN_MODE, default=DEFAULT_NIGHT_FAN_MODE)] = (
            SelectSelector(
                SelectSelectorConfig(
                    options=[DEFAULT_NIGHT_FAN_MODE, *night_fan_modes],
                    translation_key="night_fan_mode",
                )
            )
        )
        fields[vol.Required(CONF_NIGHT_SILENT, default=False)] = BooleanSelector()
        return self._form("presets", fields)

    async def async_step_device_controls(self, user_input=None) -> ConfigFlowResult:
        """Edit command priority and appliance preferences."""
        driver = Midea(self.hass, self.config_entry).driver_entry
        beep_supported = driver is not None and MIDEA_BEEP_OPTION in driver.options
        if user_input is not None:
            options = user_input.copy()
            beep = options.pop(CONF_BEEP, None)
            if (
                beep_supported
                and beep is not None
                and beep != driver.options[MIDEA_BEEP_OPTION]
            ):
                self.hass.config_entries.async_update_entry(
                    driver, options={**driver.options, MIDEA_BEEP_OPTION: beep}
                )
                self.hass.config_entries.async_schedule_reload(driver.entry_id)
            return self._save(options)

        fields = {
            vol.Required(CONF_LOCK, default=False): BooleanSelector(),
            vol.Required(CONF_KEEP_SWING, default=False): BooleanSelector(),
            vol.Required(CONF_KEEP_ION, default=False): BooleanSelector(),
            vol.Required(CONF_DISPLAY, default=DISPLAY_FOLLOW): SelectSelector(
                SelectSelectorConfig(
                    options=[DISPLAY_FOLLOW, "on", "off"],
                    translation_key="display_mode",
                )
            ),
        }
        suggested = {}
        if beep_supported:
            fields[vol.Optional(CONF_BEEP)] = BooleanSelector()
            suggested[CONF_BEEP] = driver.options[MIDEA_BEEP_OPTION]
        return self._form("device_controls", fields, suggested)

    async def async_step_energy(self, user_input=None) -> ConfigFlowResult:
        """Set the optional price for estimating electricity costs."""
        if user_input is not None:
            return self._save(user_input, remove=(CONF_ENERGY_PRICE,))
        return self._form(
            "energy",
            {
                vol.Optional(CONF_ENERGY_PRICE): NumberSelector(
                    NumberSelectorConfig(
                        min=0,
                        step="any",
                        unit_of_measurement=f"{self.hass.config.currency}/kWh",
                        mode=NumberSelectorMode.BOX,
                    )
                )
            },
        )

    async def async_step_daily_pause(self, user_input=None) -> ConfigFlowResult:
        """Edit the daily pause without touching window and presence settings."""
        errors = {}
        if user_input is not None:
            user_input = user_input.copy()
            for key in (CONF_PAUSE_START, CONF_PAUSE_END):
                user_input[key] = (
                    cv.time(user_input[key])
                    .replace(
                        tzinfo=None,
                        microsecond=0,
                    )
                    .isoformat()
                )
            if (
                user_input[CONF_PAUSE_ENABLED]
                and user_input[CONF_PAUSE_START] == user_input[CONF_PAUSE_END]
            ):
                errors["base"] = "pause_same_time"
            else:
                return self._save(user_input)
        return self._form(
            "daily_pause",
            {
                vol.Required(CONF_PAUSE_ENABLED, default=False): BooleanSelector(),
                vol.Required(
                    CONF_PAUSE_START, default=DEFAULT_PAUSE_START
                ): TimeSelector(),
                vol.Required(CONF_PAUSE_END, default=DEFAULT_PAUSE_END): TimeSelector(),
            },
            user_input,
            errors=errors,
        )

    async def async_step_windows(self, user_input=None) -> ConfigFlowResult:
        """Edit window contacts and delays."""
        midea = Midea(self.hass, self.config_entry)
        if user_input is not None:
            return self._save(
                user_input
                | {
                    CONF_WINDOWS: sorted(
                        {
                            _stable_reference(midea.registry, reference)
                            for reference in user_input.get(CONF_WINDOWS, ())
                        }
                    ),
                },
            )
        return self._form(
            "windows",
            {
                vol.Optional(CONF_WINDOWS): _WINDOW_SENSORS,
                vol.Required(
                    CONF_WINDOW_OPEN_SECONDS, default=DEFAULT_WINDOW_OPEN_SECONDS
                ): _number(0, 1800, "s"),
                vol.Required(
                    CONF_WINDOW_CLOSE_SECONDS, default=DEFAULT_WINDOW_CLOSE_SECONDS
                ): _number(0, 1800, "s"),
            },
            {
                CONF_WINDOWS: [
                    entity_id
                    for reference in midea.window_references
                    if (entity_id := midea.resolve_entity_id(reference))
                ],
            },
        )

    async def async_step_presence(self, user_input=None) -> ConfigFlowResult:
        """Choose a presence signal and what to do while it is off."""
        midea = Midea(self.hass, self.config_entry)
        selected = (
            midea.resolve_entity_id(midea.presence_reference)
            if midea.presence_reference
            else None
        )
        errors = {}
        if user_input is not None:
            selected = user_input.get(CONF_PRESENCE_ENTITY)
            registered = midea.registry.async_get(selected) if selected else None
            if selected and (
                selected.partition(".")[0] not in _PRESENCE_DOMAINS
                or (registered and registered.platform in (DOMAIN, MIDEA_DOMAIN))
            ):
                errors[CONF_PRESENCE_ENTITY] = "invalid_presence_entity"
            else:
                updates = {CONF_PRESENCE_ACTION: user_input[CONF_PRESENCE_ACTION]}
                if selected:
                    updates[CONF_PRESENCE_ENTITY] = _stable_reference(
                        midea.registry, selected
                    )
                return self._save(updates, remove=(CONF_PRESENCE_ENTITY,))
        return self._form(
            "presence",
            {
                vol.Optional(CONF_PRESENCE_ENTITY): EntitySelector(
                    EntitySelectorConfig(filter={"domain": list(_PRESENCE_DOMAINS)})
                ),
                vol.Required(
                    CONF_PRESENCE_ACTION, default=ABSENCE_TURN_OFF
                ): SelectSelector(
                    SelectSelectorConfig(
                        options=list(ABSENCE_ACTIONS), translation_key="presence_action"
                    )
                ),
            },
            dict(user_input or {}) | {CONF_PRESENCE_ENTITY: selected},
            errors=errors,
        )
