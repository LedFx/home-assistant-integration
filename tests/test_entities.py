"""Tests of the other entities."""

from homeassistant.const import STATE_OFF, STATE_ON, STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import device_registry as dr, entity_registry as er
import pytest
from pytest_homeassistant.common import MockConfigEntry

from .conftest import Wait
from .fake_ledfx import EVENING, MATRIX, PARTY, SHELF, FakeLedFx

pytestmark = pytest.mark.usefixtures("loaded")


def value(hass: HomeAssistant, entity_id: str) -> str | None:
    state = hass.states.get(entity_id)
    return state.state if state else None


async def test_lights_are_linked_to_the_same_hardware(
    hass: HomeAssistant, ledfx: FakeLedFx, loaded: MockConfigEntry, wait_for: Wait
) -> None:
    registry = dr.async_get(hass)
    other = MockConfigEntry(domain="wled")
    other.add_to_hass(hass)
    connections = {(dr.CONNECTION_NETWORK_MAC, "aa:bb:cc:dd:ee:ff")}
    wled = registry.async_get_or_create(
        config_entry_id=other.entry_id, connections=connections, name="Shelf"
    )

    def linked() -> set[str | None]:
        return {
            device.name
            for device in registry.async_get_devices(connections=connections)
            if device.id != wled.id
        }

    async def say(shelf: str | None, matrix: str | None) -> None:
        for device, address in zip(ledfx.devices[:2], (shelf, matrix), strict=True):
            device["mac_address"] = address
        await ledfx.tell("device")

    assert linked() == set()  # 3.0.0rc1 doesn't say the address
    await say("AA:BB:CC:DD:EE:FF", None)
    await wait_for(lambda: linked() == {"Shelf"})
    await say(None, "aa:bb:cc:dd:ee:ff")  # from one light to the other
    await wait_for(lambda: linked() == {"Matrix"})
    await say("aa:bb:cc:dd:ee:ff", "aa:bb:cc:dd:ee:ff")  # two devices for one WLED
    await ledfx.tell("virtual")
    await wait_for(lambda: len(linked()) == 1)
    await say(None, None)
    await wait_for(lambda: linked() == set())
    names = dr.async_entries_for_config_entry(registry, loaded.entry_id)
    assert {device.name for device in names} == {"LedFx", "Shelf", "Matrix"}


async def test_preset(hass: HomeAssistant, ledfx: FakeLedFx) -> None:
    assert value(hass, "select.shelf_preset") == "reset"
    # A light without an effect has no presets.
    assert value(hass, "select.matrix_preset") == STATE_UNAVAILABLE
    await hass.services.async_call(
        "select",
        "select_option",
        {"entity_id": "select.shelf_preset", "option": "Cascade"},
        blocking=True,
    )
    assert ledfx.changes() == [
        (
            "POST",
            f"virtuals/{SHELF}/apply-preset",
            {"type": "rainbow", "preset_id": "cascade"},
        )
    ]
    assert value(hass, "select.shelf_preset") == "Cascade"


async def test_new_preset(
    hass: HomeAssistant, ledfx: FakeLedFx, wait_for: Wait
) -> None:
    ledfx.presets["rainbow"].append(
        {"id": "mine", "name": "Mine", "effect": {"type": "rainbow", "config": {}}}
    )
    ledfx.virtuals[SHELF]["matching_preset_id"] = "mine"
    # LedFx names only the effect type, and no light.
    await ledfx.tell("preset", "rainbow")
    await wait_for(lambda: value(hass, "select.shelf_preset") == "Mine")


async def test_gradient(hass: HomeAssistant, ledfx: FakeLedFx, wait_for: Wait) -> None:
    async def run(effect_type: str, **config: object) -> None:
        ledfx.virtuals[SHELF]["effect"] = {"type": effect_type, "config": config}
        await ledfx.tell("virtual", SHELF)

    async def shows(state: str) -> None:
        await wait_for(lambda: value(hass, "select.shelf_gradient") == state)

    # Neither an effect without a gradient has it, nor a light without an effect.
    assert value(hass, "select.shelf_gradient") == STATE_UNAVAILABLE
    assert value(hass, "select.matrix_gradient") == STATE_UNAVAILABLE
    await run("plasma2d", gradient="grd_0000000002")
    await shows("Dancefloor")
    await hass.services.async_call(
        "select",
        "select_option",
        {"entity_id": "select.shelf_gradient", "option": "Ocean"},
        blocking=True,
    )
    change = {"type": "plasma2d", "config": {"gradient": "grd_0000000004"}}
    assert ledfx.changes() == [("PATCH", f"virtuals/{SHELF}/effect", change)]
    assert value(hass, "select.shelf_gradient") == "Ocean"
    # An effect can have the colors themselves, of a gradient or of one's own.
    await run("plasma2d", gradient="red, blue")
    await shows("Dancefloor")
    await run("plasma2d", gradient="red, white")
    await shows(STATE_UNKNOWN)
    # A new one, with the name of another.
    new = {"id": "grd_new", "name": "Ocean", "value": "red, white"}
    ledfx.gradients.append(new)
    await ledfx.tell("gradient", "grd_new")
    await shows("Ocean (2)")


