"""LedFx makes LED lights follow music. This shows it in Home Assistant."""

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
from homeassistant.helpers import (
    config_validation as cv,
    device_registry as dr,
    entity_registry as er,
    issue_registry as ir,
)
from homeassistant.helpers.typing import ConfigType

from .const import CONF_APP, DEFAULT_PORT, DOMAIN, LOGGER
from .coordinator import LedFxConfigEntry, LedFxCoordinator
from .entity import light_connections, light_identifier
from .helpers import async_create_client
from .services import async_setup_services

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)
PLATFORMS: Final = (
    Platform.BINARY_SENSOR,
    Platform.BUTTON,
    Platform.LIGHT,
    Platform.NOTIFY,
    Platform.NUMBER,
    Platform.SCENE,
    Platform.SELECT,
    Platform.SENSOR,
    Platform.SWITCH,
    Platform.UPDATE,
)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Set up what doesn't belong to one LedFx: the actions."""
    async_setup_services(hass)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: LedFxConfigEntry) -> None:
    """Connect to a LedFx."""
    client = await async_create_client(hass, entry.data)
    coordinator = LedFxCoordinator(hass, entry, client)
    await coordinator.async_config_entry_first_refresh()
    if entry.unique_id is None:  # taken over from another integration
        hass.config_entries.async_update_entry(
            entry, unique_id=coordinator.data.system["id"]
        )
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
def _update_devices(hass: HomeAssistant, entry: LedFxConfigEntry) -> None:
    """Follow the version of LedFx, and its lights: names, hardware and deletions."""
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
    virtual_ids = {
        (DOMAIN, light_identifier(coordinator, virtual_id)): virtual_id
        for virtual_id in coordinator.data.virtuals
    }
    connect: dict[str, set[tuple[str, str]]] = {}
    for device in dr.async_entries_for_config_entry(registry, entry.entry_id):
        if device.id == hub.id:
            continue
        known = virtual_ids.keys() & device.identifiers
        if not known:
            registry.async_remove_device(device.id)
            continue
        virtual_id = virtual_ids[known.pop()]
        name = coordinator.data.virtuals[virtual_id]["name"]
        if name != device.name:
            registry.async_update_device(device.id, name=name)
        connections = light_connections(coordinator, virtual_id)
        if connections != device.connections:
            registry.async_update_device(device.id, new_connections=set())
            connect[device.id] = connections
    # Only now, as an address can go from one light to another, and none has it twice.
    for device_id, connections in connect.items():
        registry.async_update_device(device_id, new_connections=connections)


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
