"""Tests of the repair for lights that show twice."""

from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers import issue_registry as ir
from homeassistant.setup import async_setup_component
import pytest
from pytest_homeassistant.common import MockConfigEntry
from pytest_homeassistant.components.repairs import (
    process_repair_fix_flow,
    start_repair_fix_flow,
)
from pytest_homeassistant.typing import ClientSessionGenerator

from custom_components.ledfx.const import DOMAIN

from .conftest import Wait
from .fake_ledfx import FakeLedFx

MQTT: dict[str, Any] = {"id": "int_hass", "type": "mqtt_hass", "active": True}
# These stay: another use of a broker, one that is off, and one that didn't load.
OTHERS: list[dict[str, Any]] = [
    {"id": "int_plain", "type": "mqtt", "active": True},
    {"id": "int_off", "type": "mqtt_hass", "active": False},
    {"id": "int_broken", "type": "mqtt_hass"},
]


def issue_of(hass: HomeAssistant, entry: MockConfigEntry) -> ir.IssueEntry | None:
    return ir.async_get(hass).async_get_issue(DOMAIN, f"lights_twice_{entry.entry_id}")


@pytest.fixture
async def twice(
    hass: HomeAssistant, ledfx: FakeLedFx, loaded: MockConfigEntry, wait_for: Wait
) -> MockConfigEntry:
    """An entry for a LedFx that shows its lights through MQTT too."""
    assert issue_of(hass, loaded) is None
    ledfx.integrations = [MQTT, *OTHERS]
    await ledfx.tell("integration", MQTT["id"])
    await wait_for(lambda: issue_of(hass, loaded))
    assert await async_setup_component(hass, "repairs", {})
    await hass.async_block_till_done()
    return loaded


async def choose(
    hass_client: ClientSessionGenerator, entry: MockConfigEntry, option: str
) -> dict[str, Any]:
    client = await hass_client()
    flow = await start_repair_fix_flow(client, DOMAIN, f"lights_twice_{entry.entry_id}")
    assert flow["type"] == "menu"
    result: dict[str, Any] = await process_repair_fix_flow(
        client, flow["flow_id"], json={"next_step_id": option}
    )
    return result


async def test_delete_mqtt(
    hass: HomeAssistant,
    hass_client: ClientSessionGenerator,
    ledfx: FakeLedFx,
    twice: MockConfigEntry,
) -> None:
    result = await choose(hass_client, twice, "delete_mqtt")
    assert result["type"] == "create_entry"
    assert ledfx.integrations == OTHERS
    assert issue_of(hass, twice) is None


async def test_keep_both(
    hass: HomeAssistant,
    hass_client: ClientSessionGenerator,
    ledfx: FakeLedFx,
    twice: MockConfigEntry,
) -> None:
    result = await choose(hass_client, twice, "keep_both")
    assert result["reason"] == "kept_both"
    assert MQTT in ledfx.integrations
    issue = issue_of(hass, twice)
    assert issue is not None and issue.dismissed_version


@pytest.mark.parametrize("unloaded", [True, False])
async def test_delete_mqtt_while_ledfx_is_gone(
    hass: HomeAssistant,
    hass_client: ClientSessionGenerator,
    ledfx: FakeLedFx,
    twice: MockConfigEntry,
    unloaded: bool,
) -> None:
    if unloaded:
        await hass.config_entries.async_unload(twice.entry_id)
    else:
        ledfx.problem = (409, {"detail": "LedFx is in safe mode."})
    result = await choose(hass_client, twice, "delete_mqtt")
    assert result["reason"] == "cannot_connect"
    assert issue_of(hass, twice)


async def test_mqtt_deleted_in_ledfx(
    hass: HomeAssistant, ledfx: FakeLedFx, twice: MockConfigEntry, wait_for: Wait
) -> None:
    ledfx.integrations = OTHERS
    await ledfx.tell("integration", MQTT["id"])
    await wait_for(lambda: issue_of(hass, twice) is None)
