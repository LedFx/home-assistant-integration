"""Tests of the lights and of the action on them."""

from typing import Any

from homeassistant.components.light import DOMAIN as LIGHT_DOMAIN, ColorMode
from homeassistant.const import STATE_OFF, STATE_ON
from homeassistant.core import HomeAssistant, State
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
import probatio
import pytest

from custom_components.ledfx.const import DOMAIN

from .conftest import Wait
from .fake_ledfx import MATRIX, PARTS, SHELF, FakeLedFx

SHELF_LIGHT = "light.shelf"
MATRIX_LIGHT = "light.matrix"

pytestmark = pytest.mark.usefixtures("loaded")


def state_of(hass: HomeAssistant, entity_id: str) -> State:
    state = hass.states.get(entity_id)
    assert state is not None
    return state


async def call(hass: HomeAssistant, action: str, entity_id: str, **data: Any) -> None:
    ours = ("restore_effect", "set_effect", "show_message")
    domain = DOMAIN if action in ours else LIGHT_DOMAIN
    await hass.services.async_call(
        domain, action, {"entity_id": entity_id, **data}, blocking=True
    )


async def test_state(hass: HomeAssistant) -> None:
    shelf = state_of(hass, SHELF_LIGHT)
    assert shelf.state == STATE_ON
    assert shelf.attributes["brightness"] == 255
    assert shelf.attributes["effect"] == "Rainbow"
    assert shelf.attributes["color_mode"] == ColorMode.BRIGHTNESS
    assert state_of(hass, MATRIX_LIGHT).state == STATE_OFF


async def test_effects_for_a_matrix_are_only_offered_there(hass: HomeAssistant) -> None:
    assert state_of(hass, SHELF_LIGHT).attributes["effect_list"] == [
        "Rainbow",
        "Single Color",
    ]
    assert state_of(hass, MATRIX_LIGHT).attributes["effect_list"] == [
        "Blender",
        "Plasma2d",
        "Rainbow",
        "Single Color",
    ]


async def test_off_and_on_again(hass: HomeAssistant, ledfx: FakeLedFx) -> None:
    await call(hass, "turn_off", SHELF_LIGHT)
    assert ledfx.changes() == [("PATCH", f"virtuals/{SHELF}", {"active": False})]
    # The state is there as soon as the action ends.
    assert state_of(hass, SHELF_LIGHT).state == STATE_OFF

    await call(hass, "turn_on", SHELF_LIGHT, brightness=51)
    assert ledfx.changes() == [
        (
            "PATCH",
            f"virtuals/{SHELF}",
            {"active": True, "config": {"max_brightness": 0.2}},
        )
    ]
    shelf = state_of(hass, SHELF_LIGHT)
    assert (shelf.state, shelf.attributes["brightness"]) == (STATE_ON, 51)


async def test_while_all_lights_are_off(
    hass: HomeAssistant, ledfx: FakeLedFx, wait_for: Wait
) -> None:
    ledfx.system["lights_off"] = True
    await ledfx.tell("system")
    await wait_for(lambda: state_of(hass, SHELF_LIGHT).state == STATE_OFF)
    # LedFx would take these, and stay dark.
    for action, data in (
        ("turn_on", {}),
        ("toggle", {}),
        ("set_effect", {"effect": "Rainbow", "restore_after": 10}),
    ):
        with pytest.raises(ServiceValidationError):
            await call(hass, action, SHELF_LIGHT, **data)
    assert ledfx.changes() == []
    await call(hass, "turn_off", SHELF_LIGHT)
    assert ledfx.changes() == [("PATCH", f"virtuals/{SHELF}", {"active": False})]


async def test_on_for_a_light_that_never_ran(
    hass: HomeAssistant, ledfx: FakeLedFx
) -> None:
    await call(hass, "turn_on", MATRIX_LIGHT)
    assert ledfx.changes() == [
        ("PUT", f"virtuals/{MATRIX}/effect", {"type": "single_color"})
    ]
    assert state_of(hass, MATRIX_LIGHT).state == STATE_ON


async def test_effect_with_brightness(hass: HomeAssistant, ledfx: FakeLedFx) -> None:
    await call(hass, "turn_on", MATRIX_LIGHT, effect="Plasma2d", brightness=255)
    # The brightness first, so that the light doesn't flash up.
    assert ledfx.changes() == [
        ("PATCH", f"virtuals/{MATRIX}", {"config": {"max_brightness": 1.0}}),
        ("PUT", f"virtuals/{MATRIX}/effect", {"type": "plasma2d"}),
    ]
    assert state_of(hass, MATRIX_LIGHT).attributes["effect"] == "Plasma2d"


