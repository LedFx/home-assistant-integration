"""The switches of LedFx: for all lights at once, and for its playlists."""

from abc import abstractmethod
from typing import Any, override

from homeassistant.components.switch import SwitchEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import LedFxConfigEntry
from .entity import LedFxEntity, LedFxPlayerEntity
from .helpers import errors_for_people

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: LedFxConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the switches."""
    async_add_entities(
        [
            LedFxAllLights(entry.runtime_data, "all_lights"),
            LedFxSending(entry.runtime_data, "send_to_the_lights"),
            LedFxPausePlaylist(entry.runtime_data, "pause_playlist"),
            LedFxChangesInSilence(entry.runtime_data, "changes_in_silence"),
        ]
    )


class LedFxSwitch(LedFxEntity, SwitchEntity):
    """A switch for LedFx itself."""

    _resource = "system"  # what of LedFx says whether it is on

    @abstractmethod
    async def _set(self, on: bool) -> None:
        """Ask LedFx for it."""

    async def _set_and_show(self, on: bool) -> None:
        async with errors_for_people():
            await self._set(on)
        await self.coordinator.async_refresh_resource(self._resource)

    @override
    async def async_turn_on(self, **kwargs: Any) -> None:
        """Turn it on."""
        await self._set_and_show(True)

    @override
    async def async_turn_off(self, **kwargs: Any) -> None:
        """Turn it off."""
        await self._set_and_show(False)


class LedFxAllLights(LedFxSwitch):
    """Off makes all lights dark. What runs on them goes on, and shows again."""

    _attr_translation_key = "all_lights"

    @property
    @override
    def is_on(self) -> bool:
        return not self.coordinator.data.system["lights_off"]

    @override
    async def _set(self, on: bool) -> None:
        await self.coordinator.client.set_lights_off(not on)


class LedFxSending(LedFxSwitch):
    """Off leaves the lights to themselves, or to another program."""

    _attr_translation_key = "send_to_the_lights"

    @property
    @override
    def is_on(self) -> bool:
        return not self.coordinator.data.system["sending_paused"]

    @override
    async def _set(self, on: bool) -> None:
        await self.coordinator.client.set_sending_paused(not on)


class LedFxPausePlaylist(LedFxPlayerEntity, LedFxSwitch):
    """On keeps the scene that a playlist is at."""

    _attr_translation_key = "pause_playlist"
    _resource = "playlist_player"

    @property
    @override
    def is_on(self) -> bool:
        return self.coordinator.data.player["paused"]

    @override
    async def _set(self, on: bool) -> None:
        await self.coordinator.client.pause_playlist(on)


class LedFxChangesInSilence(LedFxSwitch):
    """On has LedFx change the lights once the sound has stopped, until it is back.

    What it does then, and after how long, is chosen on LedFx's page.
    """

    _attr_entity_category = EntityCategory.CONFIG
    _attr_translation_key = "changes_in_silence"
    _resource = "config"

    @property
    @override
    def is_on(self) -> bool:
        return self.coordinator.data.config["silence_scene"].get("enabled", False)

    @override
    async def _set(self, on: bool) -> None:
        await self.coordinator.client.set_changes_in_silence(on)
