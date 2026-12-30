"""Repairs of the LedFx integration."""

from ssl import SSLError
from typing import TYPE_CHECKING

from homeassistant.components.repairs import RepairsFlow, RepairsFlowResult
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import (
    device_registry as dr,
    entity_registry as er,
    issue_registry as ir,
)

from .api import LedFxError
from .const import DOMAIN
from .coordinator import LedFxConfigEntry, new_ledfx_issue_id
from .helpers import async_create_client, entry_of


class LightsTwiceFlow(RepairsFlow):
    """Lets people choose between this integration and LedFx's MQTT."""

    def __init__(self, entry: LedFxConfigEntry) -> None:
        """Keep the entry of the LedFx."""
        self._entry = entry

    async def async_step_init(
        self, user_input: dict[str, str] | None = None
    ) -> RepairsFlowResult:
        """Ask what to keep."""
        return self.async_show_menu(
            step_id="init",
            menu_options=["delete_mqtt", "keep_both"],
            description_placeholders={"name": self._entry.title},
        )

    async def async_step_delete_mqtt(
        self, user_input: dict[str, str] | None = None
    ) -> RepairsFlowResult:
        """Delete LedFx's connection to Home Assistant through MQTT."""
        if self._entry.state is not ConfigEntryState.LOADED:
            return self.async_abort(reason="cannot_connect")
        coordinator = self._entry.runtime_data
        try:
            await coordinator.client.delete_mqtt()
        except LedFxError:
            return self.async_abort(reason="cannot_connect")
        await coordinator.async_refresh_resource("integration")
        return self.async_create_entry(data={})

    async def async_step_keep_both(
        self, user_input: dict[str, str] | None = None
    ) -> RepairsFlowResult:
        """Don't ask again."""
        ir.async_ignore_issue(self.hass, DOMAIN, self.issue_id, True)
        return self.async_abort(reason="kept_both")


class NewLedFxFlow(RepairsFlow):
    """Lets an entry go on with the LedFx that took the place of its own."""

    def __init__(self, entry: LedFxConfigEntry) -> None:
        """Keep the entry."""
        self._entry = entry

    async def async_step_init(
        self, user_input: dict[str, str] | None = None
    ) -> RepairsFlowResult:
        """Start with the question."""
        return await self.async_step_confirm()

    async def async_step_confirm(
        self, user_input: dict[str, str] | None = None
    ) -> RepairsFlowResult:
        """Ask, and then use the LedFx that answers now."""
        if user_input is None:
            return self.async_show_form(
                step_id="confirm",
                description_placeholders={"name": self._entry.title},
            )
        try:
            client = await async_create_client(self.hass, self._entry.data)
            ledfx_id = (await client.system())["id"]
        except LedFxError, SSLError, ValueError:
            ledfx_id = None
        if ledfx_id is None:  # or in safe mode
            return self.async_abort(reason="cannot_connect")
        if entry_of(self.hass, ledfx_id) not in (None, self._entry):
            return self.async_abort(reason="already_configured")
        if ledfx_id != self._entry.unique_id:
            entries = self.hass.config_entries
            if ignored := entries.async_entry_for_domain_unique_id(DOMAIN, ledfx_id):
                await entries.async_remove(ignored.entry_id)
            _use(self.hass, self._entry, ledfx_id)
        self.hass.config_entries.async_schedule_reload(self._entry.entry_id)
        return self.async_create_entry(data={})


@callback
def _use(hass: HomeAssistant, entry: LedFxConfigEntry, ledfx_id: str) -> None:
    """Give an entry, its devices and its entities the id of another LedFx.

    So what both LedFx have keeps its entity IDs, names and rooms. The setup then
    removes the lights and scenes that the new one doesn't have.
    """
    old = f"{entry.unique_id}"
    entities = er.async_get(hass)
    for entity in er.async_entries_for_config_entry(entities, entry.entry_id):
        entities.async_update_entity(
            entity.entity_id,
            new_unique_id=f"{ledfx_id}{entity.unique_id.removeprefix(old)}",
        )
    devices = dr.async_get(hass)
    for device in dr.async_entries_for_config_entry(devices, entry.entry_id):
        devices.async_update_device(
            device.id,
            new_identifiers={
                (domain, f"{ledfx_id}{identifier.removeprefix(old)}")
                if domain == DOMAIN
                else (domain, identifier)
                for domain, identifier in device.identifiers
            },
        )
    hass.config_entries.async_update_entry(entry, unique_id=ledfx_id)
    # Home Assistant may offer it as a new one.
    flows = hass.config_entries.flow
    for flow in flows.async_progress_by_handler(DOMAIN):
        if flow["context"].get("unique_id") == ledfx_id:
            flows.async_abort(flow["flow_id"])


async def async_create_fix_flow(
    hass: HomeAssistant,
    issue_id: str,
    data: dict[str, str | int | float | None] | None,
) -> RepairsFlow:
    """Create the flow for an issue, which is about one entry."""
    if TYPE_CHECKING:
        assert data is not None
    entry = hass.config_entries.async_get_known_entry(str(data["entry_id"]))
    if issue_id == new_ledfx_issue_id(entry):
        return NewLedFxFlow(entry)
    return LightsTwiceFlow(entry)