async def test_unknown_effect(hass: HomeAssistant, ledfx: FakeLedFx) -> None:
    with pytest.raises(ServiceValidationError):
        await call(hass, "set_effect", SHELF_LIGHT, effect="Plasma")
    assert ledfx.changes() == []


async def test_color(hass: HomeAssistant, ledfx: FakeLedFx) -> None:
    await call(hass, "turn_on", SHELF_LIGHT, rgb_color=(0, 255, 16))
    shelf = state_of(hass, SHELF_LIGHT)
    assert shelf.attributes["rgb_color"] == (0, 255, 16)
    assert shelf.attributes["color_mode"] == ColorMode.RGB
    await call(hass, "turn_on", SHELF_LIGHT, rgb_color=(1, 2, 3))
    # Its other settings stay when the effect runs already.
    assert ledfx.changes() == [
        (
            "PUT",
            f"virtuals/{SHELF}/effect",
            {"type": "single_color", "config": {"color": "#00ff10"}},
        ),
        (
            "PATCH",
            f"virtuals/{SHELF}/effect",
            {"type": "single_color", "config": {"color": "#010203"}},
        ),
    ]


@pytest.mark.parametrize(
    ("color", "shown"),
    [("col_0000000003", (255, 120, 0)), ("col_gone", None)],
)
async def test_color_by_its_id(
    hass: HomeAssistant,
    ledfx: FakeLedFx,
    wait_for: Wait,
    color: str,
    shown: tuple[int, int, int] | None,
) -> None:
    ledfx.virtuals[SHELF]["effect"] = {
        "type": "single_color",
        "config": {"color": color},
    }
    await ledfx.tell("virtual", SHELF)
    await wait_for(
        lambda: state_of(hass, SHELF_LIGHT).attributes["effect"] == "Single Color"
    )
    assert state_of(hass, SHELF_LIGHT).attributes["rgb_color"] == shown


async def test_new_color(hass: HomeAssistant, ledfx: FakeLedFx, wait_for: Wait) -> None:
    ledfx.virtuals[SHELF]["effect"] = {
        "type": "single_color",
        "config": {"color": "col_new"},
    }
    ledfx.colors.append({"id": "col_new", "name": "Dusk", "value": "#4b0082"})
    await ledfx.tell("color", "col_new")
    await ledfx.tell("virtual", SHELF)
    await wait_for(
        lambda: state_of(hass, SHELF_LIGHT).attributes.get("rgb_color") == (75, 0, 130)
    )


async def test_light_on_without_an_effect(
    hass: HomeAssistant, ledfx: FakeLedFx, wait_for: Wait
) -> None:
    ledfx.virtuals[MATRIX]["active"] = True
    await ledfx.tell("virtual", MATRIX)
    await wait_for(lambda: state_of(hass, MATRIX_LIGHT).state == STATE_ON)
    assert state_of(hass, MATRIX_LIGHT).attributes["effect"] is None


async def test_effect_that_ledfx_lost(
    hass: HomeAssistant, ledfx: FakeLedFx, wait_for: Wait
) -> None:
    ledfx.virtuals[SHELF]["effect"] = {"type": "gone", "config": {}}
    await ledfx.tell("virtual", SHELF)
    await wait_for(lambda: state_of(hass, SHELF_LIGHT).attributes["effect"] == "gone")


async def test_two_effects_with_one_name(
    hass: HomeAssistant, ledfx: FakeLedFx, wait_for: Wait
) -> None:
    ledfx.effect_types.append(
        {"type": "eff_8k3q2m9xwz", "name": "Rainbow", "uses_rows": False}
    )
    await ledfx.tell("effect", "eff_8k3q2m9xwz")
    await wait_for(
        lambda: "Rainbow (2)" in state_of(hass, SHELF_LIGHT).attributes["effect_list"]
    )
    await call(hass, "turn_on", SHELF_LIGHT, effect="Rainbow (2)")
    assert ledfx.changes() == [
        ("PUT", f"virtuals/{SHELF}/effect", {"type": "eff_8k3q2m9xwz"})
    ]


