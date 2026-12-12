"""Presets visuales compuestos por ajustes de color y efectos existentes.

Los presets son recetas inmutables: se aplican al documento de timeline, nunca
modifican los archivos fuente y reutilizan la misma cadena de render de preview
y exportación.
"""
from __future__ import annotations

from dataclasses import dataclass
import math
import re
from types import MappingProxyType
from typing import Mapping

from .timeline_models import TimelineEffect


_COLOR_GRADING_RANGES = {
    "exposure_ev": (-3.0, 3.0),
    "contrast": (0.0, 2.0),
    "saturation": (0.0, 2.0),
    "temperature": (-100.0, 100.0),
    "tint": (-100.0, 100.0),
    "highlights": (-100.0, 100.0),
    "shadows": (-100.0, 100.0),
}


@dataclass(frozen=True, slots=True)
class ClipVisualPreset:
    """Receta validada para reemplazar el acabado visual de un clip."""

    preset_id: str
    name: str
    description: str
    color_grading: tuple[tuple[str, float], ...]
    effects: tuple[tuple[str, tuple[tuple[str, float], ...]], ...]

    def __post_init__(self) -> None:
        preset_id = str(self.preset_id or "").strip().lower()
        name = str(self.name or "").strip()
        description = str(self.description or "").strip()
        if not re.fullmatch(r"[a-z][a-z0-9_]{1,63}", preset_id):
            raise ValueError("El identificador del preset visual no es válido.")
        if not name or len(name) > 80:
            raise ValueError("El nombre del preset visual debe tener entre 1 y 80 caracteres.")
        if not description or len(description) > 240:
            raise ValueError("La descripción del preset visual debe tener entre 1 y 240 caracteres.")

        raw_grading = dict(self.color_grading)
        if set(raw_grading) != set(_COLOR_GRADING_RANGES):
            raise ValueError("El preset debe definir todos los parámetros de corrección de color.")
        normalized_grading: list[tuple[str, float]] = []
        for key, (minimum, maximum) in _COLOR_GRADING_RANGES.items():
            try:
                value = float(raw_grading[key])
            except (TypeError, ValueError, OverflowError) as exc:
                raise ValueError(f"El valor de color '{key}' no es numérico.") from exc
            if not math.isfinite(value) or not minimum <= value <= maximum:
                raise ValueError(f"El valor de color '{key}' debe estar entre {minimum:g} y {maximum:g}.")
            normalized_grading.append((key, value))

        normalized_effects: list[tuple[str, tuple[tuple[str, float], ...]]] = []
        for index, recipe in enumerate(self.effects):
            if not isinstance(recipe, (tuple, list)) or len(recipe) != 2:
                raise ValueError("Cada efecto del preset debe declarar tipo y parámetros.")
            kind, raw_parameters = recipe
            if not isinstance(raw_parameters, (Mapping, tuple, list)):
                raise ValueError("Los parámetros del preset deben ser un objeto o pares nombre/valor.")
            parameters = dict(raw_parameters)
            # TimelineEffect es la fuente única de validación de tipos y rangos.
            checked = TimelineEffect(
                effect_id=f"preset-validation-{index}",
                kind=str(kind),
                parameters=parameters,
            )
            normalized_effects.append((checked.kind, checked.parameters))

        object.__setattr__(self, "preset_id", preset_id)
        object.__setattr__(self, "name", name)
        object.__setattr__(self, "description", description)
        object.__setattr__(self, "color_grading", tuple(normalized_grading))
        object.__setattr__(self, "effects", tuple(normalized_effects))

    @property
    def color_grading_values(self) -> dict[str, float]:
        """Devuelve una copia editable de los ajustes de color."""
        return dict(self.color_grading)

    @property
    def effect_recipes(self) -> tuple[tuple[str, dict[str, float]], ...]:
        """Devuelve recetas nuevas para crear instancias con IDs independientes."""
        return tuple(
            (kind, dict(parameters))
            for kind, parameters in self.effects
        )


CLIP_VISUAL_PRESETS = (
    ClipVisualPreset(
        preset_id="natural_detail",
        name="Natural",
        description="Color equilibrado y nitidez suave para conservar un aspecto realista.",
        color_grading=(
            ("exposure_ev", 0.0), ("contrast", 1.06), ("saturation", 1.08),
            ("temperature", 2.0), ("tint", 0.0), ("highlights", -4.0), ("shadows", 5.0),
        ),
        effects=(("sharpen", (("amount", 0.35),)),),
    ),
    ClipVisualPreset(
        preset_id="warm_cinematic",
        name="Cine cálido",
        description="Contraste moderado, altas luces contenidas y temperatura cálida.",
        color_grading=(
            ("exposure_ev", 0.05), ("contrast", 1.12), ("saturation", 1.08),
            ("temperature", 18.0), ("tint", 4.0), ("highlights", -14.0), ("shadows", 10.0),
        ),
        effects=(
            ("vignette", (("amount", 0.22),)),
            ("sharpen", (("amount", 0.45),)),
        ),
    ),
    ClipVisualPreset(
        preset_id="faded_film",
        name="Película suave",
        description="Negros ligeramente levantados, color contenido y grano discreto.",
        color_grading=(
            ("exposure_ev", 0.08), ("contrast", 0.92), ("saturation", 0.82),
            ("temperature", 8.0), ("tint", 2.0), ("highlights", -10.0), ("shadows", 12.0),
        ),
        effects=(
            ("vignette", (("amount", 0.16),)),
            ("film_grain", (("amount", 8.0),)),
        ),
    ),
    ClipVisualPreset(
        preset_id="monochrome",
        name="Monocromo",
        description="Blanco y negro de contraste marcado con viñeta y grano sutil.",
        color_grading=(
            ("exposure_ev", -0.05), ("contrast", 1.18), ("saturation", 0.0),
            ("temperature", 0.0), ("tint", 0.0), ("highlights", -8.0), ("shadows", 10.0),
        ),
        effects=(
            ("vignette", (("amount", 0.28),)),
            ("film_grain", (("amount", 10.0),)),
        ),
    ),
    ClipVisualPreset(
        preset_id="vivid",
        name="Intenso",
        description="Contraste y saturación reforzados para imágenes con más presencia.",
        color_grading=(
            ("exposure_ev", 0.02), ("contrast", 1.16), ("saturation", 1.35),
            ("temperature", -2.0), ("tint", 0.0), ("highlights", -6.0), ("shadows", 4.0),
        ),
        effects=(("sharpen", (("amount", 0.65),)),),
    ),
)

CLIP_VISUAL_PRESETS_BY_ID = MappingProxyType({
    preset.preset_id: preset for preset in CLIP_VISUAL_PRESETS
})


def get_clip_visual_preset(preset_id: str) -> ClipVisualPreset | None:
    """Busca un preset integrado por ID sin exponer el catálogo mutable."""
    return CLIP_VISUAL_PRESETS_BY_ID.get(str(preset_id or "").strip().lower())


__all__ = [
    "ClipVisualPreset",
    "CLIP_VISUAL_PRESETS",
    "CLIP_VISUAL_PRESETS_BY_ID",
    "get_clip_visual_preset",
]
