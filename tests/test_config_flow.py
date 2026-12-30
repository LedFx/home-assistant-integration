"""Tests of setting up a LedFx, by hand and from its app."""

from collections.abc import Iterator
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, patch

from aiohasupervisor import SupervisorError
from homeassistant.config_entries import (
    SOURCE_HASSIO,
    SOURCE_IGNORE,
    SOURCE_USER,
    ConfigFlowResult,
)
from homeassistant.const import CONF_HOST, CONF_PORT, CONF_TOKEN
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers.service_info.hassio import HassioServiceInfo
import pytest
from pytest_homeassistant.common import MockConfigEntry

from custom_components.ledfx.const import CONF_APP, CONF_CA_CERTIFICATE, DOMAIN

from .conftest import data_for, ends_a_websocket
from .fake_ledfx import LEDFX_ID, TOKEN, FakeLedFx

SLUG = "a1b2c3d4_ledfx"
MQTT = {"id": "int_hass", "type": "mqtt_hass", "active": True}
PLAIN_MQTT = {"id": "int_plain", "type": "mqtt", "active": True}


@pytest.fixture(autouse=True)
def setup_entry() -> Iterator[AsyncMock]:
    """Test the flow alone."""
    with patch("custom_components.ledfx.async_setup_entry", return_value=None) as setup:
        yield setup


def form_for(ledfx: FakeLedFx, **changes: Any) -> dict[str, Any]:
    return {
        CONF_HOST: "127.0.0.1",
        CONF_PORT: ledfx.servers[-1].port,
        "https": {"ssl": False, "verify_ssl": True},
        **changes,
    }


async def start(hass: HomeAssistant) -> ConfigFlowResult:
    return await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )


async def answer(
    hass: HomeAssistant, flow: ConfigFlowResult, user_input: dict[str, Any]
) -> ConfigFlowResult:
    result = await hass.config_entries.flow.async_configure(flow["flow_id"], user_input)
    await hass.async_block_till_done()
    return result


