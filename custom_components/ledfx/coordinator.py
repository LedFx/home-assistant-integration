"""Keeps what Home Assistant shows of a LedFx up to date."""

import asyncio
from collections import defaultdict
from collections.abc import Collection, Iterable
from dataclasses import dataclass, replace
from datetime import timedelta
from typing import Final, override

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.device_registry import format_mac
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import (
    Audio,
    Changes,
    Config,
    Device,
    EffectType,
    Gradient,
    LedFxAuthError,
    LedFxClient,
    LedFxError,
    LedFxTooOldError,
    LedFxUnreachableError,
    Notice,
    Playlist,
    PlaylistPlayer,
    Preset,
    Scene,
    System,
    Track,
    Trouble,
    Update,
    Virtual,
)
from .const import DOMAIN, LOGGER, MINIMUM_LEDFX
from .helpers import entry_of

# LedFx tells of each change. This is for what might get lost all the same.
_SAFETY_NET: Final = timedelta(minutes=15)
_RECONNECT_AFTER_SECONDS: Final = 1.0
_RECONNECT_AFTER_AT_MOST_SECONDS: Final = 60.0

# What an answer raises that isn't as expected: from a LedFx that isn't released, or
# one that is much newer than this integration.
_NOT_AS_EXPECTED: Final = (AttributeError, LookupError, TypeError)

_RESOURCES: Final = frozenset(
    {
        "audio_device",
        "color",
        "config",
        "device",
        "effect",
        "gradient",
        "integration",
        "now_playing",
        "playlist",
        "playlist_player",
        "preset",
        "scene",
        "schema",
        "system",
        "update",
        "virtual",
    }
)

type LedFxConfigEntry = ConfigEntry[LedFxCoordinator]


@dataclass(frozen=True, kw_only=True)
class LedFxData:
    """What LedFx said last."""

    system: System
    config: Config
    virtuals: dict[str, Virtual]  # without the helpers of a Blender
    mac_addresses: dict[str, str]  # of what a virtual is all of, by its id
    troubles: dict[str, Trouble | None]  # by device, for those where LedFx can tell
    scenes: dict[str, Scene]
    playlists: dict[str, Playlist]
    player: PlaylistPlayer
    effect_types: dict[str, EffectType]
    presets: dict[str, list[Preset]]  # by the effect types that lights run
    colors: dict[str, str]  # values by id
    gradients: list[Gradient]
    audio: Audio
    track: Track | None  # the song
    update: Update
    mqtt_ids: list[str]  # LedFx's connections to Home Assistant through MQTT


def _lights(virtuals: Iterable[Virtual]) -> dict[str, Virtual]:
    """Return virtuals by id, without the helpers of a Blender."""
    return {
        virtual["id"]: virtual for virtual in virtuals if not virtual["blender_helper"]
    }


def _mac_addresses(devices: Iterable[Device]) -> dict[str, str]:
    """Return them by the virtuals, each only once.

    LedFx can have two devices for one WLED. With the same address, Home Assistant
    would take their two lights for one.
    """
    virtual_ids = {
        format_mac(address): virtual_id
        for device in devices
        if (virtual_id := device.get("own_virtual_id"))
        and (address := device.get("mac_address"))
    }
    return {virtual_id: address for address, virtual_id in virtual_ids.items()}


def _troubles(devices: Iterable[Device]) -> dict[str, Trouble | None]:
    """Return what is wrong with devices, for those of which LedFx knows it.

    It isn't told of one that LedFx hasn't asked yet, or that never answers, as most
    that take plain UDP.
    """
    return {
        device["id"]: trouble
        for device in devices
        if (trouble := device.get("trouble")) or device.get("contact") == "answered"
    }


def _running(virtuals: Iterable[Virtual]) -> set[str]:
    """Return the effect types that virtuals run."""
    return {effect["type"] for virtual in virtuals if (effect := virtual["effect"])}


def new_ledfx_issue_id(entry: ConfigEntry) -> str:
    """Return the id of the repair for a LedFx that was set up anew."""
    return f"new_ledfx_{entry.entry_id}"


