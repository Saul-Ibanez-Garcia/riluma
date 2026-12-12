"""Render no destructivo de documentos de línea de tiempo mediante FFmpeg."""
from __future__ import annotations

import math
import os
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from .ports import TimelineRenderRuntimePort
from riluma_backend.domain.timeline_models import (
    TimelineAsset,
    TimelineClip,
    TimelineDocument,
    TimelineEffect,
    TimelineTrack,
)


class TimelineRenderError(RuntimeError):
    """La composición no puede renderizarse con las capacidades actuales."""


@dataclass(frozen=True, slots=True)
class _ClipInput:
    clip: TimelineClip
    track: TimelineTrack
    asset: TimelineAsset
    input_index: int


def _number(value: float) -> str:
    return f"{float(value):.9f}".rstrip("0").rstrip(".") or "0"


def _property_is_animated(clip: TimelineClip, property_name: str) -> bool:
    values = [getattr(clip, property_name)]
    values.extend(getattr(frame, property_name) for frame in clip.keyframes)
    return any(not math.isclose(values[0], value, abs_tol=1e-9) for value in values[1:])


def _keyframe_expression(
    clip: TimelineClip,
    property_name: str,
    *,
    time_variable: str = "t",
) -> str:
    """Construye una expresión FFmpeg con la curva definida por cada keyframe."""
    if not clip.keyframes:
        return _number(getattr(clip, property_name))

    local_time = f"({time_variable}-{_number(clip.timeline_start)})"
    expression = _number(getattr(clip.keyframes[-1], property_name))
    for left, right in reversed(tuple(zip(clip.keyframes, clip.keyframes[1:]))):
        start_value = getattr(left, property_name)
        end_value = getattr(right, property_name)
        span = right.time_seconds - left.time_seconds
        progress = (
            f"(({local_time}-{_number(left.time_seconds)})/{_number(span)})"
        )
        if left.interpolation == "ease_in":
            progress = f"({progress})*({progress})"
        elif left.interpolation == "ease_out":
            progress = f"(1-(1-({progress}))*(1-({progress})))"
        elif left.interpolation == "ease_in_out":
            progress = (
                f"if(lt(({progress}),0.5),"
                f"2*({progress})*({progress}),"
                f"1-2*(1-({progress}))*(1-({progress})))"
            )
        interpolated = (
            f"({_number(start_value)}+"
            f"({_number(end_value - start_value)})*({progress}))"
        )
        expression = (
            f"if(lt({local_time},{_number(right.time_seconds)}),"
            f"{interpolated},{expression})"
        )

    first = clip.keyframes[0]
    return (
        f"if(lt({local_time},{_number(first.time_seconds)}),"
        f"{_number(getattr(clip, property_name))},{expression})"
    )



def _drawtext_escape(value: str) -> str:
    """Escapa texto para las capas de opciones y filtergraph de FFmpeg."""
    escaped = str(value).replace("\\\\", "\\\\\\\\")
    escaped = escaped.replace("\r\n", "\n").replace("\r", "\n")
    escaped = escaped.replace("\n", "\\n")
    for character in ("'", ":", ",", "[", "]", ";", "%"):
        escaped = escaped.replace(character, "\\" + character)
    return escaped


def _ffmpeg_color(value: str) -> str:
    return "0x" + value.lstrip("#").upper()


def _color_grading_filters(clip: TimelineClip) -> list[str]:
    """Construye filtros FFmpeg para la corrección de color por clip."""
    filters: list[str] = []
    if abs(clip.exposure_ev) > 1e-9:
        filters.append(
            f"exposure=exposure={_number(clip.exposure_ev)}:black=0"
        )
    if (
        abs(clip.contrast - 1.0) > 1e-9
        or abs(clip.saturation - 1.0) > 1e-9
    ):
        filters.append(
            f"eq=contrast={_number(clip.contrast)}:"
            f"saturation={_number(clip.saturation)}"
        )
    if abs(clip.temperature) > 1e-9 or abs(clip.tint) > 1e-9:
        warmth = clip.temperature / 100.0 * 0.30
        magenta = clip.tint / 100.0 * 0.24
        red = warmth + magenta * 0.5
        green = -magenta
        blue = -warmth + magenta * 0.5
        filters.append(
            "colorbalance="
            f"rs={_number(red * 0.8)}:gs={_number(green * 0.8)}:bs={_number(blue * 0.8)}:"
            f"rm={_number(red)}:gm={_number(green)}:bm={_number(blue)}:"
            f"rh={_number(red * 0.8)}:gh={_number(green * 0.8)}:bh={_number(blue * 0.8)}:pl=1"
        )
    if abs(clip.highlights) > 1e-9 or abs(clip.shadows) > 1e-9:
        shadow_output = 0.25 + clip.shadows / 100.0 * 0.15
        highlight_output = 0.75 + clip.highlights / 100.0 * 0.15
        filters.append(
            "curves=all='0/0 "
            f"0.25/{_number(shadow_output)} "
            f"0.5/0.5 "
            f"0.75/{_number(highlight_output)} "
            "1/1'"
        )
    return filters


