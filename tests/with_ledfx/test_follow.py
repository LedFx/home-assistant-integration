"""What happens in LedFx shows in Home Assistant, at once and by itself."""

import asyncio
from itertools import count
import math
from pathlib import Path
import struct

from homeassistant.const import (
    STATE_OFF,
    STATE_ON,
    STATE_UNAVAILABLE,
    STATE_UNKNOWN,
)
from homeassistant.core import HomeAssistant
import pytest
from pytest_homeassistant.common import MockConfigEntry

from ..conftest import Wait
from .conftest import Lights, Shows
from .real_ledfx import RealLedFx

SHELF = "light.shelf"
SOUND_INPUT = "select.ledfx_sound_input"
SOUND = "binary_sensor.ledfx_sound"

pytestmark = pytest.mark.usefixtures("loaded")


async def test_a_change_of_a_light(
    hass: HomeAssistant, ledfx: RealLedFx, lights: Lights, shows: Shows, wait_for: Wait
) -> None:
    path = f"virtuals/{lights.shelf}"
    await ledfx.run(lights.shelf, "energy")
    await wait_for(lambda: shows(SHELF).attributes["effect"] == "Energy")
    await ledfx.ask("PATCH", path, {"active": False})
    await wait_for(lambda: shows(SHELF).state == STATE_OFF)
    change = {"active": True, "config": {"max_brightness": 0.2, "name": "Board"}}
    await ledfx.ask("PATCH", path, change)
    await wait_for(lambda: shows(SHELF).attributes["friendly_name"] == "Board")
    assert shows(SHELF).state == STATE_ON
    assert shows(SHELF).attributes["brightness"] == 51


async def test_a_gradient(
    ledfx: RealLedFx, lights: Lights, shows: Shows, wait_for: Wait
) -> None:
    select = "select.shelf_gradient"
    colors = "linear-gradient(90deg, rgb(1, 2, 3) 0%, rgb(4, 5, 6) 100%)"
    await ledfx.run(lights.shelf, "blocks", gradient=colors)
    await wait_for(lambda: shows(select).state == STATE_UNKNOWN)
    mine = await ledfx.ask("POST", "gradients", {"name": "Mine", "value": colors})
    await wait_for(lambda: shows(select).state == "Mine")
    await ledfx.ask("DELETE", f"gradients/{mine['id']}")
    await wait_for(lambda: "Mine" not in shows(select).attributes["options"])


async def test_lights_and_scenes_come_and_go(
    hass: HomeAssistant, ledfx: RealLedFx, wait_for: Wait
) -> None:
    await ledfx.add_light("Desk")
    await wait_for(lambda: hass.states.get("light.desk"))
    scene = await ledfx.ask("POST", "scenes", {"name": "Evening"})
    await wait_for(lambda: hass.states.get("scene.ledfx_evening"))
    [desk] = [d for d in await ledfx.ask("GET", "devices") if d["name"] == "Desk"]
    await ledfx.ask("DELETE", f"devices/{desk['id']}")
    await ledfx.ask("DELETE", f"scenes/{scene['id']}")
    await wait_for(lambda: hass.states.get("light.desk") is None)
    await wait_for(lambda: hass.states.get("scene.ledfx_evening") is None)


async def test_the_scene_that_shows(
    hass: HomeAssistant, ledfx: RealLedFx, lights: Lights, shows: Shows, wait_for: Wait
) -> None:
    sensor = "sensor.ledfx_scene"
    calm = await ledfx.ask("POST", "scenes", {"name": "Calm"})
    await wait_for(lambda: shows(sensor).state == "Calm")  # it is what runs
    await ledfx.run(lights.shelf, "energy")
    await wait_for(lambda: shows(sensor).state == STATE_UNKNOWN)
    await ledfx.ask("POST", "scenes", {"name": "Party"})
    await wait_for(lambda: shows(sensor).state == "Party")
    # Started on LedFx's page.
    await ledfx.ask("POST", f"scenes/{calm['id']}/activate")
    await wait_for(lambda: shows(sensor).state == "Calm")
    # For a moment, as when somebody rings.
    red = {"type": "single_color", "config": {"color": "red"}, "restore_after_s": 1}
    await ledfx.ask("PUT", f"virtuals/{lights.shelf}/effect", red)
    await wait_for(lambda: shows(sensor).state == STATE_UNKNOWN)
    await wait_for(lambda: shows(sensor).state == "Calm")


async def test_song(
    hass: HomeAssistant, ledfx: RealLedFx, shows: Shows, wait_for: Wait
) -> None:
    sensor = "sensor.ledfx_song"
    assert shows(sensor).state == STATE_UNKNOWN
    port = 9147
    script = Path(__file__).parent / "soloist.py"
    await asyncio.to_thread(ledfx.run_beside, script, str(port))
    config = {"name": "Spotify", "port": port}
    spotify = {"type": "spotify", "active": True, "config": config}
    await ledfx.ask("POST", "integrations", spotify)
    await wait_for(lambda: shows(sensor).state == "One More Time")
    assert shows(sensor).attributes["artist"] == "Daft Punk"
    assert shows(sensor).attributes["album"] == "Discovery"
    await wait_for(lambda: shows(sensor).state == "Digital Love")
    await wait_for(lambda: shows(sensor).state == STATE_UNKNOWN)  # it is paused


