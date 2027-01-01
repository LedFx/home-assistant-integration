"""The lights of LedFx."""

from typing import Any, Final, override

from homeassistant.components.light import (
    ColorMode,
    LightEntity,
    LightEntityFeature,
    LightServiceArgument,
)
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util.color import color_rgb_to_hex, rgb_hex_to_rgb_list
from homeassistant.util.json import JsonObjectType

from .api import Preset, Virtual
from .const import DOMAIN
from .coordinator import LedFxConfigEntry, LedFxCoordinator
from .entity import LedFxLightEntity, async_follow
from .helpers import errors_for_people, id_of_name, unique_names

PARALLEL_UPDATES = 0

# The effect that shows a plain color.
_COLOR_EFFECT = "single_color"

# How messages look. In LedFx's font for them a letter is as wide as it is high, and
# made for 8 pixels: from this many rows on, half of the height is enough.
_ROOMY_FROM_ROWS: Final = 16
# In halves of the matrix's width a second. LedFx takes no more.
_FASTEST: Final = 3.0
# LedFx ends a message once it has scrolled past. This is for one that it doesn't draw.
_SPARE_SECONDS: Final = 5


def _size(virtual: Virtual) -> tuple[int, int]:
    """Return how wide and how high the picture is that somebody sees."""
    rows = virtual["config"]["rows"]
    columns = max(1, virtual["pixel_count"] // rows)
    return (rows, columns) if virtual["config"]["rotate"] % 2 else (columns, rows)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: LedFxConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the lights, also those that come later."""
    async_follow(
        entry,
        async_add_entities,
        lambda data: data.virtuals,
        lambda virtual_id: LedFxLight(entry.runtime_data, virtual_id),
    )


class LedFxLight(LedFxLightEntity, LightEntity):
    """A light of LedFx, which runs an effect."""

    _attr_name = None
    _attr_supported_color_modes = {ColorMode.RGB}
    _attr_supported_features = LightEntityFeature.EFFECT
    _attr_translation_key = "light"

    def __init__(self, coordinator: LedFxCoordinator, virtual_id: str) -> None:
        """Set up the light."""
        super().__init__(coordinator, virtual_id, virtual_id)

    @property
    @override
    def is_on(self) -> bool:
        all_are_off = self.coordinator.data.system["lights_off"]
        return self.virtual["active"] and not all_are_off

    @property
    @override
    def brightness(self) -> int:
        return round(self.virtual["config"]["max_brightness"] * 255)

    @property
    @override
    def color_mode(self) -> ColorMode:
        effect = self.virtual["effect"]
        if effect is None or effect["type"] == _COLOR_EFFECT:
            return ColorMode.RGB
        return ColorMode.BRIGHTNESS

    @property
    @override
    def rgb_color(self) -> tuple[int, int, int] | None:
        effect = self.virtual["effect"]
        if effect is None or effect["type"] != _COLOR_EFFECT:
            return None
        color = str(effect["config"].get("color"))
        # Either a value or the id of a color that LedFx knows by name.
        value = self.coordinator.data.colors.get(color, color)
        try:
            red, green, blue = rgb_hex_to_rgb_list(value.removeprefix("#"))
        except ValueError:
            return None
        return red, green, blue

    def _effect_names(self) -> dict[str, str]:
        """Return the names of the effects that suit this light, by type."""
        has_rows = self.virtual["config"]["rows"] > 1
        running = self.virtual["effect"]
        return unique_names(
            (kind["type"], kind["name"])
            for kind in sorted(
                self.coordinator.data.effect_types.values(),
                key=lambda kind: kind["name"].casefold(),
            )
            if has_rows
            or not kind["uses_rows"]
            or (running and kind["type"] == running["type"])
        )

    @property
    @override
    def effect_list(self) -> list[str]:
        return list(self._effect_names().values())

    @property
    @override
    def effect(self) -> str | None:
        effect = self.virtual["effect"]
        if effect is None:
            return None
        return self._effect_names().get(effect["type"], effect["type"])

    def _effect_type(self, name: str) -> str:
        """Return the effect type that a name, or the type itself, stands for."""
        if name in self.coordinator.data.effect_types:
            return name
        if effect_type := id_of_name(self._effect_names(), name):
            return effect_type
        raise ServiceValidationError(
            translation_domain=DOMAIN,
            translation_key="unknown_effect",
            translation_placeholders={"effect": name},
        )

    @override
    async def async_turn_on(self, **kwargs: Any) -> None:
        """Switch the light on, or change what it shows."""
        self.raise_if_all_lights_are_off()
        virtual = self.virtual
        effect_type: str | None = None
        config: JsonObjectType | None = None
        if LightServiceArgument.EFFECT in kwargs:
            effect_type = self._effect_type(kwargs[LightServiceArgument.EFFECT])
        elif LightServiceArgument.RGB_COLOR in kwargs:
            effect_type = _COLOR_EFFECT
            config = {
                "color": f"#{color_rgb_to_hex(*kwargs[LightServiceArgument.RGB_COLOR])}"
            }
        elif virtual["effect"] is None and virtual["last_effect_id"] is None:
            effect_type = _COLOR_EFFECT  # it never ran one that it could go on with
        client = self.coordinator.client
        async with errors_for_people():
            # First, so that a light doesn't flash up at its old brightness.
            if LightServiceArgument.BRIGHTNESS in kwargs or effect_type is None:
                brightness = kwargs.get(LightServiceArgument.BRIGHTNESS)
                await client.update_virtual(
                    self.virtual_id,
                    active=True if effect_type is None else None,
                    max_brightness=None if brightness is None else brightness / 255,
                )
            if effect_type is not None:
                await self._start(effect_type, config)
        await self.coordinator.async_refresh_virtual(self.virtual_id)

    async def _start(self, effect_type: str, config: JsonObjectType | None) -> None:
        """Start an effect, or only change its settings when it runs already."""
        client = self.coordinator.client
        running = self.virtual["effect"]
        if (
            config is not None
            and self.is_on
            and running is not None
            and running["type"] == effect_type
        ):
            await client.adjust_effect(self.virtual_id, effect_type, config)
        else:
            await client.start_effect(self.virtual_id, effect_type, config)

    @override
    async def async_turn_off(self, **kwargs: Any) -> None:
        """Switch the light off. It keeps its effect."""
        async with errors_for_people():
            await self.coordinator.client.update_virtual(self.virtual_id, active=False)
        await self.coordinator.async_refresh_virtual(self.virtual_id)

    async def async_set_effect(
        self,
        effect: str | None = None,
        preset: str | None = None,
        settings: JsonObjectType | None = None,
        restore_after: float | None = None,
    ) -> None:
        """Start an effect with settings, or change those of the one that runs."""
        self.raise_if_all_lights_are_off()
        running = self.virtual["effect"]
        if effect is not None:
            effect_type = self._effect_type(effect)
        elif running is not None:
            effect_type = running["type"]
        else:
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="no_effect_runs"
            )
        client = self.coordinator.client
        async with errors_for_people():
            if preset is not None:
                chosen = await self._find_preset(effect_type, preset)
                if settings is None and restore_after is None:
                    await client.apply_preset(
                        self.virtual_id, effect_type, chosen["id"]
                    )
                else:
                    # LedFx's own presets of a Blender have no parts. The light's stay.
                    parts = chosen["effect"].get("parts") or {}
                    await client.start_effect(
                        self.virtual_id,
                        effect_type,
                        chosen["effect"]["config"] | (settings or {}),
                        parts=dict(parts) if any(parts.values()) else None,
                        restore_after_s=restore_after,
                    )
            elif effect is None and settings is not None and restore_after is None:
                await client.adjust_effect(self.virtual_id, effect_type, settings)
            else:
                await client.start_effect(
                    self.virtual_id,
                    effect_type,
                    settings,
                    restore_after_s=restore_after,
                )
        await self.coordinator.async_refresh_virtual(self.virtual_id)

    async def async_show_message(
        self, message: str, speed: float, color: str | None, size: int | None
    ) -> None:
        """Let a text scroll across a matrix once. A light that is off goes on for it.

        The speed is in letters a second, the size in percent of the height.
        """
        self.raise_if_all_lights_are_off()
        if self.virtual["config"]["rows"] < 2:
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="not_a_matrix"
            )
        text = " ".join(message.split())
        width, height = _size(self.virtual)
        if size is None:
            size = 50 if height >= _ROOMY_FROM_ROWS else 100
        letter = height * size / 100
        scroll = min(_FASTEST, speed * letter / (width / 2))
        config: JsonObjectType = {
            "text": text,
            "height_percent": size,
            "speed_option_1": scroll,
        }
        if color is not None:
            config["text_color"] = color
        takes = (width + len(text) * letter) / (scroll * width / 2)
        async with errors_for_people():
            await self.coordinator.client.show_text(
                self.virtual_id, config, at_most_s=takes + _SPARE_SECONDS
            )
        await self.coordinator.async_refresh_virtual(self.virtual_id)

    async def async_restore_effect(self) -> None:
        """Show again what ran before an effect with restore_after."""
        async with errors_for_people():
            await self.coordinator.client.restore_effect(self.virtual_id)
        await self.coordinator.async_refresh_virtual(self.virtual_id)

    async def _find_preset(self, effect_type: str, name: str) -> Preset:
        """Return the preset with a name or an id."""
        presets = await self.coordinator.client.presets(effect_type)
        for preset in presets:
            if name in (preset["id"], preset["name"]):
                return preset
        raise ServiceValidationError(
            translation_domain=DOMAIN,
            translation_key="unknown_preset",
            translation_placeholders={"preset": name},
        )
