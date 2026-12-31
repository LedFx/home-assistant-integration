"""What Home Assistant asks for, LedFx does, and Home Assistant shows it."""

import asyncio
from typing import Any

from homeassistant.const import STATE_OFF, STATE_ON, STATE_UNAVAILABLE
from homeassistant.core import Event, EventStateChangedData, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers.event import async_track_state_change_event
import pytest

from custom_components.ledfx.const import DOMAIN

from ..conftest import Wait
from .conftest import Lights, Shows
from .real_ledfx import RealLedFx

SHELF = "light.shelf"
MATRIX = "light.matrix"
SHELF_PRESET = "select.shelf_preset"

pytestmark = pytest.mark.usefixtures("loaded")


async def act(hass: HomeAssistant, action: str, entity_id: str, **data: Any) -> None:
    """Run an action, such as light.turn_on."""
    domain, _, name = action.partition(".")
    await hass.services.async_call(
        domain, name, {"entity_id": entity_id, **data}, blocking=True
    )


async def set_effect(hass: HomeAssistant, entity_id: str, **data: Any) -> None:
    await act(hass, f"{DOMAIN}.set_effect", entity_id, **data)


async def test_off_on_and_brightness(
    hass: HomeAssistant, ledfx: RealLedFx, lights: Lights, shows: Shows
) -> None:
    await act(hass, "light.turn_off", SHELF)
    assert (await ledfx.light(lights.shelf))["active"] is False
    assert shows(SHELF).state == STATE_OFF
    await act(hass, "light.turn_on", SHELF, brightness_pct=40)
    shelf = await ledfx.light(lights.shelf)
    assert (shelf["active"], shelf["effect"]["type"]) == (True, "rainbow")
    assert shelf["config"]["max_brightness"] == pytest.approx(0.4)
    assert shows(SHELF).attributes["brightness"] == 102


async def test_color(
    hass: HomeAssistant, ledfx: RealLedFx, lights: Lights, shows: Shows
) -> None:
    for color in ((255, 0, 0), (0, 0, 255)):  # starts the effect, then changes it
        await act(hass, "light.turn_on", SHELF, rgb_color=color)
        effect = (await ledfx.light(lights.shelf))["effect"]
        assert effect["type"] == "single_color"
        assert shows(SHELF).attributes["rgb_color"] == color


async def test_on_for_a_light_that_never_ran(
    hass: HomeAssistant, ledfx: RealLedFx, lights: Lights, shows: Shows
) -> None:
    assert shows(MATRIX).state == STATE_OFF
    await act(hass, "light.turn_on", MATRIX)
    assert (await ledfx.light(lights.matrix))["active"]
    assert shows(MATRIX).state == STATE_ON


async def test_every_effect_starts_and_shows_its_name(
    hass: HomeAssistant, ledfx: RealLedFx, lights: Lights, shows: Shows
) -> None:
    names = shows(MATRIX).attributes["effect_list"]
    types = {each["type"] for each in await ledfx.ask("GET", "schemas/effect")}
    assert len(names) == len(types)
    seen = set()
    for name in names:
        await act(hass, "light.turn_on", MATRIX, effect=name)
        light = await ledfx.light(lights.matrix)
        assert (name, light["active"]) == (name, True)
        assert (name, shows(MATRIX).attributes["effect"]) == (name, name)
        assert (name, shows("select.matrix_preset").state) != (name, "unavailable")
        seen.add(light["effect"]["type"])
    assert seen == types
    # Those for rows are not offered on a strip.
    assert set(shows(SHELF).attributes["effect_list"]) < set(names)


async def test_preset(
    hass: HomeAssistant, ledfx: RealLedFx, lights: Lights, shows: Shows
) -> None:
    options = shows(SHELF_PRESET).attributes["options"]
    presets = await ledfx.ask("GET", "effects/rainbow/presets")
    assert sorted(options) == sorted(preset["name"] for preset in presets)
    other = next(name for name in options if name != shows(SHELF_PRESET).state)
    await act(hass, "select.select_option", SHELF_PRESET, option=other)
    assert shows(SHELF_PRESET).state == other
    [wanted] = [preset for preset in presets if preset["name"] == other]
    shelf = await ledfx.light(lights.shelf)
    assert shelf["matching_preset_id"] == wanted["id"]


