"""LedFx's own description of its API, to check the tests and the integration with.

ledfx-api.json is cut from it by scripts/cut_ledfx_api.py. The option --ledfx-api takes
the whole one of a checkout of LedFx instead: its folder openapi.
"""

from functools import cache
import json
from pathlib import Path
import re
from types import NoneType, UnionType
from typing import (
    Any,
    NotRequired,
    TypeAliasType,
    Union,
    get_args,
    get_origin,
    get_type_hints,
    is_typeddict,
)

from jsonschema import Draft202012Validator

from custom_components.ledfx import api as client

Json = dict[str, Any]

_CUT = Path(__file__).parent / "ledfx-api.json"
_TO_SCHEMAS = "#/components/schemas/"
_JSON_TYPES: dict[object, set[str]] = {
    str: {"string"},
    bool: {"boolean"},
    int: {"integer"},
    float: {"number", "integer"},
    NoneType: {"null"},
    dict: {"object"},
    list: {"array"},
}


class LedFxApi:
    """What LedFx takes and answers."""

    def __init__(self, folder: Path | None = None) -> None:
        """Read the cut description, or the whole one in a folder."""
        if folder is None:
            description = json.loads(_CUT.read_text())
            self._messages: Json = description["messages"]
        else:
            description = json.loads((folder / "ledfx-v2.json").read_text())
            live = json.loads((folder / "ledfx-v2-asyncapi.json").read_text())
            self._messages = live["components"]["schemas"]
        self._paths: Json = description["paths"]
        self._schemas: Json = description["components"]["schemas"]
        self._validator = cache(self._make_validator)

    def _make_validator(self, what: str, *, whole: bool) -> Draft202012Validator:
        """Return what checks values by a schema.

        what: the schema, as JSON. whole: whether a value has to have all that LedFx
        always gives. The stand-in for LedFx leaves out what the integration doesn't
        read.
        """
        schemas = self._schemas | self._messages
        schema = json.loads(what) | {"components": {"schemas": schemas}}
        return Draft202012Validator(schema if whole else _with_parts_missing(schema))

    def _wrong(self, schema: Json, value: object, *, whole: bool) -> list[str]:
        validator = self._validator(json.dumps(schema), whole=whole)
        return [
            f"{'.'.join(map(str, error.absolute_path)) or 'all'}: {error.message[:300]}"
            for error in validator.iter_errors(value)
        ]

    def operation(self, method: str, path: str) -> Json:
        """Return what LedFx says about a request, or {} if it has no such one."""
        for template, operations in self._paths.items():
            if re.fullmatch(re.sub(r"\{\w+\}", "[^/]+", template), f"/api/v2/{path}"):
                operation: Json = operations.get(method.lower(), {})
                return operation
        return {}

    def wrong_in_request(self, method: str, path: str, body: Json | None) -> list[str]:
        """Return why LedFx would refuse a request."""
        operation = self.operation(method, path)
        if not operation:
            return [f"LedFx has no {method} {path}"]
        takes = operation.get("requestBody")
        if takes is None:
            return [] if body is None else [f"{method} {path} takes no body"]
        if body is None:
            return ["The body is missing"] if takes.get("required") else []
        wrong = self._wrong(_content(takes), body, whole=True)
        # Which settings there are depends on the effect, which the schema leaves open.
        settings = f"EffectConfig_{body.get('type')}"
        if body.get("config") is not None and settings in self._schemas:
            schema = {"$ref": _TO_SCHEMAS + settings, "unevaluatedProperties": False}
            wrong += self._wrong(schema, body["config"], whole=True)
        return wrong

    def wrong_in_answer(self, method: str, path: str, answer: object) -> list[str]:
        """Return what LedFx would answer in another way. Parts may be missing."""
        schema = self.answer(method, path)
        return self._wrong(schema, answer, whole=False) if schema else []

    def wrong_in_message(self, name: str, message: Json, *, whole: bool) -> list[str]:
        """Return what is wrong with a message of the websocket."""
        if name not in self._messages:
            return [f"LedFx has no message {name}"]
        return self._wrong({"$ref": _TO_SCHEMAS + name}, message, whole=whole)

    def answer(self, method: str, path: str) -> Json:
        """Return the schema of a good answer, or {} if it has no content."""
        responses = self.operation(method, path).get("responses", {})
        for status, response in responses.items():
            if status.startswith("2") and "content" in response:
                return _content(response)
        return {}

    def message(self, name: str) -> Json:
        """Return the schema of a message of the websocket."""
        schema: Json = self._messages[name]
        return schema

    def unlike(self, schema: Json, hint: Any, where: str = "") -> list[str]:
        """Return where the integration expects something else than LedFx gives."""
        if ref := schema.get("$ref"):
            return self.unlike(self._named(ref), hint, where)
        if "allOf" in schema:
            return self.unlike(self._in_one(schema), hint, where)
        for union in ("anyOf", "oneOf"):
            if union in schema:
                return [
                    each
                    for branch in schema[union]
                    for each in self.unlike(branch, hint, where)
                ]
        kind = schema.get("type") or _type_of(schema)
        for expected in _alternatives(hint):
            if kind in _JSON_TYPES[_plain(expected)]:
                return self._unlike_inside(schema, expected, where)
        return [f"{where or 'the answer'}: LedFx can give {kind}"]

    def _named(self, ref: str) -> Json:
        name = ref.removeprefix(_TO_SCHEMAS)
        schema: Json = self._schemas.get(name) or self._messages[name]
        return schema

    def _in_one(self, schema: Json) -> Json:
        """Return the parts of an object as one."""
        parts = [self._named(p["$ref"]) if "$ref" in p else p for p in schema["allOf"]]
        parts.append({key: each for key, each in schema.items() if key != "allOf"})
        return {
            "type": "object",
            "properties": {
                k: v for p in parts for k, v in p.get("properties", {}).items()
            },
            "required": [name for p in parts for name in p.get("required", [])],
        }

    def _unlike_inside(self, schema: Json, hint: Any, where: str) -> list[str]:
        if get_origin(hint) is list:
            return self.unlike(schema["items"], get_args(hint)[0], f"{where}[]")
        if not is_typeddict(hint):
            return []
        found = []
        for name, expected in get_type_hints(hint, include_extras=True).items():
            place = f"{where}.{name}".removeprefix(".")
            optional = get_origin(expected) is NotRequired
            if name not in schema.get("properties", {}):
                if not optional:
                    found.append(f"{place}: LedFx has no such field")
                continue
            if not optional and name not in schema.get("required", []):
                found.append(f"{place}: LedFx can leave it out")
            inner = get_args(expected)[0] if optional else expected
            found += self.unlike(schema["properties"][name], inner, place)
        return found


