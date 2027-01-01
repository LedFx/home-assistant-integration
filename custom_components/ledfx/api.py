"""A client for API v2 of LedFx, and what of its answers the integration reads."""

from collections.abc import AsyncIterator, Callable, Collection
from contextlib import asynccontextmanager
from http import HTTPStatus
import json
import os
from ssl import SSLContext, SSLError
from typing import Any, Final, Literal, NotRequired, Self, TypedDict

from aiohttp import (
    ClientConnectorCertificateError,
    ClientConnectorError,
    ClientError,
    ClientResponse,
    ClientSession,
    ClientTimeout,
    ClientWebSocketResponse,
    ClientWSTimeout,
    WSMsgType,
    WSServerHandshakeError,
)
from homeassistant.util.json import JsonObjectType
from yarl import URL

_TIMEOUT: Final = ClientTimeout(total=15)
_WS_TIMEOUT: Final = ClientWSTimeout(ws_close=5)
# LedFx answers a ping, so a connection that was cut is noticed within a minute.
_HEARTBEAT_SECONDS: Final = 30
_ANSWER_SECONDS: Final = 15
# The ids of what a connection opens.
_CHANGES: Final = 1
_JOINED: Final = 2
_SONG_PART: Final = 3


class System(TypedDict):
    """LedFx itself."""

    id: str | None  # None in safe mode
    version: str
    lights_off: bool
    sending_paused: bool
    config_error: str | None  # why LedFx is in safe mode


class SilenceScene(TypedDict):
    """What LedFx does with the lights once the sound has stopped."""

    enabled: NotRequired[bool]


class Config(TypedDict):
    """The settings of LedFx itself, as far as they matter here."""

    # Only there if somebody asks for them.
    global_brightness: NotRequired[float]
    silence_scene: NotRequired[SilenceScene]


class Effect(TypedDict):
    """The effect that a light runs, or that a preset starts."""

    type: str
    config: JsonObjectType
    parts: NotRequired[dict[str, JsonObjectType | None]]  # what a Blender mixes


class VirtualConfig(TypedDict):
    """Settings of a virtual."""

    max_brightness: float
    rows: int
    rotate: int  # quarter turns


class Segment(TypedDict):
    """Some LEDs of a device, as a part of a light."""

    device_id: str  # or "gap"


class Virtual(TypedDict):
    """A light of LedFx."""

    id: str
    name: str
    config: VirtualConfig
    segments: list[Segment]
    pixel_count: int
    active: bool
    effect: Effect | None
    last_effect_id: str | None
    matching_preset_id: str | None
    blender_helper: bool  # without LEDs, only there for another one's Blender to show


class Trouble(TypedDict):
    """Why LedFx can't reach a device."""

    reason: str  # a sentence for people
    since: str


class Device(TypedDict):
    """What LedFx sends to, such as a WLED."""

    id: str
    # These are missing for a device that LedFx could not load.
    contact: NotRequired[str]  # answered, no_answer or unknown
    trouble: NotRequired[Trouble | None]
    # The light that is all of it.
    own_virtual_id: NotRequired[str | None]
    mac_address: NotRequired[str | None]  # 3.0.0rc1 didn't say it


class Preset(TypedDict):
    """Stored settings of an effect type."""

    id: str
    name: str
    effect: Effect


class Scene(TypedDict):
    """A scene."""

    id: str
    name: str
    active: bool  # whether its lights show what it gives them


class Playlist(TypedDict):
    """Scenes that play one after another."""

    id: str
    name: str


class PlaylistPlayer(TypedDict):
    """What plays the playlists, one at a time."""

    playlist_id: str | None  # None while none plays
    paused: bool


class NotSet(TypedDict):
    """A light that a scene could not set, and why."""

    virtual_id: str
    reason: str


class SceneActivation(TypedDict):
    """What became of a scene that was activated."""

    not_set: list[NotSet]


