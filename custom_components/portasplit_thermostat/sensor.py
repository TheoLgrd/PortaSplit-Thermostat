"""Attribute Midea's measured electrical consumption to thermostat presets."""

from collections.abc import Callable
from datetime import datetime, timedelta
from time import monotonic

from homeassistant.components.climate import ATTR_PRESET_MODE, PRESET_NONE, HVACMode
from homeassistant.components.sensor import (
    RestoreSensor,
    SensorDeviceClass,
    SensorStateClass,
)
from homeassistant.const import UnitOfEnergy
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.event import async_track_time_interval

from . import PortaSplitConfigEntry
from .const import CONF_ENERGY_PRICE, DOMAIN, PRESET_MODES
from .midea import Midea, finite_number

_WATT_SECONDS_PER_KWH = 3_600_000
_METER_INTERVAL = timedelta(minutes=1)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: PortaSplitConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add counters when the Midea driver exposes a power sensor."""
    midea = entry.runtime_data
    if midea.power_sensor_id is None:
        return
    meter = PresetPowerMeter(midea, entry.entry_id)
    entry.async_on_unload(
        midea.async_watch(meter.async_source_changed, extra_entities=meter.entity_ids)
    )
    entry.async_on_unload(
        async_track_time_interval(hass, meter.async_tick, _METER_INTERVAL)
    )
    sensors = [PresetConsumptionSensor(meter, preset) for preset in PRESET_MODES]
    if (price := entry.options.get(CONF_ENERGY_PRICE)) is not None:
        sensors.extend(
            PresetConsumptionSensor(meter, preset, price, hass.config.currency)
            for preset in PRESET_MODES
        )
    async_add_entities(sensors)


class PresetPowerMeter:
    """Integrate each power reading until it changes or the active preset changes."""

    def __init__(self, midea: Midea, entry_id: str) -> None:
        self.midea = midea
        self.entry_id = entry_id
        self.listeners: dict[str, set[Callable[[float], None]]] = {
            preset: set() for preset in PRESET_MODES
        }
        self._sample: tuple[str | None, float | None] = (None, None)
        self._sample_time = monotonic()

    def entity_ids(self) -> tuple[str | None, str | None]:
        """Resolve the thermostat and power source through registry renames."""
        thermostat = self.midea.registry.async_get_entity_id(
            "climate", DOMAIN, self.entry_id
        )
        return thermostat, self.midea.power_sensor_id

    @callback
    def async_source_changed(self) -> None:
        self._update(force=False)

    @callback
    def async_tick(self, _now: datetime) -> None:
        self._update(force=True)

    @callback
    def _update(self, *, force: bool) -> None:
        thermostat = self.midea.state(self.entity_ids()[0])
        preset = None
        if thermostat is not None and thermostat.state != HVACMode.OFF:
            selected = thermostat.attributes.get(ATTR_PRESET_MODE)
            preset = selected if selected in PRESET_MODES else PRESET_NONE
        sample = (preset, self.midea.power_watts)
        if not force and sample == self._sample:
            return

        now = monotonic()
        previous_preset, previous_watts = self._sample
        elapsed = now - self._sample_time
        self._sample = sample
        self._sample_time = now
        if previous_preset is not None and previous_watts:
            energy = previous_watts * elapsed / _WATT_SECONDS_PER_KWH
            for listener in self.listeners[previous_preset]:
                listener(energy)


class PresetConsumptionSensor(RestoreSensor):
    """Keep a cumulative energy or cost total for a single preset."""

    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(
        self,
        meter: PresetPowerMeter,
        preset: str,
        price: float = 1.0,
        currency: str | None = None,
    ) -> None:
        self._meter = meter
        self._preset = preset
        self._price = price
        self._attr_device_info = meter.midea.device_info
        self._attr_native_value = 0.0
        if currency is None:
            kind = "energy"
            self._attr_device_class = SensorDeviceClass.ENERGY
            self._attr_state_class = SensorStateClass.TOTAL_INCREASING
            self._attr_native_unit_of_measurement = UnitOfEnergy.KILO_WATT_HOUR
            self._attr_suggested_display_precision = 3
        else:
            kind = "cost"
            self._attr_device_class = SensorDeviceClass.MONETARY
            self._attr_state_class = SensorStateClass.TOTAL
            self._attr_native_unit_of_measurement = currency
            self._attr_suggested_display_precision = 2
        self._attr_translation_key = f"{kind}_{preset}"
        self._attr_unique_id = f"{meter.entry_id}-{self._attr_translation_key}"

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        data = await self.async_get_last_sensor_data()
        if data and data.native_unit_of_measurement == self.native_unit_of_measurement:
            total = finite_number(data.native_value)
            if total is not None and total >= 0:
                self._attr_native_value = total
        listeners = self._meter.listeners[self._preset]
        listeners.add(self._async_add_energy)
        self.async_on_remove(lambda: listeners.discard(self._async_add_energy))

    @callback
    def _async_add_energy(self, energy: float) -> None:
        if amount := energy * self._price:
            self._attr_native_value += amount
            self.async_write_ha_state()