async def test_sound_input(hass: HomeAssistant, ledfx: FakeLedFx) -> None:
    assert value(hass, "select.ledfx_sound_input") == STATE_UNKNOWN
    await hass.services.async_call(
        "select",
        "select_option",
        {"entity_id": "select.ledfx_sound_input", "option": "Line in"},
        blocking=True,
    )
    assert ledfx.changes() == [
        ("PATCH", "config", {"audio": {"audio_device_id": "inp_4caf6d9439"}})
    ]
    assert value(hass, "select.ledfx_sound_input") == "Line in"


async def test_sound(hass: HomeAssistant, ledfx: FakeLedFx, wait_for: Wait) -> None:
    assert value(hass, "binary_sensor.ledfx_sound") == STATE_UNKNOWN
    ledfx.audio["state"] = "running"
    await ledfx.tell("audio_device")
    await wait_for(lambda: value(hass, "binary_sensor.ledfx_sound") == STATE_ON)
    ledfx.audio["state"] = "silent"
    await ledfx.tell("audio_device")
    await wait_for(lambda: value(hass, "binary_sensor.ledfx_sound") == STATE_OFF)


@pytest.mark.parametrize(
    ("entity_id", "field"),
    [
        ("switch.ledfx_all_lights", "lights_off"),
        ("switch.ledfx_send_to_the_lights", "sending_paused"),
    ],
)
async def test_switches(
    hass: HomeAssistant, ledfx: FakeLedFx, entity_id: str, field: str
) -> None:
    assert value(hass, entity_id) == STATE_ON
    for action, is_off, shown in (
        ("turn_off", True, STATE_OFF),
        ("turn_on", False, STATE_ON),
    ):
        await hass.services.async_call(
            "switch", action, {"entity_id": entity_id}, blocking=True
        )
        assert ledfx.changes() == [("PATCH", "system", {field: is_off})]
        assert value(hass, entity_id) == shown


async def test_brightness_of_all_lights(
    hass: HomeAssistant, ledfx: FakeLedFx, wait_for: Wait
) -> None:
    assert value(hass, "number.ledfx_brightness_of_all_lights") == "100"
    await hass.services.async_call(
        "number",
        "set_value",
        {"entity_id": "number.ledfx_brightness_of_all_lights", "value": 30},
        blocking=True,
    )
    assert ledfx.changes() == [("PATCH", "config", {"global_brightness": 0.3})]
    assert value(hass, "number.ledfx_brightness_of_all_lights") == "30"
    # Each light has its own besides, and none goes on by it.
    shelf = hass.states.get("light.shelf")
    assert shelf
    assert shelf.attributes["brightness"] == 255
    assert value(hass, "light.matrix") == STATE_OFF
    ledfx.config["global_brightness"] = 0.555
    await ledfx.tell("config")
    await wait_for(lambda: value(hass, "number.ledfx_brightness_of_all_lights") == "56")


async def test_a_light_can_start_while_nothing_is_sent(
    hass: HomeAssistant, ledfx: FakeLedFx
) -> None:
    """It shows once LedFx sends again. That is no reason to stop an automation."""
    ledfx.system["sending_paused"] = True
    await ledfx.tell("system")
    await hass.services.async_call(
        "light", "turn_on", {"entity_id": "light.matrix"}, blocking=True
    )
    assert value(hass, "light.matrix") == STATE_ON