async def test_gradient(
    hass: HomeAssistant, ledfx: RealLedFx, lights: Lights, shows: Shows, wait_for: Wait
) -> None:
    select = "select.shelf_gradient"
    assert shows(select).state == STATE_UNAVAILABLE  # Rainbow has none
    await act(hass, "light.turn_on", SHELF, effect="Blocks")
    assert shows(select).state == "Rainbow"  # what LedFx starts it with
    before = (await ledfx.light(lights.shelf))["effect"]["config"]
    await act(hass, "select.select_option", select, option="Ocean")
    [ocean] = [g for g in await ledfx.ask("GET", "gradients") if g["name"] == "Ocean"]
    after = (await ledfx.light(lights.shelf))["effect"]["config"]
    assert after == before | {"gradient": ocean["id"]}
    assert shows(select).state == "Ocean"
    # It can be chosen for a light that is off, and doesn't switch it on.
    await act(hass, "light.turn_off", SHELF)
    await act(hass, "select.select_option", select, option="Sunset")
    assert (shows(select).state, shows(SHELF).state) == ("Sunset", STATE_OFF)


async def test_scene(
    hass: HomeAssistant,
    ledfx: RealLedFx,
    lights: Lights,
    shows: Shows,
    wait_for: Wait,
) -> None:
    await ledfx.ask("POST", "scenes", {"name": "Party"})
    await wait_for(lambda: hass.states.get("scene.ledfx_party"))
    await ledfx.run(lights.shelf, "energy")
    await wait_for(lambda: shows(SHELF).attributes["effect"] == "Energy")
    await act(hass, "scene.turn_on", "scene.ledfx_party")
    await wait_for(lambda: shows(SHELF).attributes["effect"] == "Rainbow")
    await wait_for(lambda: shows("sensor.ledfx_scene").state == "Party")


async def test_playlist(
    hass: HomeAssistant, ledfx: RealLedFx, lights: Lights, shows: Shows, wait_for: Wait
) -> None:
    async def until_it_shows(effect: str) -> None:
        await wait_for(lambda: shows(SHELF).attributes["effect"] == effect)

    playlist, pause = "select.ledfx_playlist", "switch.ledfx_pause_playlist"
    effects = ("energy", "rainbow", "fade")
    evening = await ledfx.add_playlist("Evening", lights.shelf, effects, 600)
    await wait_for(lambda: "Evening" in shows(playlist).attributes["options"])
    await act(hass, "select.select_option", playlist, option="Evening")
    player = await ledfx.ask("GET", "playlist-player")
    assert (player["playlist_id"], shows(playlist).state) == (evening, "Evening")
    await until_it_shows("Energy")
    await act(hass, "button.press", "button.ledfx_next_scene")
    await until_it_shows("Rainbow")
    await act(hass, "button.press", "button.ledfx_previous_scene")
    await until_it_shows("Energy")
    # A light that is off doesn't stay so, as the README says.
    await act(hass, "light.turn_off", SHELF)
    await act(hass, "button.press", "button.ledfx_next_scene")
    await until_it_shows("Rainbow")
    assert shows(SHELF).state == STATE_ON
    for action, paused, state in (("on", True, STATE_ON), ("off", False, STATE_OFF)):
        await act(hass, f"switch.turn_{action}", pause)
        assert (await ledfx.ask("GET", "playlist-player"))["paused"] is paused
        assert shows(pause).state == state
    await act(hass, "select.select_option", playlist, option="none")
    assert (await ledfx.ask("GET", "playlist-player"))["playlist_id"] is None
    assert shows(playlist).state == "none"
    # The lights go on with what the last scene gave them.
    assert shows(SHELF).attributes["effect"] == "Rainbow"


