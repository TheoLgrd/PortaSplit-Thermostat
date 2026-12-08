"""Constants for the PortaSplit thermostat."""

from homeassistant.components.climate import (
    FAN_LOW,
    PRESET_AWAY,
    PRESET_BOOST,
    PRESET_COMFORT,
    PRESET_ECO,
    PRESET_NONE,
    PRESET_SLEEP,
    HVACMode,
)

DOMAIN = "portasplit_thermostat"
MIDEA_DOMAIN = "midea_ac"

CONF_MIDEA = "midea"
CONF_INDOOR = "indoor_sensor"
CONF_OUTDOOR = "outdoor_sensor"
CONF_HEAT = "heat_presets"
CONF_COOL = "cool_presets"
CONF_CORRECTION = "max_correction"
CONF_BEEP = "beep"
CONF_LOCK = "lock_controls"
CONF_DISPLAY = "display_mode"
CONF_KEEP_SWING = "keep_swing"
CONF_KEEP_ION = "keep_ion"
CONF_ENERGY_PRICE = "energy_price"
CONF_PAUSE_ENABLED = "pause_enabled"
CONF_PAUSE_START = "pause_start"
CONF_PAUSE_END = "pause_end"
CONF_BOOST_MINUTES = "boost_minutes"
CONF_NIGHT_FAN_MODE = "night_fan_mode"
CONF_NIGHT_SILENT = "night_silent"
CONF_PRESENCE_ENTITY = "presence_entity"
CONF_PRESENCE_ACTION = "presence_action"
CONF_WINDOWS = "window_sensors"
CONF_WINDOW_OPEN_SECONDS = "window_open_seconds"
CONF_WINDOW_CLOSE_SECONDS = "window_close_seconds"
MIDEA_BEEP_OPTION = "prompt_tone"
PRESET_IECO = "ieco"
DISPLAY_FOLLOW = "follow"
DEFAULT_NIGHT_FAN_MODE = "follow"
NIGHT_FAN_MODES = (FAN_LOW, "silent")
ABSENCE_TURN_OFF = "off"
ABSENCE_PRESETS = (PRESET_AWAY, PRESET_ECO, PRESET_COMFORT, PRESET_SLEEP)
ABSENCE_ACTIONS = (ABSENCE_TURN_OFF, *ABSENCE_PRESETS)
DEFAULT_PAUSE_START = "02:00:00"
DEFAULT_PAUSE_END = "03:00:00"

THERMAL_MODES = (HVACMode.HEAT, HVACMode.COOL)
WINDOW_PAUSE_MODES = (*THERMAL_MODES, HVACMode.AUTO)
HVAC_MODES = (
    *THERMAL_MODES,
    HVACMode.AUTO,
    HVACMode.DRY,
    HVACMode.FAN_ONLY,
    HVACMode.OFF,
)
DEFAULT_MANUAL = {HVACMode.HEAT: 20.0, HVACMode.COOL: 25.0}
DEFAULT_PRESETS = {
    HVACMode.HEAT: {
        PRESET_AWAY: 16.0,
        PRESET_ECO: 18.0,
        PRESET_COMFORT: 20.0,
        PRESET_BOOST: 22.0,
        PRESET_SLEEP: 17.0,
    },
    HVACMode.COOL: {
        PRESET_AWAY: 29.0,
        PRESET_ECO: 27.0,
        PRESET_COMFORT: 25.0,
        PRESET_BOOST: 22.0,
        PRESET_SLEEP: 26.0,
    },
}
PRESET_MODES = [PRESET_NONE, *DEFAULT_PRESETS[HVACMode.HEAT]]

DEFAULT_CORRECTION = 2.0
DEFAULT_BOOST_MINUTES = 30
DEFAULT_WINDOW_OPEN_SECONDS = 120
DEFAULT_WINDOW_CLOSE_SECONDS = 180
MIN_TEMP = 16.0
MAX_TEMP = 30.0
TEMP_STEP = 0.5
CORRECTION_INTERVAL = 120