@pytest.mark.parametrize(
    ("domain", "action", "data"),
    [
        ("scene", "turn_on", {"entity_id": "scene.ledfx_party"}),
        (
            "select",
            "select_option",
            {"entity_id": "select.shelf_preset", "option": "Cascade"},
        ),
        (
            "select",
            "select_option",
            {"entity_id": "select.ledfx_playlist", "option": "Evening"},
        ),
        (
            "notify",
            "send_message",
            {"entity_id": "notify.matrix_message", "message": "Hi"},
        ),
    ],
)
async def test_nothing_starts_while_all_lights_are_off(
    hass: HomeAssistant,
    ledfx: FakeLedFx,
    domain: str,
    action: str,
    data: dict[str, str],
) -> None:
    switch = {"entity_id": "switch.ledfx_all_lights"}
    await hass.services.async_call("switch", "turn_off", switch, blocking=True)
    ledfx.changes()
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(domain, action, data, blocking=True)
    assert ledfx.changes() == []
    # Right after this, as in an automation, it works.
    await hass.services.async_call("switch", "turn_on", switch, blocking=True)
    await hass.services.async_call(domain, action, data, blocking=True)
    assert len(ledfx.changes()) == 2


async def test_problem(hass: HomeAssistant, ledfx: FakeLedFx, wait_for: Wait) -> None:
    sensor = "binary_sensor.shelf_problem"
    shelf, matrix, _ = ledfx.devices

    async def shows(state: str, reason: str | None = None) -> None:
        await wait_for(
            lambda: (
                (now := hass.states.get(sensor))
                and (now.state, now.attributes["reason"]) == (state, reason)
            )
        )

    def trouble(reason: str, day: int) -> dict[str, object]:
        since = f"2026-12-{day}T10:00:00Z"
        return {"code": None, "reason": reason, "message": None, "since": since}

    assert value(hass, sensor) == STATE_UNKNOWN  # LedFx hasn't asked the WLED yet
    shelf["contact"] = "answered"
    await ledfx.tell("device", "dev_shelf")
    await shows(STATE_OFF)
    shelf["trouble"] = trouble("No answer from 192.0.2.8.", 31)
    await ledfx.tell("device", "dev_shelf")
    await shows(STATE_ON, "No answer from 192.0.2.8.")
    assert value(hass, "binary_sensor.matrix_problem") == STATE_UNKNOWN

    # A light on several devices, of which another one failed first.
    ledfx.virtuals[SHELF]["segments"] += [
        {"device_id": device_id, "start": 0, "end": 9, "invert": False}
        for device_id in ("gap", "dev_matrix")
    ]
    matrix["trouble"] = trouble("The connection to 192.0.2.9 was lost.", 30)
    await ledfx.tell("virtual", SHELF)
    await ledfx.tell("device")
    await shows(STATE_ON, "The connection to 192.0.2.9 was lost.")
    shelf["trouble"] = matrix["trouble"] = None
    await ledfx.tell("device")
    await shows(STATE_UNKNOWN)  # nothing is wrong with one, and the other never says
    matrix["contact"] = "answered"
    await ledfx.tell("device")
    await shows(STATE_OFF)


async def send(hass: HomeAssistant, message: str) -> None:
    await hass.services.async_call(
        "notify",
        "send_message",
        {"entity_id": "notify.matrix_message", "message": message},
        blocking=True,
    )


@pytest.mark.parametrize(
    ("pixels", "rows", "rotate", "percent", "speed", "seconds"),
    [
        # Letters of 8 pixels, 3 of them a second: 24 pixels.
        (256, 16, 0, 50, 3, (16 + 6 * 8) / 24),
        (256, 8, 0, 100, 1.5, (32 + 6 * 8) / 24),
        (256, 32, 1, 100, 1.5, (32 + 6 * 8) / 24),  # the same, hung upright
        # 16 pixels high and 4 wide: no faster than LedFx can.
        (64, 16, 0, 50, 3, (4 + 6 * 8) / 6),
    ],
)
async def test_message(
    hass: HomeAssistant,
    ledfx: FakeLedFx,
    wait_for: Wait,
    pixels: int,
    rows: int,
    rotate: int,
    percent: int,
    speed: float,
    seconds: float,
) -> None:
    """It scrolls through once, which depends on the shape of the matrix."""
    matrix = ledfx.virtuals[MATRIX]
    matrix |= {"pixel_count": pixels, "active": True}
    matrix["config"] |= {"rows": rows, "rotate": rotate, "max_brightness": 0.2}
    await ledfx.tell("virtual", MATRIX)
    await wait_for(
        lambda: (
            (light := hass.states.get("light.matrix"))
            and light.attributes.get("brightness") == 51
        )
    )
    await send(hass, " Hi\n you ")
    [(method, path, body)] = ledfx.changes()
    assert (method, path) == ("PUT", f"virtuals/{MATRIX}/effect")
    assert body
    assert body.pop("restore_after_s") == pytest.approx(seconds)
    settings = {"text": "Hi you", "height_percent": percent, "speed_option_1": speed}
    assert body == {"type": "texter2d", "config": settings}


