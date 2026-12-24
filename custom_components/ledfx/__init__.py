"""LedFx makes LED lights follow music. This shows it in Home Assistant."""

from ssl import SSLError
from typing import Final

from homeassistant.components.scene import DOMAIN as SCENE_DOMAIN
from homeassistant.const import (
    CONF_HOST,
    CONF_IP_ADDRESS,
    CONF_PORT,
    CONF_SSL,
    CONF_VERIFY_SSL,
    Platform,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryError
from homeassistant.helpers import (
    config_validation as cv,
    device_registry as dr,
    entity_registry as er,
    issue_registry as ir,
)
from homeassistant.helpers.typing import ConfigType

from .const import CONF_APP, DEFAULT_PORT, DOMAIN, LOGGER
from .coordinator import LedFxConfigEntry, LedFxCoordinator
from .entity import light_identifier
from .helpers import async_create_client
from .services import async_setup_services

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)
PLATFORMS: Final = (
    Platform.BINARY_SENSOR,
    Platform.LIGHT,
    Platform.SCENE,
    Platform.SELECT,
    Platform.SWITCH,
)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Set up what doesn't belong to one LedFx: the actions."""
    async_setup_services(hass)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: LedFxConfigEntry) -> None:
    """Connect to a LedFx."""
    try:
        client = await async_create_client(hass, entry.data)
    except (SSLError, ValueError) as error:
        raise ConfigEntryError(
            translation_domain=DOMAIN, translation_key="invalid_certificate"
        ) from error
    coordinator = LedFxCoordinator(hass, entry, client)
    await coordinator.async_config_entry_first_refresh()
    if entry.unique_id is None:
        _take_id(hass, entry, coordinator)
    entry.runtime_data = coordinator

    @callback
    def follow_ledfx() -> None:
        if coordinator.last_update_success:
            _update_devices(hass, entry)
            _remove_deleted_scenes(hass, entry)
            _tell_of_mqtt(hass, entry)

    follow_ledfx()
    entry.async_on_unload(coordinator.async_add_listener(follow_ledfx))
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_create_background_task(
        hass, coordinator.async_listen(), f"{entry.title} listens"
    )


async def async_unload_entry(hass: HomeAssistant, entry: LedFxConfigEntry) -> None:
    """Let go of a LedFx."""
    await hass.config_entries.async_unload_platforms_or_raise(entry, PLATFORMS)


async def async_migrate_entry(hass: HomeAssistant, entry: LedFxConfigEntry) -> None:
    """Take over an entry that another integration for LedFx made.

    Those use the same domain, and their entries have version 1. Of an entry only
    the address is of use here. The id of LedFx comes with the setup.
    """
    if entry.version > 1:
        return
    LOGGER.info("Taking over %s from another integration for LedFx", entry.title)
    er.async_get(hass).async_clear_config_entry(entry.entry_id)
    device_registry = dr.async_get(hass)
    for device in dr.async_entries_for_config_entry(device_registry, entry.entry_id):
        device_registry.async_remove_device(device.id)
    hass.config_entries.async_update_entry(
        entry,
        data={
            CONF_HOST: entry.data.get(CONF_HOST) or entry.data[CONF_IP_ADDRESS],
            CONF_PORT: int(entry.data.get(CONF_PORT, DEFAULT_PORT)),
            CONF_SSL: False,
            CONF_VERIFY_SSL: True,
        },
        options={},
        unique_id=None,
        version=2,
        minor_version=1,
    )


@callback
def _take_id(
    hass: HomeAssistant, entry: LedFxConfigEntry, coordinator: LedFxCoordinator
) -> None:
    """Give an entry that was taken over the id of its LedFx."""
    ledfx_id = coordinator.data.system["id"]
    if ledfx_id and hass.config_entries.async_entry_for_domain_unique_id(
        DOMAIN, ledfx_id
    ):
        raise ConfigEntryError(
            translation_domain=DOMAIN, translation_key="already_set_up"
        )
    hass.config_entries.async_update_entry(entry, unique_id=ledfx_id)


@callback
def _update_devices(hass: HomeAssistant, entry: LedFxConfigEntry) -> None:
    """Follow the version of LedFx, and the names and deletions of its lights."""
    coordinator = entry.runtime_data
    registry = dr.async_get(hass)
    hub = registry.async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers={(DOMAIN, f"{entry.unique_id}")},
        entry_type=dr.DeviceEntryType.SERVICE,
        manufacturer="LedFx",
        name="LedFx",
        sw_version=coordinator.data.system["version"],
        configuration_url=(
            f"homeassistant://app/{entry.data[CONF_APP]}"
            if entry.data.get(CONF_APP)
            else coordinator.client.url
        ),
    )
    coordinator.hub_device_id = hub.id
    names = {
        (DOMAIN, light_identifier(coordinator, virtual_id)): virtual["name"]
        for virtual_id, virtual in coordinator.data.lights.items()
    }
    for device in dr.async_entries_for_config_entry(registry, entry.entry_id):
        if device.id == hub.id:
            continue
        name = next(
            (names[known] for known in device.identifiers if known in names), None
        )
        if name is None:
            registry.async_remove_device(device.id)
        elif name != device.name:
            registry.async_update_device(device.id, name=name)


@callback
def _remove_deleted_scenes(hass: HomeAssistant, entry: LedFxConfigEntry) -> None:
    registry = er.async_get(hass)
    current = {
        f"{entry.unique_id}_{scene_id}" for scene_id in entry.runtime_data.data.scenes
    }
    for entity in er.async_entries_for_config_entry(registry, entry.entry_id):
        if entity.domain == SCENE_DOMAIN and entity.unique_id not in current:
            registry.async_remove(entity.entity_id)


@callback
def _tell_of_mqtt(hass: HomeAssistant, entry: LedFxConfigEntry) -> None:
    """Say it when LedFx shows the same lights here through MQTT too."""
    issue_id = f"lights_twice_{entry.entry_id}"
    if not entry.runtime_data.data.mqtt_ids:
        ir.async_delete_issue(hass, DOMAIN, issue_id)
        return
    ir.async_create_issue(
        hass,
        DOMAIN,
        issue_id,
        config_entry_id=entry.entry_id,
        data={"entry_id": entry.entry_id},
        is_fixable=True,
        severity=ir.IssueSeverity.WARNING,
        translation_key="lights_twice",
        translation_placeholders={"name": entry.title},
    )