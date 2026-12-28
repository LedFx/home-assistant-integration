"""Choices of LedFx: a preset for each light, the playlist, and the sound input."""

from typing import TYPE_CHECKING, Final, override

from homeassistant.components.select import DOMAIN as SELECT_DOMAIN, SelectEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .api import Preset
from .coordinator import LedFxConfigEntry, LedFxCoordinator
from .entity import LedFxEntity, LedFxLightEntity, async_follow, object_id_of
from .helpers import errors_for_people, id_of_name, unique_names

PARALLEL_UPDATES = 0

# The choice while no playlist plays. A playlist that is called so gets a number.
_NO_PLAYLIST: Final = "none"


async def async_setup_entry(
    hass: HomeAssistant,
    entry: LedFxConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add what LedFx has once, and a preset for each light."""
    async_add_entities(
        [
            LedFxPlaylist(entry.runtime_data, "playlist"),
            LedFxSoundInput(entry.runtime_data, "sound_input"),
        ]
    )
    async_follow(
        entry,
        async_add_entities,
        lambda data: data.virtuals,
        lambda virtual_id: LedFxPreset(entry.runtime_data, virtual_id),
    )


class LedFxPreset(LedFxLightEntity, SelectEntity):
    """The preset of the effect that a light runs."""

    _attr_translation_key = "preset"

    def __init__(self, coordinator: LedFxCoordinator, virtual_id: str) -> None:
        """Set up the select."""
        super().__init__(coordinator, virtual_id, f"{virtual_id}_preset")
        self.entity_id = f"{SELECT_DOMAIN}.{object_id_of(self.virtual)}_preset"

    def _presets(self) -> list[Preset]:
        effect = self.virtual["effect"]
        if effect is None:
            return []
        return self.coordinator.data.presets.get(effect["type"], [])

    def _names(self) -> dict[str, str]:
        """Return the names of the presets by their ids."""
        return unique_names(
            (preset["id"], preset["name"]) for preset in self._presets()
        )

    @property
    @override
    def available(self) -> bool:
        return super().available and bool(self._presets())

    @property
    @override
    def options(self) -> list[str]:
        return list(self._names().values())

    @property
    @override
    def current_option(self) -> str | None:
        preset_id = self.virtual["matching_preset_id"]
        return self._names().get(preset_id) if preset_id else None

    @override
    async def async_select_option(self, option: str) -> None:
        """Start the effect with the settings of a preset."""
        self.raise_if_all_lights_are_off()
        effect = self.virtual["effect"]
        preset_id = id_of_name(self._names(), option)
        if TYPE_CHECKING:
            # Home Assistant takes only one of the options, and they need an effect.
            assert effect is not None
            assert preset_id is not None
        async with errors_for_people():
            await self.coordinator.client.apply_preset(
                self.virtual_id, effect["type"], preset_id
            )
        await self.coordinator.async_refresh_virtual(self.virtual_id)


class LedFxPlaylist(LedFxEntity, SelectEntity):
    """The playlist that plays."""

    _attr_translation_key = "playlist"

    def _names(self) -> dict[str, str]:
        """Return the names of the playlists by their ids, after the one for none."""
        playlists = self.coordinator.data.playlists.values()
        return unique_names(
            [
                (_NO_PLAYLIST, _NO_PLAYLIST),
                *((playlist["id"], playlist["name"]) for playlist in playlists),
            ]
        )

    @property
    @override
    def options(self) -> list[str]:
        return list(self._names().values())

    @property
    @override
    def current_option(self) -> str | None:
        plays = self.coordinator.data.player["playlist_id"]
        return self._names().get(plays or _NO_PLAYLIST)

    @override
    async def async_select_option(self, option: str) -> None:
        """Start a playlist, or end the one that plays."""
        playlist_id = id_of_name(self._names(), option)
        if TYPE_CHECKING:
            assert playlist_id is not None  # Home Assistant takes only the options
        client = self.coordinator.client
        if playlist_id == _NO_PLAYLIST:
            async with errors_for_people():
                await client.control_playlist("stop")
        else:
            self.raise_if_all_lights_are_off()
            async with errors_for_people():
                await client.start_playlist(playlist_id)
        await self.coordinator.async_refresh_resource("playlist_player")


class LedFxSoundInput(LedFxEntity, SelectEntity):
    """Where LedFx hears the music."""

    _attr_entity_category = EntityCategory.CONFIG
    _attr_translation_key = "sound_input"

    def _names(self) -> dict[str, str]:
        """Return the names of the inputs by their ids."""
        return unique_names(
            [
                (sound_input["id"], sound_input["name"])
                for sound_input in self.coordinator.data.audio["items"]
            ]
        )

    @property
    @override
    def options(self) -> list[str]:
        return list(self._names().values())

    @property
    @override
    def current_option(self) -> str | None:
        # None until LedFx first opens an input. It then keeps the one it took.
        chosen = self.coordinator.data.audio["chosen_id"]
        return self._names().get(chosen) if chosen else None

    @override
    async def async_select_option(self, option: str) -> None:
        """Listen to another input."""
        input_id = id_of_name(self._names(), option)
        if TYPE_CHECKING:
            assert input_id is not None  # Home Assistant takes only the options
        async with errors_for_people():
            await self.coordinator.client.choose_audio_input(input_id)
        await self.coordinator.async_refresh_resource("audio_device")
