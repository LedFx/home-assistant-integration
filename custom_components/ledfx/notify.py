"""Shows messages on the lights that are a matrix."""

from typing import Final, override

from homeassistant.components.notify import NotifyEntity
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .api import Virtual
from .coordinator import LedFxConfigEntry, LedFxCoordinator, LedFxData
from .entity import LedFxLightEntity, async_follow
from .helpers import errors_for_people

PARALLEL_UPDATES = 0

_TEXT_EFFECT: Final = "texter2d"
# Its default font, of which each letter is as wide as it is high. It is made for 8
# pixels, so on a matrix with 16 rows or more the letters take half of the height.
_LARGE_FROM_ROWS: Final = 16
_LETTERS_PER_SECOND: Final = 3
# In halves of the matrix's width a second. LedFx takes no more.
_FASTEST: Final = 3.0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: LedFxConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add one for each matrix, also for those that come later."""
    async_follow(
        entry,
        async_add_entities,
        _matrices,
        lambda virtual_id: LedFxMessage(entry.runtime_data, virtual_id),
    )


def _is_matrix(virtual: Virtual) -> bool:
    return virtual["config"]["rows"] > 1


def _matrices(data: LedFxData) -> list[str]:
    return [
        virtual_id
        for virtual_id, virtual in data.virtuals.items()
        if _is_matrix(virtual)
    ]


def _size(virtual: Virtual) -> tuple[int, int]:
    """Return how wide and how high the picture is that somebody sees."""
    rows = virtual["config"]["rows"]
    columns = max(1, virtual["pixel_count"] // rows)
    return (rows, columns) if virtual["config"]["rotate"] % 2 else (columns, rows)


class LedFxMessage(LedFxLightEntity, NotifyEntity):
    """Lets a text scroll through once, and then brings back what ran before."""

    _attr_translation_key = "message"

    def __init__(self, coordinator: LedFxCoordinator, virtual_id: str) -> None:
        """Set up the entity."""
        super().__init__(coordinator, virtual_id, f"{virtual_id}_message")

    @callback
    @override
    def _handle_coordinator_update(self) -> None:
        virtual = self.coordinator.data.virtuals.get(self.virtual_id)
        if virtual and not _is_matrix(virtual):  # somebody made a strip of it
            er.async_get(self.hass).async_remove(self.entity_id)
            return
        super()._handle_coordinator_update()

    @override
    async def async_send_message(self, message: str, title: str | None = None) -> None:
        """Show a message. A light that is off goes on for it."""
        self.raise_if_all_lights_are_off()
        text = " ".join(message.split())
        width, height = _size(self.virtual)
        percent = 50 if height >= _LARGE_FROM_ROWS else 100
        letter = height * percent / 100
        speed = min(_FASTEST, _LETTERS_PER_SECOND * letter / (width / 2))
        async with errors_for_people():
            await self.coordinator.client.start_effect(
                self.virtual_id,
                _TEXT_EFFECT,
                {"text": text, "height_percent": percent, "speed_option_1": speed},
                restore_after_s=(width + len(text) * letter) / (speed * width / 2),
            )
        await self.coordinator.async_refresh_virtual(self.virtual_id)
