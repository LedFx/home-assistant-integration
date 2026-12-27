"""What only a real Home Assistant shows.

That it loads the integration, with its forms and texts, and what happens to it through
restarts, a cut connection and a real MQTT broker. What LedFx's lights do is in
with_ledfx, which is faster.
"""

import asyncio
import json

from ..with_ledfx.real_ledfx import LedFxOfAnImage, run
from .conftest import Becomes, address_of
from .real_home_assistant import BROKER_IMAGE, RealHomeAssistant

SHELF = "light.shelf"


async def test_the_form(home: RealHomeAssistant, ledfx: LedFxOfAnImage) -> None:
    form = await home.start_flow("ledfx")
    assert form["step_id"] == "manual"
    form = await home.fill_in(form, **address_of(ledfx, port=8889))
    assert form["errors"] == {"base": "cannot_connect"}
    https = {"ssl": True, "verify_ssl": True}
    form = await home.fill_in(form, **address_of(ledfx, https=https))
    assert "HTTPS doesn't work" in form["description_placeholders"]["reason"]
    # The address as somebody copies it from the browser.
    page = f"http://{ledfx.host}:{ledfx.port}/#/Home"
    form = await home.fill_in(form, **address_of(ledfx, host=page))
    assert form["type"] == "create_entry"
    again = await home.start_flow("ledfx")
    again = await home.fill_in(again, **address_of(ledfx))
    assert again["reason"] == "already_configured"


async def test_entities(home: RealHomeAssistant, entry: str, becomes: Becomes) -> None:
    await becomes(SHELF, "on")
    registry = (await home.say("config/entity_registry/list"))["result"]
    assert {each["entity_id"] for each in registry if each["platform"] == "ledfx"} == {
        "binary_sensor.ledfx_sound",
        "button.ledfx_next_scene",
        "button.ledfx_previous_scene",
        SHELF,
        "number.ledfx_brightness_of_all_lights",
        "scene.ledfx_party",
        "select.ledfx_playlist",
        "select.ledfx_sound_input",
        "select.shelf_gradient",
        "select.shelf_preset",
        "sensor.ledfx_scene",
        "sensor.ledfx_song",
        "switch.ledfx_all_lights",
        "switch.ledfx_pause_playlist",
        "switch.ledfx_send_to_the_lights",
        "update.ledfx_update",
    }


async def test_what_people_read_when_ledfx_refuses(
    home: RealHomeAssistant, entry: str, becomes: Becomes
) -> None:
    await becomes(SHELF, "on")
    wrong = {"effect": "Single Color", "settings": {"color": "nocolor"}}
    answer = await home.act("ledfx.set_effect", SHELF, **wrong)
    assert "LedFx refused: color: " in answer["error"]["message"]
    answer = await home.act("ledfx.set_effect", SHELF, effect="Nonsense")
    assert "This light has no effect Nonsense" in answer["error"]["message"]
    assert (await home.act("switch.turn_off", "switch.ledfx_all_lights"))["success"]
    answer = await home.act("light.turn_on", SHELF)
    assert "All lights are off in LedFx" in answer["error"]["message"]


async def test_both_restart(
    home: RealHomeAssistant, ledfx: LedFxOfAnImage, entry: str, becomes: Becomes
) -> None:
    await becomes(SHELF, "on")
    renamed = await home.say(
        "config/entity_registry/update", entity_id=SHELF, new_entity_id="light.mine"
    )
    assert renamed["success"]
    await asyncio.to_thread(ledfx.stop)
    await becomes("light.mine", "unavailable")
    await asyncio.to_thread(ledfx.start)
    await becomes("light.mine", "on", 60)
    await asyncio.to_thread(home.restart)
    await home.has_started()
    await becomes("light.mine", "on", 60)
    assert await home.state(SHELF) is None


def _set_link(ledfx: LedFxOfAnImage, state: str) -> None:
    """Pull LedFx's network cable, or put it back in."""
    run(
        *("docker", "run", "--rm", "--network", f"container:{ledfx.name}"),
        *("--cap-add", "NET_ADMIN", "--entrypoint", "ip", BROKER_IMAGE),
        *("link", "set", "eth0", state),
    )


