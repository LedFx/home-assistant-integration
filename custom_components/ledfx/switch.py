"""The switch for all lights of LedFx at once."""

from typing import Any, override

from homeassistant.components.switch import SwitchEntity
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
    """Add the switch."""
    async_add_entities([LedFxAllLights(entry.runtime_data, "all_lights")])


class LedFxAllLights(LedFxEntity, SwitchEntity):
    """Off makes all lights dark. What runs on them goes on, and shows again."""

    _attr_translation_key = "all_lights"

    @property
    @override
    def is_on(self) -> bool:
        return not self.coordinator.data.system["lights_off"]

    @override
    async def async_turn_on(self, **kwargs: Any) -> None:
        """Show again what the lights run."""
        await self._set_lights_off(False)

    @override
    async def async_turn_off(self, **kwargs: Any) -> None:
        """Make all lights dark."""
        await self._set_lights_off(True)

    async def _set_lights_off(self, off: bool) -> None:
        async with errors_for_people():
            await self.coordinator.client.set_lights_off(off)
        await self.coordinator.async_refresh_resource("system")
