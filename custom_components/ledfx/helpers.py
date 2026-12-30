"""What several parts of the integration need."""

from collections.abc import AsyncIterator, Iterable, Mapping
from contextlib import asynccontextmanager
from functools import partial
from http import HTTPStatus
from ssl import SSLContext, create_default_context
from typing import Any

from homeassistant.config_entries import SOURCE_IGNORE, ConfigEntry
from homeassistant.const import (
    CONF_HOST,
    CONF_PORT,
    CONF_SSL,
    CONF_TOKEN,
    CONF_VERIFY_SSL,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from yarl import URL

from .api import LedFxClient, LedFxError, LedFxRefusedError
from .const import CONF_CA_CERTIFICATE, DOMAIN


async def async_create_client(
    hass: HomeAssistant, data: Mapping[str, Any]
) -> LedFxClient:
    """Create the client for the data of a config entry.

    Raise ssl.SSLError or ValueError for a certificate that can't be read.
    """
    ssl: SSLContext | bool = data[CONF_VERIFY_SSL]
    if ssl and (certificate := data.get(CONF_CA_CERTIFICATE)):
        ssl = await hass.async_add_executor_job(
            partial(create_default_context, cadata=certificate)
        )
    return LedFxClient(
        async_get_clientsession(hass),
        URL.build(
            scheme="https" if data[CONF_SSL] else "http",
            host=data[CONF_HOST],
            port=data[CONF_PORT],
        ),
        token=data.get(CONF_TOKEN),
        ssl=ssl,
    )


@asynccontextmanager
async def errors_for_people() -> AsyncIterator[None]:
    """Turn what goes wrong with a command into what Home Assistant shows."""
    try:
        yield
    except LedFxRefusedError as error:
        wrong_value = error.status == HTTPStatus.UNPROCESSABLE_ENTITY
        kind = ServiceValidationError if wrong_value else HomeAssistantError
        raise kind(
            translation_domain=DOMAIN,
            translation_key="refused",
            translation_placeholders={"reason": str(error)},
        ) from error
    except LedFxError as error:
        raise HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key="cannot_connect",
            translation_placeholders={"reason": str(error)},
        ) from error


def unique_names(things: Iterable[tuple[str, str]]) -> dict[str, str]:
    """Return a name for each id, numbering those that several ids have."""
    names: dict[str, str] = {}
    taken: set[str] = set()
    for thing_id, name in things:
        unique, number = name, 1
        while unique in taken:
            number += 1
            unique = f"{name} ({number})"
        taken.add(unique)
        names[thing_id] = unique
    return names


def id_of_name(names: Mapping[str, str], name: str) -> str | None:
    """Return the id that has a name."""
    return next((thing_id for thing_id, known in names.items() if known == name), None)


@callback
def entry_of(hass: HomeAssistant, ledfx_id: str) -> ConfigEntry | None:
    """Return the entry of a LedFx. One that somebody ignored has none."""
    entry = hass.config_entries.async_entry_for_domain_unique_id(DOMAIN, ledfx_id)
    return None if entry is None or entry.source == SOURCE_IGNORE else entry
