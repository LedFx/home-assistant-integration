"""Repairs of the LedFx integration."""

from typing import TYPE_CHECKING

from homeassistant.components.repairs import RepairsFlow, RepairsFlowResult
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.helpers import issue_registry as ir

from .api import LedFxError
from .const import DOMAIN
from .coordinator import LedFxConfigEntry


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


async def async_create_fix_flow(
    hass: HomeAssistant,
    issue_id: str,
    data: dict[str, str | int | float | None] | None,
) -> RepairsFlow:
    """Create the flow for the only issue there is, about one entry."""
    if TYPE_CHECKING:
        assert data is not None
    return LightsTwiceFlow(
        hass.config_entries.async_get_known_entry(str(data["entry_id"]))
    )