async def test_only_a_matrix_shows_messages(
    hass: HomeAssistant, ledfx: FakeLedFx, wait_for: Wait
) -> None:
    async def has(entity_id: str, rows: int, *, is_there: bool) -> None:
        ledfx.virtuals[MATRIX]["config"]["rows"] = rows
        await ledfx.tell("virtual", MATRIX)
        await wait_for(lambda: bool(hass.states.get(entity_id)) is is_there)

    registry = er.async_get(hass)
    assert registry.async_get("notify.shelf_message") is None
    await has("notify.matrix_message", 1, is_there=False)
    assert registry.async_get("notify.matrix_message") is None
    await has("notify.matrix_message", 16, is_there=True)
    await send(hass, "Hi")
    assert len(ledfx.changes()) == 1


async def test_changes_in_silence(
    hass: HomeAssistant, ledfx: FakeLedFx, wait_for: Wait
) -> None:
    switch = "switch.ledfx_change_the_lights_when_the_sound_stops"
    assert value(hass, switch) == STATE_OFF
    await hass.services.async_call(
        "switch", "turn_on", {"entity_id": switch}, blocking=True
    )
    change = {"silence_scene": {"enabled": True}}
    assert ledfx.changes() == [("PATCH", "config", change)]
    assert value(hass, switch) == STATE_ON
    ledfx.config["silence_scene"]["enabled"] = False
    await ledfx.tell("config")
    await wait_for(lambda: value(hass, switch) == STATE_OFF)


async def activate_party(hass: HomeAssistant) -> None:
    await hass.services.async_call(
        "scene", "turn_on", {"entity_id": "scene.ledfx_party"}, blocking=True
    )


async def test_scene(hass: HomeAssistant, ledfx: FakeLedFx) -> None:
    await activate_party(hass)
    assert ledfx.changes() == [("POST", f"scenes/{PARTY}/activate", None)]


async def test_scene_that_could_not_set_a_light(
    hass: HomeAssistant, ledfx: FakeLedFx
) -> None:
    ledfx.not_set = [
        {"virtual_id": SHELF, "reason": "The effect is gone."},
        {"virtual_id": "vrt_gone", "reason": "The light is gone."},
    ]
    with pytest.raises(
        HomeAssistantError, match=r"Shelf: The effect is gone\.; The light is gone"
    ):
        await activate_party(hass)


async def test_the_scene_that_shows(
    hass: HomeAssistant, ledfx: FakeLedFx, wait_for: Wait
) -> None:
    async def show(*active: str, lights_off: bool = False) -> None:
        for scene_id, scene in ledfx.scenes.items():
            scene["active"] = scene_id in active
        ledfx.system["lights_off"] = lights_off
        await ledfx.tell("scene")
        await ledfx.tell("system")

    async def shows(name: str) -> None:
        await wait_for(lambda: value(hass, "sensor.ledfx_scene") == name)

    assert value(hass, "sensor.ledfx_scene") == STATE_UNKNOWN
    # Two for other lights, and with the same name.
    ledfx.scenes["scn_a"] = {"id": "scn_a", "name": "Calm", "active": False}
    ledfx.scenes["scn_b"] = {"id": "scn_b", "name": "Calm", "active": False}
    await show(PARTY)
    await shows("Party")
    sensor = hass.states.get("sensor.ledfx_scene")
    assert sensor
    assert sensor.attributes["options"] == ["Party", "Calm", "Calm (2)"]
    # The one that came last, until its lights show something else.
    await show(PARTY, "scn_a", "scn_b")
    await shows("Calm (2)")
    await show(PARTY, "scn_b")
    ledfx.scenes["scn_b"]["name"] = "Quiet"
    await ledfx.tell("scene", "scn_b")
    await shows("Quiet")
    await show(PARTY)
    await shows("Party")
    await show(PARTY, lights_off=True)
    await shows(STATE_UNKNOWN)
    await show(PARTY)
    await shows("Party")
    del ledfx.scenes[PARTY]
    await ledfx.tell("scene", PARTY)
    await shows(STATE_UNKNOWN)


async def choose_playlist(hass: HomeAssistant, name: str) -> None:
    await hass.services.async_call(
        "select",
        "select_option",
        {"entity_id": "select.ledfx_playlist", "option": name},
        blocking=True,
    )


