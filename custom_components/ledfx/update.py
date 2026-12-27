"""Whether there is a newer LedFx."""

from typing import override

from homeassistant.components.update import UpdateEntity, UpdateEntityFeature
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .api import Release
from .coordinator import LedFxConfigEntry
from .entity import LedFxEntity

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: LedFxConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the entity, unless Home Assistant has one for the LedFx app already."""
    if entry.runtime_data.data.update["installation"] != "home_assistant":
        async_add_entities([LedFxNewer(entry.runtime_data, "update")])


class LedFxNewer(LedFxEntity, UpdateEntity):
    """What LedFx knows of a newer one.

    LedFx looks for one only if somebody allowed it, so nothing here makes it look.
    """

    _attr_supported_features = UpdateEntityFeature.RELEASE_NOTES
    _attr_title = "LedFx"
    _attr_translation_key = "update"

    def _latest(self) -> Release | None:
        return self.coordinator.data.update["latest"]

    @property
    @override
    def installed_version(self) -> str:
        return self.coordinator.data.update["current_version"]

    @property
    @override
    def latest_version(self) -> str | None:
        latest = self._latest()
        return latest["version"] if latest else None

    @property
    @override
    def release_url(self) -> str | None:
        latest = self._latest()
        return latest["url"] if latest else None

    @override
    def version_is_newer(self, latest_version: str, installed_version: str) -> bool:
        """LedFx has compared them, and knows how it counts its versions."""
        return self.coordinator.data.update["status"] == "available"

    @override
    async def async_release_notes(self) -> str | None:
        """Return what is new, as LedFx got it with the version."""
        latest = self._latest()
        return latest["notes"] if latest else None
