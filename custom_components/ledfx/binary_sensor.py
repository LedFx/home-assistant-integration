"""Whether LedFx hears sound, and whether it reaches the lights."""

from collections.abc import Mapping
from typing import override

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import LedFxConfigEntry, LedFxCoordinator
from .entity import LedFxEntity, LedFxLightEntity, async_follow

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: LedFxConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the sensors, also those of lights that come later."""
    async_add_entities([LedFxSound(entry.runtime_data, "sound")])
    async_follow(
        entry,
        async_add_entities,
        lambda data: data.virtuals,
        lambda virtual_id: LedFxProblem(entry.runtime_data, virtual_id),
    )


class LedFxSound(LedFxEntity, BinarySensorEntity):
    """Whether LedFx hears sound."""

    _attr_device_class = BinarySensorDeviceClass.SOUND

    @property
    @override
    def is_on(self) -> bool | None:
        """Unknown while LedFx doesn't listen, as when no effect needs sound."""
        return {"running": True, "silent": False}.get(
            self.coordinator.data.audio["state"]
        )


class LedFxProblem(LedFxLightEntity, BinarySensorEntity):
    """Whether LedFx fails to reach a device that the light is on."""

    _attr_device_class = BinarySensorDeviceClass.PROBLEM
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_translation_key = "problem"

    def __init__(self, coordinator: LedFxCoordinator, virtual_id: str) -> None:
        """Set up the sensor."""
        super().__init__(coordinator, virtual_id, f"{virtual_id}_problem")

    def _device_ids(self) -> set[str]:
        return {segment["device_id"] for segment in self.virtual["segments"]} - {"gap"}

    @property
    @override
    def is_on(self) -> bool | None:
        """Unknown if LedFx can't tell, as most lights over plain UDP never answer."""
        troubles = self.coordinator.data.troubles
        device_ids = self._device_ids()
        if any(troubles.get(device_id) for device_id in device_ids):
            return True
        return False if device_ids and device_ids <= troubles.keys() else None

    @property
    @override
    def extra_state_attributes(self) -> Mapping[str, str | None]:
        """Say what is wrong. Of several, the one that began first."""
        troubles = [
            trouble
            for device_id in self._device_ids()
            if (trouble := self.coordinator.data.troubles.get(device_id))
        ]
        first = min(troubles, key=lambda trouble: trouble["since"], default=None)
        return {
            "reason": first["reason"] if first else None,
            "since": first["since"] if first else None,
        }
