"""Diagnostics of the LedFx integration, for a report about a problem."""

from dataclasses import asdict
from typing import Any, Final

from homeassistant.components.diagnostics import REDACTED, async_redact_data
from homeassistant.const import CONF_HOST, CONF_TOKEN
from homeassistant.core import HomeAssistant

from .const import CONF_CA_CERTIFICATE
from .coordinator import LedFxConfigEntry

_PRIVATE: Final = {
    CONF_CA_CERTIFICATE,
    CONF_HOST,
    CONF_TOKEN,
    "hosts",
    "mac_addresses",
    "reason",  # why a device can't be reached, with its address
    "text",  # what a matrix shows, such as a message
    "track",  # the song that somebody hears
    "url",
}


def _without_urls(value: Any) -> Any:
    """Leave out each text with a URL, such as the picture of an effect.

    It can have an address in it, and even a password.
    """
    if isinstance(value, dict):
        return {key: _without_urls(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_without_urls(item) for item in value]
    if isinstance(value, str) and "://" in value:
        return REDACTED
    return value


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
        "ledfx": _without_urls(async_redact_data(asdict(coordinator.data), _PRIVATE)),
    }