async def test_messages(
    hass: HomeAssistant, ledfx: RealLedFx, lights: Lights, shows: Shows, wait_for: Wait
) -> None:
    def shows_effect(name: str) -> bool:
        light = shows(MATRIX)
        return light.state == STATE_ON and light.attributes["effect"] == name

    async def send(message: str) -> None:
        await act(hass, "notify.send_message", "notify.matrix_message", message=message)
        assert shows_effect("Texter")
        effect = (await ledfx.light(lights.matrix))["effect"]
        assert effect["config"]["text"] == message

    await send("Hi")
    await wait_for(lambda: shows(MATRIX).state == STATE_OFF)  # as it was before
    await act(hass, "light.turn_on", MATRIX, effect="Energy")
    await send("The first of two")
    await send("Hi")
    await wait_for(lambda: shows_effect("Energy"))


async def test_changes_in_silence(
    hass: HomeAssistant, ledfx: RealLedFx, shows: Shows
) -> None:
    switch = "switch.ledfx_change_the_lights_when_the_sound_stops"
    dark = {"silence_scene": {"timeout_s": 60, "action": {"type": "dark"}}}
    await ledfx.ask("PATCH", "config", dark)
    for action, enabled, state in (("on", True, STATE_ON), ("off", False, STATE_OFF)):
        await act(hass, f"switch.turn_{action}", switch)
        kept = {"enabled": enabled, "timeout_s": 60, "action": {"type": "dark"}}
        config = await ledfx.ask("GET", "config?key=silence_scene")
        assert config["silence_scene"].items() >= kept.items()
        assert shows(switch).state == state


async def test_all_lights(
    hass: HomeAssistant, ledfx: RealLedFx, lights: Lights, shows: Shows, wait_for: Wait
) -> None:
    await act(hass, "switch.turn_off", "switch.ledfx_all_lights")
    assert (await ledfx.ask("GET", "system"))["lights_off"] is True
    assert shows(SHELF).state == STATE_OFF
    before = await ledfx.light(lights.shelf)
    with pytest.raises(ServiceValidationError):
        await act(hass, "light.turn_on", SHELF, effect="Energy")
    assert await ledfx.light(lights.shelf) == before
    await act(hass, "switch.turn_on", "switch.ledfx_all_lights")
    await wait_for(lambda: shows(SHELF).state == STATE_ON)


async def test_brightness_of_all_lights(
    hass: HomeAssistant, ledfx: RealLedFx, lights: Lights, shows: Shows
) -> None:
    await ledfx.run(lights.shelf, "single_color", color="white")
    await act(
        hass, "number.set_value", "number.ledfx_brightness_of_all_lights", value=40
    )
    assert (await ledfx.ask("GET", "config"))["global_brightness"] == 0.4
    assert shows("number.ledfx_brightness_of_all_lights").state == "40"
    async with asyncio.timeout(5):
        while await ledfx.color_shown(lights.shelf) != (102, 102, 102):
            await asyncio.sleep(0.02)
    assert shows(SHELF).attributes["brightness"] == 255
    assert shows(MATRIX).state == STATE_OFF


async def test_send_to_the_lights(
    hass: HomeAssistant, ledfx: RealLedFx, lights: Lights, shows: Shows
) -> None:
    switch = "switch.ledfx_send_to_the_lights"
    await act(hass, "switch.turn_off", switch)
    assert (await ledfx.ask("GET", "system"))["sending_paused"] is True
    assert shows(switch).state == STATE_OFF
    # What runs goes on meanwhile, and something else can start.
    assert shows(SHELF).state == STATE_ON
    await act(hass, "light.turn_on", SHELF, effect="Energy")
    assert (await ledfx.light(lights.shelf))["effect"]["type"] == "energy"
    await act(hass, "switch.turn_on", switch)
    assert (await ledfx.ask("GET", "system"))["sending_paused"] is False
    assert shows(switch).state == STATE_ON


