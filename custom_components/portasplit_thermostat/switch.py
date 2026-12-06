"""Expose the Midea iECO program as a cooling-only switch."""

from typing import Any

from homeassistant.components.climate import (
    ATTR_PRESET_MODE,
    ATTR_PRESET_MODES,
    PRESET_NONE,
    SERVICE_SET_PRESET_MODE,
    HVACMode,
)
from homeassistant.components.switch import SwitchEntity
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import PortaSplitConfigEntry
from .const import DOMAIN, PRESET_IECO
from .midea import Midea


async def async_setup_entry(
    hass: HomeAssistant,
    entry: PortaSplitConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the iECO control."""
    async_add_entities([PortaSplitIEco(entry.runtime_data, entry.entry_id)])


class PortaSplitIEco(SwitchEntity):
    """Control iECO when Midea Smart AC exposes it in cool mode."""

    _attr_has_entity_name = True
    _attr_translation_key = "ieco"
    _attr_should_poll = False

    def __init__(self, midea: Midea, unique_id: str) -> None:
        self._midea = midea
        self._attr_unique_id = f"{unique_id}_ieco"
        self._attr_device_info = midea.device_info

    @property
    def available(self) -> bool:
        state = self._midea.climate_state
        return bool(
            state
            and state.state == HVACMode.COOL
            and PRESET_IECO in state.attributes.get(ATTR_PRESET_MODES, ())
        )

    @property
    def is_on(self) -> bool:
        return self._midea.attrs.get(ATTR_PRESET_MODE) == PRESET_IECO

    async def async_added_to_hass(self) -> None:
        """Track the preset and operating mode of the appliance."""
        await super().async_added_to_hass()
        self.async_on_remove(self._midea.async_watch(self.async_write_ha_state))

    async def _async_set_ieco(self, enabled: bool) -> None:
        async with self._midea.lock:
            if not self.available:
                raise ServiceValidationError(
                    translation_domain=DOMAIN, translation_key="ieco_unavailable"
                )
            if enabled != self.is_on:
                await self._midea.async_call(
                    SERVICE_SET_PRESET_MODE,
                    preset_mode=PRESET_IECO if enabled else PRESET_NONE,
                )

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self._async_set_ieco(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._async_set_ieco(False)
