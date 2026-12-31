"""How bright all lights of LedFx are."""

from typing import override

from homeassistant.components.number import NumberEntity
from homeassistant.const import PERCENTAGE
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import LedFxConfigEntry
from .entity import LedFxEntity
from .helpers import errors_for_people

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: LedFxConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the number."""
    async_add_entities([LedFxBrightness(entry.runtime_data, "brightness")])


class LedFxBrightness(LedFxEntity, NumberEntity):
    """Dims all lights together, and switches none on."""

    _attr_native_max_value = 100
    _attr_native_min_value = 0
    _attr_native_step = 1
    _attr_native_unit_of_measurement = PERCENTAGE
    _attr_translation_key = "brightness"

    @property
    @override
    def native_value(self) -> int:
        return round(self.coordinator.data.config["global_brightness"] * 100)

    @override
    async def async_set_native_value(self, value: float) -> None:
        """Dim the lights."""
        async with errors_for_people():
            await self.coordinator.client.set_brightness(value / 100)
        await self.coordinator.async_refresh_resource("config")
