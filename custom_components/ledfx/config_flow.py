"""Setting up a LedFx in Home Assistant."""

from collections.abc import Mapping
from ssl import SSLError
from typing import TYPE_CHECKING, Any, Final, override

from aiohasupervisor import SupervisorError
from homeassistant.components.hassio import get_supervisor_client
from homeassistant.config_entries import (
    SOURCE_IGNORE,
    SOURCE_REAUTH,
    SOURCE_RECONFIGURE,
    SOURCE_USER,
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
)
from homeassistant.const import (
    CONF_HOST,
    CONF_PORT,
    CONF_SSL,
    CONF_TOKEN,
    CONF_VERIFY_SSL,
)
from homeassistant.data_entry_flow import AbortFlow, section
from homeassistant.helpers.hassio import is_hassio
from homeassistant.helpers.selector import (
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)
from homeassistant.helpers.service_info.hassio import HassioServiceInfo
import probatio
from yarl import URL

from .api import (
    LedFxAuthError,
    LedFxCertificateError,
    LedFxClient,
    LedFxError,
    LedFxRefusedError,
    LedFxTooOldError,
)
from .const import (
    CONF_APP,
    CONF_CA_CERTIFICATE,
    DEFAULT_PORT,
    DOMAIN,
    LOGGER,
    MINIMUM_LEDFX,
)
from .helpers import async_create_client

_HTTPS: Final = "https"  # the section of the form

_ADDRESS_SCHEMA: Final = probatio.Schema(
    {
        probatio.Required(CONF_HOST): str,
        probatio.Required(CONF_PORT, default=DEFAULT_PORT): probatio.All(
            probatio.Coerce(int), probatio.Range(min=1, max=65535)
        ),
        probatio.Required(_HTTPS): section(
            probatio.Schema(
                {
                    probatio.Required(CONF_SSL, default=False): bool,
                    probatio.Required(CONF_VERIFY_SSL, default=True): bool,
                    probatio.Optional(CONF_CA_CERTIFICATE): TextSelector(
                        TextSelectorConfig(multiline=True)
                    ),
                }
            ),
            {"collapsed": True},
        ),
    }
)
_TOKEN_SCHEMA: Final = probatio.Schema(
    {
        probatio.Required(probatio.Secret(CONF_TOKEN)): TextSelector(
            TextSelectorConfig(type=TextSelectorType.PASSWORD)
        )
    }
)


class _UnusableError(Exception):
    """A LedFx that can't be set up, or not now."""

    def __init__(self, key: str, **placeholders: str) -> None:
        """Keep the key of the text, and what goes into it."""
        super().__init__(key)
        self.key = key
        self.placeholders = placeholders


def _data_of_form(user_input: Mapping[str, Any]) -> dict[str, Any]:
    """Return the data of an entry for what somebody typed."""
    host: str = user_input[CONF_HOST].strip()
    port: int = user_input[CONF_PORT]
    https: Mapping[str, Any] = user_input[_HTTPS]
    ssl: bool = https[CONF_SSL]
    if "://" in host:  # copied from the browser
        try:
            url = URL(host)
        except ValueError:
            url = URL()
        host, ssl = url.host or "", url.scheme == "https"
        port = url.explicit_port or port
    return {
        CONF_HOST: host.strip("[]"),
        CONF_PORT: port,
        CONF_SSL: ssl,
        CONF_VERIFY_SSL: https[CONF_VERIFY_SSL],
        CONF_CA_CERTIFICATE: https.get(CONF_CA_CERTIFICATE),
        CONF_TOKEN: None,
        CONF_APP: None,
    }


def _data_of_app(config: Mapping[str, Any], slug: str) -> dict[str, Any]:
    """Return the data of an entry for what the app of LedFx announced."""
    return {
        CONF_HOST: str(config[CONF_HOST]),
        CONF_PORT: int(config[CONF_PORT]),
        # The app is on the computer of Home Assistant.
        CONF_SSL: False,
        CONF_VERIFY_SSL: True,
        CONF_CA_CERTIFICATE: None,
        CONF_TOKEN: None,
        CONF_APP: slug,
    }


def _address(data: Mapping[str, Any]) -> tuple[str, int, bool]:
    return data[CONF_HOST], data[CONF_PORT], data[CONF_SSL]


async def _is_same_running(old: LedFxClient, new: LedFxClient) -> bool:
    """Whether two addresses lead to one running LedFx.

    The id can't tell: a copy of LedFx's settings has it too. So open a connection
    at one address, and look for it at the other.
    """
    async with old.changes({"system"}) as changes:
        return changes.client_id in {client["id"] for client in await new.clients()}