class EffectType(TypedDict):
    """A kind of effect that lights can run."""

    type: str
    name: str
    uses_rows: bool


class Color(TypedDict):
    """A saved or built-in color."""

    id: str
    name: str
    value: str


class Gradient(TypedDict):
    """Saved or built-in colors that go over into each other."""

    id: str
    name: str
    value: str


class AudioInput(TypedDict):
    """A sound input."""

    id: str
    name: str


class Audio(TypedDict):
    """The sound inputs, and what LedFx hears."""

    items: list[AudioInput]
    chosen_id: str | None
    state: str  # running, silent, failed or idle


class Track(TypedDict):
    """A song."""

    title: str | None
    artist: str | None
    album: str | None
    is_playing: bool | None  # None if the player doesn't tell


class NowPlaying(TypedDict):
    """The song that LedFx knows of, from a player."""

    track: Track | None


class Release(TypedDict):
    """A release of LedFx."""

    version: str
    url: str
    notes: str


class Update(TypedDict):
    """What LedFx knows of a newer one. It asks nobody for this answer."""

    status: str  # available, up_to_date, or why LedFx doesn't know
    current_version: str
    latest: Release | None
    installation: str


class Integration(TypedDict):
    """One of LedFx's own connections to something else."""

    id: str
    type: str
    active: NotRequired[bool]  # missing for one that LedFx could not load


class ConnectedClient(TypedDict):
    """A client that told LedFx over its websocket who it is."""

    id: str


class Notice(TypedDict):
    """Something to read again. No id means all of them, or the only one."""

    resource: str
    id: str | None
    change: str


class SongPartHeard(TypedDict):
    """The part of a song that LedFx hears: normal, build, drop or breakdown."""

    part: str | None  # None while it hears nothing


class LedFxError(Exception):
    """LedFx didn't do what it was asked."""


class LedFxUnreachableError(LedFxError):
    """Nothing answers, or not in a way that makes sense."""


class LedFxUnexpectedStatusError(LedFxUnreachableError):
    """Something answers, but no API v2 of LedFx."""

    def __init__(self, status: int) -> None:
        """Say the status."""
        super().__init__(f"Unexpected answer {status}")


class LedFxCertificateError(LedFxUnreachableError):
    """The certificate can't be trusted."""


class LedFxAuthError(LedFxError):
    """The access token is missing or wrong."""


class LedFxTooOldError(LedFxError):
    """A LedFx without what the integration needs."""

    def __init__(self, version: str) -> None:
        """Keep the version for the message."""
        super().__init__(f"LedFx {version} is too old")
        self.version = version


class LedFxRefusedError(LedFxError):
    """LedFx refused a request, and says why in a sentence for people."""

    def __init__(self, status: int, detail: str) -> None:
        """Keep the status, to tell the reasons apart."""
        super().__init__(detail)
        self.status = status


def _sentence(problem: JsonObjectType) -> str:
    """Return what went wrong, with the reason for each wrong value."""
    detail = str(problem.get("detail", ""))
    errors = problem.get("errors")
    if not isinstance(errors, list):
        return detail
    reasons = [_wrong_value(error) for error in errors if isinstance(error, dict)]
    return "; ".join(reasons) or detail


def _wrong_value(error: JsonObjectType) -> str:
    """Return what is wrong with a value, after the name of its setting."""
    place = error.get("loc")
    names = place if isinstance(place, list) else []
    setting = ".".join(str(name) for name in names if name not in ("body", "config"))
    message = str(error.get("msg", ""))
    return f"{setting}: {message}" if setting else message


async def _raise_for_status(response: ClientResponse) -> None:
    """Raise what the status of an answer means."""
    if response.status == HTTPStatus.UNAUTHORIZED:
        raise LedFxAuthError("The access token is missing or wrong")
    if response.ok:
        return
    if response.content_type == "application/problem+json":
        raise LedFxRefusedError(response.status, _sentence(await response.json()))
    raise LedFxUnexpectedStatusError(response.status)