async def test_a_cut_connection(
    home: RealHomeAssistant, ledfx: LedFxOfAnImage, entry: str, becomes: Becomes
) -> None:
    """Nobody says goodbye then. It is noticed within a minute."""
    await becomes(SHELF, "on")
    _set_link(ledfx, "down")
    try:
        await becomes(SHELF, "unavailable", 90)
    finally:
        _set_link(ledfx, "up")
    await becomes(SHELF, "on", 90)


async def test_lights_that_are_there_through_mqtt_too(
    home: RealHomeAssistant, ledfx: LedFxOfAnImage, entry: str, becomes: Becomes
) -> None:
    broker = {"broker": home.broker, "port": 1883}
    form = await home.start_flow("mqtt")
    form = await home.fill_in(
        form,
        **broker,
        protocol="5",
        other_settings={"set_client_cert": False, "set_ca_cert": "off"},
    )
    assert form["type"] == "create_entry", form
    config = {"name": "Home", "ip_address": home.broker, "port": 1883}
    mqtt = {"type": "mqtt_hass", "active": True, "config": config}
    await ledfx.ask("POST", "integrations", mqtt)

    async def lights_of_mqtt() -> list[str]:
        registry = (await home.say("config/entity_registry/list"))["result"]
        lights = [each for each in registry if each["entity_id"].startswith("light.")]
        return [each["entity_id"] for each in lights if each["platform"] == "mqtt"]

    async def issues() -> list[str]:
        found = (await home.say("repairs/list_issues"))["result"]["issues"]
        return [each["issue_id"] for each in found if each["domain"] == "ledfx"]

    async with asyncio.timeout(30):
        while not (await lights_of_mqtt() and await issues()):
            await asyncio.sleep(0.5)
    [issue] = await issues()
    start = {"handler": "ledfx", "issue_id": issue}
    flow = await home.ask("POST", "repairs/issues/fix", start)
    done = await home.ask(
        "POST",
        f"repairs/issues/fix/{flow['flow_id']}",
        {"next_step_id": "delete_mqtt"},
    )
    assert done["type"] == "create_entry"
    async with asyncio.timeout(30):
        while await lights_of_mqtt() or await issues():
            await asyncio.sleep(0.5)
    assert await home.state(SHELF) == "on"


async def test_ledfx_moves_to_another_port(
    home: RealHomeAssistant, ledfx: LedFxOfAnImage, entry: str, becomes: Becomes
) -> None:
    form = await home.start_flow("ledfx", entry_id=entry)
    assert form["step_id"] == "reconfigure"
    form = await home.fill_in(form, **address_of(ledfx, port=8889))
    assert form["errors"] == {"base": "cannot_connect"}
    before = ledfx.port
    await ledfx.ask("PATCH", "config", {"port": 8899})
    try:
        await asyncio.to_thread(ledfx.stop)
        ledfx.port = 8899
        await asyncio.to_thread(ledfx.start)
        done = await home.fill_in(form, **address_of(ledfx))
        assert done["reason"] == "reconfigure_successful"
        await becomes(SHELF, "on", 30)
    finally:
        await ledfx.ask("PATCH", "config", {"port": before})
        await asyncio.to_thread(ledfx.stop)
        ledfx.port = before
        await asyncio.to_thread(ledfx.start)


async def test_removal_leaves_nothing(
    home: RealHomeAssistant, ledfx: LedFxOfAnImage, entry: str, becomes: Becomes
) -> None:
    await becomes(SHELF, "on")
    diagnostics = await home.ask("GET", f"diagnostics/config_entry/{entry}")
    assert diagnostics["data"]["ledfx"]["virtuals"]
    assert ledfx.host not in json.dumps(diagnostics["data"])
    await home.ask("DELETE", f"config/config_entries/entry/{entry}")
    await becomes(SHELF, None)
    for registry in ("entity", "device"):
        found = (await home.say(f"config/{registry}_registry/list"))["result"]
        assert entry not in json.dumps(found)
    assert await ledfx.ask("GET", "clients") == []


async def test_no_errors_in_the_log(home: RealHomeAssistant, entry: str) -> None:
    """Of all tests before, but for what they cause: refusals, and a cut connection."""
    caused = (
        "LedFx refused: ",
        "This light has no effect",
        "All lights are off",
        "Could not connect to LedFx",
    )
    errors = [
        line
        for line in home.log().splitlines()
        if "ERROR" in line and "ledfx" in line.lower()
    ]
    assert [line for line in errors if not any(c in line for c in caused)] == []