@pytest.mark.parametrize(
    ("data", "method", "path", "body"),
    [
        (
            {"effect": "Rainbow", "preset": "Cascade"},
            "POST",
            "apply-preset",
            {"type": "rainbow", "preset_id": "cascade"},
        ),
        (
            {"preset": "cascade", "settings": {"blur": 2}, "restore_after": 10},
            "PUT",
            "effect",
            {
                "type": "rainbow",
                "config": {"speed": 3, "blur": 2},
                "restore_after_s": 10.0,
            },
        ),
        (
            {"effect": "blender", "preset": "Mix", "restore_after": 10},
            "PUT",
            "effect",
            {
                "type": "blender",
                "config": {"brightness": 0.5},
                "parts": PARTS,
                "restore_after_s": 10.0,
            },
        ),
        (
            {"effect": "blender", "preset": "reset", "restore_after": 10},
            "PUT",
            "effect",
            {
                "type": "blender",
                "config": {"brightness": 1},
                "restore_after_s": 10.0,
            },
        ),
        (
            {"settings": {"speed": 5}},
            "PATCH",
            "effect",
            {"type": "rainbow", "config": {"speed": 5}},
        ),
        (
            {"effect": "single_color", "settings": {"color": "red"}},
            "PUT",
            "effect",
            {"type": "single_color", "config": {"color": "red"}},
        ),
    ],
)
async def test_set_effect(
    hass: HomeAssistant,
    ledfx: FakeLedFx,
    data: dict[str, Any],
    method: str,
    path: str,
    body: dict[str, Any],
) -> None:
    await call(hass, "set_effect", SHELF_LIGHT, **data)
    assert ledfx.changes() == [(method, f"virtuals/{SHELF}/{path}", body)]


async def test_set_effect_without_enough(hass: HomeAssistant, ledfx: FakeLedFx) -> None:
    with pytest.raises(ServiceValidationError):
        await call(hass, "set_effect", MATRIX_LIGHT, preset="Cascade")
    with pytest.raises(ServiceValidationError):
        await call(hass, "set_effect", SHELF_LIGHT, preset="Nothing")
    assert ledfx.changes() == []


async def test_refusals_say_why(hass: HomeAssistant, ledfx: FakeLedFx) -> None:
    ledfx.problem = (
        422,
        {
            "detail": "2 invalid value(s)",
            "errors": [
                {"loc": ["body", "config", "speed"], "msg": "At most 20"},
                {"loc": ["body"], "msg": "Too much"},
            ],
        },
    )
    with pytest.raises(ServiceValidationError, match="speed: At most 20; Too much"):
        await call(hass, "set_effect", SHELF_LIGHT, settings={"speed": 500})
    ledfx.problem = (409, {"detail": "LedFx is in safe mode."})
    with pytest.raises(HomeAssistantError, match="LedFx is in safe mode"):
        await call(hass, "turn_off", SHELF_LIGHT)


async def test_command_while_only_the_proxy_answers(
    hass: HomeAssistant, ledfx: FakeLedFx
) -> None:
    ledfx.problem = (502, {})
    with pytest.raises(HomeAssistantError):
        await call(hass, "turn_off", SHELF_LIGHT)


async def test_restore_effect(hass: HomeAssistant, ledfx: FakeLedFx) -> None:
    # Also while all lights are off: it is what somebody wants to be over.
    switch = {"entity_id": "switch.ledfx_all_lights"}
    await hass.services.async_call("switch", "turn_off", switch, blocking=True)
    ledfx.changes()
    await call(hass, "restore_effect", SHELF_LIGHT)
    assert ledfx.changes() == [("POST", f"virtuals/{SHELF}/restore-effect", None)]


async def flash(hass: HomeAssistant, *entity_ids: str, **data: Any) -> None:
    await hass.services.async_call(
        DOMAIN, "flash", {"entity_id": list(entity_ids), **data}, blocking=True
    )


@pytest.mark.parametrize(
    ("color", "asked"), [([255, 120, 0], "#ff7800"), ("red", "red")]
)
async def test_flash(
    hass: HomeAssistant, ledfx: FakeLedFx, color: object, asked: str
) -> None:
    await call(hass, "turn_on", MATRIX_LIGHT)
    ledfx.changes()
    await flash(hass, SHELF_LIGHT, MATRIX_LIGHT, color=color, duration=2, fade=0.25)
    [(method, path, body)] = ledfx.changes()  # one, so that they flash together
    assert (method, path) == ("POST", "flashes")
    assert body
    assert set(body.pop("virtual_ids")) == {SHELF, MATRIX}
    assert body == {"color": asked, "hold_ms": 2000, "fade_ms": 250}


