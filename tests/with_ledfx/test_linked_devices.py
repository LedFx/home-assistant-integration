"""LedFx says which hardware a light is, so that Home Assistant can link it."""

from collections.abc import AsyncIterator, Callable

from aiohttp import web
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
import pytest
from pytest_homeassistant.common import MockConfigEntry

from ..conftest import SetUp, Wait
from .real_ledfx import LedFxOfACheckout, RealLedFx

MACS = {"127.0.0.1": "aabbccddeeff", "127.0.0.2": "001122334455"}


@pytest.fixture
async def wleds(ledfx: RealLedFx) -> AsyncIterator[None]:
    """Two stand-ins for a WLED. LedFx only looks for one at port 80."""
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
    for host in MACS:
        await web.TCPSite(runner, host, 80).start()
    yield
    await runner.cleanup()


async def test_a_light_is_linked_to_its_wled(
    hass: HomeAssistant,
    ledfx: RealLedFx,
    wleds: None,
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
