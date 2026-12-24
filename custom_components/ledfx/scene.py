"""The scenes of LedFx."""

from typing import Any, override

from homeassistant.components.scene import Scene
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import DOMAIN
from .coordinator import LedFxConfigEntry, LedFxCoordinator
from .entity import LedFxEntity, async_follow
from .helpers import errors_for_people

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: LedFxConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the scenes, also those that come later."""
    async_follow(
        entry,
        async_add_entities,
        lambda data: data.scenes,
        lambda scene_id: LedFxScene(entry.runtime_data, scene_id),
    )


class LedFxScene(LedFxEntity, Scene):
    """A scene of LedFx."""

    _attr_translation_key = "scene"

    def __init__(self, coordinator: LedFxCoordinator, scene_id: str) -> None:
        """Set up the scene."""
        super().__init__(coordinator, scene_id)
        self._scene_id = scene_id
        self._attr_name = coordinator.data.scenes[scene_id]["name"]

    @callback
    @override
    def _handle_coordinator_update(self) -> None:
        # Between LedFx deleting the scene and Home Assistant removing this.
        if scene := self.coordinator.data.scenes.get(self._scene_id):
            self._attr_name = scene["name"]
            super()._handle_coordinator_update()

    @override
    async def async_activate(self, **kwargs: Any) -> None:
        """Give the lights what the scene has for them."""
        self.raise_if_all_lights_are_off()
        async with errors_for_people():
            activation = await self.coordinator.client.activate_scene(self._scene_id)
        if not (not_set := activation["not_set"]):
            return
        virtuals = self.coordinator.data.virtuals
        raise HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key="scene_not_complete",
            translation_placeholders={
                "scene": str(self.name),
                "lights": "; ".join(
                    f"{virtuals[light['virtual_id']]['name']}: {light['reason']}"
                    if light["virtual_id"] in virtuals
                    else light["reason"]
                    for light in not_set
                ),
            },
        )
