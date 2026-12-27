"""Buttons of LedFx: to the next and the previous scene of a playlist."""

from typing import Literal, override

from homeassistant.components.button import ButtonEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import LedFxConfigEntry, LedFxCoordinator
from .entity import LedFxPlayerEntity
from .helpers import errors_for_people

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: LedFxConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the buttons."""
    async_add_entities(
        [
            LedFxOtherScene(entry.runtime_data, "next"),
            LedFxOtherScene(entry.runtime_data, "previous"),
        ]
    )


class LedFxOtherScene(LedFxPlayerEntity, ButtonEntity):
    """Goes to another scene of the playlist that plays."""

    def __init__(
        self, coordinator: LedFxCoordinator, which: Literal["next", "previous"]
    ) -> None:
        """Set up the button."""
        super().__init__(coordinator, f"{which}_scene")
        self._which = which
        self._attr_translation_key = f"{which}_scene"

    @override
    async def async_press(self) -> None:
        """Go there. The change of the lights comes with LedFx's notices."""
        self.raise_if_all_lights_are_off()
        async with errors_for_people():
            await self.coordinator.client.control_playlist(self._which)