def _clip_effect_filter(effect: TimelineEffect) -> str | None:
    """Traduce un efecto de una sola rama a un filtro FFmpeg."""
    values = effect.parameter_values
    kind = effect.kind
    if kind == "gaussian_blur":
        sigma = values["sigma"]
        return f"gblur=sigma={_number(sigma)}:steps=2" if sigma > 1e-9 else None
    if kind == "sharpen":
        amount = values["amount"]
        return f"unsharp=5:5:{_number(amount)}:5:5:0.0" if amount > 1e-9 else None
    if kind == "vignette":
        amount = values["amount"]
        return f"vignette=angle={_number(amount * math.pi / 4.0)}" if amount > 1e-9 else None
    if kind == "grayscale":
        return f"hue=s={_number(1.0 - values['amount'])}"
    if kind == "sepia":
        amount = values["amount"]
        if amount <= 1e-9:
            return None
        return (
            "colorchannelmixer="
            f"rr={_number(1.0 - 0.607 * amount)}:"
            f"rg={_number(0.769 * amount)}:"
            f"rb={_number(0.189 * amount)}:"
            f"gr={_number(0.349 * amount)}:"
            f"gg={_number(1.0 - 0.314 * amount)}:"
            f"gb={_number(0.168 * amount)}:"
            f"br={_number(0.272 * amount)}:"
            f"bg={_number(0.534 * amount)}:"
            f"bb={_number(1.0 - 0.869 * amount)}"
        )
    if kind == "film_grain":
        amount = values["amount"]
        return f"noise=alls={_number(amount)}:allf=t+u" if amount > 1e-9 else None
    if kind == "hue":
        degrees = values["degrees"]
        return f"hue=h={_number(degrees)}" if abs(degrees) > 1e-9 else None
    if kind == "invert":
        return "negate"
    if kind == "horizontal_flip":
        return "hflip"
    if kind == "vertical_flip":
        return "vflip"
    if kind in {"glow", "ellipse_mask", "rectangle_mask"}:
        return None
    raise TimelineRenderError(f"El efecto '{kind}' no tiene un filtro FFmpeg disponible.")


def _effect_parameter_expression(
    effect: TimelineEffect,
    parameter: str,
    clip: TimelineClip,
) -> str:
    """Expresión FFmpeg para un parámetro animado en tiempo local del clip."""
    base = effect.parameter_values[parameter]
    frames = [
        frame for frame in effect.keyframes
        if parameter in frame.parameter_values
    ]
    if not frames:
        return _number(base)

    local_time = f"(T-{_number(clip.timeline_start)})"
    expression = _number(frames[-1].parameter_values[parameter])
    for left, right in reversed(tuple(zip(frames, frames[1:]))):
        start_value = left.parameter_values[parameter]
        end_value = right.parameter_values[parameter]
        span = right.time_seconds - left.time_seconds
        progress = f"(({local_time}-{_number(left.time_seconds)})/{_number(span)})"
        if left.interpolation == "ease_in":
            progress = f"({progress})*({progress})"
        elif left.interpolation == "ease_out":
            progress = f"(1-(1-({progress}))*(1-({progress})))"
        elif left.interpolation == "ease_in_out":
            progress = (
                f"if(lt(({progress}),0.5),"
                f"2*({progress})*({progress}),"
                f"1-2*(1-({progress}))*(1-({progress})))"
            )
        interpolated = (
            f"({_number(start_value)}+"
            f"({_number(end_value - start_value)})*({progress}))"
        )
        expression = (
            f"if(lt({local_time},{_number(right.time_seconds)}),"
            f"{interpolated},{expression})"
        )
    return (
        f"if(lt({local_time},{_number(frames[0].time_seconds)}),"
        f"{_number(base)},{expression})"
    )


def _mask_alpha_filter(effect: TimelineEffect, clip: TimelineClip) -> str:
    """Crea una máscara geométrica suave y animable sobre el canal alfa."""
    center_x = _effect_parameter_expression(effect, "center_x", clip)
    center_y = _effect_parameter_expression(effect, "center_y", clip)
    width = _effect_parameter_expression(effect, "width", clip)
    height = _effect_parameter_expression(effect, "height", clip)
    feather = _effect_parameter_expression(effect, "feather", clip)
    invert = _effect_parameter_expression(effect, "invert", clip)

    normalized_x = f"((X-W*({center_x}))/(W*({width})/2))"
    normalized_y = f"((Y-H*({center_y}))/(H*({height})/2))"
    if effect.kind == "ellipse_mask":
        distance = f"sqrt(pow({normalized_x},2)+pow({normalized_y},2))"
    else:
        distance = f"max(abs({normalized_x}),abs({normalized_y}))"

    hard_coverage = f"if(lte({distance},1),1,0)"
    soft_coverage = (
        f"if(lte({distance},1-({feather})),1,"
        f"if(gte({distance},1),0,"
        f"(1-({distance}))/({feather})))"
    )
    coverage = (
        f"if(lt({feather},0.000001),"
        f"{hard_coverage},{soft_coverage})"
    )
    coverage = f"if(gte({invert},0.5),1-({coverage}),({coverage}))"

    return (
        "geq=lum='lum(X,Y)':cb='cb(X,Y)':cr='cr(X,Y)':"
        f"a='alpha(X,Y)*({coverage})'"
    )

