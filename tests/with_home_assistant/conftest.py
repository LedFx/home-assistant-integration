"""Fixtures for the tests in a real Home Assistant.

They only run with --home-assistant, which names its version, and --ledfx, which names
an image of LedFx.
"""

import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable, Iterator
from pathlib import Path
import tempfile
from typing import Any

from aiohttp import ClientSession
import pytest
import pytest_socket

from ..with_ledfx.real_ledfx import LedFxOfAnImage
from .real_home_assistant import RealHomeAssistant

Becomes = Callable[..., Awaitable[None]]


def address_of(ledfx: LedFxOfAnImage, **changes: Any) -> dict[str, Any]:
    """Return what somebody fills in for a LedFx."""
    https = {"ssl": False, "verify_ssl": True}
    return {"host": ledfx.host, "port": ledfx.port, "https": https, **changes}


@pytest.fixture(scope="session")
def both(
    pytestconfig: pytest.Config,
) -> Iterator[tuple[RealHomeAssistant, LedFxOfAnImage]]:
    """Home Assistant and LedFx for all tests, as starting them takes a while."""
    ledfx = LedFxOfAnImage(
        Path(tempfile.mkdtemp(prefix="ledfx-for-tests-")), pytestconfig.option.ledfx
    )
    home = None
    try:
        ledfx.start()
        home = RealHomeAssistant(
            Path(tempfile.mkdtemp(prefix="home-assistant-for-tests-")),
            pytestconfig.option.home_assistant,
            ledfx.name,
        )
        yield home, ledfx
    finally:
        if home is not None:
            home.remove()
        ledfx.remove()


@pytest.fixture
async def ledfx(
    both: tuple[RealHomeAssistant, LedFxOfAnImage], socket_enabled: None
) -> AsyncIterator[LedFxOfAnImage]:
    """LedFx with a light that runs Rainbow, and a scene."""
    home, ledfx = both
    pytest_socket.socket_allow_hosts(["127.0.0.1", home.host, ledfx.host])
    async with ClientSession() as ledfx.session:
        await ledfx.make_empty()
        await ledfx.run(await ledfx.add_light("Shelf", 60), "rainbow")
        await ledfx.ask("POST", "scenes", {"name": "Party"})
        yield ledfx


@pytest.fixture
async def home(
    both: tuple[RealHomeAssistant, LedFxOfAnImage], ledfx: LedFxOfAnImage
) -> AsyncIterator[RealHomeAssistant]:
    """Home Assistant without any entry of LedFx or MQTT."""
    home = both[0]
    async with ClientSession() as home.session:
        await home.sign_in()
        await home.has_started()
        for domain in ("ledfx", "mqtt"):
            for entry in await home.entries(domain):
                await home.ask("DELETE", f"config/config_entries/entry/{entry}")
        yield home


@pytest.fixture
async def entry(home: RealHomeAssistant, ledfx: LedFxOfAnImage) -> str:
    """LedFx, set up in Home Assistant."""
    form = await home.start_flow("ledfx")
    done = await home.fill_in(form, **address_of(ledfx))
    assert done["type"] == "create_entry", done
    entry: str = done["result"]["entry_id"]
    return entry


@pytest.fixture
def becomes(home: RealHomeAssistant) -> Becomes:
    """Wait until an entity has a state, or is gone (None)."""

    async def becomes(entity_id: str, state: str | None, seconds: float = 15) -> None:
        seen: str | None = "nothing yet"
        try:
            async with asyncio.timeout(seconds):
                while (seen := await home.state(entity_id)) != state:
                    await asyncio.sleep(0.2)
        except TimeoutError:
            said = "\n".join(home.log().splitlines()[-40:])
            pytest.fail(f"{entity_id} is {seen}, not {state}. Its log:\n{said}")

    return becomes
