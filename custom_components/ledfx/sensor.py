"""What LedFx shows, and what it hears."""

from collections.abc import Mapping
from typing import override

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.const import MAX_LENGTH_STATE_STATE
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .api import Track
from .coordinator import LedFxConfigEntry, LedFxCoordinator
from .entity import LedFxEntity
from .helpers import unique_names

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: LedFxConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the sensors."""
    async_add_entities(
        [
            LedFxSceneThatShows(entry.runtime_data),
            LedFxSong(entry.runtime_data, "song"),
        ]
    )


class LedFxSceneThatShows(LedFxEntity, SensorEntity):
    """The scene that the lights show, whoever started it."""

    _attr_device_class = SensorDeviceClass.ENUM
    _attr_translation_key = "scene"

    def __init__(self, coordinator: LedFxCoordinator) -> None:
        """Set up the sensor."""
        super().__init__(coordinator, "scene")
        self._active: set[str] = set()
        self._last: str | None = None
        self._follow_scenes()

    def _follow_scenes(self) -> None:
        """Keep the one that came last: scenes for other lights can show together."""
        active = [
            scene["id"]
            for scene in self.coordinator.data.scenes.values()
            if scene["active"]
        ]
        new = [scene_id for scene_id in active if scene_id not in self._active]
        if new or self._last not in active:
            self._last = next(reversed(new or active), None)
        self._active = set(active)

    @callback
    @override
    def _handle_coordinator_update(self) -> None:
        self._follow_scenes()
        super()._handle_coordinator_update()

    def _names(self) -> dict[str, str]:
        """Return the names of the scenes by their ids."""
        return unique_names(
            (scene["id"], scene["name"])
            for scene in self.coordinator.data.scenes.values()
        )

    @property
    @override
    def options(self) -> list[str]:
        return list(self._names().values())

    @property
    @override
    def native_value(self) -> str | None:
        if self._last is None or self.coordinator.data.system["lights_off"]:
            return None
        return self._names().get(self._last)


class LedFxSong(LedFxEntity, SensorEntity):
    """The song that plays, if a player tells LedFx."""

    _attr_translation_key = "song"

    def _track(self) -> Track | None:
        track = self.coordinator.data.track
        return None if track is None or track["is_playing"] is False else track

    @property
    @override
    def native_value(self) -> str | None:
        track = self._track()
        title = track["title"] if track else None
        return title[:MAX_LENGTH_STATE_STATE] if title else None

    @property
    @override
    def extra_state_attributes(self) -> Mapping[str, str | None]:
        track = self._track()
        return {
            "artist": track["artist"] if track else None,
            "album": track["album"] if track else None,
        }
