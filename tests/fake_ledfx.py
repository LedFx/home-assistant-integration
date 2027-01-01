"""A small LedFx: API v2 with its websocket, as far as the integration uses it.

It answers over HTTP, so the tests go through the integration's own client. The
answers are cut from those of a real LedFx. What it is asked and what it answers is
checked by LedFx's description of its API: a test fails if LedFx would refuse a request,
or never answers so.
"""

import asyncio
import json
from ssl import Purpose, create_default_context
from typing import Any
from uuid import uuid4

from aiohttp import WSMsgType, web
from aiohttp.test_utils import TestServer
import trustme

from .ledfx_api import LedFxApi

LEDFX_ID = "0035f87e-8600-4ce2-ad88-d40bae11df0d"
SHELF = "vrt_j2ph7ms6q0"
MATRIX = "vrt_0c3r8t5hzn"
PARTY = "scn_phmkrkanym"
EVENING = "pls_7c2m4x9kqa"
NIGHT = "pls_0b6d8f3hjw"
TOKEN = "a-token-of-the-proxy"
# What a Blender mixes, and that of LedFx's own presets of it.
PARTS = {
    "mask": {"type": "rainbow", "config": {"speed": 5}},
    "foreground": {"type": "single_color", "config": {"color": "#ff0000"}},
    "background": None,
}
NO_PARTS = dict.fromkeys(PARTS)

Json = dict[str, Any]


def _virtual(virtual_id: str, name: str, device_id: str, rows: int = 1) -> Json:
    return {
        "id": virtual_id,
        "name": name,
        "config": {"name": name, "max_brightness": 1, "rows": rows, "rotate": 0},
        "segments": [{"device_id": device_id, "start": 0, "end": 255, "invert": False}],
        "pixel_count": 256,
        "active": False,
        "effect": None,
        "last_effect_id": None,
        "matching_preset_id": None,
        "blender_helper": False,
    }


def _preset(preset_id: str, name: str, effect_type: str, **config: Any) -> Json:
    return {
        "id": preset_id,
        "name": name,
        "builtin": True,
        "effect": {"type": effect_type, "config": config},
    }


