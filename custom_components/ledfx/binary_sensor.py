"""Whether LedFx hears sound."""

from typing import override

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import LedFxConfigEntry
from .entity import LedFxEntity

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: LedFxConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the sensor."""
    async_add_entities([LedFxSound(entry.runtime_data, "sound")])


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
