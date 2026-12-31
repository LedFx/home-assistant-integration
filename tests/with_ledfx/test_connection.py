"""LedFx restarts, stops, or can't read its settings, and has MQTT too."""

from homeassistant.const import STATE_ON, STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er, issue_registry as ir
from homeassistant.setup import async_setup_component
import pytest
from pytest_homeassistant.common import MockConfigEntry
from pytest_homeassistant.components.diagnostics import get_diagnostics_for_config_entry
from pytest_homeassistant.components.repairs import (
    process_repair_fix_flow,
    start_repair_fix_flow,
)
from pytest_homeassistant.typing import ClientSessionGenerator

from custom_components.ledfx import coordinator
from custom_components.ledfx.const import DOMAIN

from ..conftest import Wait, ends_a_websocket
from .conftest import Lights, Shows
from .real_ledfx import RealLedFx

SHELF = "light.shelf"


@pytest.fixture(autouse=True)
def soon(monkeypatch: pytest.MonkeyPatch) -> None:
    """Try each second, as LedFx can take longer to start than wait_for waits."""
    monkeypatch.setattr(coordinator, "_RECONNECT_AFTER_AT_MOST_SECONDS", 1)


@ends_a_websocket
async def test_restart(
    hass: HomeAssistant,
    ledfx: RealLedFx,
    loaded: MockConfigEntry,
    shows: Shows,
    wait_for: Wait,
) -> None:
    await hass.async_add_executor_job(ledfx.stop)
    await wait_for(lambda: shows(SHELF).state == STATE_UNAVAILABLE)
    await hass.async_add_executor_job(ledfx.start)
    await wait_for(lambda: shows(SHELF).state == STATE_ON)


@ends_a_websocket
async def test_safe_mode_deletes_nothing(
    hass: HomeAssistant,
    ledfx: RealLedFx,
    loaded: MockConfigEntry,
    shows: Shows,
    wait_for: Wait,
) -> None:
    await hass.async_add_executor_job(ledfx.stop)
    good = ledfx.exchange_settings("{ this is broken")
    try:
        await hass.async_add_executor_job(ledfx.start)
        assert (await ledfx.ask("GET", "system"))["id"] is None
        await loaded.runtime_data.async_refresh()
        assert shows(SHELF).state == STATE_UNAVAILABLE
        assert er.async_get(hass).async_get(SHELF)
        await hass.async_add_executor_job(ledfx.stop)
    finally:
        ledfx.exchange_settings(good)
    await hass.async_add_executor_job(ledfx.start)
    await wait_for(lambda: shows(SHELF).state == STATE_ON)


async def test_no_look_for_a_newer_ledfx(
    ledfx: RealLedFx, loaded: MockConfigEntry, shows: Shows
) -> None:
    """This LedFx is offline, and nobody has allowed it to look."""
    update = shows("update.ledfx_update")
    version = (await ledfx.ask("GET", "system"))["version"]
    assert update.attributes["installed_version"] == version
    assert (update.state, update.attributes["latest_version"]) == (STATE_UNKNOWN, None)
    assert (await ledfx.ask("GET", "system/update"))["checked_at"] is None


async def test_mqtt_is_offered_to_go(
    hass: HomeAssistant,
    hass_client: ClientSessionGenerator,
    ledfx: RealLedFx,
    loaded: MockConfigEntry,
    wait_for: Wait,
) -> None:
    config = {"name": "Home", "ip_address": "127.0.0.1", "port": 1}  # nobody is there
    mqtt = {"type": "mqtt_hass", "active": True, "config": config}
    await ledfx.ask("POST", "integrations", mqtt)
    issue = f"lights_twice_{loaded.entry_id}"
    await wait_for(lambda: ir.async_get(hass).async_get_issue(DOMAIN, issue))
    assert await async_setup_component(hass, "repairs", {})
    client = await hass_client()
    flow = await start_repair_fix_flow(client, DOMAIN, issue)
    choice = {"next_step_id": "delete_mqtt"}
    result = await process_repair_fix_flow(client, flow["flow_id"], json=choice)
    assert result["type"] == "create_entry"
    assert await ledfx.ask("GET", "integrations") == []


async def test_diagnostics_have_no_address(
    hass: HomeAssistant,
    hass_client: ClientSessionGenerator,
    ledfx: RealLedFx,
    lights: Lights,
    loaded: MockConfigEntry,
    wait_for: Wait,
    shows: Shows,
) -> None:
    picture = "http://me:secret@192.0.2.7/cat.gif"
    await ledfx.run(lights.matrix, "gifplayer", image_location=picture)
    await wait_for(lambda: shows("light.matrix").state == STATE_ON)
    text = str(await get_diagnostics_for_config_entry(hass, hass_client, loaded))
    assert lights.matrix in text
    for private in (ledfx.host, "secret", "192.0.2.7"):
        assert private not in text
