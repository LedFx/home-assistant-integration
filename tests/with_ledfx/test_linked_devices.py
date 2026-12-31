"""LedFx says which WLED a light is, and whether it reaches it."""

from collections.abc import AsyncIterator, Awaitable, Callable
from socket import AF_INET, SOCK_DGRAM, socket

from aiohttp import web
from homeassistant.const import STATE_OFF, STATE_ON
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
import pytest
from pytest_homeassistant.common import MockConfigEntry

from ..conftest import SetUp, Wait
from .conftest import Shows
from .real_ledfx import LedFxOfACheckout, RealLedFx

MACS = {"127.0.0.1": "aabbccddeeff", "127.0.0.2": "001122334455"}


@pytest.fixture
async def wleds(ledfx: RealLedFx) -> AsyncIterator[Callable[[], Awaitable[None]]]:
    """Two stand-ins for a WLED, and what takes their power.

    LedFx only looks for one at port 80.
    """
    if not isinstance(ledfx, LedFxOfACheckout):
        pytest.skip("Only a LedFx of a checkout reaches the stand-in for a WLED")

    async def info(request: web.Request) -> web.Response:
        mac = MACS[request.host]
        leds = {"count": 30, "rgbw": False, "fps": 42}
        about = {"ver": "0.15.4", "vid": 2508020, "brand": "WLED", "arch": "esp32"}
        return web.json_response(about | {"name": "Desk", "mac": mac, "leds": leds})

    app = web.Application()
    app.router.add_get("/json/info", info)
    runner = web.AppRunner(app)
    await runner.setup()
    lights = []
    for host in MACS:
        await web.TCPSite(runner, host, 80).start()
        # Where it takes what it shows. LedFx notices when nobody does.
        lights.append(socket(AF_INET, SOCK_DGRAM))
        lights[-1].bind((host, 4048))

    async def stop() -> None:
        for light in lights:
            light.close()
        await runner.cleanup()

    yield stop
    await stop()


async def test_a_light_is_linked_to_its_wled(
    hass: HomeAssistant,
    ledfx: RealLedFx,
    wleds: object,
    entry: MockConfigEntry,
    set_up: SetUp,
    wait_for: Wait,
) -> None:
    registry = dr.async_get(hass)

    def is_linked(host: str) -> Callable[[], bool]:
        connections = {(dr.CONNECTION_NETWORK_MAC, dr.format_mac(MACS[host]))}
        return lambda: (
            [d.name for d in registry.async_get_devices(connections=connections)]
            == ["Desk"]
        )

    config = {"name": "Desk", "ip_address": "127.0.0.1"}
    desk = await ledfx.ask("POST", "devices", {"type": "wled", "config": config})
    if "mac_address" not in desk:
        pytest.skip("This LedFx doesn't say it yet")
    await set_up(entry)
    await wait_for(is_linked("127.0.0.1"))
    # Another WLED, while Home Assistant listens
    change = {"config": {"ip_address": "127.0.0.2"}}
    await ledfx.ask("PATCH", f"devices/{desk['id']}", change)
    await wait_for(lambda: not is_linked("127.0.0.1")())
    # LedFx asks it once a light uses it.
    await ledfx.run(desk["own_virtual_id"], "rainbow")
    await wait_for(is_linked("127.0.0.2"))


async def test_a_wled_without_power(
    hass: HomeAssistant,
    ledfx: RealLedFx,
    wleds: Callable[[], Awaitable[None]],
    entry: MockConfigEntry,
    set_up: SetUp,
    shows: Shows,
    wait_for: Wait,
) -> None:
    config = {"name": "Desk", "ip_address": "127.0.0.1"}
    desk = await ledfx.ask("POST", "devices", {"type": "wled", "config": config})
    await ledfx.run(desk["own_virtual_id"], "rainbow")
    await set_up(entry)
    sensor = "binary_sensor.desk_problem"
    await wait_for(lambda: shows(sensor).state == STATE_OFF)
    await wleds()
    await wait_for(lambda: shows(sensor).state == STATE_ON)
    assert "127.0.0.1" in shows(sensor).attributes["reason"]
