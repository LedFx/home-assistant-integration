"""Plays two songs, as LedFx hears it from Soloist, Spotify's speaker program.

It runs beside LedFx, in its container too, and so has only what LedFx has. It ends by
itself.
"""

import asyncio
import sys
from typing import Any

from aiohttp import web

SECONDS = 1.5  # for each
WHAT_PLAYS = (
    ("playing", "One More Time"),
    ("playing", "Digital Love"),
    ("paused", "Digital Love"),
)


def called(name: str, **more: Any) -> dict[str, Any]:
    return {
        "uri": "spotify:track:1",
        "decorations": {"identity": {"name": name}} | more,
    }


async def play(request: web.Request) -> web.WebSocketResponse:
    socket = web.WebSocketResponse()
    await socket.prepare(request)
    for status, title in WHAT_PLAYS:
        song = called(title)
        song["decorations"] |= {
            "creators": [{"entity": called("Daft Punk")}],
            "parent": {"entity": called("Discovery")},
        }
        await socket.send_json(
            {
                "type": "playback_state",
                "status": status,
                "item": song,
                "is_active": True,
            }
        )
        await asyncio.sleep(SECONDS)
    return socket


async def main(port: int) -> None:
    app = web.Application()
    app.add_routes([web.get("/", play)])
    runner = web.AppRunner(app)
    await runner.setup()
    await web.TCPSite(runner, "127.0.0.1", port).start()
    print("ready", flush=True)
    await asyncio.sleep(20)


if __name__ == "__main__":
    asyncio.run(main(int(sys.argv[1])))