@pytest.mark.parametrize(("state", "after"), [(STATE_ON, "Rainbow"), (STATE_OFF, None)])
async def test_set_effect_for_a_while(
    hass: HomeAssistant,
    ledfx: RealLedFx,
    lights: Lights,
    shows: Shows,
    wait_for: Wait,
    state: str,
    after: str | None,
) -> None:
    """The doorbell of the README. A light that is off shows no effect."""
    await act(hass, f"light.turn_{state}", SHELF)
    before = (await ledfx.light(lights.shelf))["effect"]
    await set_effect(
        hass, SHELF, effect="Single Color", settings={"color": "red"}, restore_after=1
    )
    assert shows(SHELF).state == STATE_ON
    assert shows(SHELF).attributes["rgb_color"] == (255, 0, 0)
    await wait_for(lambda: shows(SHELF).attributes["effect"] == after)
    assert shows(SHELF).state == state
    assert (await ledfx.light(lights.shelf))["effect"] == before


@pytest.mark.parametrize(("state", "after"), [(STATE_ON, "Rainbow"), (STATE_OFF, None)])
async def test_restore_effect(
    hass: HomeAssistant,
    ledfx: RealLedFx,
    lights: Lights,
    shows: Shows,
    state: str,
    after: str | None,
) -> None:
    """Before its time is up, as when somebody disarms the alarm."""
    await act(hass, f"light.turn_{state}", SHELF)
    before = (await ledfx.light(lights.shelf))["effect"]
    red = {"effect": "Single Color", "settings": {"color": "red"}}
    await set_effect(hass, SHELF, **red, restore_after=3600)
    assert shows(SHELF).attributes["rgb_color"] == (255, 0, 0)
    for _ in range(2):  # the second time there is nothing to end
        await act(hass, f"{DOMAIN}.restore_effect", SHELF)
        assert (shows(SHELF).state, shows(SHELF).attributes["effect"]) == (state, after)
        assert (await ledfx.light(lights.shelf))["effect"] == before


async def test_flash(hass: HomeAssistant, ledfx: RealLedFx, lights: Lights) -> None:
    async def until_it_is(color: tuple[int, int, int]) -> None:
        async with asyncio.timeout(5):
            while await ledfx.color_shown(lights.shelf) != color:
                await asyncio.sleep(0.02)

    await ledfx.run(lights.shelf, "single_color", color="blue")
    await until_it_is((0, 0, 255))
    before = await ledfx.light(lights.shelf)
    both = {"entity_id": [SHELF, MATRIX], "color": [255, 0, 0]}
    await hass.services.async_call(
        DOMAIN, "flash", both | {"duration": 1, "fade": 0}, blocking=True
    )
    await until_it_is((255, 0, 0))
    assert await ledfx.light(lights.shelf) == before  # the effect goes on below it
    assert not (await ledfx.light(lights.matrix))["active"]
    await until_it_is((0, 0, 255))
    # LedFx knows its colors by name too, and says what it doesn't know.
    await act(hass, f"{DOMAIN}.flash", SHELF, color="lime", duration=1)
    await until_it_is((0, 255, 0))
    with pytest.raises(ServiceValidationError):
        await act(hass, f"{DOMAIN}.flash", SHELF, color="nocolor")


async def test_set_effect_with_a_preset_and_settings(
    hass: HomeAssistant, ledfx: RealLedFx, lights: Lights
) -> None:
    presets = await ledfx.ask("GET", "effects/rainbow/presets")
    preset = next(each for each in presets if each["id"] != "reset")
    await set_effect(
        hass, SHELF, effect="Rainbow", preset=preset["name"], settings={"speed": 7}
    )
    config = (await ledfx.light(lights.shelf))["effect"]["config"]
    given = preset["effect"]["config"] | {"speed": 7}
    assert {name: config[name] for name in given} == given
    await set_effect(hass, SHELF, settings={"speed": 3})
    assert (await ledfx.light(lights.shelf))["effect"]["config"]["speed"] == 3


