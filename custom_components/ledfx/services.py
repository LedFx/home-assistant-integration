"""The actions of the LedFx integration."""

from homeassistant.components.light import DOMAIN as LIGHT_DOMAIN
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.service import async_register_platform_entity_service
import probatio

from .const import DOMAIN

SERVICE_SET_EFFECT = "set_effect"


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
