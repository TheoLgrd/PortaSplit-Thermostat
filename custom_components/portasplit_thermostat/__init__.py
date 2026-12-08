"""Home Assistant thermostat for a Midea PortaSplit heat pump."""

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryNotReady

from .const import DOMAIN
from .midea import Midea

PLATFORMS = (Platform.CLIMATE, Platform.SWITCH, Platform.SENSOR)

type PortaSplitConfigEntry = ConfigEntry[Midea]


async def async_setup_entry(hass: HomeAssistant, entry: PortaSplitConfigEntry) -> bool:
    """Set up the thermostat, iECO switch, and consumption sensors."""
    midea = Midea(hass, entry)
    if not (driver := midea.driver_entry) or driver.disabled_by is not None:
        raise ConfigEntryNotReady(
            translation_domain=DOMAIN, translation_key="midea_not_configured"
        )
    entry.runtime_data = midea
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: PortaSplitConfigEntry) -> bool:
    """Unload the thermostat without sending a command to the appliance."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