async def test_a_playlist_changes_the_lights(
    hass: HomeAssistant, ledfx: RealLedFx, lights: Lights, shows: Shows, wait_for: Wait
) -> None:
    playlist, pause = "select.ledfx_playlist", "switch.ledfx_pause_playlist"
    effects = ("energy", "rainbow")
    both = await ledfx.add_playlist("Both", lights.shelf, effects, 1.5)
    await wait_for(lambda: "Both" in shows(playlist).attributes["options"])
    assert (shows(playlist).state, shows(pause).state) == ("none", STATE_UNAVAILABLE)
    await ledfx.ask("POST", f"playlists/{both}/start", {})
    await wait_for(lambda: shows(playlist).state == "Both")
    await wait_for(lambda: shows(SHELF).attributes["effect"] == "Energy")
    await wait_for(lambda: shows(SHELF).attributes["effect"] == "Rainbow")
    await ledfx.ask("PATCH", "playlist-player", {"paused": True})
    await wait_for(lambda: shows(pause).state == STATE_ON)
    await ledfx.ask("DELETE", f"playlists/{both}")
    await wait_for(lambda: shows(playlist).state == "none")
    await wait_for(lambda: shows(playlist).attributes["options"] == ["none"])
    assert shows(pause).state == STATE_UNAVAILABLE


async def test_all_lights_off(ledfx: RealLedFx, shows: Shows, wait_for: Wait) -> None:
    await ledfx.ask("PATCH", "system", {"lights_off": True})
    await wait_for(lambda: shows("switch.ledfx_all_lights").state == STATE_OFF)
    assert shows(SHELF).state == STATE_OFF


async def test_brightness_of_all_lights(
    ledfx: RealLedFx, shows: Shows, wait_for: Wait
) -> None:
    assert shows("number.ledfx_brightness_of_all_lights").state == "100"
    await ledfx.ask("PATCH", "config", {"global_brightness": 0.25})
    await wait_for(lambda: shows("number.ledfx_brightness_of_all_lights").state == "25")


async def test_sending_is_paused(
    ledfx: RealLedFx, shows: Shows, wait_for: Wait
) -> None:
    switch = "switch.ledfx_send_to_the_lights"
    assert shows(switch).state == STATE_ON
    await ledfx.ask("PATCH", "system", {"sending_paused": True})
    await wait_for(lambda: shows(switch).state == STATE_OFF)


async def test_sound(
    hass: HomeAssistant, ledfx: RealLedFx, lights: Lights, shows: Shows, wait_for: Wait
) -> None:
    """A page of LedFx in a browser can be its sound input. So can this test."""
    await ledfx.run(lights.shelf, "energy")  # it only listens for one that needs it
    assert ledfx.session
    url = f"http://{ledfx.host}:{ledfx.port}/api/v2/websocket"
    async with ledfx.session.ws_connect(url) as socket:
        assert (await socket.receive_json())["type"] == "hello"
        stream = {"type": "open_sound_stream", "id": 7, "name": "Tone"}
        await socket.send_json(stream | {"sample_rate": 48000})
        assert (await socket.receive_json())["type"] == "ok"
        await wait_for(lambda: "Tone" in shows(SOUND_INPUT).attributes["options"])
        await hass.services.async_call(
            "select",
            "select_option",
            {"entity_id": SOUND_INPUT, "option": "Tone"},
            blocking=True,
        )
        assert shows(SOUND_INPUT).state == "Tone"

        async def play() -> None:
            size = 800
            for part in count():
                loud = 24000 if part // 15 % 2 else 9000
                tone = (
                    int(loud * math.sin(2 * math.pi * 220 * at / 48000))
                    for at in range(part * size, (part + 1) * size)
                )
                head = struct.pack("<BBHHHI", 3, 0, 1, size, 0, 7)
                await socket.send_bytes(head + struct.pack(f"<{size}h", *tone))
                await asyncio.sleep(size / 48000)

        player = asyncio.create_task(play())
        await wait_for(lambda: shows(SOUND).state == STATE_ON)
        player.cancel()
    await wait_for(lambda: shows(SOUND).state != STATE_ON)


async def test_ledfx_lists_home_assistant(
    hass: HomeAssistant, ledfx: RealLedFx, loaded: MockConfigEntry, wait_for: Wait
) -> None:
    [client] = await ledfx.ask("GET", "clients")
    assert client["name"].startswith("Home Assistant")
    await hass.config_entries.async_unload(loaded.entry_id)
    async with asyncio.timeout(5):
        while await ledfx.ask("GET", "clients"):
            await asyncio.sleep(0.1)