class Changes:
    """The change notices that LedFx sends over its websocket."""

    def __init__(self, socket: ClientWebSocketResponse, client_id: str) -> None:
        """Keep the open websocket."""
        self._socket = socket
        self.client_id = client_id  # as in LedFx's list of clients
        self._on_song_part: Callable[[str | None], None] | None = None

    @classmethod
    async def subscribe(
        cls, socket: ClientWebSocketResponse, resources: Collection[str]
    ) -> Self:
        """Ask for notices. None is missed from the return on."""
        try:
            greeting = await socket.receive_json(timeout=_ANSWER_SECONDS)
            client_id: str = greeting["client_id"]
            # Before the subscription, so that no notice comes in between. Each
            # connection has a name of its own, as LedFx refuses one in use.
            await socket.send_json(
                {
                    "type": "join_clients",
                    "id": _JOINED,
                    "name": f"Home Assistant {client_id[:8]}",
                    "client_type": "controller",
                }
            )
            await socket.receive_json(timeout=_ANSWER_SECONDS)
            await socket.send_json(
                {
                    "type": "subscribe_changes",
                    "id": _CHANGES,
                    "resources": sorted(resources),
                }
            )
            await socket.receive_json(timeout=_ANSWER_SECONDS)
        # A connection that ends here is a TypeError of aiohttp.
        except (TypeError, ValueError, KeyError) as error:
            raise LedFxUnreachableError(_reason(error)) from error
        return cls(socket, client_id)

    async def follow_song_part(self, on_part: Callable[[str | None], None]) -> None:
        """Have on_part called with the part that plays, now and at each change.

        LedFx works it out only for who asks. One that can't doesn't call it.
        """
        self._on_song_part = on_part
        await self._socket.send_json({"type": "subscribe_song_part", "id": _SONG_PART})

    async def close(self) -> None:
        """End the connection."""
        await self._socket.close()

    async def __aiter__(self) -> AsyncIterator[list[Notice]]:
        """Yield notices until the connection ends."""
        async for message in self._socket:
            if message.type is not WSMsgType.TEXT:
                continue
            content = json.loads(message.data)
            if content.get("type") == "changes":
                yield content["changes"]
            elif content.get("type") == "song_part" and self._on_song_part:
                heard: SongPartHeard = content
                self._on_song_part(heard["part"])


