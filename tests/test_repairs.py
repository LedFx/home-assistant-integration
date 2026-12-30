"""Tests of the repairs: lights that show twice, and a LedFx that was set up anew."""

from typing import Any

from homeassistant.config_entries import SOURCE_HASSIO, SOURCE_IGNORE, ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.helpers import (
    device_registry as dr,
    entity_registry as er,
    issue_registry as ir,
)
from homeassistant.helpers.service_info.hassio import HassioServiceInfo
from homeassistant.setup import async_setup_component
import pytest
from pytest_homeassistant.common import MockConfigEntry
from pytest_homeassistant.components.repairs import (
    process_repair_fix_flow,
    start_repair_fix_flow,
)
from pytest_homeassistant.typing import ClientSessionGenerator

from custom_components.ledfx.const import DOMAIN

from .conftest import Wait, data_for
from .fake_ledfx import LEDFX_ID, FakeLedFx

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


# A LedFx that was set up anew has another id at the old address.


ANEW = "set-up-anew"


def new_ledfx_issue(
    hass: HomeAssistant, entry: MockConfigEntry
) -> ir.IssueEntry | None:
    return ir.async_get(hass).async_get_issue(DOMAIN, f"new_ledfx_{entry.entry_id}")


@pytest.fixture
async def replaced(
    hass: HomeAssistant, ledfx: FakeLedFx, loaded: MockConfigEntry
) -> MockConfigEntry:
    """An entry at whose address LedFx was set up anew."""
    assert new_ledfx_issue(hass, loaded) is None
    ledfx.system["id"] = ANEW
    await hass.config_entries.async_reload(loaded.entry_id)
    assert loaded.state is ConfigEntryState.SETUP_RETRY
    assert await async_setup_component(hass, "repairs", {})
    await hass.async_block_till_done()
    return loaded


async def use_it(
    hass: HomeAssistant, hass_client: ClientSessionGenerator, entry: MockConfigEntry
) -> dict[str, Any]:
    client = await hass_client()
    flow = await start_repair_fix_flow(client, DOMAIN, f"new_ledfx_{entry.entry_id}")
    assert (flow["type"], flow["step_id"]) == ("form", "confirm")
    result: dict[str, Any] = await process_repair_fix_flow(client, flow["flow_id"])
    await hass.async_block_till_done()
    return result


async def test_use_the_new_ledfx(
    hass: HomeAssistant,
    hass_client: ClientSessionGenerator,
    replaced: MockConfigEntry,
    wait_for: Wait,
) -> None:
    entities, devices = er.async_get(hass), dr.async_get(hass)
    entities.async_update_entity("light.shelf", name="My shelf")

    def known() -> tuple[dict[str, str], set[str]]:
        entry_id = replaced.entry_id
        return (
            {
                e.id: e.entity_id
                for e in er.async_entries_for_config_entry(entities, entry_id)
            },
            {d.id for d in dr.async_entries_for_config_entry(devices, entry_id)},
        )

    # Nothing changes before somebody agreed.
    before = known()
    assert replaced.unique_id == LEDFX_ID

    result = await use_it(hass, hass_client, replaced)
    assert result["type"] == "create_entry"
    await wait_for(lambda: replaced.state is ConfigEntryState.LOADED)
    assert replaced.unique_id == ANEW
    assert new_ledfx_issue(hass, replaced) is None
    # All is the same for automations, rooms and names. Only the ids of LedFx are new.
    assert known() == before
    shelf = entities.async_get("light.shelf")
    assert shelf is not None and shelf.name == "My shelf"
    for entity in er.async_entries_for_config_entry(entities, replaced.entry_id):
        assert entity.unique_id.startswith(ANEW)


async def test_no_repair_for_a_ledfx_in_safe_mode(
    hass: HomeAssistant, ledfx: FakeLedFx, loaded: MockConfigEntry
) -> None:
    """It has no id then, and is the same LedFx."""
    ledfx.system |= {"id": None, "config_error": "It can't be read"}
    await hass.config_entries.async_reload(loaded.entry_id)
    assert loaded.state is ConfigEntryState.SETUP_RETRY
    assert new_ledfx_issue(hass, loaded) is None


async def test_the_old_settings_come_back(
    hass: HomeAssistant, ledfx: FakeLedFx, replaced: MockConfigEntry
) -> None:
    """Somebody who changes from one app to another imports them after the start."""
    assert new_ledfx_issue(hass, replaced)
    ledfx.system["id"] = LEDFX_ID
    await hass.config_entries.async_reload(replaced.entry_id)
    assert replaced.state is ConfigEntryState.LOADED
    assert new_ledfx_issue(hass, replaced) is None


async def test_the_new_ledfx_does_not_answer(
    hass: HomeAssistant,
    hass_client: ClientSessionGenerator,
    ledfx: FakeLedFx,
    replaced: MockConfigEntry,
) -> None:
    ledfx.broken = True
    result = await use_it(hass, hass_client, replaced)
    assert result["reason"] == "cannot_connect"
    assert replaced.unique_id == LEDFX_ID


async def test_the_new_ledfx_has_an_entry(
    hass: HomeAssistant,
    hass_client: ClientSessionGenerator,
    ledfx: FakeLedFx,
    replaced: MockConfigEntry,
) -> None:
    MockConfigEntry(
        domain=DOMAIN, unique_id=ANEW, version=2, data=data_for(ledfx)
    ).add_to_hass(hass)
    result = await use_it(hass, hass_client, replaced)
    assert result["reason"] == "already_configured"
    assert replaced.unique_id == LEDFX_ID
    # It isn't asked again, as there is nothing to choose.
    await hass.config_entries.async_reload(replaced.entry_id)
    assert new_ledfx_issue(hass, replaced) is None
    assert replaced.error_reason_translation_key == "set_up_twice"


async def test_somebody_ignored_the_offer_of_the_new_ledfx(
    hass: HomeAssistant,
    hass_client: ClientSessionGenerator,
    replaced: MockConfigEntry,
    wait_for: Wait,
) -> None:
    """As versions before this repair offered it as a second one."""
    MockConfigEntry(
        domain=DOMAIN, unique_id=ANEW, version=2, source=SOURCE_IGNORE
    ).add_to_hass(hass)
    await hass.config_entries.async_reload(replaced.entry_id)
    assert new_ledfx_issue(hass, replaced)
    result = await use_it(hass, hass_client, replaced)
    assert result["type"] == "create_entry"
    await wait_for(lambda: replaced.state is ConfigEntryState.LOADED)
    assert hass.config_entries.async_entries(DOMAIN) == [replaced]


async def test_an_app_that_was_installed_anew(
    hass: HomeAssistant, ledfx: FakeLedFx, loaded: MockConfigEntry
) -> None:
    """The repair asks at once, and Home Assistant offers no second LedFx beside it."""
    ledfx.system["id"] = ANEW
    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": SOURCE_HASSIO},
        data=HassioServiceInfo(
            config={"host": "127.0.0.1", "port": ledfx.servers[-1].port},
            name="LedFx",
            slug="a1b2c3d4_ledfx",
            uuid="1234",
        ),
    )
    await hass.async_block_till_done()
    assert result["reason"] == "replaced"
    assert new_ledfx_issue(hass, loaded)