async def test_playlist(hass: HomeAssistant, ledfx: FakeLedFx) -> None:
    playlist = hass.states.get("select.ledfx_playlist")
    assert playlist
    assert playlist.state == "none"
    assert playlist.attributes["options"] == ["none", "Evening", "Night"]
    await choose_playlist(hass, "Evening")
    assert ledfx.changes() == [("POST", f"playlists/{EVENING}/start", None)]
    assert value(hass, "select.ledfx_playlist") == "Evening"
    await choose_playlist(hass, "none")
    assert ledfx.changes() == [("POST", "playlist-player/stop", None)]
    assert value(hass, "select.ledfx_playlist") == "none"


async def test_control_of_a_playlist(hass: HomeAssistant, ledfx: FakeLedFx) -> None:
    next_scene, previous_scene = (
        "button.ledfx_next_scene",
        "button.ledfx_previous_scene",
    )
    pause = "switch.ledfx_pause_playlist"
    controls = (next_scene, previous_scene, pause)
    assert {value(hass, control) for control in controls} == {STATE_UNAVAILABLE}
    await choose_playlist(hass, "Evening")
    ledfx.changes()
    assert STATE_UNAVAILABLE not in {value(hass, control) for control in controls}
    for action, entity_id, asked in (
        ("button.press", next_scene, ("POST", "playlist-player/next", None)),
        ("button.press", previous_scene, ("POST", "playlist-player/previous", None)),
        ("switch.turn_on", pause, ("PATCH", "playlist-player", {"paused": True})),
    ):
        domain, _, name = action.partition(".")
        data = {"entity_id": entity_id}
        await hass.services.async_call(domain, name, data, blocking=True)
        assert ledfx.changes() == [asked]
    assert value(hass, pause) == STATE_ON
    await hass.services.async_call(
        "switch", "turn_off", {"entity_id": pause}, blocking=True
    )
    assert ledfx.changes() == [("PATCH", "playlist-player", {"paused": False})]
    assert value(hass, pause) == STATE_OFF
    await choose_playlist(hass, "none")
    assert {value(hass, control) for control in controls} == {STATE_UNAVAILABLE}


async def test_a_playlist_ends_while_all_lights_are_off(
    hass: HomeAssistant, ledfx: FakeLedFx
) -> None:
    await choose_playlist(hass, "Evening")
    switch = {"entity_id": "switch.ledfx_all_lights"}
    await hass.services.async_call("switch", "turn_off", switch, blocking=True)
    ledfx.changes()
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            "button", "press", {"entity_id": "button.ledfx_next_scene"}, blocking=True
        )
    assert ledfx.changes() == []
    await choose_playlist(hass, "none")
    assert ledfx.changes() == [("POST", "playlist-player/stop", None)]


async def test_playlists_change(
    hass: HomeAssistant, ledfx: FakeLedFx, wait_for: Wait
) -> None:
    def options() -> object:
        playlist = hass.states.get("select.ledfx_playlist")
        return playlist and playlist.attributes["options"]

    # One is called as the choice for none of them.
    ledfx.playlists[EVENING]["name"] = "none"
    ledfx.player = {"playlist_id": EVENING, "paused": True}
    await ledfx.tell("playlist", EVENING)
    await ledfx.tell("playlist_player")
    await wait_for(lambda: value(hass, "select.ledfx_playlist") == "none (2)")
    assert options() == ["none", "none (2)", "Night"]
    await wait_for(lambda: value(hass, "switch.ledfx_pause_playlist") == STATE_ON)

    # LedFx stops the one that plays when somebody deletes it.
    ledfx.playlists.clear()
    ledfx.player = {"playlist_id": None, "paused": False}
    await ledfx.tell("playlist", EVENING)
    await ledfx.tell("playlist_player")
    await wait_for(lambda: value(hass, "select.ledfx_playlist") == "none")
    await wait_for(lambda: options() == ["none"])


async def test_song(hass: HomeAssistant, ledfx: FakeLedFx, wait_for: Wait) -> None:
    async def shows(state: str, artist: str | None) -> None:
        await wait_for(lambda: value(hass, "sensor.ledfx_song") == state)
        song = hass.states.get("sensor.ledfx_song")
        assert song
        assert song.attributes.get("artist") == artist

    song = {"title": "One More Time", "artist": "Daft Punk", "album": "Discovery"}
    await shows(STATE_UNKNOWN, None)
    # Not every player says whether it plays.
    for plays, state in ((True, "One More Time"), (None, "One More Time")):
        ledfx.now_playing["track"] = song | {"is_playing": plays}
        await ledfx.tell("now_playing")
        await shows(state, "Daft Punk")
    ledfx.now_playing["track"] = song | {"is_playing": False}
    await ledfx.tell("now_playing")
    await shows(STATE_UNKNOWN, None)
    # A state has 255 characters at most.
    ledfx.now_playing["track"] = song | {"title": "La " * 100, "is_playing": True}
    await ledfx.tell("now_playing")
    await shows(("La " * 100)[:255], "Daft Punk")


