"""The actions of the LedFx integration."""

from collections import defaultdict

from homeassistant.components.light import DOMAIN as LIGHT_DOMAIN
from homeassistant.core import HomeAssistant, ServiceCall, callback
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.service import (
    async_register_batched_platform_entity_service,
    async_register_platform_entity_service,
)
from homeassistant.util.color import color_rgb_to_hex
import probatio

from .const import DOMAIN
from .coordinator import LedFxCoordinator
from .helpers import errors_for_people
from .light import LedFxLight

SERVICE_FLASH = "flash"
SERVICE_RESTORE_EFFECT = "restore_effect"
SERVICE_SET_EFFECT = "set_effect"

# In seconds. LedFx takes no more.
_FLASH_TIME = probatio.All(probatio.Coerce(float), probatio.Range(min=0, max=60))


@callback
def async_setup_services(hass: HomeAssistant) -> None:
    """Register the actions."""
    async_register_platform_entity_service(
        hass,
        DOMAIN,
        SERVICE_SET_EFFECT,
        entity_domain=LIGHT_DOMAIN,
        func="async_set_effect",
        schema=probatio.All(
            cv.make_entity_service_schema(
                {
                    probatio.Optional("effect"): cv.string,
                    probatio.Optional("preset"): cv.string,
                    probatio.Optional("settings"): dict,
                    probatio.Optional("restore_after"): probatio.All(
                        probatio.Coerce(float), probatio.Range(min=1)
                    ),
                }
            ),
            cv.has_at_least_one_key("effect", "preset", "settings"),
        ),
    )
    async_register_platform_entity_service(
        hass,
        DOMAIN,
        SERVICE_RESTORE_EFFECT,
        entity_domain=LIGHT_DOMAIN,
        func="async_restore_effect",
        schema=None,
    )
    async_register_batched_platform_entity_service(
        hass,
        DOMAIN,
        SERVICE_FLASH,
        entity_domain=LIGHT_DOMAIN,
        func=_async_flash,
        schema={
            probatio.Required("color"): probatio.Any(
                str, probatio.All([cv.byte], probatio.Length(min=3, max=3))
            ),
            probatio.Optional("duration", default=0.5): _FLASH_TIME,
            probatio.Optional("fade", default=0.5): _FLASH_TIME,
        },
    )


async def _async_flash(lights: list[LedFxLight], call: ServiceCall) -> None:
    """Flash those that are on, all at the same time."""
    color = call.data["color"]
    ids: defaultdict[LedFxCoordinator, list[str]] = defaultdict(list)
    for light in lights:
        if light.is_on:
            ids[light.coordinator].append(light.virtual_id)
    for coordinator, virtual_ids in ids.items():
        async with errors_for_people():
            await coordinator.client.flash(
                virtual_ids,
                color if isinstance(color, str) else f"#{color_rgb_to_hex(*color)}",
                hold_s=call.data["duration"],
                fade_s=call.data["fade"],
            )
