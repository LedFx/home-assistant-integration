"""Tests of the entity that says whether there is a newer LedFx."""

from homeassistant.components.update import UpdateEntityFeature
from homeassistant.const import STATE_OFF, STATE_ON, STATE_UNKNOWN
from homeassistant.core import HomeAssistant, State
import pytest
from pytest_homeassistant.common import MockConfigEntry
from pytest_homeassistant.typing import WebSocketGenerator

from .conftest import SetUp, Wait
from .fake_ledfx import FakeLedFx

UPDATE = "update.ledfx_update"


def release(version: str) -> dict[str, object]:
    url = f"https://github.com/LedFx/LedFx/releases/tag/v{version}"
    return {"version": version, "age_days": 2, "url": url, "notes": "Faster."}


def shown(hass: HomeAssistant) -> State:
    state = hass.states.get(UPDATE)
    assert state is not None
    return state


@pytest.mark.usefixtures("loaded")
async def test_a_newer_ledfx(
    hass: HomeAssistant,
    ledfx: FakeLedFx,
    wait_for: Wait,
    hass_ws_client: WebSocketGenerator,
) -> None:
    # Nobody has allowed LedFx to look for one, so nobody knows.
    assert shown(hass).state == STATE_UNKNOWN
    assert shown(hass).attributes["installed_version"] == "3.0.0"
    ledfx.update |= {"status": "available", "latest": release("3.1.0")}
    await ledfx.tell("update")
    await wait_for(lambda: shown(hass).state == STATE_ON)
    assert shown(hass).attributes["latest_version"] == "3.1.0"
    assert shown(hass).attributes["release_url"].endswith("/v3.1.0")
    client = await hass_ws_client(hass)
    await client.send_json_auto_id(
        {"type": "update/release_notes", "entity_id": UPDATE}
    )
    # Home Assistant 2026.11 answers with the text alone.
    assert "Faster." in str((await client.receive_json())["result"])
    # The integration never makes LedFx look, nor install anything.
    assert ledfx.changes() == []
    assert shown(hass).attributes["supported_features"] == (
        UpdateEntityFeature.RELEASE_NOTES
    )


@pytest.mark.usefixtures("loaded")
@pytest.mark.parametrize(
    ("installed", "status", "latest", "state"),
    [
        ("3.1.0", "up_to_date", "3.1.0", STATE_OFF),
        # One that is newer than the newest release, as a candidate can be.
        ("3.1.0rc1", "up_to_date", "3.0.0", STATE_OFF),
        ("3.1.0rc1", "available", "3.1.0", STATE_ON),
        ("something", "available", "3.1.0", STATE_ON),
    ],
)
async def test_ledfx_says_what_is_newer(
    hass: HomeAssistant,
    ledfx: FakeLedFx,
    wait_for: Wait,
    installed: str,
    status: str,
    latest: str,
    state: str,
) -> None:
    ledfx.update |= {
        "current_version": installed,
        "status": status,
        "latest": release(latest),
    }
    await ledfx.tell("update")
    await wait_for(lambda: shown(hass).state == state)


async def test_the_app_has_an_update_entity_already(
    hass: HomeAssistant, ledfx: FakeLedFx, entry: MockConfigEntry, set_up: SetUp
) -> None:
    ledfx.update["installation"] = "home_assistant"
    await set_up(entry)
    assert hass.states.get(UPDATE) is None
