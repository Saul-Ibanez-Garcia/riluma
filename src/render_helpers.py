#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Filtros y coordenadas compartidos por el renderizador y las vistas previas."""
from reel_constants import WIDTH, HEIGHT, FPS


def _clamp_focus(value):
    return max(0.0, min(1.0, float(value)))


def _focus_expression(start, end, duration):
    """Crea una trayectoria de recorte suave, evaluada por fotograma."""
    start = _clamp_focus(start)
    end = _clamp_focus(end)
    try:
        duration = max(0.1, float(duration))
    except (TypeError, ValueError, OverflowError):
        duration = 0.1
    if abs(end - start) < 0.002:
        return f"{start:.4f}"
    progress = f"min(max(t/{duration:.4f},0),1)"
    eased = f"(({progress})*({progress})*(3-2*({progress})))"
    return f"({start:.4f}+({end:.4f}-{start:.4f})*{eased})"


def _focus_keyframe_expression(keyframes, axis: str, duration: float) -> str | None:
    """Construye una trayectoria por tramos con interpolación suave para crop de FFmpeg."""
    if axis not in ("x", "y") or not isinstance(keyframes, (list, tuple)):
        return None
    points = []
    for item in keyframes:
        if not isinstance(item, dict):
            continue
        try:
            timestamp = max(0.0, min(float(duration), float(item.get("time", 0.0))))
            value = _clamp_focus(item.get(axis, 0.5))
        except (TypeError, ValueError, OverflowError):
            continue
        points.append((timestamp, value))
    points.sort(key=lambda pair: pair[0])
    unique = []
    for point in points:
        if unique and abs(point[0] - unique[-1][0]) < 1e-4:
            unique[-1] = point
        else:
            unique.append(point)
    if len(unique) < 2:
        return None
    clip_duration = max(0.1, float(duration))
    if unique[0][0] > 0.0:
        unique.insert(0, (0.0, unique[0][1]))
    if unique[-1][0] < clip_duration:
        unique.append((clip_duration, unique[-1][1]))
    expression = f"{unique[-1][1]:.5f}"
    for (left_t, left_v), (right_t, right_v) in reversed(list(zip(unique, unique[1:]))):
        span = max(1e-4, right_t - left_t)
        progress = f"min(max((t-{left_t:.5f})/{span:.5f},0),1)"
        eased = f"(({progress})*({progress})*(3-2*({progress})))"
        segment = f"({left_v:.5f}+({right_v:.5f}-{left_v:.5f})*{eased})"
        expression = f"if(lt(t,{right_t:.5f}),{segment},{expression})"
    return f"if(lt(t,{unique[0][0]:.5f}),{unique[0][1]:.5f},{expression})"

def _video_segment_filter(
    framing, width=WIDTH, height=HEIGHT, fps=FPS, focus_x=0.5, focus_y=0.5,
    focus_x_end=None, focus_y_end=None, duration=1.0, focus_keyframes=None,
):
    width, height, fps = int(width), int(height), float(fps)
    focus_x = _clamp_focus(focus_x)
    focus_y = _clamp_focus(focus_y)
    focus_x_end = focus_x if focus_x_end is None else _clamp_focus(focus_x_end)
    focus_y_end = focus_y if focus_y_end is None else _clamp_focus(focus_y_end)
    x_focus = _focus_keyframe_expression(focus_keyframes, "x", duration) or _focus_expression(focus_x, focus_x_end, duration)
    y_focus = _focus_keyframe_expression(focus_keyframes, "y", duration) or _focus_expression(focus_y, focus_y_end, duration)
    dynamic = bool(focus_keyframes) or abs(focus_x_end - focus_x) >= 0.002 or abs(focus_y_end - focus_y) >= 0.002
    # FFmpeg crop evalúa x/y por fotograma; no admite una opción eval separada.
    eval_part = ""
    if framing == "Fondo desenfocado":
        return (
            f"[0:v]split=2[bg][fg];"
            f"[bg]scale={width}:{height}:force_original_aspect_ratio=increase,"
            f"crop={width}:{height}:x='(in_w-out_w)*{x_focus}':"
            f"y='(in_h-out_h)*{y_focus}'{eval_part},boxblur=14:2[bgblur];"
            f"[fg]scale={width}:{height}:force_original_aspect_ratio=decrease[fgfit];"
            f"[bgblur][fgfit]overlay=x=(W-w)/2:y=(H-h)/2,setsar=1,fps={fps:g},format=yuv420p[vout]"
        )
    return (
        f"scale={width}:{height}:force_original_aspect_ratio=increase,"
        f"crop={width}:{height}:x='(in_w-out_w)*{x_focus}':"
        f"y='(in_h-out_h)*{y_focus}'{eval_part},"
        f"setsar=1,fps={fps:g},format=yuv420p"
    )


def _ffconcat_escape(path):
    return str(path.resolve()).replace("\\", "/").replace("'", "'\\''")


def _overlay_coordinates(position):
    values = {
        "Arriba izquierda": ("28", "28"),
        "Arriba derecha": ("W-w-28", "28"),
        "Abajo izquierda": ("28", "H-h-56"),
        "Abajo derecha": ("W-w-28", "H-h-56"),
        "Centro": ("(W-w)/2", "(H-h)/2"),
    }
    return values.get(position, values["Abajo derecha"])