def _append_clip_effect_graph(
    graph: list[str],
    source_label: str,
    clip: TimelineClip,
    layer_index: int,
) -> str:
    """Aplica filtros en orden y emite ramas auxiliares para efectos compuestos."""
    current_label = source_label
    pending_filters: list[str] = []
    operation_index = 0

    def flush_linear() -> None:
        nonlocal current_label, operation_index, pending_filters
        if not pending_filters:
            return
        output_label = f"veffect_{layer_index}_{operation_index}"
        graph.append(f"[{current_label}]{','.join(pending_filters)}[{output_label}]")
        current_label = output_label
        operation_index += 1
        pending_filters = []

    for effect in clip.effects:
        if not effect.enabled:
            continue
        if effect.kind == "glow":
            flush_linear()
            values = effect.parameter_values
            base_label = f"vfx_glow_base_{layer_index}_{operation_index}"
            source_branch = f"vfx_glow_source_{layer_index}_{operation_index}"
            blurred_label = f"vfx_glow_blur_{layer_index}_{operation_index}"
            output_label = f"vfx_glow_out_{layer_index}_{operation_index}"
            graph.append(
                f"[{current_label}]format=yuva420p,split=2"
                f"[{base_label}][{source_branch}]"
            )
            graph.append(
                f"[{source_branch}]"
                f"lutyuv=y='if(gte(val,{_number(values['threshold'] * 255.0)}),val,0)':"
                "u=128:v=128,"
                f"gblur=sigma={_number(values['radius'])}:steps=2"
                f"[{blurred_label}]"
            )
            graph.append(
                f"[{base_label}][{blurred_label}]"
                f"blend=all_mode={effect.blend_mode}:"
                f"all_opacity={_number(values['amount'])}"
                f"[{output_label}]"
            )
            current_label = output_label
            operation_index += 1
            continue
        if effect.kind in {"ellipse_mask", "rectangle_mask"}:
            pending_filters.extend(["format=yuva420p", _mask_alpha_filter(effect, clip)])
            continue
        linear_filter = _clip_effect_filter(effect)
        if linear_filter:
            pending_filters.append(linear_filter)
    flush_linear()
    return current_label


def _text_filter(clip: TimelineClip, asset: TimelineAsset) -> str:
    content = asset.text_content
    if not content and asset.path:
        try:
            content = Path(asset.path).expanduser().read_text(encoding="utf-8")
        except (OSError, UnicodeError) as exc:
            raise TimelineRenderError(
                f"No se pudo leer el texto de '{clip.label or asset.path}'."
            ) from exc
    if not content.strip():
        raise TimelineRenderError(
            f"El clip de texto '{clip.label or clip.clip_id}' está vacío."
        )
    text = _drawtext_escape(content)
    font = _drawtext_escape(asset.font_family)
    position_x = _keyframe_expression(clip, "position_x")
    position_y = _keyframe_expression(clip, "position_y")
    opacity = _keyframe_expression(clip, "opacity")
    alignment_x = (
        "(w-text_w)/2"
        if asset.alignment == "center"
        else ("w*0.05" if asset.alignment == "left" else "w*0.95-text_w")
    )
    options = [
        f"text='{text}'",
        f"font='{font}'",
        f"fontcolor={_ffmpeg_color(asset.font_color)}",
        f"fontsize={asset.font_size}",
        f"borderw={_number(asset.outline_width)}",
        f"bordercolor={_ffmpeg_color(asset.outline_color)}",
        f"x='{alignment_x}+({position_x})'",
        f"y='(h-text_h)/2+({position_y})'",
        f"alpha='{opacity}'",
        "expansion=none",
        f"enable='gte(t,{_number(clip.timeline_start)})*lt(t,{_number(clip.timeline_end)})'",
    ]
    if asset.background_color:
        options.extend([
            "box=1",
            f"boxcolor={_ffmpeg_color(asset.background_color)}@0.55",
            "boxborderw=12",
        ])
    return "drawtext=" + ":".join(options)