async def test_new_renamed_and_deleted(
    hass: HomeAssistant, ledfx: FakeLedFx, loaded: MockConfigEntry, wait_for: Wait
) -> None:
    def names() -> set[str | None]:
        return {
            device.name
            for device in dr.async_entries_for_config_entry(
                dr.async_get(hass), loaded.entry_id
            )
        }

    # New ones
    ledfx.virtuals["vrt_new"] = {
        **ledfx.virtuals[MATRIX],
        "id": "vrt_new",
        "name": "Lamp",
    }
    ledfx.scenes["scn_new"] = {"id": "scn_new", "name": "Calm", "active": False}
    await ledfx.tell("virtual", "vrt_new")
    await ledfx.tell("scene")
    await wait_for(
        lambda: value(hass, "light.lamp") and value(hass, "scene.ledfx_calm")
    )

    # Another name, the same entity
    ledfx.virtuals["vrt_new"]["name"] = "Floor lamp"
    ledfx.scenes["scn_new"]["name"] = "Quiet"
    await ledfx.tell("virtual", "vrt_new")
    await ledfx.tell("scene", "scn_new")
    await wait_for(
        lambda: (
            "Floor lamp" in names()
            and (calm := hass.states.get("scene.ledfx_calm"))
            and calm.name == "LedFx Quiet"
        )
    )
    assert value(hass, "light.lamp") == STATE_OFF

    # Gone
    del ledfx.virtuals["vrt_new"], ledfx.scenes["scn_new"]
    await ledfx.tell("virtual", "vrt_new")
    await ledfx.tell("scene", "scn_new")
    await wait_for(lambda: "Floor lamp" not in names())
    await wait_for(lambda: not value(hass, "scene.ledfx_calm"))
    assert value(hass, "light.lamp") is None
    assert value(hass, "select.lamp_preset") is None


async def test_every_light_shows_whatever_its_name(
    hass: HomeAssistant, ledfx: FakeLedFx, wait_for: Wait
) -> None:
    # LedFx's MQTT leaves out what ends so.
    ledfx.virtuals["vrt_tv"] = {
        **ledfx.virtuals[MATRIX],
        "id": "vrt_tv",
        "name": "TV-background",
    }
    await ledfx.tell("virtual")  # all of them
    await wait_for(lambda: value(hass, "light.tv_background"))


async def test_helpers_of_a_blender_are_left_out(
    hass: HomeAssistant, ledfx: FakeLedFx, wait_for: Wait
) -> None:
    ledfx.virtuals["vrt_mask"] = {
        **ledfx.virtuals[MATRIX],
        "id": "vrt_mask",
        "name": "Mask",
        "blender_helper": True,
    }
    ledfx.virtuals["vrt_mixed"] = {
        **ledfx.virtuals[MATRIX],
        "id": "vrt_mixed",
        "name": "Mixed",
    }
    await ledfx.tell("virtual")  # all of them
    await wait_for(lambda: value(hass, "light.mixed"))
    assert er.async_get(hass).async_get("light.mask") is None


async def test_a_light_that_becomes_a_helper_goes_and_comes_back(
    hass: HomeAssistant, ledfx: FakeLedFx, wait_for: Wait
) -> None:
    registry = er.async_get(hass)
    registry.async_update_entity("light.matrix", new_entity_id="light.wall")
    await hass.async_block_till_done()

    ledfx.virtuals[MATRIX]["blender_helper"] = True
    await ledfx.tell("virtual", MATRIX)
    await wait_for(lambda: registry.async_get("light.wall") is None)
    assert registry.async_get("select.matrix_preset") is None
    assert value(hass, "light.wall") is None
    assert value(hass, "light.shelf") == STATE_ON

    # Home Assistant still knows what somebody called it.
    ledfx.virtuals[MATRIX]["blender_helper"] = False
    await ledfx.tell("virtual", MATRIX)
    await wait_for(lambda: value(hass, "light.wall") == STATE_OFF)
    assert registry.async_get("select.matrix_preset")