async def test_only_lights_that_are_on_flash(
    hass: HomeAssistant, ledfx: FakeLedFx
) -> None:
    await flash(hass, SHELF_LIGHT, MATRIX_LIGHT, color="red", fade=0)
    [(_, _, body)] = ledfx.changes()
    assert body
    assert body["virtual_ids"] == [SHELF]
    # An automation goes on when none is.
    await flash(hass, MATRIX_LIGHT, color="red")
    switch = {"entity_id": "switch.ledfx_all_lights"}
    await hass.services.async_call("switch", "turn_off", switch, blocking=True)
    ledfx.changes()
    await flash(hass, SHELF_LIGHT, color="red")
    assert ledfx.changes() == []


@pytest.mark.parametrize(
    "wrong", [{"color": [1, 2]}, {"color": "red", "duration": 61}, {"duration": 1}]
)
async def test_flash_refuses(
    hass: HomeAssistant, ledfx: FakeLedFx, wrong: dict[str, object]
) -> None:
    with pytest.raises(probatio.Invalid):
        await flash(hass, SHELF_LIGHT, **wrong)
    assert ledfx.changes() == []


async def show_message(hass: HomeAssistant, message: str, **data: Any) -> None:
    await call(hass, "show_message", MATRIX_LIGHT, message=message, **data)


@pytest.mark.parametrize(
    ("pixels", "rows", "rotate", "chosen", "percent", "scroll", "seconds"),
    [
        # Letters of 8 pixels, 3 of them a second: 24 pixels.
        (256, 16, 0, {}, 50, 3, (16 + 6 * 8) / 24),
        (256, 8, 0, {}, 100, 1.5, (32 + 6 * 8) / 24),
        (256, 32, 1, {}, 100, 1.5, (32 + 6 * 8) / 24),  # the same, hung upright
        # 16 pixels high and 4 wide: no faster than LedFx can.
        (64, 16, 0, {}, 50, 3, (4 + 6 * 8) / 6),
        (256, 8, 0, {"speed": 1, "size": 50}, 50, 0.25, (32 + 6 * 4) / 4),
    ],
)
async def test_message(
    hass: HomeAssistant,
    ledfx: FakeLedFx,
    wait_for: Wait,
    pixels: int,
    rows: int,
    rotate: int,
    chosen: dict[str, float],
    percent: int,
    scroll: float,
    seconds: float,
) -> None:
    """How fast LedFx has to scroll it depends on the shape of the matrix."""
    matrix = ledfx.virtuals[MATRIX]
    matrix |= {"pixel_count": pixels, "active": True}
    matrix["config"] |= {"rows": rows, "rotate": rotate, "max_brightness": 0.2}
    await ledfx.tell("virtual", MATRIX)
    await wait_for(
        lambda: (
            (light := hass.states.get(MATRIX_LIGHT))
            and light.attributes.get("brightness") == 51
        )
    )
    await show_message(hass, " Hi\n you ", **chosen)
    [(method, path, body)] = ledfx.changes()
    assert (method, path) == ("PUT", f"virtuals/{MATRIX}/effect")
    assert body
    # LedFx ends it by itself. This is for when it can't.
    assert body.pop("restore_after_s") == pytest.approx(seconds + 5)
    settings = {"text": "Hi you", "height_percent": percent, "speed_option_1": scroll}
    assert body == {"type": "texter2d", "config": settings, "transition": True}


@pytest.mark.parametrize(
    ("color", "sent"), [("red", "red"), ([255, 128, 0], "#ff8000")]
)
async def test_message_in_a_color(
    hass: HomeAssistant, ledfx: FakeLedFx, color: str | list[int], sent: str
) -> None:
    await show_message(hass, "Hi", color=color)
    [(_, _, body)] = ledfx.changes()
    assert body
    assert body["config"]["text_color"] == sent


async def test_message_on_a_ledfx_that_can_only_cut(
    hass: HomeAssistant, ledfx: FakeLedFx
) -> None:
    ledfx.knows_transition = False
    await show_message(hass, "Hi")
    asked, again = (body for _, _, body in ledfx.changes())
    assert asked
    assert asked == (again or {}) | {"transition": True}
    assert ledfx.virtuals[MATRIX]["effect"]["config"]["text"] == "Hi"


async def test_only_a_matrix_shows_messages(
    hass: HomeAssistant, ledfx: FakeLedFx
) -> None:
    with pytest.raises(ServiceValidationError):
        await call(hass, "show_message", SHELF_LIGHT, message="Hi")
    with pytest.raises(probatio.Invalid):
        await show_message(hass, " \n")
    assert ledfx.changes() == []