async def test_set_effect_with_a_preset_of_a_blender(
    hass: HomeAssistant, ledfx: RealLedFx, lights: Lights
) -> None:
    """Such a preset also has the three effects that the Blender mixes."""

    async def mix() -> dict[str, str]:
        parts = (await ledfx.light(lights.matrix))["effect"]["parts"]
        return {name: part and part["type"] for name, part in parts.items()}

    def parts(mask: str) -> dict[str, dict[str, str]]:
        return {
            "mask": {"type": mask},
            "foreground": {"type": "rainbow"},
            "background": {"type": "single_color"},
        }

    new = {"name": "Mix", "config": {}, "parts": parts("energy")}
    preset = await ledfx.ask("POST", "effects/blender/presets", new)
    try:
        await ledfx.ask(
            "PUT",
            f"virtuals/{lights.matrix}/effect",
            {"type": "blender", "parts": parts("scan")},
        )
        before = await mix()
        chosen = {"effect": "Blender", "preset": "Mix"}
        await set_effect(hass, MATRIX, **chosen, restore_after=60)
        assert await mix() == before | {"mask": "energy"}
        await act(hass, f"{DOMAIN}.restore_effect", MATRIX)
        assert await mix() == before
        await set_effect(hass, MATRIX, **chosen, settings={"brightness": 0.5})
        assert await mix() == before | {"mask": "energy"}
        # LedFx's own preset has none, and leaves those of the light.
        built_in = {"effect": "Blender", "preset": "reset"}
        await set_effect(hass, MATRIX, **built_in, settings={"brightness": 0.7})
        assert await mix() == before | {"mask": "energy"}
    finally:
        await ledfx.ask("DELETE", f"effects/blender/presets/{preset['id']}")


@pytest.mark.parametrize(
    ("settings", "reason"),
    [
        ({"color": "nocolor"}, "color: "),
        ({"speed": 1000}, "speed: "),
        ({"nonsense": 1}, "nonsense: "),
        ({"color": "nocolor", "brightness": "much"}, r"brightness: .*; color: "),
    ],
)
async def test_ledfx_says_what_is_wrong(
    hass: HomeAssistant,
    ledfx: RealLedFx,
    lights: Lights,
    settings: dict[str, object],
    reason: str,
) -> None:
    before = await ledfx.light(lights.shelf)
    with pytest.raises(HomeAssistantError, match=reason):
        await set_effect(hass, SHELF, effect="Single Color", settings=settings)
    assert (await ledfx.light(lights.shelf))["effect"] == before["effect"]


async def test_a_light_that_fades_out_shows_off_all_the_time(
    hass: HomeAssistant, ledfx: RealLedFx, lights: Lights, shows: Shows
) -> None:
    config = {"transition_time": 2, "transition_mode": "Add"}
    await ledfx.ask("PATCH", f"virtuals/{lights.shelf}", {"config": config})
    await hass.async_block_till_done()
    seen: list[str] = []

    @callback
    def note(event: Event[EventStateChangedData]) -> None:
        if (new := event.data["new_state"]) and new.state not in seen[-1:]:
            seen.append(new.state)

    stop = async_track_state_change_event(hass, SHELF, note)
    await act(hass, "light.turn_off", SHELF)
    assert shows(SHELF).state == STATE_OFF
    await asyncio.sleep(2.5)
    assert seen == [STATE_OFF]
    # Pressed again in the middle of it.
    await act(hass, "light.turn_on", SHELF)
    await act(hass, "light.turn_off", SHELF)
    await asyncio.sleep(0.5)
    await act(hass, "light.turn_on", SHELF, effect="Energy")
    await asyncio.sleep(2.5)
    stop()
    assert seen == [STATE_OFF, STATE_ON, STATE_OFF, STATE_ON]
    shelf = await ledfx.light(lights.shelf)
    assert (shelf["active"], shelf["effect"]["type"]) == (True, "energy")