class LedFxCoordinator(DataUpdateCoordinator[LedFxData]):
    """Reads LedFx once, and then what it says has changed."""

    config_entry: LedFxConfigEntry

    def __init__(
        self, hass: HomeAssistant, entry: LedFxConfigEntry, client: LedFxClient
    ) -> None:
        """Set up the coordinator."""
        super().__init__(
            hass,
            LOGGER,
            config_entry=entry,
            name=entry.title,
            update_interval=_SAFETY_NET,
        )
        self.client = client
        self.hub_device_id = ""  # the device of LedFx itself, from the setup on
        # Held to read, so that an older answer never replaces a newer one.
        self._reading = asyncio.Lock()
        self._to_read: list[Notice] = []
        self._reader: asyncio.Task[None] | None = None
        self._changes: Changes | None = None  # while connected
        self.follows_song_part = False  # set before it listens, if somebody wants it
        self.song_part: str | None = None
        self._reasons: set[str] = set()  # why it is unavailable, once each
        self._version = ""  # of LedFx, once it told it

    @override
    async def _async_update_data(self) -> LedFxData:
        """Read everything."""
        async with self._reading:
            try:
                return await self._read_all()
            except LedFxAuthError as error:
                raise ConfigEntryAuthFailed(
                    translation_domain=DOMAIN, translation_key="invalid_auth"
                ) from error
            except LedFxTooOldError as error:
                raise UpdateFailed(
                    translation_domain=DOMAIN,
                    translation_key="too_old",
                    translation_placeholders={
                        "version": error.version,
                        "minimum": MINIMUM_LEDFX,
                    },
                ) from error
            except LedFxError as error:
                raise UpdateFailed(
                    translation_domain=DOMAIN,
                    translation_key="cannot_connect",
                    translation_placeholders={"reason": str(error)},
                ) from error
            except _NOT_AS_EXPECTED as error:
                raise self._not_understood(error) from error

    def _not_understood(self, error: Exception) -> UpdateFailed:
        """Return what to say of an answer that lacks something."""
        LOGGER.debug("LedFx's answer isn't as expected", exc_info=error)
        return UpdateFailed(
            translation_domain=DOMAIN,
            translation_key="not_understood",
            translation_placeholders={
                "version": self._version,
                "reason": repr(error),
            },
        )

    async def _read_all(self) -> LedFxData:
        system = await self._read_system()
        # Three times, as the types of gather end at six.
        virtuals, scenes, effect_types = await asyncio.gather(
            self.client.virtuals(),
            self.client.scenes(),
            self.client.effect_types(),
        )
        colors, gradients, audio, track = await asyncio.gather(
            self.client.colors(),
            self.client.gradients(),
            self.client.audio(),
            self.client.track(),
        )
        config, playlists, player, update, mqtt_ids, devices = await asyncio.gather(
            self.client.config(),
            self.client.playlists(),
            self.client.playlist_player(),
            self.client.update(),
            self.client.mqtt_ids(),
            self.client.devices(),
        )
        lights = _lights(virtuals)
        return LedFxData(
            system=system,
            config=config,
            virtuals=lights,
            mac_addresses=_mac_addresses(devices),
            troubles=_troubles(devices),
            scenes={scene["id"]: scene for scene in scenes},
            playlists={playlist["id"]: playlist for playlist in playlists},
            player=player,
            effect_types={effect["type"]: effect for effect in effect_types},
            presets=await self._read_presets(_running(lights.values())),
            colors={color["id"]: color["value"] for color in colors},
            gradients=gradients,
            audio=audio,
            track=track,
            update=update,
            mqtt_ids=mqtt_ids,
        )

    async def _read_system(self) -> System:
        """Read LedFx itself, and make sure that it is the right one."""
        system = await self.client.system()
        self._version = system["version"]
        if system["id"] is None:
            # Its lists are empty then, so nothing here may be deleted for it.
            raise UpdateFailed(translation_domain=DOMAIN, translation_key="safe_mode")
        # An entry of another integration for LedFx gets its id at the setup.
        if self.config_entry.unique_id not in (None, system["id"]):
            is_set_up = entry_of(self.hass, system["id"]) is not None
            self._ask_about_another(is_set_up)
            raise UpdateFailed(
                translation_domain=DOMAIN,
                translation_key="set_up_twice" if is_set_up else "another_ledfx",
            )
        ir.async_delete_issue(self.hass, DOMAIN, new_ledfx_issue_id(self.config_entry))
        return system

    @callback
    def _ask_about_another(self, is_set_up: bool) -> None:
        """Ask whether to use the LedFx that answers in place of the known one.

        It never happens by itself: somebody who changes from one app of LedFx to
        another starts it without settings first, and imports the old ones then.
        """
        issue_id = new_ledfx_issue_id(self.config_entry)
        if is_set_up:  # in another entry, so there is nothing to choose
            ir.async_delete_issue(self.hass, DOMAIN, issue_id)
            return
        ir.async_create_issue(
            self.hass,
            DOMAIN,
            issue_id,
            config_entry_id=self.config_entry.entry_id,
            data={"entry_id": self.config_entry.entry_id},
            is_fixable=True,
            severity=ir.IssueSeverity.ERROR,
            translation_key="new_ledfx",
            translation_placeholders={"name": self.config_entry.title},
        )

    async def _read_presets(
        self, effect_types: Iterable[str]
    ) -> dict[str, list[Preset]]:
        ordered = sorted(effect_types)
        presets = await asyncio.gather(*map(self.client.presets, ordered))
        return dict(zip(ordered, presets, strict=True))

    async def _read_virtuals(self, ids: Collection[str | None]) -> dict[str, Virtual]:
        """Read some virtuals again, or all of them if an id is None."""
        named = [virtual_id for virtual_id in ids if virtual_id is not None]
        if len(named) < len(ids):
            return _lights(await self.client.virtuals())
        read = await asyncio.gather(*map(self.client.virtual, named))
        virtuals = dict(self.data.virtuals)
        for virtual_id, virtual in zip(named, read, strict=True):
            if virtual is None or virtual["blender_helper"]:
                virtuals.pop(virtual_id, None)
            else:
                virtuals[virtual_id] = virtual
        return virtuals

    async def _read_changed(self, notices: Collection[Notice]) -> LedFxData:
        """Read again what notices name."""
        changed: defaultdict[str, set[str | None]] = defaultdict(set)
        for notice in notices:
            changed[notice["resource"]].add(notice["id"])
        data = await self._read_ledfx_itself(self.data, changed.keys())
        data = await self._read_lists(data, changed.keys())
        # A changed preset is named by its effect type, and has no notice for the
        # lights that show it.
        virtual_ids = changed["virtual"] | {
            virtual["id"]
            for virtual in data.virtuals.values()
            if virtual["effect"] and virtual["effect"]["type"] in changed["preset"]
        }
        if virtual_ids:
            data = replace(data, virtuals=await self._read_virtuals(virtual_ids))
        running = _running(data.virtuals.values())
        to_read = running & changed["preset"] | running - data.presets.keys()
        return replace(
            data,
            presets={
                effect_type: presets
                for effect_type, presets in data.presets.items()
                if effect_type in running
            }
            | await self._read_presets(to_read),
        )

    async def _read_ledfx_itself(
        self, data: LedFxData, changed: Collection[str]
    ) -> LedFxData:
        """Read again what LedFx has only one of."""
        if "system" in changed:
            data = replace(data, system=await self._read_system())
        if "config" in changed:
            data = replace(data, config=await self.client.config())
        if "device" in changed:
            devices = await self.client.devices()
            data = replace(
                data,
                mac_addresses=_mac_addresses(devices),
                troubles=_troubles(devices),
            )
        if "audio_device" in changed:
            data = replace(data, audio=await self.client.audio())
        if "playlist_player" in changed:
            data = replace(data, player=await self.client.playlist_player())
        if "now_playing" in changed:
            data = replace(data, track=await self.client.track())
        if "update" in changed:
            data = replace(data, update=await self.client.update())
        if "integration" in changed:
            data = replace(data, mqtt_ids=await self.client.mqtt_ids())
        return data

    async def _read_lists(self, data: LedFxData, changed: Collection[str]) -> LedFxData:
        """Read again what LedFx has several of, but for its lights and presets."""
        if "effect" in changed or "schema" in changed:
            types = await self.client.effect_types()
            data = replace(data, effect_types={kind["type"]: kind for kind in types})
        if "color" in changed:
            colors = await self.client.colors()
            data = replace(
                data, colors={color["id"]: color["value"] for color in colors}
            )
        if "gradient" in changed:
            data = replace(data, gradients=await self.client.gradients())
        if "scene" in changed:
            scenes = await self.client.scenes()
            data = replace(data, scenes={scene["id"]: scene for scene in scenes})
        if "playlist" in changed:
            playlists = await self.client.playlists()
            data = replace(
                data, playlists={playlist["id"]: playlist for playlist in playlists}
            )
        return data

    async def async_refresh_virtual(self, virtual_id: str) -> None:
        """Show what a command did, without waiting for LedFx's notice."""
        await self._async_read_again(
            [Notice(resource="virtual", id=virtual_id, change="changed")]
        )

    async def async_refresh_resource(self, resource: str) -> None:
        """Show what a command did, without waiting for LedFx's notice."""
        await self._async_read_again(
            [Notice(resource=resource, id=None, change="changed")]
        )

    async def _async_read_again(self, notices: Collection[Notice]) -> None:
        async with self._reading:
            try:
                data = await self._read_changed(notices)
            except (LedFxError, UpdateFailed, *_NOT_AS_EXPECTED) as error:
                self._show_unavailable(
                    self._not_understood(error)
                    if isinstance(error, _NOT_AS_EXPECTED)
                    else error
                )
                if self._changes:
                    # async_listen then connects anew, and reads everything.
                    await self._changes.close()
                return
            self.async_set_updated_data(data)

    async def async_listen(self) -> None:
        """Follow LedFx's changes, and connect again whenever that ends."""
        wait = _RECONNECT_AFTER_SECONDS
        while True:
            try:
                async with self.client.changes(_RESOURCES) as changes:
                    # Whatever changed before the subscription.
                    await self.async_refresh()
                    if not self.last_update_success:
                        raise LedFxUnreachableError(str(self.last_exception))
                    wait = _RECONNECT_AFTER_SECONDS
                    self._reasons.clear()
                    self._changes = changes
                    if self.follows_song_part:
                        await changes.follow_song_part(self._hear_song_part)
                    async for notices in changes:
                        self._read_soon(notices)
                if self.last_update_success:  # else it ended for that reason
                    self._show_unavailable(
                        LedFxUnreachableError("The connection ended")
                    )
            except LedFxAuthError as error:
                self._show_unavailable(error)
                # New access data sets the entry up again. Until then go on, as
                # the old may work again: a proxy can refuse it for a moment.
                self.config_entry.async_start_reauth(self.hass)
            except LedFxError as error:
                self._show_unavailable(error)
            finally:
                self._changes = None
                self.song_part = None
            await asyncio.sleep(wait)
            wait = min(wait * 2, _RECONNECT_AFTER_AT_MOST_SECONDS)

    @callback
    def _hear_song_part(self, part: str | None) -> None:
        self.song_part = part
        self.async_update_listeners()

    @callback
    def _read_soon(self, notices: Collection[Notice]) -> None:
        """Read again what changed. What changes meanwhile is read together."""
        self._to_read.extend(notices)
        if self._reader is None or self._reader.done():
            self._reader = self.config_entry.async_create_background_task(
                self.hass, self._read_noticed(), f"{self.name} reads changes"
            )

    async def _read_noticed(self) -> None:
        while self._to_read:
            notices, self._to_read = self._to_read, []
            await self._async_read_again(notices)

    @callback
    def _show_unavailable(self, error: Exception) -> None:
        """Show that LedFx is gone, and log each reason once."""
        self.last_exception = error
        if (reason := str(error)) not in self._reasons:
            self._reasons.add(reason)
            LOGGER.info("%s is unavailable: %s", self.name, reason)
        if self.last_update_success:
            self.last_update_success = False
            self.async_update_listeners()