async def announce(hass: HomeAssistant, ledfx: FakeLedFx) -> ConfigFlowResult:
    """Send what the Supervisor passes on from the app."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": SOURCE_HASSIO},
        data=HassioServiceInfo(
            config={
                "host": "127.0.0.1",
                "port": ledfx.servers[-1].port,
                "addon": "LedFx",
            },
            name="LedFx",
            slug=SLUG,
            uuid="1234",
        ),
    )
    await hass.async_block_till_done()
    return result


# By hand


async def test_by_hand(hass: HomeAssistant, ledfx: FakeLedFx) -> None:
    flow = await start(hass)
    assert (flow["type"], flow["step_id"]) == (FlowResultType.FORM, "manual")
    result = await answer(hass, flow, form_for(ledfx))
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "127.0.0.1"
    assert result["data"] == data_for(ledfx)
    assert result["result"].unique_id == LEDFX_ID


async def test_address_from_the_browser(hass: HomeAssistant, ledfx: FakeLedFx) -> None:
    address = f"http://127.0.0.1:{ledfx.servers[0].port}/#/home"
    flow = await start(hass)
    result = await answer(hass, flow, form_for(ledfx, host=address, port=1))
    assert result["data"] == data_for(ledfx)


@pytest.mark.parametrize("host", ["http://[", "bad host/", ""])
async def test_what_is_no_address(
    hass: HomeAssistant, ledfx: FakeLedFx, host: str
) -> None:
    result = await answer(hass, await start(hass), form_for(ledfx, host=host))
    assert result["errors"] == {"base": "invalid_host"}
    # It can be mended in the same form.
    result = await answer(hass, result, form_for(ledfx))
    assert result["type"] is FlowResultType.CREATE_ENTRY


async def test_nobody_answers(hass: HomeAssistant, ledfx: FakeLedFx) -> None:
    form = form_for(ledfx)
    await ledfx.stop()
    result = await answer(hass, await start(hass), form)
    assert result["errors"] == {"base": "cannot_connect"}
    placeholders = result["description_placeholders"]
    assert placeholders is not None and placeholders["reason"]
    await ledfx.serve()
    result = await answer(hass, result, form_for(ledfx))
    assert result["type"] is FlowResultType.CREATE_ENTRY


@pytest.mark.parametrize(
    ("system", "error"),
    [
        ({"id": None, "version": "3.0.0"}, "safe_mode"),
        ({"version": "2.3.0"}, "too_old"),
        ({"something": "else"}, "cannot_connect"),
    ],
)
async def test_ledfx_that_can_not_be_used(
    hass: HomeAssistant, ledfx: FakeLedFx, system: dict[str, Any], error: str
) -> None:
    good, ledfx.system = ledfx.system, system
    result = await answer(hass, await start(hass), form_for(ledfx))
    assert result["errors"] == {"base": error}
    ledfx.system = good
    result = await answer(hass, result, form_for(ledfx))
    assert result["type"] is FlowResultType.CREATE_ENTRY


@pytest.mark.parametrize(
    ("info", "error"),
    [({"version": "2.2.1"}, "too_old"), ({"name": "other"}, "cannot_connect")],
)
async def test_ledfx_without_api_v2(
    hass: HomeAssistant, ledfx: FakeLedFx, info: dict[str, str], error: str
) -> None:
    ledfx.v1_info = info
    result = await answer(hass, await start(hass), form_for(ledfx))
    assert result["errors"] == {"base": error}
    if error == "too_old":
        assert result["description_placeholders"] == {
            "version": "2.2.1",
            "minimum": "3.0.0",
        }


async def test_name_that_ledfx_does_not_know(
    hass: HomeAssistant, ledfx: FakeLedFx
) -> None:
    ledfx.forbidden = "Host not allowed: example.org."
    result = await answer(hass, await start(hass), form_for(ledfx))
    assert result["errors"] == {"base": "refused"}
    assert result["description_placeholders"] == {"reason": ledfx.forbidden}


async def test_token_when_asked(hass: HomeAssistant, ledfx: FakeLedFx) -> None:
    ledfx.token = TOKEN
    result = await answer(hass, await start(hass), form_for(ledfx))
    assert (result["type"], result["step_id"]) == (FlowResultType.FORM, "token")
    result = await answer(hass, result, {CONF_TOKEN: "wrong"})
    assert result["errors"] == {"base": "invalid_auth"}
    ledfx.system["id"] = None
    result = await answer(hass, result, {CONF_TOKEN: TOKEN})
    assert result["errors"] == {"base": "safe_mode"}
    ledfx.system["id"] = LEDFX_ID
    result = await answer(hass, result, {CONF_TOKEN: f" {TOKEN}\n"})  # as pasted
    assert result["data"] == data_for(ledfx, token=TOKEN)


async def test_https_with_an_own_authority(
    hass: HomeAssistant, ledfx: FakeLedFx
) -> None:
    await ledfx.stop()
    await ledfx.serve(ssl=True)
    authority = ledfx.authority.cert_pem.bytes().decode()

    def https(**changes: Any) -> dict[str, Any]:
        return form_for(ledfx, https={"ssl": True, "verify_ssl": True, **changes})

    # The server complains of a client that doesn't trust it.
    hass.loop.set_exception_handler(None)

    result = await answer(hass, await start(hass), https())
    assert result["errors"] == {"base": "certificate_not_trusted"}
    result = await answer(hass, result, https(ca_certificate="nonsense"))
    assert result["errors"] == {"base": "invalid_certificate"}
    result = await answer(hass, result, https(ca_certificate=authority))
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == data_for(
        ledfx, ssl=True, **{CONF_CA_CERTIFICATE: authority}
    )


async def test_https_with_any_certificate(
    hass: HomeAssistant, ledfx: FakeLedFx
) -> None:
    await ledfx.stop()
    await ledfx.serve(ssl=True)
    form = form_for(ledfx, https={"ssl": True, "verify_ssl": False})
    result = await answer(hass, await start(hass), form)
    assert result["type"] is FlowResultType.CREATE_ENTRY


async def test_https_at_a_port_without_it(
    hass: HomeAssistant, ledfx: FakeLedFx
) -> None:
    form = form_for(ledfx, https={"ssl": True, "verify_ssl": True})
    result = await answer(hass, await start(hass), form)
    assert result["errors"] == {"base": "cannot_connect"}
    placeholders = result["description_placeholders"]
    assert placeholders is not None
    # What is in the brackets are OpenSSL's words, which differ between its versions.
    assert placeholders["reason"].startswith("HTTPS doesn't work at this port (")


# From the app


async def test_app(hass: HomeAssistant, ledfx: FakeLedFx) -> None:
    ledfx.integrations = [PLAIN_MQTT]
    flow = await announce(hass, ledfx)
    assert (flow["type"], flow["step_id"]) == (FlowResultType.FORM, "app_confirm")
    result = await answer(hass, flow, {})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "LedFx"
    assert result["data"] == data_for(ledfx, app=SLUG)
    assert ledfx.integrations == [PLAIN_MQTT]


async def test_app_replaces_mqtt(hass: HomeAssistant, ledfx: FakeLedFx) -> None:
    ledfx.integrations = [MQTT, PLAIN_MQTT]
    flow = await announce(hass, ledfx)
    assert flow["step_id"] == "app_replaces_mqtt"
    # Nothing goes before somebody agreed.
    assert ledfx.changes() == []
    result = await answer(hass, flow, {})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert ledfx.integrations == [PLAIN_MQTT]


async def test_app_whose_mqtt_can_not_be_deleted(
    hass: HomeAssistant, ledfx: FakeLedFx
) -> None:
    ledfx.integrations = [MQTT]
    flow = await announce(hass, ledfx)
    ledfx.problem = (409, {"detail": "LedFx is in safe mode."})
    result = await answer(hass, flow, {})
    assert result["type"] is FlowResultType.CREATE_ENTRY


async def test_app_with_another_port(
    hass: HomeAssistant, ledfx: FakeLedFx, entry: MockConfigEntry
) -> None:
    hass.config_entries.async_update_entry(entry, data=data_for(ledfx, app=SLUG))
    await ledfx.stop()
    await ledfx.serve()
    result = await announce(hass, ledfx)
    assert result["reason"] == "already_configured"
    assert entry.data == data_for(ledfx, app=SLUG)


@ends_a_websocket
async def test_app_of_a_ledfx_that_was_set_up_by_hand(
    hass: HomeAssistant, ledfx: FakeLedFx, entry: MockConfigEntry, supervisor: AsyncMock
) -> None:
    # Such as a proxy, with a token that somebody entered.
    by_hand = data_for(ledfx, token=TOKEN)
    hass.config_entries.async_update_entry(entry, data=by_hand)
    await ledfx.serve()
    result = await announce(hass, ledfx)
    assert result["reason"] == "already_configured"
    assert entry.data == {**by_hand, CONF_APP: SLUG}
    # So the app isn't offered again.
    assert (await start(hass))["step_id"] == "manual"


async def test_app_that_somebody_ignores(hass: HomeAssistant, ledfx: FakeLedFx) -> None:
    MockConfigEntry(
        domain=DOMAIN, unique_id=LEDFX_ID, version=2, source=SOURCE_IGNORE
    ).add_to_hass(hass)
    result = await announce(hass, ledfx)
    assert result["reason"] == "already_configured"


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        ({"system": {"id": None, "version": "3.0.0"}}, "safe_mode"),
        ({"broken": True}, "cannot_connect"),
        ({"broken_list": "integrations"}, "cannot_connect"),
    ],
)
async def test_app_that_can_not_be_used(
    hass: HomeAssistant, ledfx: FakeLedFx, change: dict[str, Any], reason: str
) -> None:
    for name, value in change.items():
        setattr(ledfx, name, value)
    result = await announce(hass, ledfx)
    assert (result["type"], result["reason"]) == (FlowResultType.ABORT, reason)


@pytest.fixture
def supervisor(hass: HomeAssistant, ledfx: FakeLedFx) -> Iterator[AsyncMock]:
    """A Supervisor that keeps the message of the app."""
    hass.config.components.add("hassio")
    message = SimpleNamespace(
        service=DOMAIN,
        addon=SLUG,
        config={"host": "127.0.0.1", "port": ledfx.servers[0].port},
    )
    with patch("custom_components.ledfx.config_flow.get_supervisor_client") as client:
        messages = client.return_value.discovery.list = AsyncMock(
            return_value=[SimpleNamespace(service="mqtt", addon="mosquitto"), message]
        )
        yield messages


async def test_app_that_announced_itself_before_the_installation(
    hass: HomeAssistant, ledfx: FakeLedFx, supervisor: AsyncMock
) -> None:
    flow = await start(hass)
    assert flow["type"] is FlowResultType.MENU
    result = await answer(hass, flow, {"next_step_id": "app"})
    assert result["step_id"] == "app_confirm"
    result = await answer(hass, result, {})
    assert result["data"][CONF_APP] == SLUG

    # Once it is set up, there is nothing to choose.
    assert (await start(hass))["step_id"] == "manual"


async def test_app_chosen_while_home_assistant_offers_it(
    hass: HomeAssistant, ledfx: FakeLedFx, supervisor: AsyncMock
) -> None:
    await announce(hass, ledfx)
    flow = await answer(hass, await start(hass), {"next_step_id": "app"})
    assert flow["step_id"] == "app_confirm"
    result = await answer(hass, flow, {})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    # The offer goes, as there is nothing left to set up.
    assert hass.config_entries.flow.async_progress() == []


async def test_by_hand_while_home_assistant_offers_the_app(
    hass: HomeAssistant, ledfx: FakeLedFx
) -> None:
    await announce(hass, ledfx)
    result = await answer(hass, await start(hass), form_for(ledfx))
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert hass.config_entries.flow.async_progress() == []


async def test_supervisor_that_does_not_answer(
    hass: HomeAssistant, ledfx: FakeLedFx, supervisor: AsyncMock
) -> None:
    supervisor.side_effect = SupervisorError
    assert (await start(hass))["step_id"] == "manual"


# A LedFx that has an entry


@ends_a_websocket
async def test_known_at_another_address(
    hass: HomeAssistant, ledfx: FakeLedFx, entry: MockConfigEntry
) -> None:
    before = dict(entry.data)
    await ledfx.serve()
    result = await answer(hass, await start(hass), form_for(ledfx))
    assert result["reason"] == "already_configured"
    assert entry.data == before


async def test_known_that_moved(
    hass: HomeAssistant, ledfx: FakeLedFx, entry: MockConfigEntry
) -> None:
    await ledfx.stop()
    await ledfx.serve()
    result = await answer(hass, await start(hass), form_for(ledfx))
    assert result["reason"] == "already_configured"
    assert entry.data == data_for(ledfx)


async def test_another_ledfx_has_its_old_address(
    hass: HomeAssistant, ledfx: FakeLedFx, entry: MockConfigEntry
) -> None:
    moved = FakeLedFx(ledfx._api)
    await moved.serve()
    ledfx.system["id"] = "another"
    result = await answer(hass, await start(hass), form_for(moved))
    assert result["reason"] == "already_configured"
    assert entry.data == data_for(moved)
    await moved.stop()


@ends_a_websocket
@pytest.mark.parametrize("from_app", [True, False])
async def test_two_with_one_id(
    hass: HomeAssistant, ledfx: FakeLedFx, entry: MockConfigEntry, from_app: bool
) -> None:
    before = dict(entry.data)
    copy = FakeLedFx(ledfx._api)
    await copy.serve()
    if from_app:
        result = await announce(hass, copy)
    else:
        result = await answer(hass, await start(hass), form_for(copy))
    assert result["reason"] == "same_id"
    assert entry.data == before
    await copy.stop()


# Changing an entry


async def test_reconfigure(
    hass: HomeAssistant, ledfx: FakeLedFx, entry: MockConfigEntry
) -> None:
    await ledfx.serve()
    flow = await entry.start_reconfigure_flow(hass)
    assert flow["step_id"] == "reconfigure"
    result = await answer(hass, flow, form_for(ledfx))
    assert result["reason"] == "reconfigure_successful"
    assert entry.data == data_for(ledfx)


async def test_reconfigure_keeps_the_token_only_for_its_address(
    hass: HomeAssistant, ledfx: FakeLedFx, entry: MockConfigEntry
) -> None:
    ledfx.token = TOKEN
    hass.config_entries.async_update_entry(entry, data=data_for(ledfx, token=TOKEN))
    same = form_for(ledfx)
    result = await answer(hass, await entry.start_reconfigure_flow(hass), same)
    assert result["reason"] == "reconfigure_successful"
    assert entry.data[CONF_TOKEN] == TOKEN

    await ledfx.serve()
    result = await answer(
        hass, await entry.start_reconfigure_flow(hass), form_for(ledfx)
    )
    assert result["step_id"] == "token"


async def test_reconfigure_to_another_ledfx(
    hass: HomeAssistant, ledfx: FakeLedFx, entry: MockConfigEntry
) -> None:
    before = dict(entry.data)
    ledfx.system["id"] = "another"
    # At the old address, the repair asks whether to use it.
    result = await answer(
        hass, await entry.start_reconfigure_flow(hass), form_for(ledfx)
    )
    assert result["reason"] == "replaced"
    await ledfx.serve()
    result = await answer(
        hass, await entry.start_reconfigure_flow(hass), form_for(ledfx)
    )
    assert result["reason"] == "another_ledfx"
    assert entry.data == before


async def test_by_hand_where_another_ledfx_was(
    hass: HomeAssistant, ledfx: FakeLedFx, entry: MockConfigEntry
) -> None:
    ledfx.system["id"] = "another"
    result = await answer(hass, await start(hass), form_for(ledfx))
    assert result["reason"] == "replaced"
    assert hass.config_entries.async_entries(DOMAIN) == [entry]


async def test_app_that_was_installed_anew_with_another_port(
    hass: HomeAssistant, ledfx: FakeLedFx, entry: MockConfigEntry
) -> None:
    hass.config_entries.async_update_entry(entry, data=data_for(ledfx, app=SLUG))
    await ledfx.stop()
    await ledfx.serve()
    ledfx.system["id"] = "another"
    result = await announce(hass, ledfx)
    assert result["reason"] == "replaced"
    assert entry.data == data_for(ledfx, app=SLUG)
    assert entry.unique_id == LEDFX_ID


async def test_reauth(
    hass: HomeAssistant, ledfx: FakeLedFx, entry: MockConfigEntry
) -> None:
    ledfx.token = "new"
    flow = await entry.start_reauth_flow(hass)
    assert flow["step_id"] == "token"
    result = await answer(hass, flow, {CONF_TOKEN: "new"})
    assert result["reason"] == "reauth_successful"
    assert entry.data == data_for(ledfx, token="new")
