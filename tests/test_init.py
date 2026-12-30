"""Tests of the setup, of the connection, and of what is stored."""

import logging
from unittest.mock import patch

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
from pytest_homeassistant.components.diagnostics import get_diagnostics_for_config_entry
from pytest_homeassistant.typing import ClientSessionGenerator

from custom_components.ledfx import coordinator
from custom_components.ledfx.api import LedFxClient
from custom_components.ledfx.const import CONF_APP, DOMAIN

from .conftest import SetUp, Wait, data_for, ends_a_websocket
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
    # Each reason once, however often it tries.
    reasons = [line for line in caplog.messages if "LedFx is unavailable" in line]
    assert len(reasons) == len(set(reasons)) >= 1


@ends_a_websocket
@pytest.mark.parametrize(
    ("change", "reason"),
    [
        ({"id": None, "config_error": "Could not read it"}, "runs in safe mode"),
        ({"id": "another"}, "LedFx has been reinstalled or reset"),
    ],
)
async def test_log_says_why_it_does_not_come_back(
    hass: HomeAssistant,
    ledfx: FakeLedFx,
    loaded: MockConfigEntry,
    wait_for: Wait,
    caplog: pytest.LogCaptureFixture,
    change: dict[str, str | None],
    reason: str,
) -> None:
    caplog.set_level(logging.INFO)
    ledfx.system |= change
    connections = ledfx.connections
    await ledfx.hang_up()
    await wait_for(lambda: ledfx.connections > connections + 3)
    assert shelf(hass) == STATE_UNAVAILABLE
    assert caplog.text.count(reason) == 1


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


async def test_an_answer_without_what_it_should_have(
    hass: HomeAssistant, ledfx: FakeLedFx, entry: MockConfigEntry
) -> None:
    """Such as from a LedFx that isn't released, or one that is much newer."""
    with patch.object(LedFxClient, "virtuals", return_value=[{"id": SHELF}]):
        await hass.config_entries.async_setup(entry.entry_id)
    assert entry.state is ConfigEntryState.SETUP_RETRY
    assert entry.error_reason_translation_key == "not_understood"
    placeholders = entry.error_reason_translation_placeholders
    assert placeholders == {"version": "3.0.0", "reason": "KeyError('blender_helper')"}


@ends_a_websocket
async def test_a_change_without_what_it_should_have(
    hass: HomeAssistant, ledfx: FakeLedFx, loaded: MockConfigEntry, wait_for: Wait
) -> None:
    with patch.object(LedFxClient, "virtual", return_value={"id": SHELF}):
        await ledfx.tell("virtual", SHELF)
        await wait_for(lambda: not loaded.runtime_data.last_update_success)
    # It connects anew, and reads everything.
    await wait_for(lambda: loaded.runtime_data.last_update_success)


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
    # A proxy can do that for a moment only. Then it follows LedFx's changes again.
    ledfx.token = None
    await wait_for(lambda: shelf(hass) == STATE_ON and loaded.runtime_data._changes)
    ledfx.virtuals[SHELF]["active"] = False
    await ledfx.tell("virtual", SHELF)
    await wait_for(lambda: shelf(hass) == STATE_OFF)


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
    hass: HomeAssistant, foreign_entry: MockConfigEntry, set_up: SetUp
) -> None:
    await set_up(foreign_entry)
    assert (foreign_entry.version, foreign_entry.unique_id) == (2, LEDFX_ID)
    assert foreign_entry.options == {}
    entities = er.async_entries_for_config_entry(
        er.async_get(hass), foreign_entry.entry_id
    )
    assert all(entity.unique_id.startswith(LEDFX_ID) for entity in entities)
    assert shelf(hass) == STATE_ON


async def test_diagnostics_have_no_secret(
    hass: HomeAssistant,
    hass_client: ClientSessionGenerator,
    ledfx: FakeLedFx,
    entry: MockConfigEntry,
    set_up: SetUp,
) -> None:
    ledfx.token = TOKEN
    ledfx.now_playing["track"] = {"title": "A song", "is_playing": True}
    hass.config_entries.async_update_entry(
        entry, data={**entry.data, CONF_TOKEN: TOKEN, CONF_APP: "local_ledfx"}
    )
    address = "aa:bb:cc:dd:ee:ff"
    ledfx.devices[0]["mac_address"] = address
    await set_up(entry)
    [shelf] = dr.async_get(hass).async_get_devices(
        connections={(dr.CONNECTION_NETWORK_MAC, address)}
    )
    assert shelf.name == "Shelf"  # linked from the start
    diagnostics = await get_diagnostics_for_config_entry(hass, hass_client, entry)
    assert diagnostics["ledfx"]["system"]["version"] == "3.0.0"
    text = str(diagnostics)
    known = (TOKEN, entry.data[CONF_HOST], "192.0.2.7", "localhost", address, "A song")
    for private in known:
        assert private not in text


async def test_diagnostics_have_no_address_of_a_picture(
    hass: HomeAssistant,
    hass_client: ClientSessionGenerator,
    ledfx: FakeLedFx,
    entry: MockConfigEntry,
    set_up: SetUp,
) -> None:
    address = "https://me:secret@example.org/cat.gif"
    ledfx.virtuals[SHELF]["effect"]["config"] = {"image_location": address, "speed": 2}
    ledfx.presets["rainbow"][1]["effect"]["config"] = {"image_source": address}
    await set_up(entry)
    diagnostics = await get_diagnostics_for_config_entry(hass, hass_client, entry)
    assert "example.org" not in str(diagnostics)
    config = diagnostics["ledfx"]["virtuals"][SHELF]["effect"]["config"]
    assert config == {"image_location": "**REDACTED**", "speed": 2}


async def test_token_is_never_logged(
    hass: HomeAssistant,
    ledfx: FakeLedFx,
    entry: MockConfigEntry,
    set_up: SetUp,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    hass.config_entries.async_update_entry(
        entry, data={**entry.data, CONF_TOKEN: TOKEN}
    )
    await set_up(entry)
    await ledfx.stop()
    await entry.runtime_data.async_refresh()
    assert TOKEN not in caplog.text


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


@ends_a_websocket
async def test_trouble_with_reading_connects_anew(
    hass: HomeAssistant, ledfx: FakeLedFx, loaded: MockConfigEntry, wait_for: Wait
) -> None:
    ledfx.forbidden = "Not now."
    await loaded.runtime_data.async_refresh_virtual(SHELF)
    assert shelf(hass) == STATE_UNAVAILABLE
    ledfx.forbidden = None
    await wait_for(lambda: shelf(hass) == STATE_ON)


async def test_page_of_the_app(
    hass: HomeAssistant, entry: MockConfigEntry, set_up: SetUp
) -> None:
    hass.config_entries.async_update_entry(
        entry, data={**entry.data, CONF_APP: "local_ledfx"}
    )
    await set_up(entry)
    urls = {
        device.configuration_url
        for device in dr.async_entries_for_config_entry(
            dr.async_get(hass), entry.entry_id
        )
    }
    assert "homeassistant://app/local_ledfx" in urls
