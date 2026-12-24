"""Diagnostics of the LedFx integration, for a report about a problem."""

from dataclasses import asdict
from typing import Any, Final

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.const import CONF_HOST, CONF_TOKEN
from homeassistant.core import HomeAssistant

from .const import CONF_CA_CERTIFICATE
from .coordinator import LedFxConfigEntry

_PRIVATE: Final = {CONF_CA_CERTIFICATE, CONF_HOST, CONF_TOKEN, "hosts", "url"}


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: LedFxConfigEntry
) -> dict[str, Any]:
    """Return what the integration knows, without access data and addresses."""
    coordinator = entry.runtime_data
    return {
        "entry": async_redact_data(dict(entry.data), _PRIVATE),
        "connected": coordinator.last_update_success,
        "last_problem": type(coordinator.last_exception).__name__
        if coordinator.last_exception
        else None,
        "ledfx": async_redact_data(asdict(coordinator.data), _PRIVATE),
    }