def _content(part: Json) -> Json:
    schema: Json = part["content"]["application/json"]["schema"]
    return schema


def _with_parts_missing(value: Any) -> Any:
    """Return a schema by which nothing is required."""
    if isinstance(value, list):
        return [_with_parts_missing(each) for each in value]
    if not isinstance(value, dict):
        return value
    return {
        # Without what tells them apart, a value can be several of them.
        ("anyOf" if key == "oneOf" else key): _with_parts_missing(each)
        for key, each in value.items()
        if not (key == "required" and isinstance(each, list))
    }


def _type_of(schema: Json) -> str:
    """Return the type of a schema that has only its values."""
    values = [schema["const"]] if "const" in schema else schema.get("enum", [])
    return "string" if values and isinstance(values[0], str) else "object"


def _alternatives(hint: Any) -> tuple[Any, ...]:
    if isinstance(hint, TypeAliasType):
        return _alternatives(hint.__value__)
    return get_args(hint) if get_origin(hint) in (Union, UnionType) else (hint,)


def _plain(hint: Any) -> object:
    return dict if is_typeddict(hint) else get_origin(hint) or hint


# What the integration reads, by what it asks for.
READS: list[tuple[str, str, Any]] = [
    ("GET", "system", client.System),
    ("GET", "devices", list[client.Device]),
    ("GET", "virtuals", list[client.Virtual]),
    ("GET", "virtuals/an-id", client.Virtual),
    ("GET", "scenes", list[client.Scene]),
    ("GET", "effects/rainbow/presets", list[client.Preset]),
    ("GET", "playlists", list[client.Playlist]),
    ("GET", "playlist-player", client.PlaylistPlayer),
    ("GET", "colors", list[client.Color]),
    ("GET", "gradients", list[client.Gradient]),
    ("GET", "audio/devices", client.Audio),
    ("GET", "system/update", client.Update),
    ("GET", "config", client.Config),
    ("GET", "now-playing", client.NowPlaying),
    ("GET", "integrations", list[client.Integration]),
    ("GET", "clients", list[client.ConnectedClient]),
    ("POST", "scenes/an-id/activate", client.SceneActivation),
]