class LedFxConfigFlow(ConfigFlow, domain=DOMAIN):
    """Sets up a LedFx, by hand or from its app."""

    # Entries of other integrations for LedFx have version 1.
    VERSION = 2

    def __init__(self) -> None:
        """Start without a LedFx."""
        self._data: dict[str, Any] = {}

    @override
    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Offer the app of LedFx if there is one, or else ask for the address.

        Home Assistant forgets what an app announced before this was installed. So
        look whether the app did.
        """
        if data := await self._find_app():
            self._data = data
            return self.async_show_menu(step_id="user", menu_options=["app", "manual"])
        return await self.async_step_manual()

    async def _find_app(self) -> dict[str, Any] | None:
        """Return the data for an app of LedFx that isn't set up yet."""
        if not is_hassio(self.hass):
            return None
        try:
            messages = await get_supervisor_client(self.hass).discovery.list()
        except SupervisorError as error:
            LOGGER.debug("Could not ask for the app of LedFx: %s", error)
            return None
        known = {entry.data.get(CONF_APP) for entry in self._async_current_entries()}
        for message in messages:
            if message.service == DOMAIN and message.addon not in known:
                return _data_of_app(message.config, message.addon)
        return None

    @override
    async def async_step_hassio(
        self, discovery_info: HassioServiceInfo
    ) -> ConfigFlowResult:
        """Take what the app of LedFx announces, also when it has another port."""
        self._data = _data_of_app(discovery_info.config, discovery_info.slug)
        return await self.async_step_app()

    async def async_step_app(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Look at the LedFx of the app."""
        try:
            await self._identify()
            client = await async_create_client(self.hass, self._data)
            has_mqtt = bool(await client.mqtt_ids())
        except _UnusableError as error:
            return self.async_abort(
                reason=error.key, description_placeholders=error.placeholders
            )
        except LedFxError as error:
            return self.async_abort(
                reason="cannot_connect",
                description_placeholders={"reason": str(error)},
            )
        await self._abort_if_known()
        if has_mqtt:
            return await self.async_step_app_replaces_mqtt()
        return await self.async_step_app_confirm()

    async def async_step_app_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask before the app of LedFx is set up."""
        if user_input is not None:
            return self.async_create_entry(title="LedFx", data=self._data)
        self._set_confirm_only()
        return self.async_show_form(step_id="app_confirm")

    async def async_step_app_replaces_mqtt(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Say that the lights through MQTT go, and then delete them."""
        if user_input is not None:
            client = await async_create_client(self.hass, self._data)
            try:
                await client.delete_mqtt()
            except LedFxError as error:
                # The repair that comes with the entry offers it again.
                LOGGER.warning("Could not delete the MQTT of LedFx: %s", error)
            return self.async_create_entry(title="LedFx", data=self._data)
        self._set_confirm_only()
        return self.async_show_form(step_id="app_replaces_mqtt")

    async def async_step_manual(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for the address."""
        return await self._ask_for_address("manual", user_input)

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for another address."""
        return await self._ask_for_address("reconfigure", user_input)

    async def _ask_for_address(
        self, step_id: str, user_input: dict[str, Any] | None
    ) -> ConfigFlowResult:
        old = (
            self._get_reconfigure_entry().data
            if self.source == SOURCE_RECONFIGURE
            else None
        )
        suggested = user_input
        problem: _UnusableError | None = None
        if user_input is not None:
            self._data = _data_of_form(user_input)
            if old and _address(old) == _address(self._data):
                # A token goes only where it was meant for.
                self._data |= {key: old.get(key) for key in (CONF_TOKEN, CONF_APP)}
            try:
                await self._identify()
            except LedFxAuthError:
                return await self.async_step_token()
            except _UnusableError as error:
                problem = error
            else:
                return await self._finish()
        elif old:
            suggested = {**old, _HTTPS: dict(old)}
        return self.async_show_form(
            step_id=step_id,
            data_schema=self.add_suggested_values_to_schema(_ADDRESS_SCHEMA, suggested),
            errors={"base": problem.key} if problem else {},
            description_placeholders=problem.placeholders if problem else None,
        )

    async def async_step_reauth(
        self, entry_data: Mapping[str, Any]
    ) -> ConfigFlowResult:
        """Ask for a new token, as the old one is refused."""
        self._data = dict(entry_data)
        return await self.async_step_token()

    async def async_step_token(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for the access token of what protects this LedFx."""
        errors: dict[str, str] = {}
        placeholders: dict[str, str] = {}
        if user_input is not None:
            self._data[CONF_TOKEN] = user_input[CONF_TOKEN].strip()
            try:
                await self._identify()
            except LedFxAuthError:
                errors["base"] = "invalid_auth"
            except _UnusableError as error:
                errors["base"] = error.key
                placeholders = error.placeholders
            else:
                return await self._finish()
        return self.async_show_form(
            step_id="token",
            data_schema=_TOKEN_SCHEMA,
            errors=errors,
            description_placeholders={"host": self._data[CONF_HOST], **placeholders},
        )

    async def _identify(self) -> None:
        """Find out which LedFx is at the address."""
        try:
            client = await async_create_client(self.hass, self._data)
        except SSLError as error:
            raise _UnusableError("invalid_certificate") from error
        except ValueError as error:
            raise _UnusableError("invalid_host") from error
        try:
            system = await client.system()
        except LedFxAuthError:
            raise
        except LedFxTooOldError as error:
            raise _UnusableError(
                "too_old", version=error.version, minimum=MINIMUM_LEDFX
            ) from error
        except LedFxRefusedError as error:
            raise _UnusableError("refused", reason=str(error)) from error
        except LedFxCertificateError as error:
            raise _UnusableError("certificate_not_trusted") from error
        except LedFxError as error:
            raise _UnusableError("cannot_connect", reason=str(error)) from error
        if system["id"] is None:
            raise _UnusableError("safe_mode")
        # Somebody who sets it up needn't take the offer that Home Assistant shows.
        await self.async_set_unique_id(
            system["id"], raise_on_progress=self.source != SOURCE_USER
        )

    async def _finish(self) -> ConfigFlowResult:
        """Store what works, in a new entry or in the one that asked."""
        if self.source in (SOURCE_REAUTH, SOURCE_RECONFIGURE):
            if self.source == SOURCE_RECONFIGURE:
                await self._abort_if_it_replaced(self._get_reconfigure_entry())
            self._abort_if_unique_id_mismatch(reason="another_ledfx")
            entry = (
                self._get_reauth_entry()
                if self.source == SOURCE_REAUTH
                else self._get_reconfigure_entry()
            )
            return self.async_update_reload_and_abort(entry, data=self._data)
        await self._abort_if_known()
        return self.async_create_entry(title=self._data[CONF_HOST], data=self._data)

    async def _abort_if_known(self) -> None:
        """Abort for a LedFx that has an entry, which follows it if it moved."""
        if TYPE_CHECKING:
            assert self.unique_id is not None  # from _identify
        entry = self.hass.config_entries.async_entry_for_domain_unique_id(
            DOMAIN, self.unique_id
        )
        if entry is None or entry.source == SOURCE_IGNORE:
            self._abort_if_unique_id_configured()
            for other in self._async_current_entries(include_ignore=False):
                await self._abort_if_it_replaced(other)
            return
        updates: dict[str, Any] | None = None
        if _address(entry.data) == _address(self._data) or not (
            await self._still_answers(entry)
        ):
            updates = self._data
        elif app := self._data[CONF_APP]:
            # The way that somebody chose stays, but the app isn't offered again.
            updates = {CONF_APP: app}
        self._abort_if_unique_id_configured(updates=updates)

    async def _abort_if_it_replaced(self, entry: ConfigEntry) -> None:
        """Abort for a LedFx that took the place of an entry's.

        That is so at the same address, and for the same app. The entry then asks in a
        repair whether to use it.
        """
        if entry.unique_id in (None, self.unique_id) or entry.disabled_by:
            return
        if _address(entry.data) != _address(self._data):
            app = self._data[CONF_APP]
            if app is None or entry.data.get(CONF_APP) != app:
                return
            if not await self._still_answers(entry):  # the app has another port too
                self.hass.config_entries.async_update_entry(entry, data=self._data)
        self.hass.config_entries.async_schedule_reload(entry.entry_id)
        raise AbortFlow("replaced", {"name": entry.title})

    async def _still_answers(self, entry: ConfigEntry) -> bool:
        """Whether an entry's LedFx is still at its address.

        Abort if that is another one with the same id.
        """
        try:
            old = await async_create_client(self.hass, entry.data)
            if (await old.system())["id"] != self.unique_id:
                return False
            new = await async_create_client(self.hass, self._data)
            is_same = await _is_same_running(old, new)
        except LedFxError, SSLError, ValueError:
            return False
        if not is_same:
            raise AbortFlow(
                "same_id",
                {"known": entry.data[CONF_HOST], "new": self._data[CONF_HOST]},
            )
        return True
