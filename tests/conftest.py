"""Fixtures for the tests of the LedFx integration."""

import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable
from pathlib import Path
from typing import Any

from homeassistant.const import (
    CONF_HOST,
    CONF_PORT,
    CONF_SSL,
    CONF_TOKEN,
    CONF_VERIFY_SSL,
)
from homeassistant.core import HomeAssistant
import pytest
from pytest_homeassistant.common import MockConfigEntry

from custom_components.ledfx.const import CONF_APP, CONF_CA_CERTIFICATE, DOMAIN

from .fake_ledfx import LEDFX_ID, FakeLedFx
from .ledfx_api import LedFxApi

Wait = Callable[[Callable[[], object]], Awaitable[None]]
SetUp = Callable[[MockConfigEntry], Awaitable[None]]

# aiohttp starts the timer of its heartbeat once more for the answer to a close.
ends_a_websocket = pytest.mark.parametrize("expected_lingering_timers", [True])


def pytest_addoption(parser: pytest.Parser) -> None:
    """Add what the tests run against."""
    group = parser.getgroup("ledfx", "LedFx")
    group.addoption(
        "--ledfx-api",
        type=Path,
        metavar="FOLDER",
        help="LedFx's description of its API: the folder openapi of its checkout",
    )
    group.addoption(
        "--ledfx",
        metavar="IMAGE_OR_FOLDER",
        help="run the tests in with_ledfx against this LedFx. See scripts/try-ledfx",
    )
    group.addoption(
        "--home-assistant",
        metavar="VERSION",
        help="run the tests in with_home_assistant, in containers. See"
        " scripts/try-home-assistant",
    )


def pytest_ignore_collect(collection_path: Path, config: pytest.Config) -> bool | None:
    """Leave out the tests that need more than this folder, unless asked for."""
    needs = {
        "with_ledfx": config.option.ledfx and not config.option.home_assistant,
        "with_home_assistant": config.option.ledfx and config.option.home_assistant,
    }
    return not needs.get(collection_path.name, True) or None


@pytest.fixture(scope="session")
def ledfx_api(pytestconfig: pytest.Config) -> LedFxApi:
    """What LedFx takes and answers, as it says itself."""
    return LedFxApi(pytestconfig.option.ledfx_api)


@pytest.fixture
async def ledfx(socket_enabled: None, ledfx_api: LedFxApi) -> AsyncIterator[FakeLedFx]:
    """A LedFx that runs."""
    fake = FakeLedFx(ledfx_api)
    await fake.serve()
    yield fake
    await fake.stop()
    assert not fake.unlike_ledfx


def data_for(ledfx: FakeLedFx, **changes: Any) -> dict[str, Any]:
    """Return the data of an entry for a LedFx."""
    return {
        CONF_HOST: "127.0.0.1",
        CONF_PORT: ledfx.servers[-1].port,
        CONF_SSL: False,
        CONF_VERIFY_SSL: True,
        CONF_CA_CERTIFICATE: None,
        CONF_TOKEN: None,
        CONF_APP: None,
        **changes,
    }


@pytest.fixture
def entry(hass: HomeAssistant, ledfx: FakeLedFx) -> MockConfigEntry:
    """An entry for that LedFx, which isn't set up yet."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="LedFx",
        unique_id=LEDFX_ID,
        version=2,
        data=data_for(ledfx),
    )
    entry.add_to_hass(hass)
    return entry


@pytest.fixture
def set_up(hass: HomeAssistant, wait_for: Wait) -> SetUp:
    """Set an entry up, and wait until it follows LedFx."""

    async def set_up(entry: MockConfigEntry) -> None:
        assert await hass.config_entries.async_setup(entry.entry_id)
        await wait_for(lambda: entry.runtime_data._changes)

    return set_up


@pytest.fixture
async def loaded(entry: MockConfigEntry, set_up: SetUp) -> MockConfigEntry:
    """An entry that is set up and follows LedFx."""
    await set_up(entry)
    return entry


@pytest.fixture
def wait_for(hass: HomeAssistant) -> Wait:
    """Wait until something is so. It fails the test after ten seconds."""

    async def wait(is_so: Callable[[], object]) -> None:
        async with asyncio.timeout(10):
            while not is_so():
                await asyncio.sleep(0.01)
        await hass.async_block_till_done()

    return wait