def _audio_volume_expression(clip: TimelineClip, track_volume: float) -> str:
    """Construye la ganancia FFmpeg usando volumen base y puntos automatizados."""
    track_gain = float(track_volume)
    base = clip.volume * track_gain
    if not clip.audio_keyframes:
        return _number(base)

    local_time = "t"
    expression = _number(clip.audio_keyframes[-1].volume * track_gain)
    for left, right in reversed(tuple(zip(clip.audio_keyframes, clip.audio_keyframes[1:]))):
        start_value = left.volume * track_gain
        end_value = right.volume * track_gain
        span = right.time_seconds - left.time_seconds
        progress = f"(({local_time}-{_number(left.time_seconds)})/{_number(span)})"
        if left.interpolation == "ease_in":
            progress = f"({progress})*({progress})"
        elif left.interpolation == "ease_out":
            progress = f"(1-(1-({progress}))*(1-({progress})))"
        elif left.interpolation == "ease_in_out":
            progress = (
                f"if(lt(({progress}),0.5),"
                f"2*({progress})*({progress}),"
                f"1-2*(1-({progress}))*(1-({progress})))"
            )
        interpolated = (
            f"({_number(start_value)}+"
            f"({_number(end_value - start_value)})*({progress}))"
        )
        expression = (
            f"if(lt({local_time},{_number(right.time_seconds)}),"
            f"{interpolated},{expression})"
        )
    first = clip.audio_keyframes[0]
    return (
        f"if(lt({local_time},{_number(first.time_seconds)}),"
        f"{_number(base)},{expression})"
    )


def _escape_filter_path(value: str) -> str:
    """Escapa rutas locales para usarlas como valor dentro de un filtergraph FFmpeg."""
    escaped = str(value).replace("\\", "\\\\")
    for character in (":", "'", ",", "[", "]", ";"):
        escaped = escaped.replace(character, "\\" + character)
    return escaped


def _atempo_filters(playback_rate: float) -> list[str]:
    """Divide velocidades fuera del rango individual admitido por atempo."""
    remaining = float(playback_rate)
    filters: list[str] = []
    while remaining > 2.0:
        filters.append("atempo=2")
        remaining /= 2.0
    while remaining < 0.5:
        filters.append("atempo=0.5")
        remaining /= 0.5
    if not math.isclose(remaining, 1.0, rel_tol=1e-9, abs_tol=1e-9):
        filters.append(f"atempo={_number(remaining)}")
    return filters


def _input_arguments(clip: TimelineClip, asset: TimelineAsset, frame_rate: float) -> list[str]:
    source_duration = clip.source_end - clip.source_start
    if asset.media_type == "image":
        return [
            "-loop", "1",
            "-framerate", _number(frame_rate),
            "-t", _number(source_duration),
            "-i", asset.path,
        ]
    return [
        "-ss", _number(clip.source_start),
        "-t", _number(source_duration),
        "-i", asset.path,
    ]


def _collect_clips(
    document: TimelineDocument,
) -> tuple[
    list[tuple[TimelineTrack, TimelineClip, TimelineAsset]],
    list[tuple[TimelineTrack, TimelineClip, TimelineAsset]],
    list[tuple[TimelineTrack, TimelineClip, TimelineAsset]],
]:
    assets = {asset.asset_id: asset for asset in document.assets}
    visual: list[tuple[TimelineTrack, TimelineClip, TimelineAsset]] = []
    audio: list[tuple[TimelineTrack, TimelineClip, TimelineAsset]] = []
    text: list[tuple[TimelineTrack, TimelineClip, TimelineAsset]] = []

    for track in sorted(document.tracks, key=lambda item: (item.order, item.track_id)):
        if track.hidden:
            continue
        for clip in sorted(track.clips, key=lambda item: (item.timeline_start, item.clip_id)):
            if not clip.enabled:
                continue
            asset = assets.get(clip.asset_id)
            if asset is None:
                raise TimelineRenderError(f"El clip '{clip.clip_id}' no tiene un medio asociado.")
            entry = (track, clip, asset)
            if asset.media_type == "text":
                content = asset.text_content
                if not content and asset.path:
                    try:
                        content = Path(asset.path).expanduser().read_text(encoding="utf-8")
                    except (OSError, UnicodeError) as exc:
                        raise TimelineRenderError(
                            f"No se pudo leer el texto de '{clip.label or asset.path}'."
                        ) from exc
                if not content.strip():
                    raise TimelineRenderError(
                        f"El clip de texto '{clip.label or clip.clip_id}' está vacío."
                    )
                text.append(entry)
                continue
            source = Path(asset.path).expanduser()
            if not source.is_file():
                raise TimelineRenderError(
                    f"No se encuentra el medio de '{clip.label or source.name}': {source}"
                )
            if track.kind in ("video", "overlay"):
                if asset.media_type not in ("video", "image"):
                    raise TimelineRenderError(
                        f"El medio '{source.name}' no se puede mostrar en la pista '{track.name}'."
                    )
                visual.append(entry)
            elif track.kind == "audio":
                if track.muted:
                    continue
                if asset.media_type not in ("audio", "video"):
                    raise TimelineRenderError(
                        f"El medio '{source.name}' no contiene audio utilizable."
                    )
                audio.append(entry)

    if not visual and not text:
        raise TimelineRenderError("Añade al menos un clip de vídeo, imagen o texto a una pista visible.")
    return visual, audio, text


