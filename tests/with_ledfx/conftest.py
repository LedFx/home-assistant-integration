"""Fixtures for the tests against a LedFx that runs.

They only run with --ledfx, which names an image or a folder with LedFx's code.
"""

from collections.abc import AsyncIterator, Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
import tempfile
from typing import Any

from aiohttp import ClientSession
from homeassistant.const import (
    CONF_HOST,
    CONF_PORT,
    CONF_SSL,
    CONF_TOKEN,
    CONF_VERIFY_SSL,
)
from homeassistant.core import HomeAssistant, State
import pytest
from pytest_homeassistant.common import MockConfigEntry
import pytest_socket

from custom_components.ledfx.const import CONF_APP, CONF_CA_CERTIFICATE, DOMAIN

from .real_ledfx import RealLedFx, make_ledfx

Shows = Callable[[str], State]


@dataclass
class Lights:
    """The two that each test begins with, by their ids in LedFx."""

    shelf: str  # a strip that runs Rainbow
    matrix: str  # with 16 rows, and off


@pytest.fixture(scope="session")
def running(pytestconfig: pytest.Config) -> Iterator[RealLedFx]:
    """A LedFx for all tests, as starting it takes a while."""
    folder = Path(tempfile.mkdtemp(prefix="ledfx-for-tests-"))
    ledfx = make_ledfx(folder, pytestconfig.option.ledfx)
    try:
        ledfx.start()
        yield ledfx
    finally:
        ledfx.remove()


@pytest.fixture
async def ledfx(running: RealLedFx, socket_enabled: None) -> AsyncIterator[RealLedFx]:
    """That LedFx, with nothing in it."""
    pytest_socket.socket_allow_hosts(["127.0.0.1", running.host])
    if not running.is_running():  # an earlier test stopped it, and failed
        running.start()
    async with ClientSession() as running.session:
        await running.make_empty()
        yield running
    running.session = None


@pytest.fixture
async def lights(ledfx: RealLedFx) -> Lights:
    """Add two lights."""
    lights = Lights(
        await ledfx.add_light("Shelf", 60),
        await ledfx.add_light("Matrix", 256, rows=16),
    )
    await ledfx.run(lights.shelf, "rainbow")
    return lights


@pytest.fixture
async def entry(
    hass: HomeAssistant, ledfx: RealLedFx, lights: Lights
) -> MockConfigEntry:
    """An entry for that LedFx, which isn't set up yet."""
    system = await ledfx.ask("GET", "system")
    data: dict[str, Any] = {
        CONF_HOST: ledfx.host,
        CONF_PORT: ledfx.port,
        CONF_SSL: False,
        CONF_VERIFY_SSL: True,
        CONF_CA_CERTIFICATE: None,
        CONF_TOKEN: None,
        CONF_APP: None,
    }
    entry = MockConfigEntry(
        domain=DOMAIN, title="LedFx", unique_id=system["id"], version=2, data=data
    )
    entry.add_to_hass(hass)
    return entry


@pytest.fixture
def shows(hass: HomeAssistant) -> Shows:
    """Return what Home Assistant shows of an entity."""

    def shows(entity_id: str) -> State:
        state = hass.states.get(entity_id)
        assert state is not None, f"There is no {entity_id}"
        return state

    return shows
