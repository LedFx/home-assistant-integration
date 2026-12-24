"""Tests of the setup, of the connection, and of what is stored."""

import logging

from homeassistant.config_entries import SOURCE_REAUTH, ConfigEntryState
from homeassistant.const import (
    CONF_HOST,
    CONF_IP_ADDRESS,
    CONF_PORT,
    CONF_TOKEN,
    STATE_OFF,
    STATE_ON,
    STATE_UNAVAILABLE,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr, entity_registry as er
import pytest
from pytest_homeassistant.common import MockConfigEntry
from pytest_homeassistant.components.diagnostics import (
    get_diagnostics_for_config_entry,
)
from pytest_homeassistant.typing import ClientSessionGenerator

from custom_components.ledfx import coordinator
from custom_components.ledfx.const import CONF_APP, CONF_CA_CERTIFICATE, DOMAIN

from .conftest import Wait, data_for, ends_a_websocket
from .fake_ledfx import LEDFX_ID, SHELF, TOKEN, FakeLedFx


def shelf(hass: HomeAssistant) -> str | None:
    state = hass.states.get("light.shelf")
    return state.state if state else None


@pytest.fixture(autouse=True)
def soon(monkeypatch: pytest.MonkeyPatch) -> None:
    """Connect again at once."""
    monkeypatch.setattr(coordinator, "_RECONNECT_AFTER_SECONDS", 0.01)
    monkeypatch.setattr(coordinator, "_RECONNECT_AFTER_AT_MOST_SECONDS", 0.05)


async def test_unload(
    hass: HomeAssistant, ledfx: FakeLedFx, loaded: MockConfigEntry, wait_for: Wait
) -> None:
    assert await hass.config_entries.async_unload(loaded.entry_id)
    assert loaded.state is ConfigEntryState.NOT_LOADED
    await wait_for(lambda: not ledfx.sockets)


async def test_restart_of_ledfx(
    hass: HomeAssistant,
    ledfx: FakeLedFx,
    loaded: MockConfigEntry,
    wait_for: Wait,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO)
    port = ledfx.servers[0].port
    await ledfx.stop()
    await wait_for(lambda: shelf(hass) == STATE_UNAVAILABLE)
    # It changed while nobody listened.
    ledfx.system["version"] = "3.1.0"
    await ledfx.serve()
    hass.config_entries.async_update_entry(loaded, data=data_for(ledfx))
    if ledfx.servers[0].port != port:
        loaded.runtime_data.client.url = loaded.runtime_data.client.url.with_port(
            ledfx.servers[0].port
        )
    await wait_for(lambda: shelf(hass) == STATE_ON)
    hub = next(
        device
        for device in dr.async_entries_for_config_entry(
            dr.async_get(hass), loaded.entry_id
        )
        if device.name == "LedFx"
    )
    assert hub.sw_version == "3.1.0"
    assert caplog.text.count("LedFx is unavailable") == 1


@ends_a_websocket
async def test_answer_that_fails_while_connected(
    hass: HomeAssistant,
    ledfx: FakeLedFx,
    loaded: MockConfigEntry,
    wait_for: Wait,
) -> None:
    system = ledfx.system
    ledfx.system = {}
    await ledfx.tell("system")
    await wait_for(lambda: shelf(hass) == STATE_UNAVAILABLE)
    ledfx.system = system
    # It connects anew, without another notice.
    await wait_for(lambda: shelf(hass) == STATE_ON)
    assert ledfx.connections > 1


async def test_safe_mode_deletes_nothing(
    hass: HomeAssistant,
    ledfx: FakeLedFx,
    loaded: MockConfigEntry,
    wait_for: Wait,
) -> None:
    virtuals, ledfx.virtuals = ledfx.virtuals, {}
    ledfx.system |= {"id": None, "config_error": "Could not read config.json"}
    await ledfx.hang_up()
    await wait_for(lambda: shelf(hass) == STATE_UNAVAILABLE)
    assert er.async_get(hass).async_get("light.shelf")
    ledfx.virtuals = virtuals
    ledfx.system |= {"id": LEDFX_ID, "config_error": None}
    await wait_for(lambda: shelf(hass) == STATE_ON)


async def test_another_ledfx_at_the_address(
    hass: HomeAssistant, ledfx: FakeLedFx, entry: MockConfigEntry
) -> None:
    ledfx.system["id"] = "another"
    await hass.config_entries.async_setup(entry.entry_id)
    assert entry.state is ConfigEntryState.SETUP_RETRY
    assert entry.error_reason_translation_key == "another_ledfx"


async def test_too_old(
    hass: HomeAssistant, ledfx: FakeLedFx, entry: MockConfigEntry
) -> None:
    del ledfx.system["id"]
    await hass.config_entries.async_setup(entry.entry_id)
    assert entry.state is ConfigEntryState.SETUP_RETRY
    assert entry.error_reason_translation_key == "too_old"


async def test_token_refused_at_the_setup(
    hass: HomeAssistant, ledfx: FakeLedFx, entry: MockConfigEntry
) -> None:
    ledfx.token = TOKEN
    await hass.config_entries.async_setup(entry.entry_id)
    assert entry.state is ConfigEntryState.SETUP_ERROR
    assert [
        flow["context"]["source"] for flow in hass.config_entries.flow.async_progress()
    ] == [SOURCE_REAUTH]


async def test_token_refused_later(
    hass: HomeAssistant,
    ledfx: FakeLedFx,
    loaded: MockConfigEntry,
    wait_for: Wait,
) -> None:
    ledfx.token = TOKEN
    await ledfx.hang_up()
    await wait_for(hass.config_entries.flow.async_progress)
    assert shelf(hass) == STATE_UNAVAILABLE


async def test_certificate_that_can_not_be_read(
    hass: HomeAssistant, entry: MockConfigEntry
) -> None:
    hass.config_entries.async_update_entry(
        entry, data={**entry.data, CONF_CA_CERTIFICATE: "nonsense"}
    )
    await hass.config_entries.async_setup(entry.entry_id)
    assert entry.state is ConfigEntryState.SETUP_ERROR
    assert entry.error_reason_translation_key == "invalid_certificate"


@pytest.fixture
def foreign_entry(hass: HomeAssistant, ledfx: FakeLedFx) -> MockConfigEntry:
    """An entry as other integrations for LedFx make them."""
    port = str(ledfx.servers[0].port)
    entry = MockConfigEntry(
        domain=DOMAIN,
        title=f"127.0.0.1:{port}",
        unique_id=f"127.0.0.1:{port}",
        version=1,
        data={CONF_IP_ADDRESS: "127.0.0.1", CONF_PORT: port, "scan_interval": 7},
        options={"cleanup_version": 2},
    )
    entry.add_to_hass(hass)
    device = dr.async_get(hass).async_get_or_create(
        config_entry_id=entry.entry_id, identifiers={(DOMAIN, "127.0.0.1")}
    )
    er.async_get(hass).async_get_or_create(
        "light",
        DOMAIN,
        f"{entry.entry_id}-shelf",
        config_entry=entry,
        device_id=device.id,
    )
    return entry


async def test_entry_of_another_integration(
    hass: HomeAssistant, foreign_entry: MockConfigEntry
) -> None:
    assert await hass.config_entries.async_setup(foreign_entry.entry_id)
    await hass.async_block_till_done()
    assert (foreign_entry.version, foreign_entry.unique_id) == (2, LEDFX_ID)
    assert foreign_entry.options == {}
    entities = er.async_entries_for_config_entry(
        er.async_get(hass), foreign_entry.entry_id
    )
    assert all(entity.unique_id.startswith(LEDFX_ID) for entity in entities)
    assert shelf(hass) == STATE_ON


async def test_entry_of_another_integration_for_a_known_ledfx(
    hass: HomeAssistant, loaded: MockConfigEntry, foreign_entry: MockConfigEntry
) -> None:
    await hass.config_entries.async_setup(foreign_entry.entry_id)
    assert foreign_entry.state is ConfigEntryState.SETUP_ERROR
    assert foreign_entry.error_reason_translation_key == "already_set_up"


async def test_diagnostics_have_no_secret(
    hass: HomeAssistant,
    hass_client: ClientSessionGenerator,
    ledfx: FakeLedFx,
    entry: MockConfigEntry,
) -> None:
    ledfx.token = TOKEN
    hass.config_entries.async_update_entry(
        entry, data={**entry.data, CONF_TOKEN: TOKEN, CONF_APP: "local_ledfx"}
    )
    assert await hass.config_entries.async_setup(entry.entry_id)
    diagnostics = await get_diagnostics_for_config_entry(hass, hass_client, entry)
    assert diagnostics["ledfx"]["system"]["version"] == "3.0.0"
    text = str(diagnostics)
    for private in (TOKEN, entry.data[CONF_HOST], "192.0.2.7", "localhost"):
        assert private not in text


async def test_token_is_never_logged(
    hass: HomeAssistant,
    ledfx: FakeLedFx,
    entry: MockConfigEntry,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    hass.config_entries.async_update_entry(
        entry, data={**entry.data, CONF_TOKEN: TOKEN}
    )
    assert await hass.config_entries.async_setup(entry.entry_id)
    await ledfx.stop()
    await entry.runtime_data.async_refresh()
    assert TOKEN not in caplog.text


async def test_entry_of_a_later_version(
    hass: HomeAssistant, ledfx: FakeLedFx, entry: MockConfigEntry
) -> None:
    hass.config_entries.async_update_entry(entry, minor_version=2)
    assert await hass.config_entries.async_setup(entry.entry_id)
    assert entry.unique_id == LEDFX_ID


async def test_ledfx_lists_home_assistant_among_its_clients(
    ledfx: FakeLedFx, loaded: MockConfigEntry
) -> None:
    [(client_id, client)] = ledfx.clients.items()
    # Another Home Assistant, or a connection that LedFx still has, is no clash.
    assert client == {
        "id": client_id,
        "name": f"Home Assistant {client_id[:8]}",
        "client_type": "controller",
    }


async def test_it_works_when_ledfx_refuses_the_name(
    hass: HomeAssistant, ledfx: FakeLedFx, entry: MockConfigEntry, wait_for: Wait
) -> None:
    ledfx.refused = "join_clients"
    assert await hass.config_entries.async_setup(entry.entry_id)
    await wait_for(lambda: entry.runtime_data._changes)
    ledfx.virtuals[SHELF]["active"] = False
    await ledfx.tell("virtual", SHELF)
    await wait_for(lambda: shelf(hass) == STATE_OFF)


@ends_a_websocket
async def test_websocket_that_tells_of_nothing(
    hass: HomeAssistant,
    ledfx: FakeLedFx,
    entry: MockConfigEntry,
    wait_for: Wait,
) -> None:
    ledfx.refused = "subscribe_changes"
    assert await hass.config_entries.async_setup(entry.entry_id)
    await wait_for(lambda: shelf(hass) == STATE_UNAVAILABLE)
    ledfx.refused = ""
    await wait_for(lambda: shelf(hass) == STATE_ON)


async def test_messages_of_later_versions_are_ignored(
    hass: HomeAssistant, ledfx: FakeLedFx, loaded: MockConfigEntry
) -> None:
    for socket in ledfx.sockets.values():
        await socket.send_bytes(b"picture")
        await socket.send_json({"type": "something_new"})
    await ledfx.tell("something_new")
    await hass.async_block_till_done()
    assert shelf(hass) == STATE_ON


@ends_a_websocket
async def test_trouble_with_reading_connects_anew(
    hass: HomeAssistant, ledfx: FakeLedFx, loaded: MockConfigEntry, wait_for: Wait
) -> None:
    ledfx.forbidden = "Not now."
    await loaded.runtime_data.async_refresh_virtual(SHELF)
    assert shelf(hass) == STATE_UNAVAILABLE
    ledfx.forbidden = None
    await wait_for(lambda: shelf(hass) == STATE_ON)


async def test_page_of_the_app(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    hass.config_entries.async_update_entry(
        entry, data={**entry.data, CONF_APP: "local_ledfx"}
    )
    assert await hass.config_entries.async_setup(entry.entry_id)
    urls = {
        device.configuration_url
        for device in dr.async_entries_for_config_entry(
            dr.async_get(hass), entry.entry_id
        )
    }
    assert "homeassistant://app/local_ledfx" in urls
