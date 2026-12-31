"""Cut LedFx's description of its API down to what the tests here need of it.

    uv run python scripts/cut_ledfx_api.py ../LedFx/openapi

The folder is the one of a checkout of LedFx. Of the effects, it keeps those that the
stand-in for LedFx has.
"""

import json
from pathlib import Path
import re
import sys
from typing import Any

HERE = Path(__file__).parent
CUT = HERE.parent / "tests" / "ledfx-api.json"
# Of the unions: the effects, devices and kinds of schemas that the tests don't use.
NOT_USED = re.compile(
    r"Effect(Config|State)_(?!(rainbow|single_color|plasma2d|blender|texter2d)$)"
    r"|Device_(?!wled$)"
    r"|(Device|Integration|Hub|AudioServer|NowPlaying|Config)Schema$"
)
OPERATIONS = {
    "/api/v2/system": ["get", "patch"],
    "/api/v2/system/update": ["get"],
    "/api/v2/config": ["get", "patch"],
    "/api/v2/devices": ["get"],
    "/api/v2/virtuals": ["get"],
    "/api/v2/virtuals/{virtual_id}": ["get", "patch"],
    "/api/v2/virtuals/{virtual_id}/effect": ["put", "patch"],
    "/api/v2/virtuals/{virtual_id}/apply-preset": ["post"],
    "/api/v2/virtuals/{virtual_id}/restore-effect": ["post"],
    "/api/v2/flashes": ["post"],
    "/api/v2/scenes": ["get"],
    "/api/v2/scenes/{scene_id}/activate": ["post"],
    "/api/v2/playlists": ["get"],
    "/api/v2/playlists/{playlist_id}/start": ["post"],
    "/api/v2/playlist-player": ["get", "patch"],
    "/api/v2/playlist-player/next": ["post"],
    "/api/v2/playlist-player/previous": ["post"],
    "/api/v2/playlist-player/stop": ["post"],
    "/api/v2/effects/{effect_id}/presets": ["get"],
    "/api/v2/schemas/{kind}": ["get"],
    "/api/v2/colors": ["get"],
    "/api/v2/gradients": ["get"],
    "/api/v2/audio/devices": ["get"],
    "/api/v2/now-playing": ["get"],
    "/api/v2/integrations": ["get"],
    "/api/v2/integrations/{integration_id}": ["delete"],
    "/api/v2/clients": ["get"],
}
MESSAGES = [
    "Hello",
    "Ok",
    "JoinClients",
    "SubscribeChanges",
    "Changes",
    "SubscribeSongPart",
    "SongPartHeard",
]
ONLY_FOR_PEOPLE = {
    "discriminator",
    "description",
    "title",
    "examples",
    "example",
    "summary",
    "tags",
}
TO_SCHEMAS = "#/components/schemas/"


def is_not_used(value: Any) -> bool:
    """Return whether a part of a union is one of an effect that no test uses."""
    ref = value.get("$ref", "") if isinstance(value, dict) else ""
    return bool(NOT_USED.match(ref.removeprefix(TO_SCHEMAS)))


def cut(value: Any, *, names: bool = False) -> Any:
    """Leave out texts, and those parts of unions that the tests don't use.

    names: the keys are names of properties or schemas, which all stay.
    """
    if isinstance(value, list):
        return [cut(each) for each in value if not is_not_used(each)]
    if not isinstance(value, dict):
        return value
    return {
        key: cut(each, names=key in ("properties", "schemas") and not names)
        for key, each in value.items()
        if names or not (key in ONLY_FOR_PEOPLE or key.startswith("x-"))
    }


def named_in(value: Any) -> set[str]:
    """Return the names of the schemas that a value refers to."""
    if isinstance(value, list):
        return set().union(*map(named_in, value))
    if not isinstance(value, dict):
        return set()
    names = set().union(*map(named_in, value.values()))
    if isinstance(ref := value.get("$ref"), str):
        names.add(ref.removeprefix(TO_SCHEMAS))
    return names


def with_what_they_name(start: set[str], schemas: dict[str, Any]) -> dict[str, Any]:
    """Return those schemas and all that they lead to."""
    kept: dict[str, Any] = {}
    to_keep = set(start)
    while to_keep:
        name = to_keep.pop()
        kept[name] = cut(schemas[name])
        to_keep |= named_in(kept[name]) - kept.keys()
    return dict(sorted(kept.items()))


def main(folder: Path) -> None:
    """Write the cut description."""
    api = json.loads((folder / "ledfx-v2.json").read_text())
    live = json.loads((folder / "ledfx-v2-asyncapi.json").read_text())
    paths: dict[str, Any] = {}
    for path, methods in OPERATIONS.items():
        paths[path] = {}
        for method in methods:
            operation = api["paths"][path][method]
            kept = {
                "responses": {
                    status: response
                    for status, response in operation["responses"].items()
                    if status.startswith("2")
                }
            }
            if body := operation.get("requestBody"):
                kept["requestBody"] = body
            paths[path][method] = cut(kept)
    messages = with_what_they_name(set(MESSAGES), live["components"]["schemas"])
    CUT.write_text(
        json.dumps(
            {
                "paths": paths,
                "components": {
                    "schemas": with_what_they_name(
                        named_in(paths), api["components"]["schemas"]
                    )
                },
                "messages": messages,
            },
            indent=1,
        )
        + "\n"
    )


if __name__ == "__main__":
    main(Path(sys.argv[1]))
