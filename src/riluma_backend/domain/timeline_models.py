"""Modelos de dominio para proyectos de edición no destructiva."""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from typing import Any, Mapping


ASSET_TYPES = frozenset({"video", "audio", "image", "text"})
TRACK_TYPES = frozenset({"video", "audio", "overlay", "subtitle"})
KEYFRAME_INTERPOLATIONS = frozenset({
    "linear", "ease_in", "ease_out", "ease_in_out",
})
TRACK_MEDIA_TYPES = {
    "video": frozenset({"video", "image"}),
    "audio": frozenset({"audio", "video"}),
    "overlay": frozenset({"video", "image", "text"}),
    "subtitle": frozenset({"text"}),
}


def _identifier(value: Any, label: str) -> str:
    result = str(value or "").strip()
    if not result:
        raise ValueError(f"El identificador de {label} no puede estar vacío.")
    return result


def _finite_number(value: Any, label: str, *, minimum: float | None = None) -> float:
    try:
        result = float(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError(f"El valor de {label} no es numérico.") from exc
    if not math.isfinite(result) or (minimum is not None and result < minimum):
        raise ValueError(f"El valor de {label} no es válido.")
    return result


@dataclass(frozen=True, slots=True)
class TimelineAsset:
    """Referencia a un medio fuente; el archivo original nunca se modifica."""

    asset_id: str
    path: str
    media_type: str
    duration_seconds: float | None = None
    width: int = 0
    height: int = 0
    frame_rate: float = 0.0
    text_content: str = ""
    font_family: str = "DejaVu Sans"
    font_size: int = 64
    font_color: str = "#FFFFFF"
    outline_color: str = "#000000"
    outline_width: float = 3.0
    background_color: str = ""
    alignment: str = "center"

    def __post_init__(self) -> None:
        asset_id = _identifier(self.asset_id, "medio")
        path = str(self.path or "").strip()
        media_type = str(self.media_type or "").strip().lower()
        text_content = str(self.text_content or "")
        if not path and (media_type != "text" or not text_content.strip()):
            raise ValueError("La ruta del medio no puede estar vacía.")
        if media_type not in ASSET_TYPES:
            raise ValueError(f"Tipo de medio no admitido: {media_type}.")
        duration = self.duration_seconds
        if duration is not None:
            duration = _finite_number(duration, "duración del medio", minimum=0.0)
            if duration == 0.0:
                raise ValueError("La duración conocida del medio debe ser mayor que cero.")
        width, height = int(self.width), int(self.height)
        if width < 0 or height < 0:
            raise ValueError("Las dimensiones del medio no pueden ser negativas.")
        frame_rate = _finite_number(self.frame_rate, "frecuencia del medio", minimum=0.0)
        font_family = str(self.font_family or "DejaVu Sans").strip()
        if not re.fullmatch(r"[A-Za-z0-9 _.-]{1,80}", font_family):
            raise ValueError("La familia tipográfica contiene caracteres no admitidos.")
        font_size = int(self.font_size)
        if not 8 <= font_size <= 256:
            raise ValueError("El tamaño de texto debe estar entre 8 y 256 puntos.")
        font_color = str(self.font_color or "").strip()
        outline_color = str(self.outline_color or "").strip()
        background_color = str(self.background_color or "").strip()
        alignment = str(self.alignment or "center").strip().lower()
        if alignment not in {"left", "center", "right"}:
            raise ValueError("La alineación del texto debe ser left, center o right.")
        color_pattern = re.compile(r"^#[0-9A-Fa-f]{6}$")
        if not color_pattern.fullmatch(font_color) or not color_pattern.fullmatch(outline_color):
            raise ValueError("Los colores de texto deben usar el formato hexadecimal #RRGGBB.")
        if background_color and not color_pattern.fullmatch(background_color):
            raise ValueError("El fondo debe usar el formato hexadecimal #RRGGBB.")
        outline_width = _finite_number(self.outline_width, "contorno del texto", minimum=0.0)
        if outline_width > 20:
            raise ValueError("El contorno del texto no puede superar 20 píxeles.")
        if media_type == "text" and len(text_content) > 4000:
            raise ValueError("El texto de un clip no puede superar 4000 caracteres.")
        if media_type != "text" and text_content:
            raise ValueError("Solo los medios de texto pueden contener texto editable.")
        object.__setattr__(self, "asset_id", asset_id)
        object.__setattr__(self, "path", path)
        object.__setattr__(self, "media_type", media_type)
        object.__setattr__(self, "duration_seconds", duration)
        object.__setattr__(self, "width", width)
        object.__setattr__(self, "height", height)
        object.__setattr__(self, "frame_rate", frame_rate)
        object.__setattr__(self, "text_content", text_content)
        object.__setattr__(self, "font_family", font_family)
        object.__setattr__(self, "font_size", font_size)
        object.__setattr__(self, "font_color", font_color.upper())
        object.__setattr__(self, "outline_color", outline_color.upper())
        object.__setattr__(self, "outline_width", outline_width)
        object.__setattr__(self, "background_color", background_color.upper())
        object.__setattr__(self, "alignment", alignment)

    @classmethod
    def from_mapping(cls, value: Mapping[str, Any]) -> "TimelineAsset":
        return cls(
            asset_id=value.get("asset_id", ""),
            path=value.get("path", ""),
            media_type=value.get("media_type", "video"),
            duration_seconds=value.get("duration_seconds"),
            width=value.get("width", 0),
            height=value.get("height", 0),
            frame_rate=value.get("frame_rate", 0.0),
            text_content=value.get("text_content", ""),
            font_family=value.get("font_family", "DejaVu Sans"),
            font_size=value.get("font_size", 64),
            font_color=value.get("font_color", "#FFFFFF"),
            outline_color=value.get("outline_color", "#000000"),
            outline_width=value.get("outline_width", 3.0),
            background_color=value.get("background_color", ""),
            alignment=value.get("alignment", "center"),
        )

    def to_mapping(self) -> dict[str, Any]:
        return {
            "asset_id": self.asset_id,
            "path": self.path,
            "media_type": self.media_type,
            "duration_seconds": self.duration_seconds,
            "width": self.width,
            "height": self.height,
            "frame_rate": self.frame_rate,
            "text_content": self.text_content,
            "font_family": self.font_family,
            "font_size": self.font_size,
            "font_color": self.font_color,
            "outline_color": self.outline_color,
            "outline_width": self.outline_width,
            "background_color": self.background_color,
            "alignment": self.alignment,
        }


@dataclass(frozen=True, slots=True)
class TransformKeyframe:
    """Instantánea interpolable de las propiedades visuales de un clip."""

    time_seconds: float
    position_x: float = 0.0
    position_y: float = 0.0
    scale_x: float = 1.0
    scale_y: float = 1.0
    rotation_degrees: float = 0.0
    opacity: float = 1.0
    interpolation: str = "linear"

    def __post_init__(self) -> None:
        time_seconds = _finite_number(self.time_seconds, "tiempo del fotograma clave", minimum=0.0)
        interpolation = str(self.interpolation or "").strip().lower()
        if interpolation not in KEYFRAME_INTERPOLATIONS:
            raise ValueError("La curva del fotograma clave no es válida.")
        position_x = _finite_number(self.position_x, "posición horizontal")
        position_y = _finite_number(self.position_y, "posición vertical")
        scale_x = _finite_number(self.scale_x, "escala horizontal", minimum=0.01)
        scale_y = _finite_number(self.scale_y, "escala vertical", minimum=0.01)
        rotation_degrees = _finite_number(self.rotation_degrees, "rotación")
        opacity = _finite_number(self.opacity, "opacidad", minimum=0.0)
        if abs(position_x) > 20000 or abs(position_y) > 20000:
            raise ValueError("La posición del fotograma clave debe estar entre -20000 y 20000 píxeles.")
        if scale_x > 10 or scale_y > 10:
            raise ValueError("La escala del fotograma clave debe estar entre 1 % y 1000 %.")
        if abs(rotation_degrees) > 3600:
            raise ValueError("La rotación del fotograma clave debe estar entre -3600° y 3600°.")
        if opacity > 1:
            raise ValueError("La opacidad del fotograma clave debe estar entre 0 y 1.")
        object.__setattr__(self, "time_seconds", time_seconds)
        object.__setattr__(self, "position_x", position_x)
        object.__setattr__(self, "position_y", position_y)
        object.__setattr__(self, "scale_x", scale_x)
        object.__setattr__(self, "scale_y", scale_y)
        object.__setattr__(self, "rotation_degrees", rotation_degrees)
        object.__setattr__(self, "opacity", opacity)
        object.__setattr__(self, "interpolation", interpolation)

    @classmethod
    def from_mapping(cls, value: Mapping[str, Any]) -> "TransformKeyframe":
        return cls(
            time_seconds=value.get("time_seconds", 0.0),
            position_x=value.get("position_x", 0.0),
            position_y=value.get("position_y", 0.0),
            scale_x=value.get("scale_x", 1.0),
            scale_y=value.get("scale_y", 1.0),
            rotation_degrees=value.get("rotation_degrees", 0.0),
            opacity=value.get("opacity", 1.0),
            interpolation=value.get("interpolation", "linear"),
        )

    def to_mapping(self) -> dict[str, Any]:
        return {
            "time_seconds": self.time_seconds,
            "position_x": self.position_x,
            "position_y": self.position_y,
            "scale_x": self.scale_x,
            "scale_y": self.scale_y,
            "rotation_degrees": self.rotation_degrees,
            "opacity": self.opacity,
            "interpolation": self.interpolation,
        }


@dataclass(frozen=True, slots=True)
class AudioKeyframe:
    """Nivel de volumen automatizado en el tiempo local de un clip."""

    time_seconds: float
    volume: float = 1.0
    interpolation: str = "linear"

    def __post_init__(self) -> None:
        time_seconds = _finite_number(
            self.time_seconds, "tiempo del fotograma de audio", minimum=0.0,
        )
        volume = _finite_number(self.volume, "volumen del fotograma de audio", minimum=0.0)
        interpolation = str(self.interpolation or "").strip().lower()
        if volume > 1.0:
            raise ValueError("El volumen debe estar entre 0 y 100 %.")
        if interpolation not in KEYFRAME_INTERPOLATIONS:
            raise ValueError("La curva del fotograma de audio no es válida.")
        object.__setattr__(self, "time_seconds", time_seconds)
        object.__setattr__(self, "volume", volume)
        object.__setattr__(self, "interpolation", interpolation)

    @classmethod
    def from_mapping(cls, value: Mapping[str, Any]) -> "AudioKeyframe":
        return cls(
            time_seconds=value.get("time_seconds", 0.0),
            volume=value.get("volume", 1.0),
            interpolation=value.get("interpolation", "linear"),
        )

    def to_mapping(self) -> dict[str, Any]:
        return {
            "time_seconds": self.time_seconds,
            "volume": self.volume,
            "interpolation": self.interpolation,
        }



@dataclass(frozen=True, slots=True)
class SpeedKeyframe:
    """Punto de la curva de velocidad en segundos de fuente relativos al clip."""

    time_seconds: float
    playback_rate: float = 1.0
    interpolation: str = "linear"

    def __post_init__(self) -> None:
        time_seconds = _finite_number(
            self.time_seconds, "tiempo del punto de velocidad", minimum=0.0,
        )
        playback_rate = _finite_number(
            self.playback_rate, "velocidad del punto", minimum=0.0,
        )
        interpolation = str(self.interpolation or "").strip().lower()
        if not 0.1 <= playback_rate <= 16.0:
            raise ValueError("La velocidad debe estar entre 0.1x y 16x.")
        if interpolation not in KEYFRAME_INTERPOLATIONS:
            raise ValueError("La curva de velocidad no es válida.")
        object.__setattr__(self, "time_seconds", time_seconds)
        object.__setattr__(self, "playback_rate", playback_rate)
        object.__setattr__(self, "interpolation", interpolation)

    @classmethod
    def from_mapping(cls, value: Mapping[str, Any]) -> "SpeedKeyframe":
        return cls(
            time_seconds=value.get("time_seconds", 0.0),
            playback_rate=value.get("playback_rate", 1.0),
            interpolation=value.get("interpolation", "linear"),
        )

    def to_mapping(self) -> dict[str, Any]:
        return {
            "time_seconds": self.time_seconds,
            "playback_rate": self.playback_rate,
            "interpolation": self.interpolation,
        }


def _curve_progress(progress: float, interpolation: str) -> float:
    value = min(1.0, max(0.0, float(progress)))
    if interpolation == "ease_in":
        return value * value
    if interpolation == "ease_out":
        return 1.0 - (1.0 - value) ** 2
    if interpolation == "ease_in_out":
        return (
            2.0 * value * value
            if value < 0.5
            else 1.0 - 2.0 * (1.0 - value) ** 2
        )
    return value


def _speed_rate_at(
    source_offset: float,
    base_rate: float,
    keyframes: tuple[SpeedKeyframe, ...],
) -> float:
    if not keyframes or source_offset < keyframes[0].time_seconds:
        return base_rate
    if source_offset >= keyframes[-1].time_seconds:
        return keyframes[-1].playback_rate
    for left, right in zip(keyframes, keyframes[1:]):
        if source_offset <= right.time_seconds:
            span = right.time_seconds - left.time_seconds
            progress = (source_offset - left.time_seconds) / span
            progress = _curve_progress(progress, left.interpolation)
            return left.playback_rate + (
                right.playback_rate - left.playback_rate
            ) * progress
    return keyframes[-1].playback_rate


def _integrate_speed_curve(
    source_start: float,
    source_end: float,
    base_rate: float,
    keyframes: tuple[SpeedKeyframe, ...],
) -> float:
    """Integra dt=ds/velocidad con Simpson para mantener tiempos reversibles."""
    start = max(0.0, float(source_start))
    end = max(start, float(source_end))
    if end - start <= 1e-12:
        return 0.0
    if not keyframes:
        return (end - start) / base_rate
    boundaries = sorted({
        start,
        end,
        *(
            frame.time_seconds for frame in keyframes
            if start + 1e-9 < frame.time_seconds < end - 1e-9
        ),
    })
    total_duration = 0.0
    for interval_start, interval_end in zip(boundaries, boundaries[1:]):
        steps = 32
        step = (interval_end - interval_start) / steps
        end_probe = interval_end - min(
            1e-8, (interval_end - interval_start) * 1e-6,
        )
        weighted = (
            1.0 / _speed_rate_at(interval_start, base_rate, keyframes)
            + 1.0 / _speed_rate_at(end_probe, base_rate, keyframes)
        )
        for index in range(1, steps):
            coefficient = 4.0 if index % 2 else 2.0
            point = interval_start + step * index
            weighted += coefficient / _speed_rate_at(
                point, base_rate, keyframes,
            )
        total_duration += weighted * step / 3.0
    return total_duration


EFFECT_PARAMETER_SPECS: dict[str, dict[str, tuple[float, float, float]]] = {
    "gaussian_blur": {"sigma": (0.0, 20.0, 5.0)},
    "sharpen": {"amount": (0.0, 5.0, 1.0)},
    "vignette": {"amount": (0.0, 1.0, 0.5)},
    "grayscale": {"amount": (0.0, 1.0, 1.0)},
    "sepia": {"amount": (0.0, 1.0, 1.0)},
    "film_grain": {"amount": (0.0, 100.0, 12.0)},
    "hue": {"degrees": (-180.0, 180.0, 0.0)},
    "invert": {},
    "horizontal_flip": {},
    "vertical_flip": {},
    "glow": {
        "amount": (0.0, 1.0, 0.65),
        "radius": (0.5, 40.0, 12.0),
        "threshold": (0.0, 1.0, 0.62),
    },
    "ellipse_mask": {
        "center_x": (0.0, 1.0, 0.5),
        "center_y": (0.0, 1.0, 0.5),
        "width": (0.05, 1.0, 0.82),
        "height": (0.05, 1.0, 0.82),
        "feather": (0.0, 0.5, 0.08),
        "invert": (0.0, 1.0, 0.0),
    },
    "rectangle_mask": {
        "center_x": (0.0, 1.0, 0.5),
        "center_y": (0.0, 1.0, 0.5),
        "width": (0.05, 1.0, 0.82),
        "height": (0.05, 1.0, 0.82),
        "feather": (0.0, 0.5, 0.08),
        "invert": (0.0, 1.0, 0.0),
    },
}


EFFECT_BLEND_MODES = frozenset({
    "screen", "lighten", "addition", "softlight", "overlay", "multiply",
})
_MASK_EFFECT_KINDS = frozenset({"ellipse_mask", "rectangle_mask"})
_EFFECT_KEYFRAME_PARAMETER_SPECS = {
    name: specification
    for kind in _MASK_EFFECT_KINDS
    for name, specification in EFFECT_PARAMETER_SPECS[kind].items()
}


@dataclass(frozen=True, slots=True)
class EffectKeyframe:
    """Valores animados de una máscara en segundos locales del clip."""

    time_seconds: float
    parameters: Mapping[str, Any] | tuple[tuple[str, float], ...]
    interpolation: str = "linear"

    def __post_init__(self) -> None:
        time_seconds = _finite_number(
            self.time_seconds, "tiempo del fotograma de máscara", minimum=0.0,
        )
        interpolation = str(self.interpolation or "").strip().lower()
        if interpolation not in KEYFRAME_INTERPOLATIONS:
            raise ValueError("La curva del fotograma de máscara no es válida.")
        if isinstance(self.parameters, Mapping):
            raw = dict(self.parameters)
        elif isinstance(self.parameters, (tuple, list)):
            raw = {}
            for pair in self.parameters:
                if not isinstance(pair, (tuple, list)) or len(pair) != 2:
                    raise ValueError("Los valores del fotograma de máscara deben ser pares nombre/valor.")
                name = str(pair[0])
                if name in raw:
                    raise ValueError(f"El parámetro '{name}' está duplicado en el fotograma de máscara.")
                raw[name] = pair[1]
        else:
            raise ValueError("Los valores del fotograma de máscara deben ser un objeto o lista de pares.")
        if not raw:
            raise ValueError("Un fotograma de máscara debe modificar al menos un parámetro.")
        unknown = sorted(set(raw) - set(_EFFECT_KEYFRAME_PARAMETER_SPECS))
        if unknown:
            raise ValueError(
                f"Parámetro no admitido en fotograma de máscara: {', '.join(unknown)}."
            )
        normalized: list[tuple[str, float]] = []
        for name, value in raw.items():
            minimum, maximum, _default = _EFFECT_KEYFRAME_PARAMETER_SPECS[name]
            number = _finite_number(value, f"parámetro '{name}' del fotograma de máscara")
            if not minimum <= number <= maximum:
                raise ValueError(
                    f"El parámetro '{name}' del fotograma de máscara debe estar "
                    f"entre {minimum:g} y {maximum:g}."
                )
            normalized.append((name, number))
        object.__setattr__(self, "time_seconds", time_seconds)
        object.__setattr__(self, "parameters", tuple(sorted(normalized)))
        object.__setattr__(self, "interpolation", interpolation)

    @property
    def parameter_values(self) -> dict[str, float]:
        return dict(self.parameters)

    @classmethod
    def from_mapping(cls, value: Mapping[str, Any]) -> "EffectKeyframe":
        parameters = value.get("parameters", {})
        if not isinstance(parameters, Mapping):
            raise ValueError("Los parámetros serializados del fotograma de máscara no son válidos.")
        return cls(
            time_seconds=value.get("time_seconds", 0.0),
            parameters=parameters,
            interpolation=value.get("interpolation", "linear"),
        )

    def to_mapping(self) -> dict[str, Any]:
        return {
            "time_seconds": self.time_seconds,
            "parameters": self.parameter_values,
            "interpolation": self.interpolation,
        }


@dataclass(frozen=True, slots=True)
class TimelineEffect:
    """Instancia no destructiva de un efecto visual aplicado a un clip."""

    effect_id: str
    kind: str
    parameters: Mapping[str, Any] | tuple[tuple[str, float], ...] = field(default_factory=tuple)
    enabled: bool = True
    blend_mode: str = "screen"
    keyframes: tuple[EffectKeyframe, ...] = field(default_factory=tuple)

    def __post_init__(self) -> None:
        effect_id = _identifier(self.effect_id, "efecto")
        if len(effect_id) > 128:
            raise ValueError("El identificador del efecto no puede superar 128 caracteres.")
        kind = str(self.kind or "").strip().lower()
        if kind not in EFFECT_PARAMETER_SPECS:
            raise ValueError(f"Tipo de efecto no admitido: {kind}.")
        if isinstance(self.parameters, Mapping):
            raw = dict(self.parameters)
        elif isinstance(self.parameters, (tuple, list)):
            raw = {}
            for pair in self.parameters:
                if not isinstance(pair, (tuple, list)) or len(pair) != 2:
                    raise ValueError("Los parámetros del efecto deben ser pares nombre/valor.")
                key = str(pair[0])
                if key in raw:
                    raise ValueError(f"El parámetro '{key}' está duplicado.")
                raw[key] = pair[1]
        else:
            raise ValueError("Los parámetros del efecto deben ser un objeto o una lista de pares.")
        specs = EFFECT_PARAMETER_SPECS[kind]
        unknown = sorted(set(raw) - set(specs))
        if unknown:
            raise ValueError(
                f"Parámetro no admitido para el efecto '{kind}': {', '.join(unknown)}."
            )
        normalized: list[tuple[str, float]] = []
        for name, (minimum, maximum, default) in specs.items():
            value = _finite_number(raw.get(name, default), f"parámetro '{name}' del efecto '{kind}'")
            if not minimum <= value <= maximum:
                raise ValueError(
                    f"El parámetro '{name}' del efecto '{kind}' debe estar "
                    f"entre {minimum:g} y {maximum:g}."
                )
            normalized.append((name, value))

        blend_mode = str(self.blend_mode or "").strip().lower()
        if blend_mode not in EFFECT_BLEND_MODES:
            raise ValueError(f"Modo de mezcla no admitido: {blend_mode}.")
        if kind != "glow" and blend_mode != "screen":
            raise ValueError("Los modos de mezcla adicionales solo se aplican al efecto glow.")

        keyframes = tuple(self.keyframes)
        if any(not isinstance(frame, EffectKeyframe) for frame in keyframes):
            raise ValueError("El efecto contiene un fotograma de máscara no válido.")
        if keyframes and kind not in _MASK_EFFECT_KINDS:
            raise ValueError("Solo las máscaras geométricas admiten fotogramas clave de efecto.")
        keyframes = tuple(sorted(keyframes, key=lambda frame: frame.time_seconds))
        for index, frame in enumerate(keyframes):
            frame_unknown = sorted(set(frame.parameter_values) - set(specs))
            if frame_unknown:
                raise ValueError(
                    f"Parámetro no admitido para '{kind}' en su fotograma: {', '.join(frame_unknown)}."
                )
            for name, value in frame.parameter_values.items():
                minimum, maximum, _default = specs[name]
                if not minimum <= value <= maximum:
                    raise ValueError(
                        f"El parámetro '{name}' del fotograma debe estar entre {minimum:g} y {maximum:g}."
                    )
            if index and frame.time_seconds - keyframes[index - 1].time_seconds <= 1e-6:
                raise ValueError("Un efecto no puede contener dos fotogramas en el mismo instante.")

        object.__setattr__(self, "effect_id", effect_id)
        object.__setattr__(self, "kind", kind)
        object.__setattr__(self, "parameters", tuple(normalized))
        object.__setattr__(self, "enabled", bool(self.enabled))
        object.__setattr__(self, "blend_mode", blend_mode)
        object.__setattr__(self, "keyframes", keyframes)

    @property
    def parameter_values(self) -> dict[str, float]:
        return dict(self.parameters)

    def parameter_at(self, name: str, time_seconds: float) -> float:
        """Evalúa un parámetro animado con la curva del fotograma izquierdo."""
        base = self.parameter_values[name]
        frames = [
            frame for frame in self.keyframes
            if name in frame.parameter_values
        ]
        if not frames or time_seconds < frames[0].time_seconds:
            return base
        if time_seconds >= frames[-1].time_seconds:
            return frames[-1].parameter_values[name]
        for left, right in zip(frames, frames[1:]):
            if time_seconds <= right.time_seconds:
                progress = (
                    (time_seconds - left.time_seconds)
                    / (right.time_seconds - left.time_seconds)
                )
                progress = _curve_progress(progress, left.interpolation)
                start = left.parameter_values[name]
                end = right.parameter_values[name]
                return start + (end - start) * progress
        return frames[-1].parameter_values[name]

    def parameters_at(self, time_seconds: float) -> dict[str, float]:
        return {
            name: self.parameter_at(name, float(time_seconds))
            for name in self.parameter_values
        }

    @classmethod
    def from_mapping(cls, value: Mapping[str, Any]) -> "TimelineEffect":
        parameters = value.get("parameters", {})
        raw_keyframes = value.get("keyframes", [])
        if not isinstance(parameters, Mapping):
            raise ValueError("Los parámetros serializados del efecto no son válidos.")
        if (
            not isinstance(raw_keyframes, (list, tuple))
            or any(not isinstance(item, Mapping) for item in raw_keyframes)
        ):
            raise ValueError("La lista de fotogramas del efecto no es válida.")
        return cls(
            effect_id=value.get("effect_id", ""),
            kind=value.get("kind", ""),
            parameters=parameters,
            enabled=value.get("enabled", True),
            blend_mode=value.get("blend_mode", "screen"),
            keyframes=tuple(EffectKeyframe.from_mapping(item) for item in raw_keyframes),
        )

    def to_mapping(self) -> dict[str, Any]:
        return {
            "effect_id": self.effect_id,
            "kind": self.kind,
            "parameters": self.parameter_values,
            "enabled": self.enabled,
            "blend_mode": self.blend_mode,
            "keyframes": [frame.to_mapping() for frame in self.keyframes],
        }

@dataclass(frozen=True, slots=True)
class TimelineClip:
    """Instancia editable de un medio dentro de una pista."""

    clip_id: str
    asset_id: str
    track_id: str
    timeline_start: float
    source_start: float
    source_end: float
    playback_rate: float = 1.0
    enabled: bool = True
    label: str = ""
    position_x: float = 0.0
    position_y: float = 0.0
    scale_x: float = 1.0
    scale_y: float = 1.0
    rotation_degrees: float = 0.0
    opacity: float = 1.0
    keyframes: tuple[TransformKeyframe, ...] = field(default_factory=tuple)
    volume: float = 1.0
    fade_in_seconds: float = 0.0
    fade_out_seconds: float = 0.0
    audio_keyframes: tuple[AudioKeyframe, ...] = field(default_factory=tuple)
    audio_normalize: bool = False
    audio_target_lufs: float = -16.0
    audio_noise_reduction: float = 0.0
    voice_denoise_model_path: str = ""
    group_id: str = ""
    speed_keyframes: tuple[SpeedKeyframe, ...] = field(default_factory=tuple)
    exposure_ev: float = 0.0
    contrast: float = 1.0
    saturation: float = 1.0
    temperature: float = 0.0
    tint: float = 0.0
    highlights: float = 0.0
    shadows: float = 0.0
    effects: tuple[TimelineEffect, ...] = field(default_factory=tuple)

    def __post_init__(self) -> None:
        clip_id = _identifier(self.clip_id, "clip")
        asset_id = _identifier(self.asset_id, "medio del clip")
        track_id = _identifier(self.track_id, "pista del clip")
        timeline_start = _finite_number(self.timeline_start, "posición en la línea de tiempo", minimum=0.0)
        source_start = _finite_number(self.source_start, "entrada de fuente", minimum=0.0)
        source_end = _finite_number(self.source_end, "salida de fuente", minimum=0.0)
        playback_rate = _finite_number(self.playback_rate, "velocidad", minimum=0.0)
        position_x = _finite_number(self.position_x, "posición horizontal")
        position_y = _finite_number(self.position_y, "posición vertical")
        scale_x = _finite_number(self.scale_x, "escala horizontal", minimum=0.01)
        scale_y = _finite_number(self.scale_y, "escala vertical", minimum=0.01)
        rotation_degrees = _finite_number(self.rotation_degrees, "rotación")
        opacity = _finite_number(self.opacity, "opacidad", minimum=0.0)
        volume = _finite_number(self.volume, "volumen del clip", minimum=0.0)
        fade_in_seconds = _finite_number(
            self.fade_in_seconds, "fundido de entrada", minimum=0.0,
        )
        fade_out_seconds = _finite_number(
            self.fade_out_seconds, "fundido de salida", minimum=0.0,
        )
        audio_target_lufs = _finite_number(
            self.audio_target_lufs, "objetivo de normalización LUFS",
        )
        audio_noise_reduction = _finite_number(
            self.audio_noise_reduction, "reducción de ruido", minimum=0.0,
        )
        exposure_ev = _finite_number(self.exposure_ev, "exposición")
        contrast = _finite_number(self.contrast, "contraste", minimum=0.0)
        saturation = _finite_number(self.saturation, "saturación", minimum=0.0)
        temperature = _finite_number(self.temperature, "temperatura")
        tint = _finite_number(self.tint, "matiz")
        highlights = _finite_number(self.highlights, "luces")
        shadows = _finite_number(self.shadows, "sombras")
        if not -24.0 <= audio_target_lufs <= -9.0:
            raise ValueError("La normalización de audio debe estar entre -24 y -9 LUFS.")
        if audio_noise_reduction > 1.0:
            raise ValueError("La reducción de ruido debe estar entre 0 y 100 %.")
        if not -3.0 <= exposure_ev <= 3.0:
            raise ValueError("La exposición debe estar entre -3 y +3 EV.")
        if not 0.0 <= contrast <= 2.0 or not 0.0 <= saturation <= 2.0:
            raise ValueError("Contraste y saturación deben estar entre 0 y 200 %.")
        if any(not -100.0 <= value <= 100.0 for value in (
            temperature, tint, highlights, shadows,
        )):
            raise ValueError("Temperatura, matiz, luces y sombras deben estar entre -100 y +100.")
        voice_denoise_model_path = str(self.voice_denoise_model_path or "").strip()
        group_id = str(self.group_id or "").strip()
        if len(group_id) > 128:
            raise ValueError("El identificador de grupo no puede superar 128 caracteres.")
        if volume > 1.0:
            raise ValueError("El volumen del clip debe estar entre 0 y 100 %.")
        if abs(position_x) > 20000 or abs(position_y) > 20000:
            raise ValueError("La posición del clip debe estar entre -20000 y 20000 píxeles.")
        if scale_x > 10 or scale_y > 10:
            raise ValueError("La escala del clip debe estar entre 1 % y 1000 %.")
        if abs(rotation_degrees) > 3600:
            raise ValueError("La rotación del clip debe estar entre -3600° y 3600°.")
        if opacity > 1:
            raise ValueError("La opacidad debe estar entre 0 y 1.")
        if source_end <= source_start:
            raise ValueError("La salida de fuente debe ser posterior a la entrada.")
        if not 0.1 <= playback_rate <= 16.0:
            raise ValueError("La velocidad del clip debe estar entre 0.1x y 16x.")
        object.__setattr__(self, "clip_id", clip_id)
        object.__setattr__(self, "asset_id", asset_id)
        object.__setattr__(self, "track_id", track_id)
        object.__setattr__(self, "timeline_start", timeline_start)
        object.__setattr__(self, "source_start", source_start)
        object.__setattr__(self, "source_end", source_end)
        object.__setattr__(self, "playback_rate", playback_rate)
        object.__setattr__(self, "position_x", position_x)
        object.__setattr__(self, "position_y", position_y)
        object.__setattr__(self, "scale_x", scale_x)
        object.__setattr__(self, "scale_y", scale_y)
        object.__setattr__(self, "rotation_degrees", rotation_degrees)
        keyframes = tuple(self.keyframes)
        if any(not isinstance(frame, TransformKeyframe) for frame in keyframes):
            raise ValueError("El clip contiene un fotograma clave no válido.")
        keyframes = tuple(sorted(keyframes, key=lambda frame: frame.time_seconds))
        speed_keyframes = tuple(self.speed_keyframes)
        if any(not isinstance(frame, SpeedKeyframe) for frame in speed_keyframes):
            raise ValueError("El clip contiene un punto de velocidad no válido.")
        speed_keyframes = tuple(sorted(
            speed_keyframes, key=lambda frame: frame.time_seconds,
        ))
        object.__setattr__(self, "speed_keyframes", speed_keyframes)
        source_duration = source_end - source_start
        for index, frame in enumerate(speed_keyframes):
            if frame.time_seconds > source_duration + 1e-6:
                raise ValueError("Un punto de velocidad supera la duración de fuente del clip.")
            if index and frame.time_seconds - speed_keyframes[index - 1].time_seconds <= 1e-6:
                raise ValueError("Un clip no puede contener dos puntos de velocidad en el mismo instante.")
        clip_duration = _integrate_speed_curve(
            0.0, source_duration, playback_rate, speed_keyframes,
        )
        for index, frame in enumerate(keyframes):
            if frame.time_seconds > clip_duration + 1e-6:
                raise ValueError("Un fotograma clave supera la duración del clip.")
            if index and frame.time_seconds - keyframes[index - 1].time_seconds <= 1e-6:
                raise ValueError("Un clip no puede contener dos fotogramas clave en el mismo instante.")
        if fade_in_seconds + fade_out_seconds > clip_duration + 1e-6:
            raise ValueError("Los fundidos de audio combinados no pueden superar la duración del clip.")
        audio_keyframes = tuple(self.audio_keyframes)
        if any(not isinstance(frame, AudioKeyframe) for frame in audio_keyframes):
            raise ValueError("El clip contiene un fotograma de audio no válido.")
        audio_keyframes = tuple(sorted(audio_keyframes, key=lambda frame: frame.time_seconds))
        for index, frame in enumerate(audio_keyframes):
            if frame.time_seconds > clip_duration + 1e-6:
                raise ValueError("Un fotograma de audio supera la duración del clip.")
            if index and frame.time_seconds - audio_keyframes[index - 1].time_seconds <= 1e-6:
                raise ValueError("Un clip no puede contener dos fotogramas de audio en el mismo instante.")
        object.__setattr__(self, "opacity", opacity)
        object.__setattr__(self, "exposure_ev", exposure_ev)
        object.__setattr__(self, "contrast", contrast)
        object.__setattr__(self, "saturation", saturation)
        object.__setattr__(self, "temperature", temperature)
        object.__setattr__(self, "tint", tint)
        object.__setattr__(self, "highlights", highlights)
        object.__setattr__(self, "shadows", shadows)
        object.__setattr__(self, "keyframes", keyframes)
        object.__setattr__(self, "volume", volume)
        object.__setattr__(self, "fade_in_seconds", fade_in_seconds)
        object.__setattr__(self, "fade_out_seconds", fade_out_seconds)
        object.__setattr__(self, "audio_keyframes", audio_keyframes)
        object.__setattr__(self, "audio_normalize", bool(self.audio_normalize))
        object.__setattr__(self, "audio_target_lufs", audio_target_lufs)
        object.__setattr__(self, "audio_noise_reduction", audio_noise_reduction)
        object.__setattr__(self, "voice_denoise_model_path", voice_denoise_model_path)
        object.__setattr__(self, "group_id", group_id)
        effects = tuple(self.effects)
        if any(not isinstance(effect, TimelineEffect) for effect in effects):
            raise ValueError("El clip contiene un efecto no válido.")
        effect_ids = [effect.effect_id for effect in effects]
        if len(effect_ids) != len(set(effect_ids)):
            raise ValueError("Un clip no puede contener identificadores de efecto duplicados.")
        for effect in effects:
            if any(frame.time_seconds > clip_duration + 1e-6 for frame in effect.keyframes):
                raise ValueError("Un fotograma clave de efecto supera la duración del clip.")
        object.__setattr__(self, "effects", effects)
        object.__setattr__(self, "enabled", bool(self.enabled))
        object.__setattr__(self, "label", str(self.label or "").strip())

    @property
    def duration(self) -> float:
        return _integrate_speed_curve(
            0.0, self.source_end - self.source_start,
            self.playback_rate, self.speed_keyframes,
        )

    @property
    def has_color_grading(self) -> bool:
        return any((
            abs(self.exposure_ev) > 1e-9,
            abs(self.contrast - 1.0) > 1e-9,
            abs(self.saturation - 1.0) > 1e-9,
            abs(self.temperature) > 1e-9,
            abs(self.tint) > 1e-9,
            abs(self.highlights) > 1e-9,
            abs(self.shadows) > 1e-9,
        ))

    def playback_rate_at_source_offset(self, source_offset: float) -> float:
        offset = min(
            self.source_end - self.source_start,
            max(0.0, float(source_offset)),
        )
        return _speed_rate_at(offset, self.playback_rate, self.speed_keyframes)

    def timeline_time_at_source_offset(self, source_offset: float) -> float:
        offset = min(
            self.source_end - self.source_start,
            max(0.0, float(source_offset)),
        )
        return _integrate_speed_curve(
            0.0, offset, self.playback_rate, self.speed_keyframes,
        )

    def source_offset_at_timeline_time(self, time_seconds: float) -> float:
        target = min(self.duration, max(0.0, float(time_seconds)))
        source_duration = self.source_end - self.source_start
        if target <= 1e-12:
            return 0.0
        if target >= self.duration - 1e-12:
            return source_duration
        if not self.speed_keyframes:
            return min(source_duration, target * self.playback_rate)
        low = 0.0
        high = self.source_end - self.source_start
        for _ in range(42):
            middle = (low + high) / 2.0
            if self.timeline_time_at_source_offset(middle) < target:
                low = middle
            else:
                high = middle
        return (low + high) / 2.0

    def source_position_at_elapsed(self, time_seconds: float) -> float:
        return self.source_start + self.source_offset_at_timeline_time(time_seconds)

    def speed_rate_at_elapsed(self, time_seconds: float) -> float:
        offset = self.source_offset_at_timeline_time(time_seconds)
        return self.playback_rate_at_source_offset(offset)

    def speed_profile_sections(
        self, *, samples_per_curve: int = 12,
    ) -> tuple[tuple[float, float, float, float], ...]:
        """Devuelve (fuente inicial, final, inicio local, velocidad media)."""
        source_duration = self.source_end - self.source_start
        if not self.speed_keyframes:
            return ((0.0, source_duration, 0.0, self.playback_rate),)
        boundaries = sorted({
            0.0,
            source_duration,
            *(frame.time_seconds for frame in self.speed_keyframes),
        })
        result: list[tuple[float, float, float, float]] = []
        local_start = 0.0
        for curve_start, curve_end in zip(boundaries, boundaries[1:]):
            if curve_end - curve_start <= 1e-8:
                continue
            contains_curve = any(
                curve_start - 1e-6 <= frame.time_seconds <= curve_end + 1e-6
                for frame in self.speed_keyframes
            )
            sample_count = (
                max(1, int(samples_per_curve))
                if contains_curve and samples_per_curve > 1 else 1
            )
            for index in range(sample_count):
                source_a = curve_start + (curve_end - curve_start) * index / sample_count
                source_b = curve_start + (curve_end - curve_start) * (index + 1) / sample_count
                elapsed = _integrate_speed_curve(
                    source_a, source_b, self.playback_rate,
                    self.speed_keyframes,
                )
                if elapsed <= 1e-9:
                    continue
                average_rate = (source_b - source_a) / elapsed
                result.append((source_a, source_b, local_start, average_rate))
                local_start += elapsed
        return tuple(result)

    @property
    def timeline_end(self) -> float:
        return self.timeline_start + self.duration

    def audio_volume_at(self, time_seconds: float) -> float:
        """Evalúa el volumen en el tiempo local del clip con interpolación suave."""
        current_time = _finite_number(
            time_seconds, "tiempo de evaluación de audio", minimum=0.0,
        )
        current_time = min(current_time, self.duration)
        if not self.audio_keyframes or current_time < self.audio_keyframes[0].time_seconds:
            return self.volume
        matching = next(
            (
                frame for frame in self.audio_keyframes
                if math.isclose(frame.time_seconds, current_time, abs_tol=1e-9)
            ),
            None,
        )
        if matching is not None:
            return matching.volume
        for left, right in zip(self.audio_keyframes, self.audio_keyframes[1:]):
            if current_time <= right.time_seconds:
                progress = (
                    (current_time - left.time_seconds)
                    / (right.time_seconds - left.time_seconds)
                )
                if left.interpolation == "ease_in":
                    progress *= progress
                elif left.interpolation == "ease_out":
                    progress = 1.0 - (1.0 - progress) ** 2
                elif left.interpolation == "ease_in_out":
                    progress = (
                        2.0 * progress * progress
                        if progress < 0.5
                        else 1.0 - 2.0 * (1.0 - progress) ** 2
                    )
                return left.volume + (right.volume - left.volume) * progress
        return self.audio_keyframes[-1].volume

    def audio_gain_at(
        self, time_seconds: float, *, track_volume: float = 1.0, muted: bool = False,
    ) -> float:
        """Devuelve la ganancia lineal efectiva, incluidos fundidos y silencio."""
        if muted:
            return 0.0
        current_time = min(self.duration, max(0.0, float(time_seconds)))
        gain = self.audio_volume_at(current_time) * min(1.0, max(0.0, float(track_volume)))
        if self.fade_in_seconds > 0.0:
            gain *= min(1.0, current_time / self.fade_in_seconds)
        if self.fade_out_seconds > 0.0:
            remaining = self.duration - current_time
            gain *= min(1.0, max(0.0, remaining / self.fade_out_seconds))
        return min(1.0, max(0.0, gain))

    def transform_at(self, time_seconds: float) -> TransformKeyframe:
        """Evalúa la transformación con la curva definida en el keyframe inicial."""
        current_time = _finite_number(time_seconds, "tiempo de evaluación", minimum=0.0)
        current_time = min(current_time, self.duration)
        base = (
            self.position_x, self.position_y, self.scale_x,
            self.scale_y, self.rotation_degrees, self.opacity,
        )
        if not self.keyframes:
            return TransformKeyframe(current_time, *base)
        if current_time < self.keyframes[0].time_seconds:
            return TransformKeyframe(current_time, *base)
        matching = next(
            (
                frame for frame in self.keyframes
                if math.isclose(frame.time_seconds, current_time, abs_tol=1e-9)
            ),
            None,
        )
        if matching is not None:
            return matching

        properties = (
            "position_x", "position_y", "scale_x",
            "scale_y", "rotation_degrees", "opacity",
        )
        for left, right in zip(self.keyframes, self.keyframes[1:]):
            if current_time <= right.time_seconds:
                span = right.time_seconds - left.time_seconds
                progress = (current_time - left.time_seconds) / span
                if left.interpolation == "ease_in":
                    progress *= progress
                elif left.interpolation == "ease_out":
                    progress = 1.0 - (1.0 - progress) ** 2
                elif left.interpolation == "ease_in_out":
                    progress = (
                        2.0 * progress * progress
                        if progress < 0.5
                        else 1.0 - 2.0 * (1.0 - progress) ** 2
                    )
                values = tuple(
                    getattr(left, name)
                    + (getattr(right, name) - getattr(left, name)) * progress
                    for name in properties
                )
                return TransformKeyframe(
                    current_time, *values,
                    interpolation=left.interpolation,
                )

        last = self.keyframes[-1]
        return TransformKeyframe(
            current_time,
            last.position_x, last.position_y, last.scale_x,
            last.scale_y, last.rotation_degrees, last.opacity,
            interpolation=last.interpolation,
        )

    @classmethod
    def from_mapping(cls, value: Mapping[str, Any]) -> "TimelineClip":
        raw_keyframes = value.get("keyframes", [])
        raw_audio_keyframes = value.get("audio_keyframes", [])
        raw_speed_keyframes = value.get("speed_keyframes", [])
        raw_effects = value.get("effects", [])
        if (
            not isinstance(raw_keyframes, (list, tuple))
            or any(not isinstance(item, Mapping) for item in raw_keyframes)
        ):
            raise ValueError("La lista de fotogramas clave del clip no es válida.")
        if (
            not isinstance(raw_audio_keyframes, (list, tuple))
            or any(not isinstance(item, Mapping) for item in raw_audio_keyframes)
        ):
            raise ValueError("La lista de fotogramas de audio no es válida.")
        if (
            not isinstance(raw_speed_keyframes, (list, tuple))
            or any(not isinstance(item, Mapping) for item in raw_speed_keyframes)
        ):
            raise ValueError("La lista de puntos de velocidad no es válida.")
        if (
            not isinstance(raw_effects, (list, tuple))
            or any(not isinstance(item, Mapping) for item in raw_effects)
        ):
            raise ValueError("La pila de efectos del clip no es válida.")
        return cls(
            clip_id=value.get("clip_id", ""),
            asset_id=value.get("asset_id", ""),
            track_id=value.get("track_id", ""),
            timeline_start=value.get("timeline_start", 0.0),
            source_start=value.get("source_start", 0.0),
            source_end=value.get("source_end", 0.0),
            playback_rate=value.get("playback_rate", 1.0),
            speed_keyframes=tuple(
                SpeedKeyframe.from_mapping(item)
                for item in raw_speed_keyframes
            ),
            enabled=value.get("enabled", True),
            label=value.get("label", ""),
            position_x=value.get("position_x", 0.0),
            position_y=value.get("position_y", 0.0),
            scale_x=value.get("scale_x", 1.0),
            scale_y=value.get("scale_y", 1.0),
            rotation_degrees=value.get("rotation_degrees", 0.0),
            opacity=value.get("opacity", 1.0),
            keyframes=tuple(TransformKeyframe.from_mapping(item) for item in raw_keyframes),
            volume=value.get("volume", 1.0),
            fade_in_seconds=value.get("fade_in_seconds", 0.0),
            fade_out_seconds=value.get("fade_out_seconds", 0.0),
            audio_keyframes=tuple(
                AudioKeyframe.from_mapping(item) for item in raw_audio_keyframes
            ),
            audio_normalize=value.get("audio_normalize", False),
            audio_target_lufs=value.get("audio_target_lufs", -16.0),
            audio_noise_reduction=value.get("audio_noise_reduction", 0.0),
            voice_denoise_model_path=value.get("voice_denoise_model_path", ""),
            group_id=value.get("group_id", ""),
            exposure_ev=value.get("exposure_ev", 0.0),
            contrast=value.get("contrast", 1.0),
            saturation=value.get("saturation", 1.0),
            temperature=value.get("temperature", 0.0),
            tint=value.get("tint", 0.0),
            highlights=value.get("highlights", 0.0),
            shadows=value.get("shadows", 0.0),
            effects=tuple(TimelineEffect.from_mapping(item) for item in raw_effects),
        )

    def to_mapping(self) -> dict[str, Any]:
        return {
            "clip_id": self.clip_id,
            "asset_id": self.asset_id,
            "track_id": self.track_id,
            "timeline_start": self.timeline_start,
            "source_start": self.source_start,
            "source_end": self.source_end,
            "playback_rate": self.playback_rate,
            "speed_keyframes": [
                frame.to_mapping() for frame in self.speed_keyframes
            ],
            "enabled": self.enabled,
            "label": self.label,
            "position_x": self.position_x,
            "position_y": self.position_y,
            "scale_x": self.scale_x,
            "scale_y": self.scale_y,
            "rotation_degrees": self.rotation_degrees,
            "opacity": self.opacity,
            "keyframes": [frame.to_mapping() for frame in self.keyframes],
            "volume": self.volume,
            "fade_in_seconds": self.fade_in_seconds,
            "fade_out_seconds": self.fade_out_seconds,
            "audio_keyframes": [
                frame.to_mapping() for frame in self.audio_keyframes
            ],
            "audio_normalize": self.audio_normalize,
            "audio_target_lufs": self.audio_target_lufs,
            "audio_noise_reduction": self.audio_noise_reduction,
            "voice_denoise_model_path": self.voice_denoise_model_path,
            "group_id": self.group_id,
            "exposure_ev": self.exposure_ev,
            "contrast": self.contrast,
            "saturation": self.saturation,
            "temperature": self.temperature,
            "tint": self.tint,
            "highlights": self.highlights,
            "shadows": self.shadows,
            "effects": [effect.to_mapping() for effect in self.effects],
        }


@dataclass(frozen=True, slots=True)
class TimelineTrack:
    """Pista independiente de vídeo, audio, superposición o subtítulos."""

    track_id: str
    name: str
    kind: str
    order: int
    clips: tuple[TimelineClip, ...] = field(default_factory=tuple)
    muted: bool = False
    hidden: bool = False
    locked: bool = False
    volume: float = 1.0
    audio_role: str = "standard"
    ducking_enabled: bool = False
    ducking_threshold: float = 0.025
    ducking_ratio: float = 5.0
    ducking_attenuation_db: float = 12.0
    ducking_attack_ms: int = 24
    ducking_release_ms: int = 440

    def __post_init__(self) -> None:
        track_id = _identifier(self.track_id, "pista")
        name = str(self.name or "").strip()
        kind = str(self.kind or "").strip().lower()
        if not name:
            raise ValueError("La pista debe tener un nombre.")
        if kind not in TRACK_TYPES:
            raise ValueError(f"Tipo de pista no admitido: {kind}.")
        clips = tuple(self.clips)
        if any(not isinstance(clip, TimelineClip) for clip in clips):
            raise ValueError("La pista contiene un clip no válido.")
        volume = _finite_number(self.volume, "volumen de pista", minimum=0.0)
        audio_role = str(self.audio_role or "standard").strip().lower()
        ducking_threshold = _finite_number(
            self.ducking_threshold, "umbral de ducking", minimum=0.001,
        )
        ducking_ratio = _finite_number(
            self.ducking_ratio, "ratio de ducking", minimum=1.0,
        )
        ducking_attenuation_db = _finite_number(
            self.ducking_attenuation_db, "atenuación de ducking", minimum=0.0,
        )
        try:
            ducking_attack_ms = int(self.ducking_attack_ms)
            ducking_release_ms = int(self.ducking_release_ms)
        except (TypeError, ValueError, OverflowError) as exc:
            raise ValueError("Los tiempos de ataque/liberación del ducking no son válidos.") from exc
        if audio_role not in {"standard", "voice", "music", "effects"}:
            raise ValueError("El rol de audio debe ser general, voz, música o efectos.")
        if not 0.001 <= ducking_threshold <= 0.2:
            raise ValueError("El umbral de ducking debe estar entre 0.001 y 0.2.")
        if ducking_ratio > 20.0:
            raise ValueError("El ratio de ducking no puede superar 20:1.")
        if ducking_attenuation_db > 30.0:
            raise ValueError("La atenuación de ducking no puede superar 30 dB.")
        if not 1 <= ducking_attack_ms <= 1000:
            raise ValueError("El ataque de ducking debe estar entre 1 y 1000 ms.")
        if not 10 <= ducking_release_ms <= 5000:
            raise ValueError("La liberación de ducking debe estar entre 10 y 5000 ms.")
        if volume > 1.0:
            raise ValueError("El volumen de la pista debe estar entre 0 y 100 %.")
        if any(clip.track_id != track_id for clip in clips):
            raise ValueError("Cada clip debe referenciar la pista que lo contiene.")
        clip_ids = [clip.clip_id for clip in clips]
        if len(clip_ids) != len(set(clip_ids)):
            raise ValueError("Una pista no puede contener identificadores de clip duplicados.")
        object.__setattr__(self, "track_id", track_id)
        object.__setattr__(self, "name", name)
        object.__setattr__(self, "kind", kind)
        object.__setattr__(self, "order", int(self.order))
        object.__setattr__(self, "clips", clips)
        object.__setattr__(self, "muted", bool(self.muted))
        object.__setattr__(self, "hidden", bool(self.hidden))
        object.__setattr__(self, "locked", bool(self.locked))
        object.__setattr__(self, "volume", volume)
        object.__setattr__(self, "audio_role", audio_role)
        object.__setattr__(self, "ducking_enabled", bool(self.ducking_enabled))
        object.__setattr__(self, "ducking_threshold", ducking_threshold)
        object.__setattr__(self, "ducking_ratio", ducking_ratio)
        object.__setattr__(self, "ducking_attenuation_db", ducking_attenuation_db)
        object.__setattr__(self, "ducking_attack_ms", ducking_attack_ms)
        object.__setattr__(self, "ducking_release_ms", ducking_release_ms)

    @classmethod
    def from_mapping(cls, value: Mapping[str, Any]) -> "TimelineTrack":
        raw_clips = value.get("clips", [])
        if not isinstance(raw_clips, (list, tuple)) or any(not isinstance(item, Mapping) for item in raw_clips):
            raise ValueError("La lista de clips de una pista no es válida.")
        return cls(
            track_id=value.get("track_id", ""),
            name=value.get("name", ""),
            kind=value.get("kind", "video"),
            order=value.get("order", 0),
            clips=tuple(TimelineClip.from_mapping(item) for item in raw_clips),
            muted=value.get("muted", False),
            hidden=value.get("hidden", False),
            locked=value.get("locked", False),
            volume=value.get("volume", 1.0),
            audio_role=value.get("audio_role", "standard"),
            ducking_enabled=value.get("ducking_enabled", False),
            ducking_threshold=value.get("ducking_threshold", 0.025),
            ducking_ratio=value.get("ducking_ratio", 5.0),
            ducking_attenuation_db=value.get("ducking_attenuation_db", 12.0),
            ducking_attack_ms=value.get("ducking_attack_ms", 24),
            ducking_release_ms=value.get("ducking_release_ms", 440),
        )

    def to_mapping(self) -> dict[str, Any]:
        return {
            "track_id": self.track_id,
            "name": self.name,
            "kind": self.kind,
            "order": self.order,
            "clips": [clip.to_mapping() for clip in self.clips],
            "muted": self.muted,
            "hidden": self.hidden,
            "locked": self.locked,
            "volume": self.volume,
            "audio_role": self.audio_role,
            "ducking_enabled": self.ducking_enabled,
            "ducking_threshold": self.ducking_threshold,
            "ducking_ratio": self.ducking_ratio,
            "ducking_attenuation_db": self.ducking_attenuation_db,
            "ducking_attack_ms": self.ducking_attack_ms,
            "ducking_release_ms": self.ducking_release_ms,
        }


@dataclass(frozen=True, slots=True)
class TimelineMarker:
    """Referencia temporal nombrada dentro de la composición."""

    marker_id: str
    time_seconds: float
    label: str = "Marcador"

    def __post_init__(self) -> None:
        marker_id = _identifier(self.marker_id, "marcador")
        time_seconds = _finite_number(
            self.time_seconds, "tiempo del marcador", minimum=0.0,
        )
        label = str(self.label or "").strip() or "Marcador"
        if len(label) > 80:
            raise ValueError("El nombre del marcador no puede superar 80 caracteres.")
        object.__setattr__(self, "marker_id", marker_id)
        object.__setattr__(self, "time_seconds", time_seconds)
        object.__setattr__(self, "label", label)

    @classmethod
    def from_mapping(cls, value: Mapping[str, Any]) -> "TimelineMarker":
        return cls(
            marker_id=value.get("marker_id", ""),
            time_seconds=value.get("time_seconds", 0.0),
            label=value.get("label", "Marcador"),
        )

    def to_mapping(self) -> dict[str, Any]:
        return {
            "marker_id": self.marker_id,
            "time_seconds": self.time_seconds,
            "label": self.label,
        }


@dataclass(frozen=True, slots=True)
class TimelineTransition:
    """Disolución no destructiva entre dos clips visuales adyacentes."""

    transition_id: str
    from_clip_id: str
    to_clip_id: str
    kind: str = "crossfade"
    duration_seconds: float = 0.5

    def __post_init__(self) -> None:
        transition_id = _identifier(self.transition_id, "transición")
        from_clip_id = _identifier(self.from_clip_id, "clip de origen")
        to_clip_id = _identifier(self.to_clip_id, "clip de destino")
        kind = str(self.kind or "").strip().lower()
        if from_clip_id == to_clip_id:
            raise ValueError("Una transición necesita dos clips diferentes.")
        if kind != "crossfade":
            raise ValueError(f"Tipo de transición no admitido: {kind}.")
        duration = _finite_number(
            self.duration_seconds, "duración de la transición", minimum=0.0,
        )
        if duration <= 0.0 or duration > 10.0:
            raise ValueError("La duración de la transición debe estar entre 0 y 10 segundos.")
        object.__setattr__(self, "transition_id", transition_id)
        object.__setattr__(self, "from_clip_id", from_clip_id)
        object.__setattr__(self, "to_clip_id", to_clip_id)
        object.__setattr__(self, "kind", kind)
        object.__setattr__(self, "duration_seconds", duration)

    @classmethod
    def from_mapping(cls, value: Mapping[str, Any]) -> "TimelineTransition":
        return cls(
            transition_id=value.get("transition_id", ""),
            from_clip_id=value.get("from_clip_id", ""),
            to_clip_id=value.get("to_clip_id", ""),
            kind=value.get("kind", "crossfade"),
            duration_seconds=value.get("duration_seconds", 0.5),
        )

    def to_mapping(self) -> dict[str, Any]:
        return {
            "transition_id": self.transition_id,
            "from_clip_id": self.from_clip_id,
            "to_clip_id": self.to_clip_id,
            "kind": self.kind,
            "duration_seconds": self.duration_seconds,
        }


@dataclass(frozen=True, slots=True)
class TimelineDocument:
    """Documento de montaje con referencias a fuentes y operaciones reversibles."""

    name: str
    width: int = 1920
    height: int = 1080
    frame_rate: float = 30.0
    assets: tuple[TimelineAsset, ...] = field(default_factory=tuple)
    tracks: tuple[TimelineTrack, ...] = field(default_factory=tuple)
    schema_version: int = 1
    markers: tuple[TimelineMarker, ...] = field(default_factory=tuple)
    transitions: tuple[TimelineTransition, ...] = field(default_factory=tuple)

    def __post_init__(self) -> None:
        name = str(self.name or "").strip()
        if not name:
            raise ValueError("La línea de tiempo debe tener un nombre.")
        width, height = int(self.width), int(self.height)
        if width <= 0 or height <= 0:
            raise ValueError("La resolución de la línea de tiempo debe ser positiva.")
        frame_rate = _finite_number(self.frame_rate, "frecuencia de fotogramas", minimum=0.0)
        if not 1.0 <= frame_rate <= 240.0:
            raise ValueError("La frecuencia de fotogramas debe estar entre 1 y 240 FPS.")
        assets, tracks = tuple(self.assets), tuple(self.tracks)
        markers = tuple(self.markers)
        transitions = tuple(self.transitions)
        if any(not isinstance(transition, TimelineTransition) for transition in transitions):
            raise ValueError("La línea de tiempo contiene una transición no válida.")
        if any(not isinstance(marker, TimelineMarker) for marker in markers):
            raise ValueError("La línea de tiempo contiene un marcador no válido.")
        marker_ids = [marker.marker_id for marker in markers]
        if len(marker_ids) != len(set(marker_ids)):
            raise ValueError("La línea de tiempo no puede contener marcadores duplicados.")
        markers = tuple(sorted(markers, key=lambda marker: (marker.time_seconds, marker.marker_id)))
        if any(not isinstance(asset, TimelineAsset) for asset in assets):
            raise ValueError("La biblioteca contiene un medio no válido.")
        if any(not isinstance(track, TimelineTrack) for track in tracks):
            raise ValueError("La línea de tiempo contiene una pista no válida.")
        asset_ids = [asset.asset_id for asset in assets]
        track_ids = [track.track_id for track in tracks]
        clip_ids = [clip.clip_id for track in tracks for clip in track.clips]
        if len(asset_ids) != len(set(asset_ids)):
            raise ValueError("La biblioteca no puede contener identificadores de medio duplicados.")
        if len(track_ids) != len(set(track_ids)):
            raise ValueError("La línea de tiempo no puede contener pistas duplicadas.")
        if len(clip_ids) != len(set(clip_ids)):
            raise ValueError("La línea de tiempo no puede contener identificadores de clip duplicados.")
        assets_by_id = {asset.asset_id: asset for asset in assets}
        tracks_by_id = {track.track_id: track for track in tracks}
        clips_by_id = {
            clip.clip_id: clip for track in tracks for clip in track.clips
        }
        transition_ids = [transition.transition_id for transition in transitions]
        transition_pairs = [
            (transition.from_clip_id, transition.to_clip_id)
            for transition in transitions
        ]
        if len(transition_ids) != len(set(transition_ids)):
            raise ValueError("La línea de tiempo no puede contener transiciones duplicadas.")
        if len(transition_pairs) != len(set(transition_pairs)):
            raise ValueError("No se puede repetir una transición entre los mismos clips.")
        transition_clip_ids: set[str] = set()
        for transition in transitions:
            outgoing = clips_by_id.get(transition.from_clip_id)
            incoming = clips_by_id.get(transition.to_clip_id)
            if outgoing is None or incoming is None:
                raise ValueError("La transición referencia un clip inexistente.")
            if outgoing.clip_id in transition_clip_ids or incoming.clip_id in transition_clip_ids:
                raise ValueError("Un clip solo puede participar en una transición en esta versión.")
            transition_clip_ids.update((outgoing.clip_id, incoming.clip_id))
            if outgoing.asset_id not in assets_by_id or incoming.asset_id not in assets_by_id:
                raise ValueError("La transición referencia un medio inexistente.")
            if outgoing.track_id != incoming.track_id:
                raise ValueError("Los clips de una transición deben pertenecer a la misma pista.")
            transition_track = tracks_by_id[outgoing.track_id]
            if transition_track.kind not in {"video", "overlay"}:
                raise ValueError("Las transiciones solo se admiten entre clips de vídeo o imagen.")
            if (
                assets_by_id[outgoing.asset_id].media_type not in {"video", "image"}
                or assets_by_id[incoming.asset_id].media_type not in {"video", "image"}
            ):
                raise ValueError("La transición necesita dos clips visuales.")
            if outgoing.timeline_start >= incoming.timeline_start:
                raise ValueError("El clip de destino debe comenzar después del clip de origen.")
            if transition.duration_seconds + 1e-6 < 1.0 / frame_rate:
                raise ValueError("La transición debe durar al menos un fotograma.")
            minimum_clip_duration = min(outgoing.duration, incoming.duration)
            maximum_transition_duration = minimum_clip_duration - (1.0 / frame_rate)
            if transition.duration_seconds > maximum_transition_duration + 1e-6:
                raise ValueError("La transición debe dejar al menos un fotograma visible de cada clip.")
            overlap = outgoing.timeline_end - incoming.timeline_start
            if not math.isclose(
                overlap, transition.duration_seconds, rel_tol=0.0, abs_tol=1e-4,
            ):
                raise ValueError("La duración de la transición debe coincidir con el solapamiento de clips.")
            ordered = sorted(
                transition_track.clips,
                key=lambda clip: (clip.timeline_start, clip.clip_id),
            )
            outgoing_index = next(
                index for index, clip in enumerate(ordered)
                if clip.clip_id == outgoing.clip_id
            )
            if (
                outgoing_index + 1 >= len(ordered)
                or ordered[outgoing_index + 1].clip_id != incoming.clip_id
            ):
                raise ValueError("Una transición solo puede unir clips visuales adyacentes.")
        for track in tracks:
            for clip in track.clips:
                asset = assets_by_id.get(clip.asset_id)
                if asset is None:
                    raise ValueError(f"El clip '{clip.clip_id}' referencia un medio inexistente.")
                if clip.effects and asset.media_type not in {"video", "image"}:
                    raise ValueError("Los efectos visuales solo se admiten en clips de vídeo e imágenes.")
                if asset.media_type not in TRACK_MEDIA_TYPES[track.kind]:
                    raise ValueError(
                        f"El medio '{asset.asset_id}' no es compatible con la pista '{track.name}'."
                    )
                if asset.duration_seconds is not None and clip.source_end > asset.duration_seconds + 1e-6:
                    raise ValueError(f"El clip '{clip.clip_id}' excede la duración de su medio.")
        if type(self.schema_version) is not int or self.schema_version != 1:
            raise ValueError("La versión de línea de tiempo no es compatible.")
        version = self.schema_version
        object.__setattr__(self, "name", name)
        object.__setattr__(self, "width", width)
        object.__setattr__(self, "height", height)
        object.__setattr__(self, "frame_rate", frame_rate)
        object.__setattr__(self, "assets", assets)
        object.__setattr__(self, "tracks", tracks)
        object.__setattr__(self, "schema_version", version)
        object.__setattr__(self, "markers", markers)
        object.__setattr__(self, "transitions", transitions)

    @property
    def duration(self) -> float:
        return max(
            (clip.timeline_end for track in self.tracks for clip in track.clips if clip.enabled),
            default=0.0,
        )

    @classmethod
    def empty(
        cls, name: str = "Proyecto", *, width: int = 1920,
        height: int = 1080, frame_rate: float = 30.0,
    ) -> "TimelineDocument":
        return cls(
            name=name, width=width, height=height, frame_rate=frame_rate,
            tracks=(
                TimelineTrack("video-1", "Vídeo 1", "video", 0),
                TimelineTrack("audio-1", "Audio 1", "audio", 1),
            ),
        )

    @classmethod
    def from_payload(cls, value: Mapping[str, Any]) -> "TimelineDocument":
        if not isinstance(value, Mapping):
            raise ValueError("El documento de línea de tiempo no es válido.")
        if value.get("format") != "riluma-timeline":
            raise ValueError("El archivo no tiene el formato de línea de tiempo de Riluma.")
        raw_assets, raw_tracks = value.get("assets", []), value.get("tracks", [])
        raw_markers = value.get("markers", [])
        raw_transitions = value.get("transitions", [])
        if (
            not isinstance(raw_assets, (list, tuple))
            or not isinstance(raw_tracks, (list, tuple))
            or not isinstance(raw_markers, (list, tuple))
            or not isinstance(raw_transitions, (list, tuple))
            or any(not isinstance(item, Mapping) for item in raw_assets)
            or any(not isinstance(item, Mapping) for item in raw_tracks)
            or any(not isinstance(item, Mapping) for item in raw_markers)
            or any(not isinstance(item, Mapping) for item in raw_transitions)
        ):
            raise ValueError("La biblioteca, las pistas, los marcadores o las transiciones de la línea de tiempo no son válidos.")
        return cls(
            name=value.get("name", "Proyecto"),
            width=value.get("width", 1920),
            height=value.get("height", 1080),
            frame_rate=value.get("frame_rate", 30.0),
            assets=tuple(TimelineAsset.from_mapping(item) for item in raw_assets),
            tracks=tuple(TimelineTrack.from_mapping(item) for item in raw_tracks),
            schema_version=value.get("schema_version", 1),
            markers=tuple(TimelineMarker.from_mapping(item) for item in raw_markers),
            transitions=tuple(TimelineTransition.from_mapping(item) for item in raw_transitions),
        )

    def to_payload(self) -> dict[str, Any]:
        return {
            "format": "riluma-timeline",
            "schema_version": self.schema_version,
            "name": self.name,
            "width": self.width,
            "height": self.height,
            "frame_rate": self.frame_rate,
            "assets": [asset.to_mapping() for asset in self.assets],
            "tracks": [track.to_mapping() for track in self.tracks],
            "markers": [marker.to_mapping() for marker in self.markers],
            "transitions": [transition.to_mapping() for transition in self.transitions],
        }


__all__ = [
    "ASSET_TYPES", "TRACK_TYPES", "TRACK_MEDIA_TYPES", "TimelineAsset",
    "TimelineClip", "TimelineDocument", "TimelineMarker", "TimelineTrack",
    "TimelineTransition", "TransformKeyframe", "AudioKeyframe", "SpeedKeyframe",
    "TimelineEffect", "EffectKeyframe", "EFFECT_PARAMETER_SPECS", "EFFECT_BLEND_MODES",
]
