"""Base entities of the LedFx integration."""

from collections.abc import Callable, Collection
from typing import override

from homeassistant.core import callback
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.device_registry import CONNECTION_NETWORK_MAC, DeviceInfo
from homeassistant.helpers.entity import Entity
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .api import Virtual
from .const import DOMAIN
from .coordinator import LedFxConfigEntry, LedFxCoordinator, LedFxData


class LedFxEntity(CoordinatorEntity[LedFxCoordinator]):
    """Something of LedFx itself."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: LedFxCoordinator, key: str) -> None:
        """Set up the entity. key tells it from the others of this LedFx."""
        super().__init__(coordinator)
        ledfx_id = coordinator.config_entry.unique_id
        self._attr_unique_id = f"{ledfx_id}_{key}"
        self._attr_device_info = DeviceInfo(identifiers={(DOMAIN, f"{ledfx_id}")})

    def raise_if_all_lights_are_off(self) -> None:
        """Say why nothing would light up.

        LedFx takes what starts then, but shows it only once its lights are on
        again. Its own page says all the time that they are off. Here nothing does.
        """
        if self.coordinator.data.system["lights_off"]:
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="all_lights_off"
            )


class LedFxPlayerEntity(LedFxEntity):
    """Something that is only of use while a playlist plays."""

    @property
    @override
    def available(self) -> bool:
        return (
            super().available
            and self.coordinator.data.player["playlist_id"] is not None
        )


class LedFxLightEntity(LedFxEntity):
    """Something of one light of LedFx."""

    def __init__(
        self, coordinator: LedFxCoordinator, virtual_id: str, key: str
    ) -> None:
        """Set up the entity."""
        super().__init__(coordinator, key)
        self.virtual_id = virtual_id
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, light_identifier(coordinator, virtual_id))},
            connections=light_connections(coordinator, virtual_id),
            manufacturer="LedFx",
            model="Light",
            name=self.virtual["name"],
            via_device_id=coordinator.hub_device_id,
        )

    @property
    def virtual(self) -> Virtual:
        """The light as LedFx said last."""
        return self.coordinator.data.virtuals[self.virtual_id]

    @callback
    @override
    def _handle_coordinator_update(self) -> None:
        # Else the light is gone, or a Blender's helper now, and this goes too.
        if self.virtual_id in self.coordinator.data.virtuals:
            super()._handle_coordinator_update()


def light_identifier(coordinator: LedFxCoordinator, virtual_id: str) -> str:
    """Return what the device registry knows a light by."""
    return f"{coordinator.config_entry.unique_id}_{virtual_id}"


def light_connections(
    coordinator: LedFxCoordinator, virtual_id: str
) -> set[tuple[str, str]]:
    """Return what links a light to the same hardware in other integrations."""
    address = coordinator.data.mac_addresses.get(virtual_id)
    return {(CONNECTION_NETWORK_MAC, address)} if address else set()


@callback
def async_follow(
    entry: LedFxConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
    ids: Callable[[LedFxData], Collection[str]],
    create: Callable[[str], Entity],
) -> None:
    """Add an entity for each id there is, and for each that comes later."""
    coordinator = entry.runtime_data
    known: set[str] = set()

    @callback
    def add_new() -> None:
        current = set(ids(coordinator.data))
        new = current - known
        known.intersection_update(current)
        known.update(new)
        if new:
            async_add_entities(create(thing_id) for thing_id in sorted(new))

    add_new()
    entry.async_on_unload(coordinator.async_add_listener(add_new))