def _validate_output(document: TimelineDocument, output_path: Path, inputs: list[tuple[TimelineTrack, TimelineClip, TimelineAsset]]) -> None:
    if output_path.suffix.lower() != ".mp4":
        raise TimelineRenderError("La primera versión del exportador genera archivos MP4.")
    if document.width % 2 or document.height % 2:
        raise TimelineRenderError("La resolución debe tener ancho y alto pares para exportar H.264.")
    target = output_path.resolve(strict=False)
    for _track, _clip, asset in inputs:
        source = Path(asset.path).expanduser().resolve(strict=False)
        if target == source:
            raise TimelineRenderError("El archivo de exportación no puede sobrescribir un medio fuente.")


def build_timeline_render_command(
    document: TimelineDocument,
    output_path: str | Path,
    *,
    ffmpeg_path: str | None = None,
    temporary_output: str | Path | None = None,
    audio_probe: Callable[[str], tuple[float, set[str]]] | None = None,
    video_preset: str = "medium",
    video_crf: int = 20,
    audio_bitrate_kbps: int = 192,
) -> tuple[str, ...]:
    """Construye un comando reproducible que compone vídeo, overlays y audio."""
    if not isinstance(document, TimelineDocument):
        raise TypeError("Se esperaba un documento de línea de tiempo válido.")
    if document.duration <= 0:
        raise TimelineRenderError("La línea de tiempo está vacía.")
    executable = str(ffmpeg_path or "").strip()
    if not executable:
        raise TimelineRenderError("El adaptador multimedia no proporcionó la ruta de FFmpeg.")
    allowed_presets = {
        "ultrafast", "superfast", "veryfast", "faster", "fast",
        "medium", "slow", "slower", "veryslow",
    }
    if video_preset not in allowed_presets:
        raise TimelineRenderError("El preset de codificación de vídeo no es válido.")
    if type(video_crf) is not int or not 0 <= video_crf <= 51:
        raise TimelineRenderError("El valor de calidad CRF debe estar entre 0 y 51.")
    if type(audio_bitrate_kbps) is not int or not 32 <= audio_bitrate_kbps <= 512:
        raise TimelineRenderError("El bitrate de audio debe estar entre 32 y 512 kbps.")

    visual_clips, explicit_audio_clips, text_clips = _collect_clips(document)
    destination = Path(output_path).expanduser().resolve(strict=False)
    command_output = (
        Path(temporary_output).expanduser().resolve(strict=False)
        if temporary_output else destination
    )
    all_sources = [*visual_clips, *explicit_audio_clips]
    _validate_output(document, destination, all_sources)

    input_arguments: list[str] = []
    visual_inputs: list[_ClipInput] = []
    audio_sources: list[tuple[int, TimelineTrack, TimelineClip, TimelineAsset]] = []
    probe = audio_probe
    stream_cache: dict[str, set[str]] = {}

    for track, clip, asset in visual_clips:
        input_index = len(visual_inputs)
        input_arguments.extend(_input_arguments(clip, asset, document.frame_rate))
        visual_inputs.append(_ClipInput(clip, track, asset, input_index))

        # El audio incrustado en clips de vídeo se conserva salvo que la pista esté silenciada.
        if asset.media_type == "video" and not track.muted:
            if probe is None:
                raise TimelineRenderError(
                    "Se necesita un adaptador FFprobe para detectar el audio de los vídeos."
                )
            if asset.path not in stream_cache:
                _duration, stream_types = probe(asset.path)
                stream_cache[asset.path] = set(stream_types)
            if "audio" in stream_cache[asset.path]:
                audio_sources.append((input_index, track, clip, asset))

    next_input_index = len(visual_inputs)
    for track, clip, asset in explicit_audio_clips:
        input_index = next_input_index
        next_input_index += 1
        input_arguments.extend(_input_arguments(clip, asset, document.frame_rate))
        if asset.media_type == "video":
            if probe is None:
                raise TimelineRenderError(
                    "Se necesita un adaptador FFprobe para detectar el audio de los vídeos."
                )
            if asset.path not in stream_cache:
                _duration, stream_types = probe(asset.path)
                stream_cache[asset.path] = set(stream_types)
            if "audio" not in stream_cache[asset.path]:
                continue
        audio_sources.append((input_index, track, clip, asset))

    duration = _number(document.duration)
    width, height = document.width, document.height
    frame_rate = _number(document.frame_rate)
    graph: list[str] = [
        f"color=c=black:s={width}x{height}:r={frame_rate}:d={duration},format=yuv420p[vbase0]"
    ]
    current_base = "vbase0"
    transitions_by_incoming = {
        item.to_clip_id: item for item in document.transitions
    }
    transitions_by_outgoing = {
        item.from_clip_id: item for item in document.transitions
    }

    # Las capas se componen de abajo hacia arriba. El orden menor de pista
    # representa una capa superior y, por eso, se procesa al final.
    layers = [
        (item.track.order, item.clip.timeline_start, item.clip.clip_id, "visual", item)
        for item in visual_inputs
    ] + [
        (track.order, clip.timeline_start, clip.clip_id, "text", (track, clip, asset))
        for track, clip, asset in text_clips
    ]
    for layer_index, (_order, _start, _clip_id, layer_kind, item) in enumerate(
        sorted(layers, key=lambda value: (-value[0], value[1], value[2])),
        start=1,
    ):
        next_base = f"vbase{layer_index}"
        if layer_kind == "text":
            _track, text_clip, text_asset = item
            graph.append(
                f"[{current_base}]{_text_filter(text_clip, text_asset)}[{next_base}]"
            )
            current_base = next_base
            continue
        clip = item.clip
        layer_label = f"vlayer{layer_index}"
        visual_input = f"[{item.input_index}:v:0]"
        if clip.speed_keyframes:
            speed_sections = clip.speed_profile_sections(samples_per_curve=12)
            split_labels = [f"vspeed_src{layer_index}_{i}" for i in range(len(speed_sections))]
            graph.append(
                f"[{item.input_index}:v:0]split={len(speed_sections)}"
                + "".join(f"[{label}]" for label in split_labels)
            )
            segment_labels: list[str] = []
            for segment_index, (
                source_start_offset, source_end_offset,
                _local_start, average_rate,
            ) in enumerate(speed_sections):
                segment_label = f"vspeed_seg{layer_index}_{segment_index}"
                graph.append(
                    f"[{split_labels[segment_index]}]"
                    f"trim=start={_number(source_start_offset)}:"
                    f"end={_number(source_end_offset)},"
                    f"setpts=(PTS-STARTPTS)/{_number(average_rate)}"
                    f"[{segment_label}]"
                )
                segment_labels.append(segment_label)
            speed_concat_label = f"vspeed_concat{layer_index}"
            graph.append(
                f"{''.join(f'[{label}]' for label in segment_labels)}"
                f"concat=n={len(segment_labels)}:v=1:a=0,"
                f"trim=duration={_number(clip.duration)},"
                f"setpts=PTS-STARTPTS+{_number(clip.timeline_start)}/TB"
                f"[{speed_concat_label}]"
            )
            visual_input = f"[{speed_concat_label}]"
            initial_setpts: list[str] = []
        else:
            initial_setpts = [
                f"setpts=(PTS-STARTPTS)/{_number(clip.playback_rate)}+"
                f"{_number(clip.timeline_start)}/TB",
            ]
        pre_effect_filters = [
            *initial_setpts,
            f"scale={width}:{height}:force_original_aspect_ratio=decrease:force_divisible_by=2",
            "setsar=1",
            *_color_grading_filters(clip),
        ]
        effect_input_label = f"vpre_effects_{layer_index}"
        graph.append(
            f"{visual_input}{','.join(pre_effect_filters)}[{effect_input_label}]"
        )
        effected_label = _append_clip_effect_graph(
            graph, effect_input_label, clip, layer_index,
        )
        filters: list[str] = []
        scale_x_animated = _property_is_animated(clip, "scale_x")
        scale_y_animated = _property_is_animated(clip, "scale_y")
        if (
            scale_x_animated or scale_y_animated
            or clip.scale_x != 1.0 or clip.scale_y != 1.0
        ):
            scale_x = _keyframe_expression(clip, "scale_x")
            scale_y = _keyframe_expression(clip, "scale_y")
            filters.append(
                "scale="
                f"w='max(2,trunc(iw*({scale_x})/2)*2)':"
                f"h='max(2,trunc(ih*({scale_y})/2)*2)':"
                f"eval={'frame' if scale_x_animated or scale_y_animated else 'init'}"
            )
        filters.append("fps=" + frame_rate)
        filters.append("format=yuva420p")
        transition = transitions_by_incoming.get(clip.clip_id)
        if transition is not None:
            filters.append(
                "fade=t=in:"
                f"st={_number(clip.timeline_start)}:"
                f"d={_number(transition.duration_seconds)}:alpha=1"
            )

        rotation_animated = _property_is_animated(clip, "rotation_degrees")
        if rotation_animated:
            rotation = _keyframe_expression(clip, "rotation_degrees")
            diagonal = int(math.ceil(math.hypot(width, height) / 2.0) * 2)
            filters.append(
                f"rotate=a='({rotation})*PI/180':"
                f"ow={diagonal}:oh={diagonal}:c=none"
            )
        elif clip.rotation_degrees:
            rotation = _number(math.radians(clip.rotation_degrees))
            filters.append(
                f"rotate={rotation}:ow=rotw(iw):oh=roth(ih):c=none"
            )

        opacity_animated = _property_is_animated(clip, "opacity")
        if opacity_animated:
            opacity = _keyframe_expression(clip, "opacity", time_variable="T")
            filters.append(
                "geq=lum='lum(X,Y)':cb='cb(X,Y)':cr='cr(X,Y)':"
                f"a='alpha(X,Y)*({opacity})'"
            )
        elif clip.opacity < 1.0:
            filters.append(f"colorchannelmixer=aa={_number(clip.opacity)}")

        graph.append(
            f"[{effected_label}]{','.join(filters)}[{layer_label}]"
        )
        position_x = _keyframe_expression(clip, "position_x")
        position_y = _keyframe_expression(clip, "position_y")
        graph.append(
            f"[{current_base}][{layer_label}]"
            f"overlay=x='(W-w)/2+({position_x})':"
            f"y='(H-h)/2+({position_y})':eval=frame:eof_action=pass:"
            f"shortest=0:repeatlast=0:format=auto"
            f"[{next_base}]"
        )
        current_base = next_base

    graph.append(f"[{current_base}]trim=duration={duration},setpts=PTS-STARTPTS[vout]")

    audio_labels: list[str] = []
    voice_labels: list[str] = []
    ducking_sources: list[tuple[str, TimelineTrack]] = []
    for audio_index, (input_index, track, clip, _asset) in enumerate(audio_sources, start=1):
        source_duration = _number(clip.source_end - clip.source_start)
        delay_ms = max(0, round(clip.timeline_start * 1000))
        audio_input = f"[{input_index}:a:0]"
        if clip.speed_keyframes:
            speed_sections = clip.speed_profile_sections(samples_per_curve=12)
            split_labels = [f"aspeed_src{audio_index}_{i}" for i in range(len(speed_sections))]
            graph.append(
                f"[{input_index}:a:0]asplit={len(speed_sections)}"
                + "".join(f"[{label}]" for label in split_labels)
            )
            segment_labels: list[str] = []
            for segment_index, (
                source_start_offset, source_end_offset,
                _local_start, average_rate,
            ) in enumerate(speed_sections):
                segment_label = f"aspeed_seg{audio_index}_{segment_index}"
                segment_filters = [
                    f"atrim=start={_number(source_start_offset)}:"
                    f"end={_number(source_end_offset)}",
                    "asetpts=PTS-STARTPTS",
                    *_atempo_filters(average_rate),
                ]
                graph.append(
                    f"[{split_labels[segment_index]}]"
                    f"{','.join(segment_filters)}[{segment_label}]"
                )
                segment_labels.append(segment_label)
            speed_concat_label = f"aspeed_concat{audio_index}"
            graph.append(
                f"{''.join(f'[{label}]' for label in segment_labels)}"
                f"concat=n={len(segment_labels)}:v=0:a=1,"
                f"atrim=duration={_number(clip.duration)},"
                f"asetpts=PTS-STARTPTS[{speed_concat_label}]"
            )
            audio_input = f"[{speed_concat_label}]"
            filters: list[str] = []
        else:
            filters = [
                f"atrim=duration={source_duration}",
                "asetpts=PTS-STARTPTS",
                *_atempo_filters(clip.playback_rate),
            ]
        if clip.audio_noise_reduction > 0.0:
            reduction_db = _number(clip.audio_noise_reduction * 30.0)
            filters.append(f"afftdn=nr={reduction_db}:nf=-30:tn=1")
        if clip.voice_denoise_model_path:
            model_path = Path(clip.voice_denoise_model_path).expanduser()
            if not model_path.is_file():
                raise TimelineRenderError(
                    f"No se encuentra el modelo RNNoise de '{clip.label or clip.clip_id}': {model_path}"
                )
            filters.append(f"arnndn=m='{_escape_filter_path(str(model_path.resolve()))}'")
        filters.append(
            f"volume='{_audio_volume_expression(clip, track.volume)}':eval=frame"
        )
        if clip.fade_in_seconds > 0.0:
            filters.append(
                "afade=t=in:"
                f"st=0:"
                f"d={_number(clip.fade_in_seconds)}:curve=tri"
            )
        if clip.fade_out_seconds > 0.0:
            filters.append(
                "afade=t=out:"
                f"st={_number(clip.duration - clip.fade_out_seconds)}:"
                f"d={_number(clip.fade_out_seconds)}:curve=tri"
            )
        incoming_transition = transitions_by_incoming.get(clip.clip_id)
        if incoming_transition is not None:
            filters.append(
                "afade=t=in:"
                "st=0:"
                f"d={_number(incoming_transition.duration_seconds)}:curve=tri"
            )
        outgoing_transition = transitions_by_outgoing.get(clip.clip_id)
        if outgoing_transition is not None:
            fade_start = clip.duration - outgoing_transition.duration_seconds
            filters.append(
                "afade=t=out:"
                f"st={_number(fade_start)}:"
                f"d={_number(outgoing_transition.duration_seconds)}:curve=tri"
            )
        if clip.audio_normalize:
            filters.append(
                f"loudnorm=I={_number(clip.audio_target_lufs)}:TP=-1.5:LRA=11"
            )
        filters.extend([
            f"adelay=delays={delay_ms}:all=1",
            "apad",
            f"atrim=duration={duration}",
            "asetpts=PTS-STARTPTS",
        ])
        label = f"aclip{audio_index}"
        graph.append(f"{audio_input}{','.join(filters)}[{label}]")
        audio_labels.append(label)
        if track.audio_role == "voice":
            voice_labels.append(label)
        if track.audio_role == "music" and track.ducking_enabled:
            ducking_sources.append((label, track))

    if voice_labels and ducking_sources:
        voice_source = voice_labels[0]
        if len(voice_labels) > 1:
            graph.append(
                f"{''.join(f'[{label}]' for label in voice_labels)}"
                f"amix=inputs={len(voice_labels)}:duration=longest:normalize=0[voicebus]"
            )
            voice_source = "voicebus"
        sidechain_labels = [f"voiceside{index}" for index in range(len(ducking_sources))]
        voice_main = "voicemain"
        split_labels = [voice_main, *sidechain_labels]
        graph.append(
            f"[{voice_source}]asplit={len(split_labels)}"
            + "".join(f"[{label}]" for label in split_labels)
        )
        ducked_labels: dict[str, str] = {}
        for index, (music_label, music_track) in enumerate(ducking_sources):
            ducked = f"duckedmusic{index}"
            graph.append(
                f"[{music_label}][{sidechain_labels[index]}]"
                "sidechaincompress="
                f"threshold={_number(music_track.ducking_threshold)}:"
                f"ratio={_number(music_track.ducking_ratio)}:"
                f"attack={music_track.ducking_attack_ms}:"
                f"release={music_track.ducking_release_ms}:"
                f"makeup=1:"
                f"mix={_number(1.0 - (10.0 ** (-music_track.ducking_attenuation_db / 20.0)))}"
                f"[{ducked}]"
            )
            ducked_labels[music_label] = ducked
        audio_labels = [
            ducked_labels.get(label, label)
            for label in audio_labels if label not in voice_labels
        ]
        audio_labels.append(voice_main)

    if audio_labels:
        graph.append(
            f"{''.join(f'[{label}]' for label in audio_labels)}"
            f"amix=inputs={len(audio_labels)}:"
            f"duration=longest:normalize=0,alimiter=limit=0.95,"
            f"atrim=duration={duration},asetpts=PTS-STARTPTS[aout]"
        )

    command = [
        str(executable),
        "-hide_banner", "-nostdin", "-loglevel", "error", "-y",
        *input_arguments,
        "-filter_complex", ";".join(graph),
        "-map", "[vout]",
    ]
    if audio_labels:
        command.extend([
            "-map", "[aout]", "-c:a", "aac",
            "-b:a", f"{audio_bitrate_kbps}k",
        ])
    else:
        command.append("-an")
    command.extend([
        "-c:v", "libx264",
        "-preset", video_preset,
        "-crf", str(video_crf),
        "-pix_fmt", "yuv420p",
        "-r", frame_rate,
        "-t", duration,
        "-movflags", "+faststart",
        str(command_output),
    ])
    return tuple(command)