class FakeLedFx:
    """The state of a LedFx, its server, and what it was asked."""

    def __init__(self, api: LedFxApi) -> None:
        self._api = api
        self.unlike_ledfx: list[str] = []  # what a real one would not take or say
        self.system: Json = {
            "id": LEDFX_ID,
            "version": "3.0.0",
            "hosts": ["192.0.2.7"],
            "url": "http://localhost:8888",
            "config_error": None,
            "lights_off": False,
            "sending_paused": False,
        }
        self.virtuals = {
            SHELF: _virtual(SHELF, "Shelf", "dev_shelf"),
            MATRIX: _virtual(MATRIX, "Matrix", "dev_matrix", rows=16),
        }
        self.virtuals[SHELF] |= {
            "active": True,
            "effect": {"type": "rainbow", "config": {"speed": 1}},
            "last_effect_id": "rainbow",
            "matching_preset_id": "reset",
        }
        self.devices: list[Json] = [
            {"id": "dev_shelf", "type": "wled", "own_virtual_id": SHELF},
            {"id": "dev_matrix", "type": "wled", "own_virtual_id": MATRIX},
            {"id": "dev_broken", "type": "wled"},  # LedFx could not load it
        ]
        self.scenes: Json = {PARTY: {"id": PARTY, "name": "Party", "active": False}}
        self.not_set: list[Json] = []
        self.playlists: Json = {
            EVENING: {"id": EVENING, "name": "Evening"},
            NIGHT: {"id": NIGHT, "name": "Night"},
        }
        self.player: Json = {"playlist_id": None, "paused": False}
        self.effect_types = [
            {"type": "rainbow", "name": "Rainbow", "uses_rows": False},
            {"type": "single_color", "name": "Single Color", "uses_rows": False},
            {"type": "plasma2d", "name": "Plasma2d", "uses_rows": True},
            {"type": "blender", "name": "Blender", "uses_rows": True},
        ]
        self.presets = {
            "rainbow": [
                _preset("reset", "reset", "rainbow", speed=1),
                _preset("cascade", "Cascade", "rainbow", speed=3),
            ],
            "single_color": [
                _preset("reset", "reset", "single_color", color="#ff0000")
            ],
            "blender": [
                _preset("reset", "reset", "blender", brightness=1),
                _preset("mix", "Mix", "blender", brightness=0.5),
            ],
        }
        reset, mix = self.presets["blender"]
        reset["effect"]["parts"] = NO_PARTS
        mix["effect"]["parts"] = PARTS
        self.colors = [
            {"id": "col_0000000003", "name": "orange", "value": "#ff7800"},
        ]
        self.update: Json = {
            "status": "turned_off",
            "current_version": "3.0.0",
            "latest": None,
            "installation": "docker",
        }
        self.now_playing: Json = {"track": None}
        self.config: Json = {
            "global_brightness": 1,
            "silence_scene": {"enabled": False},
        }
        self.song_part: str | None = None
        self.knows_transition = True  # since 3.0.0rc4
        self.song_part_followers: dict[str, int] = {}  # what they called it, by client
        self.gradients = [
            {"id": "grd_0000000002", "name": "Dancefloor", "value": "red, blue"},
            {"id": "grd_0000000004", "name": "Ocean", "value": "blue, green"},
        ]
        self.audio: Json = {
            "items": [
                {"id": "inp_f97d96871c", "name": "Microphone"},
                {"id": "inp_4caf6d9439", "name": "Line in"},
            ],
            "chosen_id": None,
            "active_id": None,
            "state": "idle",
        }
        self.integrations: list[Json] = []
        self.token: str | None = None
        self.forbidden: str | None = None  # why nobody gets an answer
        self.v1_info: Json | None = None  # for a LedFx without v2
        self.broken = False
        self.broken_list = "none"
        self.problem: tuple[int, Json] | None = None  # for each change
        self.requests: list[tuple[str, str, Json | None]] = []
        self.sockets: dict[str, web.WebSocketResponse] = {}
        self.clients: dict[str, Json] = {}  # those that said who they are
        self.connections = 0
        # Another path in front of the same LedFx, as with a proxy.
        self.servers: list[TestServer] = []
        # Signs its certificate, as somebody's own authority at home does.
        self.authority = trustme.CA()

    async def serve(self, *, ssl: bool = False) -> TestServer:
        """Listen on a port of its own, also once more."""
        app = web.Application(middlewares=[self._guard])
        app.add_routes(
            [
                web.get("/api/v2/websocket", self._websocket),
                web.route("*", "/api/v2/{path:.*}", self._answer),
                web.get("/api/info", self._info),
            ]
        )
        context = None
        if ssl:
            context = create_default_context(Purpose.CLIENT_AUTH)
            self.authority.issue_cert("127.0.0.1").configure_cert(context)
        server = TestServer(app, host="127.0.0.1", scheme="https" if ssl else "http")
        await server.start_server(ssl=context)
        self.servers.append(server)
        return server

    async def stop(self) -> None:
        """Go away, with every connection."""
        await self.hang_up()
        for server in self.servers:
            await server.close()
        self.servers.clear()

    async def hang_up(self) -> None:
        """End the websockets, as before a restart."""
        await asyncio.gather(
            *(socket.close(code=1012) for socket in list(self.sockets.values()))
        )

    async def tell(self, resource: str, thing_id: str | None = None) -> None:
        """Send a change notice to everybody."""
        for socket in self.sockets.values():
            await socket.send_json(
                {
                    "type": "changes",
                    "id": 1,
                    "changes": [
                        {"resource": resource, "id": thing_id, "change": "changed"}
                    ],
                }
            )

    async def play(self, part: str | None) -> None:
        """Hear a part of a song, and tell those that asked for it."""
        self.song_part = part
        for client_id, called in self.song_part_followers.items():
            await self.sockets[client_id].send_json(
                {"type": "song_part", "id": called, "part": part}
            )

    def changes(self) -> list[tuple[str, str, Json | None]]:
        """Return what clients asked for that changes something, once."""
        asked, self.requests = self.requests, []
        return asked

    @web.middleware
    async def _guard(self, request: web.Request, handler: Any) -> web.StreamResponse:
        if (
            self.token
            and request.headers.get("Authorization") != f"Bearer {self.token}"
        ):
            return web.Response(status=401)
        if (
            self.broken
            or request.match_info.get("path") == self.broken_list
            or (self.v1_info and request.path != "/api/info")
        ):
            return web.Response(status=404)
        if self.forbidden:
            return web.json_response(
                {"detail": self.forbidden},
                status=403,
                content_type="application/problem+json",
            )
        response: web.StreamResponse = await handler(request)
        return response

    async def _info(self, request: web.Request) -> web.Response:
        return web.json_response(self.v1_info)

    async def _websocket(self, request: web.Request) -> web.WebSocketResponse:
        socket = web.WebSocketResponse()
        await socket.prepare(request)
        self.connections += 1
        client_id = uuid4().hex
        await socket.send_json({"type": "hello", "client_id": client_id})
        self.sockets[client_id] = socket
        try:
            async for message in socket:
                if message.type is not WSMsgType.TEXT:
                    continue
                said = message.json()
                name = "".join(map(str.capitalize, said["type"].split("_")))
                self._note(name, self._api.wrong_in_message(name, said, whole=True))
                if said["type"] == "join_clients":
                    self.clients[client_id] = {
                        "id": client_id,
                        "name": said["name"],
                        "client_type": said["client_type"],
                    }
                await socket.send_json({"type": "ok", "id": said["id"]})
                if said["type"] == "subscribe_song_part":
                    self.song_part_followers[client_id] = said["id"]
                    await self.play(self.song_part)
        finally:
            del self.sockets[client_id]
            self.clients.pop(client_id, None)
            self.song_part_followers.pop(client_id, None)
        return socket

    def _note(self, what: str, wrong: list[str]) -> None:
        self.unlike_ledfx += [f"{what}: {each}" for each in wrong]

    async def _answer(self, request: web.Request) -> web.Response:
        method, path = request.method, request.match_info["path"]
        body = await request.json() if request.can_read_body else None
        asked = f"{method} {path}"
        if not self.problem:  # it refuses them all then
            self._note(asked, self._api.wrong_in_request(method, path, body))
        response = self._answer_to(request, body)
        if response.status == 200 and isinstance(response.text, str):
            answer = json.loads(response.text)
            self._note(
                f"answer to {asked}", self._api.wrong_in_answer(method, path, answer)
            )
        return response

    def _answer_to(self, request: web.Request, body: Json | None) -> web.Response:
        path = request.match_info["path"]
        if request.method == "GET":
            return self._read(request, path.split("/"))
        self.requests.append((request.method, path, body))
        if self.problem:
            status, problem = self.problem
            if not problem:
                return web.Response(status=status)
            return web.json_response(
                problem, status=status, content_type="application/problem+json"
            )
        return self._change(request.method, path.split("/"), body or {})

    def _read(self, request: web.Request, path: list[str]) -> web.Response:
        match path:
            case ["virtuals", virtual_id]:
                if virtual_id not in self.virtuals:
                    return _not_found()
                return web.json_response(self.virtuals[virtual_id])
            case ["effects", effect_type, "presets"]:
                if effect_type not in self.presets:
                    return _not_found()
                return web.json_response(self.presets[effect_type])
            case ["schemas", "effect"]:
                tag = f'"{len(self.effect_types)}"'
                if request.headers.get("If-None-Match") == tag:
                    return web.Response(status=304)
                return web.json_response(self.effect_types, headers={"ETag": tag})
        lists: Json = {
            "system": self.system,
            "devices": self.devices,
            "virtuals": list(self.virtuals.values()),
            "scenes": list(self.scenes.values()),
            "playlists": list(self.playlists.values()),
            "playlist-player": self.player,
            "colors": self.colors,
            "gradients": self.gradients,
            "audio/devices": self.audio,
            "system/update": self.update,
            "config": self.config,
            "now-playing": self.now_playing,
            "integrations": self.integrations,
            "clients": list(self.clients.values()),
        }
        return web.json_response(lists["/".join(path)])

    def _change(self, method: str, path: list[str], body: Json) -> web.Response:
        match method, path:
            case "PATCH", ["system"]:
                self.system |= body
                return web.json_response(self.system)
            case "PATCH", ["config"]:
                self.config |= body
                if sound_input := body.get("audio"):
                    self.audio["chosen_id"] = sound_input["audio_device_id"]
                return web.json_response({})
            case "PATCH", ["virtuals", virtual_id]:
                virtual = self.virtuals[virtual_id]
                virtual["config"] |= body.get("config", {})
                virtual["active"] = body.get("active", virtual["active"])
                return web.json_response(virtual)
            case "PUT", ["virtuals", virtual_id, "effect"]:
                if "transition" in body and not self.knows_transition:
                    return web.json_response(
                        {"detail": "Extra inputs are not permitted"},
                        status=422,
                        content_type="application/problem+json",
                    )
                self._start(virtual_id, body["type"], body.get("config", {}))
                return web.json_response({})
            case "PATCH", ["virtuals", virtual_id, "effect"]:
                self.virtuals[virtual_id]["effect"]["config"] |= body["config"]
                return web.json_response({})
            case "POST", ["virtuals", virtual_id, "apply-preset"]:
                preset = next(
                    preset
                    for preset in self.presets[body["type"]]
                    if preset["id"] == body["preset_id"]
                )
                self._start(virtual_id, body["type"], preset["effect"]["config"])
                self.virtuals[virtual_id]["matching_preset_id"] = body["preset_id"]
                return web.json_response({})
            case "POST", ["scenes", _, "activate"]:
                return web.json_response({"not_set": self.not_set, "switched_off": []})
            case "POST", ["virtuals", _, "restore-effect"]:
                return web.Response(status=204)
            case "POST", ["flashes"]:
                return web.json_response({"id": "fls_4m7x2k9qwe"}, status=201)
            case _, ["playlists" | "playlist-player", *command]:
                return self._play(command, body)
            case "DELETE", ["integrations", integration_id]:
                self.integrations = [
                    integration
                    for integration in self.integrations
                    if integration["id"] != integration_id
                ]
                return web.Response(status=204)
        raise AssertionError(f"The integration doesn't use {method} {path}")

    def _play(self, command: list[str], body: Json) -> web.Response:
        match command:
            case [playlist_id, "start"]:
                self.player = {"playlist_id": playlist_id, "paused": False}
            case ["stop"]:
                self.player = {"playlist_id": None, "paused": False}
            case []:
                self.player |= body
        return web.json_response(self.player)

    def _start(self, virtual_id: str, effect_type: str, config: Json) -> None:
        self.virtuals[virtual_id] |= {
            "active": True,
            "effect": {"type": effect_type, "config": dict(config)},
            "last_effect_id": effect_type,
            "matching_preset_id": None,
        }


def _not_found() -> web.Response:
    return web.json_response(
        {"detail": "It is gone.", "status": 404},
        status=404,
        content_type="application/problem+json",
    )