class LedFxClient:
    """Talks to one LedFx."""

    def __init__(
        self,
        session: ClientSession,
        url: URL,
        *,
        token: str | None = None,
        ssl: SSLContext | bool = True,
    ) -> None:
        """Set up the client. ssl is False to take any certificate."""
        self.url = url
        self._session = session
        self._ssl = ssl
        self._headers = {"Authorization": f"Bearer {token}"} if token else {}
        self._effect_types: list[EffectType] = []
        self._effect_types_tag: str | None = None

    async def system(self) -> System:
        """Read LedFx itself. Raise LedFxTooOldError for one that can't do."""
        try:
            system: System = await self._get("api/v2/system")
        except LedFxUnexpectedStatusError:
            # Before 3.0.0 there is no v2, only the info of v1.
            raise LedFxTooOldError(await self._version_from_v1()) from None
        if not isinstance(system, dict) or "version" not in system:
            raise LedFxUnreachableError("Not a LedFx")
        if "id" not in system:
            raise LedFxTooOldError(system["version"])
        return system

    async def _version_from_v1(self) -> str:
        info = await self._get("api/info")
        if not isinstance(info, dict) or "version" not in info:
            raise LedFxUnreachableError("Not a LedFx")
        return str(info["version"])

    async def config(self) -> Config:
        """Read those settings of LedFx itself that Home Assistant shows."""
        config: Config = await self._get(
            "api/v2/config", key=["global_brightness", "silence_scene"]
        )
        return config

    async def update(self) -> Update:
        """Read what LedFx knows of a newer one, without making it look."""
        update: Update = await self._get("api/v2/system/update")
        return update

    async def virtuals(self) -> list[Virtual]:
        """Read all lights."""
        virtuals: list[Virtual] = await self._get("api/v2/virtuals")
        return virtuals

    async def virtual(self, virtual_id: str) -> Virtual | None:
        """Read a light, or None when it is gone."""
        try:
            virtual: Virtual = await self._get(f"api/v2/virtuals/{virtual_id}")
        except LedFxRefusedError as error:
            if error.status == HTTPStatus.NOT_FOUND:
                return None
            raise
        return virtual

    async def scenes(self) -> list[Scene]:
        """Read all scenes."""
        scenes: list[Scene] = await self._get("api/v2/scenes")
        return scenes

    async def playlists(self) -> list[Playlist]:
        """Read all playlists."""
        playlists: list[Playlist] = await self._get("api/v2/playlists")
        return playlists

    async def playlist_player(self) -> PlaylistPlayer:
        """Read which playlist plays."""
        player: PlaylistPlayer = await self._get("api/v2/playlist-player")
        return player

    async def presets(self, effect_type: str) -> list[Preset]:
        """Read the presets of an effect type. One that LedFx lost has none."""
        try:
            presets: list[Preset] = await self._get(
                f"api/v2/effects/{effect_type}/presets"
            )
        except LedFxRefusedError as error:
            if error.status == HTTPStatus.NOT_FOUND:
                return []
            raise
        return presets

    async def effect_types(self) -> list[EffectType]:
        """Read the effects that lights can run. LedFx sends them once: it is much."""
        tag = self._effect_types_tag
        async with self._request(
            "GET",
            "api/v2/schemas/effect",
            headers={"If-None-Match": tag} if tag else {},
        ) as response:
            if response.status != HTTPStatus.NOT_MODIFIED:
                self._effect_types = [
                    EffectType(
                        type=schema["type"],
                        name=schema["name"],
                        uses_rows=schema["uses_rows"],
                    )
                    for schema in await response.json()
                ]
                self._effect_types_tag = response.headers.get("ETag")
        return self._effect_types

    async def devices(self) -> list[Device]:
        """Read what LedFx sends to."""
        devices: list[Device] = await self._get("api/v2/devices")
        return devices

    async def colors(self) -> list[Color]:
        """Read the colors that a setting can name by their id."""
        colors: list[Color] = await self._get("api/v2/colors")
        return colors

    async def gradients(self) -> list[Gradient]:
        """Read the gradients that a setting can name by their id."""
        gradients: list[Gradient] = await self._get("api/v2/gradients")
        return gradients

    async def audio(self) -> Audio:
        """Read the sound inputs and what LedFx hears."""
        audio: Audio = await self._get("api/v2/audio/devices")
        return audio

    async def update_virtual(
        self,
        virtual_id: str,
        *,
        active: bool | None = None,
        max_brightness: float | None = None,
    ) -> None:
        """Switch a light on or off, or set how bright it can get, in one step."""
        body: JsonObjectType = {}
        if active is not None:
            body["active"] = active
        if max_brightness is not None:
            body["config"] = {"max_brightness": max_brightness}
        await self._send("PATCH", f"api/v2/virtuals/{virtual_id}", body)

    async def start_effect(
        self,
        virtual_id: str,
        effect_type: str,
        config: JsonObjectType | None = None,
        *,
        parts: JsonObjectType | None = None,
        restore_after_s: float | None = None,
    ) -> None:
        """Start an effect. Without a config, the light's last one for it counts.

        So do its parts: the effects that a Blender mixes.
        """
        body: JsonObjectType = {"type": effect_type}
        if config is not None:
            body["config"] = config
        if parts is not None:
            body["parts"] = parts
        if restore_after_s is not None:
            body["restore_after_s"] = restore_after_s
        await self._send("PUT", f"api/v2/virtuals/{virtual_id}/effect", body)

    async def show_text(
        self, virtual_id: str, config: JsonObjectType, *, at_most_s: float
    ) -> None:
        """Let a text scroll past once, and then bring back what ran before."""
        path = f"api/v2/virtuals/{virtual_id}/effect"
        body: JsonObjectType = {
            "type": "texter2d",
            "config": config,
            "restore_after_s": at_most_s,
        }
        try:
            await self._send("PUT", path, body | {"transition": True})
        except LedFxRefusedError as error:
            if error.status != HTTPStatus.UNPROCESSABLE_ENTITY:
                raise
            # LedFx 3.0.0rc3 and older don't know transition, and cut.
            await self._send("PUT", path, body)

    async def restore_effect(self, virtual_id: str) -> None:
        """End an effect that was started for a while. Without one, do nothing."""
        await self._send("POST", f"api/v2/virtuals/{virtual_id}/restore-effect")

    async def adjust_effect(
        self, virtual_id: str, effect_type: str, config: JsonObjectType
    ) -> None:
        """Change settings of the effect that runs, if it is still that one."""
        await self._send(
            "PATCH",
            f"api/v2/virtuals/{virtual_id}/effect",
            {"type": effect_type, "config": config},
        )

    async def apply_preset(
        self, virtual_id: str, effect_type: str, preset_id: str
    ) -> None:
        """Start an effect with the settings of a preset."""
        await self._send(
            "POST",
            f"api/v2/virtuals/{virtual_id}/apply-preset",
            {"type": effect_type, "preset_id": preset_id},
        )

    async def flash(
        self, virtual_ids: list[str], color: str, *, hold_s: float, fade_s: float
    ) -> None:
        """Show a color over what lights run. LedFx passes over those that are off."""
        await self._send(
            "POST",
            "api/v2/flashes",
            {
                "virtual_ids": list(virtual_ids),
                "color": color,
                "hold_ms": hold_s * 1000,
                "fade_ms": fade_s * 1000,
            },
        )

    async def activate_scene(self, scene_id: str) -> SceneActivation:
        """Give the lights what a scene has for them."""
        activation: SceneActivation = await self._send(
            "POST", f"api/v2/scenes/{scene_id}/activate"
        )
        return activation

    async def start_playlist(self, playlist_id: str) -> None:
        """Play a playlist from its beginning, in place of the one that plays."""
        await self._send("POST", f"api/v2/playlists/{playlist_id}/start")

    async def control_playlist(
        self, command: Literal["next", "previous", "stop"]
    ) -> None:
        """Go to another scene of the playlist, or end it: the lights then stay so."""
        await self._send("POST", f"api/v2/playlist-player/{command}")

    async def pause_playlist(self, paused: bool) -> None:
        """Stay at the scene that plays, or go on."""
        await self._send("PATCH", "api/v2/playlist-player", {"paused": paused})

    async def set_lights_off(self, off: bool) -> None:
        """Make all lights dark, or end that."""
        await self._send("PATCH", "api/v2/system", {"lights_off": off})

    async def set_sending_paused(self, paused: bool) -> None:
        """Stop sending to the lights, or go on. What they run goes on."""
        await self._send("PATCH", "api/v2/system", {"sending_paused": paused})

    async def set_brightness(self, brightness: float) -> None:
        """Set how bright all lights are, on top of what each one is set to."""
        await self._send("PATCH", "api/v2/config", {"global_brightness": brightness})

    async def set_changes_in_silence(self, on: bool) -> None:
        """Have LedFx change the lights once the sound has stopped, or not."""
        await self._send("PATCH", "api/v2/config", {"silence_scene": {"enabled": on}})

    async def choose_audio_input(self, input_id: str) -> None:
        """Listen to an input."""
        await self._send(
            "PATCH", "api/v2/config", {"audio": {"audio_device_id": input_id}}
        )

    async def track(self) -> Track | None:
        """Read which song plays, or is paused."""
        now_playing: NowPlaying = await self._get("api/v2/now-playing")
        return now_playing["track"]

    async def clients(self) -> list[ConnectedClient]:
        """Read who told LedFx over a websocket who they are."""
        clients: list[ConnectedClient] = await self._get("api/v2/clients")
        return clients

    async def mqtt_ids(self) -> list[str]:
        """Return the active connections that show the lights in Home Assistant.

        A connection to a broker for anything else has the type mqtt.
        """
        integrations: list[Integration] = await self._get("api/v2/integrations")
        return [
            integration["id"]
            for integration in integrations
            if integration["type"] == "mqtt_hass" and integration.get("active")
        ]

    async def delete_mqtt(self) -> None:
        """Delete those connections. LedFx takes their entities away too."""
        for integration_id in await self.mqtt_ids():
            await self._send("DELETE", f"api/v2/integrations/{integration_id}")

    @asynccontextmanager
    async def changes(self, resources: Collection[str]) -> AsyncIterator[Changes]:
        """Hear what changes, for as long as the context is open."""
        try:
            async with self._session.ws_connect(
                self.url / "api/v2/websocket",
                headers=self._headers,
                heartbeat=_HEARTBEAT_SECONDS,
                ssl=self._ssl,
                timeout=_WS_TIMEOUT,
            ) as socket:
                yield await Changes.subscribe(socket, resources)
        except WSServerHandshakeError as error:
            if error.status == HTTPStatus.UNAUTHORIZED:
                raise LedFxAuthError("The access token is missing or wrong") from error
            raise LedFxUnexpectedStatusError(error.status) from error
        except (ClientError, TimeoutError) as error:
            raise LedFxUnreachableError(_reason(error)) from error

    # The answers are JSON of LedFx's own shapes, which the callers name.
    async def _get(self, path: str, **query: str | list[str]) -> Any:
        async with self._request("GET", path, query=query) as response:
            return await response.json()

    async def _send(
        self,
        method: Literal["PATCH", "PUT", "POST", "DELETE"],
        path: str,
        body: JsonObjectType | None = None,
    ) -> Any:
        async with self._request(method, path, body=body) as response:
            if response.status == HTTPStatus.NO_CONTENT:
                return None
            return await response.json()

    @asynccontextmanager
    async def _request(
        self,
        method: str,
        path: str,
        *,
        query: dict[str, str | list[str]] | None = None,
        body: JsonObjectType | None = None,
        headers: dict[str, str] | None = None,
    ) -> AsyncIterator[ClientResponse]:
        try:
            async with self._session.request(
                method,
                self.url / path,
                params=query,
                json=body,
                headers=self._headers | (headers or {}),
                ssl=self._ssl,
                timeout=_TIMEOUT,
                # Another address must not get the token.
                allow_redirects=False,
            ) as response:
                await _raise_for_status(response)
                yield response
        except ClientConnectorCertificateError as error:
            raise LedFxCertificateError(str(error)) from error
        # A ValueError is an answer that isn't JSON.
        except (ClientError, TimeoutError, ValueError) as error:
            raise LedFxUnreachableError(_reason(error)) from error


def _reason(error: Exception) -> str:
    """Return what went wrong. Some errors, such as a timeout, have no text."""
    if isinstance(error, ClientConnectorError) and isinstance(error.os_error, SSLError):
        # Its number is none of the system's. The other end mostly speaks HTTP.
        why = str(error.os_error.reason).replace("_", " ").lower()
        return f"HTTPS doesn't work at this port ({why})"
    if isinstance(error, ClientConnectorError) and (number := error.os_error.errno):
        return os.strerror(number) if number > 0 else str(error.strerror)
    return str(error) or type(error).__name__
