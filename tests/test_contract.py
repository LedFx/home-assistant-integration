"""Whether LedFx gives what the integration reads, and takes what it sends.

Of all other tests, the stand-in for LedFx checks each request and each answer in the
same way, by LedFx's own description of its API.
"""

from copy import deepcopy
from typing import Any

import pytest

from custom_components.ledfx import api as client
from custom_components.ledfx.coordinator import _RESOURCES
from custom_components.ledfx.sensor import _SONG_PARTS

from .ledfx_api import READS, LedFxApi


@pytest.mark.parametrize(("method", "path", "expected"), READS)
def test_ledfx_gives_what_the_integration_reads(
    ledfx_api: LedFxApi, method: str, path: str, expected: Any
) -> None:
    schema = ledfx_api.answer(method, path)
    assert schema, f"LedFx has no {method} {path}"
    assert ledfx_api.unlike(schema, expected) == []


def test_ledfx_gives_effect_types(ledfx_api: LedFxApi) -> None:
    """The address has the schemas of all kinds of things."""
    assert ledfx_api.operation("GET", "schemas/effect")
    schema = {"$ref": "#/components/schemas/EffectSchema"}
    assert ledfx_api.unlike(schema, client.EffectType) == []


def test_ledfx_tells_of_changes(ledfx_api: LedFxApi) -> None:
    notices = ledfx_api.message("Changes")["properties"]["changes"]
    assert ledfx_api.unlike(notices, list[client.Notice]) == []
    assert set(ledfx_api.message("Resource")["enum"]) >= _RESOURCES


def test_ledfx_tells_the_part_of_a_song(ledfx_api: LedFxApi) -> None:
    schema = ledfx_api.message("SongPartHeard")
    assert ledfx_api.unlike(schema, client.SongPartHeard) == []
    parts = ledfx_api.message("SongPartHeard")["properties"]["part"]
    known = next(part["enum"] for part in parts["anyOf"] if "enum" in part)
    assert set(known) == set(_SONG_PARTS)


def _without(api: LedFxApi, name: str, field: str) -> LedFxApi:
    changed = deepcopy(api._schemas)
    del changed[name]["properties"][field]
    other = LedFxApi()
    other._schemas = changed
    other._paths = api._paths
    return other


def test_the_check_notices_a_change_of_ledfx(ledfx_api: LedFxApi) -> None:
    schema = ledfx_api.answer("GET", "virtuals/an-id")
    without = _without(ledfx_api, "Virtual", "blender_helper")
    assert without.unlike(schema, client.Virtual) == [
        "blender_helper: LedFx has no such field"
    ]
    config = {"max_brightness": 0.5}
    for body, is_right in (
        ({"active": True, "config": config}, True),
        ({"active": "yes"}, False),
        ({"active": True, "brightness": 1}, False),
        ({"config": {"max_brightness": 2}}, False),
    ):
        wrong = ledfx_api.wrong_in_request("PATCH", "virtuals/an-id", body)
        assert (body, not wrong) == (body, is_right)
    effect = {"type": "rainbow", "config": {"nonsense": 1}}
    assert ledfx_api.wrong_in_request("PUT", "virtuals/an-id/effect", effect)
    assert ledfx_api.wrong_in_request("GET", "nothing", None)