def render_timeline_document(
    document: TimelineDocument,
    output_path: str | Path,
    *,
    runtime: TimelineRenderRuntimePort,
    progress_callback: Callable[[int, str], None] | None = None,
    cancel_event=None,
    log: Callable[[str], None] | None = None,
    video_preset: str = "medium",
    video_crf: int = 20,
    audio_bitrate_kbps: int = 192,
) -> Path:
    """Renderiza a un temporal y publica el MP4 solo cuando FFmpeg termina bien."""
    destination = Path(output_path).expanduser().resolve(strict=False)
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_name(
        f".{destination.stem}.{uuid.uuid4().hex}.tmp{destination.suffix}"
    )
    ffmpeg_path = runtime.find_ffmpeg()
    if not ffmpeg_path:
        raise TimelineRenderError("No encuentro FFmpeg. Instálalo y comprueba que esté en el PATH.")
    command = build_timeline_render_command(
        document,
        destination,
        ffmpeg_path=ffmpeg_path,
        temporary_output=temporary,
        audio_probe=runtime.probe_media,
        video_preset=video_preset,
        video_crf=video_crf,
        audio_bitrate_kbps=audio_bitrate_kbps,
    )
    report = log or (lambda _message: None)
    try:
        report(f"Exportando composición multipista: {document.duration:.2f} s.")
        runtime.run(
            command,
            report,
            cancel_event=cancel_event,
            progress_callback=progress_callback,
            progress_duration=document.duration,
            progress_start=3,
            progress_end=96,
        )
        if not temporary.is_file() or temporary.stat().st_size <= 0:
            raise TimelineRenderError("FFmpeg terminó sin generar un archivo MP4 válido.")
        rendered_duration, rendered_streams = runtime.probe_media(temporary, "video")
        if "video" not in rendered_streams:
            raise TimelineRenderError("El archivo temporal no contiene una pista de vídeo.")
        if "-an" not in command and "audio" not in rendered_streams:
            raise TimelineRenderError("El archivo temporal no contiene la pista de audio esperada.")
        tolerance = max(0.1, 2.0 / document.frame_rate)
        if rendered_duration < document.duration - tolerance:
            raise TimelineRenderError("El vídeo exportado terminó antes de la duración de la línea de tiempo.")
        os.replace(temporary, destination)
        if progress_callback is not None:
            progress_callback(100, "Exportación terminada.")
        report(f"Vídeo exportado: {destination}")
        return destination
    except Exception:
        temporary.unlink(missing_ok=True)
        raise


__all__ = [
    "TimelineRenderError",
    "build_timeline_render_command",
    "render_timeline_document",
]
