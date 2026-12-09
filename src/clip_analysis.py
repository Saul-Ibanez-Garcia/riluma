#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Análisis técnico de clips: perfiles, cambios de escena y calidad de fotogramas."""
import io
import json
import math
import os
import re
import subprocess
import sys
import threading
from pathlib import Path

from reel_constants import WIDTH, HEIGHT
from media_runtime import find_ffmpeg, find_ffprobe
try:
    from .riluma_backend.infrastructure.cache_store import (
        frame_quality_cache_store, technical_cache_store,
    )
except ImportError:
    from riluma_backend.infrastructure.cache_store import (
        frame_quality_cache_store, technical_cache_store,
    )

_SCENE_BOUNDARY_CACHE = {}
_SCENE_BOUNDARY_CACHE_LOCK = threading.Lock()
_SCENE_BOUNDARY_CACHE_MAX = 256

_VIDEO_PROFILE_CACHE: dict[tuple, dict] = {}

_VIDEO_PROFILE_CACHE_LOCK = threading.RLock()

_VIDEO_PROFILE_CACHE_LOADED = False

_VIDEO_PROFILE_CACHE_SAVE_COUNTER = 0
_VIDEO_PROFILE_STORE = technical_cache_store()
_FRAME_QUALITY_CACHE: dict[str, float] = {}
_FRAME_QUALITY_CACHE_LOCK = threading.RLock()
_FRAME_QUALITY_CACHE_MAX = 2048
_FRAME_QUALITY_CACHE_LOADED = False
_FRAME_QUALITY_CACHE_SAVE_COUNTER = 0
_FRAME_QUALITY_CACHE_STORE = frame_quality_cache_store()

def _detect_scene_boundaries(path, duration, max_points=18):
    """Detecta cambios visuales con el filtro scene de FFmpeg (no es IA semántica)."""
    ffmpeg = find_ffmpeg()
    if not ffmpeg or duration <= 2.0 or duration > 45.0:
        return []
    cache_key = (str(Path(path).resolve(strict=False)), round(float(duration), 2), int(max_points))
    with _SCENE_BOUNDARY_CACHE_LOCK:
        cached = _SCENE_BOUNDARY_CACHE.get(cache_key)
        if cached is not None:
            return list(cached)
    result = []
    try:
        proc = subprocess.run(
            [ffmpeg, "-hide_banner", "-nostdin", "-i", str(path), "-vf",
             "select='gt(scene,0.32)',showinfo", "-an", "-f", "null", "-"],
            capture_output=True, text=True, errors="replace", timeout=min(8, max(3, duration * 0.08 + 2)),
        )
        text = (proc.stderr or "") + "\n" + (proc.stdout or "")
        for match in re.finditer(r"pts_time:([0-9]+(?:\.[0-9]+)?)", text):
            point = float(match.group(1))
            if 0.08 < point < duration - 0.2:
                result.append(point)
        result = sorted(set(result))
        if len(result) > max_points:
            stride = len(result) / max_points
            result = [result[min(len(result) - 1, int(i * stride))] for i in range(max_points)]
    except Exception:
        result = []
    with _SCENE_BOUNDARY_CACHE_LOCK:
        _SCENE_BOUNDARY_CACHE[cache_key] = tuple(result)
        while len(_SCENE_BOUNDARY_CACHE) > _SCENE_BOUNDARY_CACHE_MAX:
            _SCENE_BOUNDARY_CACHE.pop(next(iter(_SCENE_BOUNDARY_CACHE)))
    return result

def _video_profile_cache_path():
    """Ruta de caché técnica; comparte raíz, no namespace, con la caché semántica."""
    return _VIDEO_PROFILE_STORE.path


def _load_video_profile_cache():
    global _VIDEO_PROFILE_CACHE_LOADED
    with _VIDEO_PROFILE_CACHE_LOCK:
        if _VIDEO_PROFILE_CACHE_LOADED:
            return
        _VIDEO_PROFILE_CACHE_LOADED = True
        data = _VIDEO_PROFILE_STORE.load()
        if not isinstance(data, dict):
            return
        for key, value in list(data.items())[-1500:]:
            if isinstance(key, str) and isinstance(value, dict) and all(
                field in value for field in ("width", "height", "fps", "bit_rate")
            ):
                _VIDEO_PROFILE_CACHE[tuple(key.split("|", 2))] = value


def _save_video_profile_cache():
    """Persiste perfiles técnicos; un error de caché no bloquea el render."""
    with _VIDEO_PROFILE_CACHE_LOCK:
        payload = {"|".join(key): value for key, value in list(_VIDEO_PROFILE_CACHE.items())[-1500:]}
    _VIDEO_PROFILE_STORE.save(payload)


def _parse_frame_rate(value):
    """Convierte una tasa de cuadros como 30000/1001 a FPS decimal."""
    try:
        if not value or value == "0/0":
            return 0.0
        if "/" in str(value):
            numerator, denominator = str(value).split("/", 1)
            denominator = float(denominator)
            return float(numerator) / denominator if denominator else 0.0
        return float(value)
    except (TypeError, ValueError, ZeroDivisionError):
        return 0.0


def probe_video_profile(path):
    """Obtiene métricas técnicas; cachea por ruta, tamaño y mtime para proyectos grandes."""
    global _VIDEO_PROFILE_CACHE_SAVE_COUNTER
    _load_video_profile_cache()
    path = Path(path).expanduser().resolve(strict=False)
    try:
        stat = path.stat()
        cache_key = (str(path), str(stat.st_size), str(stat.st_mtime_ns))
        cached = _VIDEO_PROFILE_CACHE.get(cache_key)
        if cached is not None:
            return dict(cached)
    except OSError:
        cache_key = None
    ffprobe = find_ffprobe()
    if not ffprobe:
        raise RuntimeError("No encuentro FFprobe para analizar la calidad de los clips.")
    try:
        proc = subprocess.run(
            [ffprobe, "-v", "error", "-select_streams", "v:0",
             "-show_entries", "stream=width,height,avg_frame_rate,r_frame_rate,bit_rate",
             "-of", "json", str(path)],
            capture_output=True, text=True, errors="replace", timeout=30,
        )
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(f"FFprobe tardó demasiado al analizar la imagen de {Path(path).name}.") from exc
    if proc.returncode != 0:
        raise RuntimeError((proc.stderr or "No se pudieron leer los datos del video.").strip()[-1200:])
    try:
        streams = json.loads(proc.stdout or "{}").get("streams", [])
        stream = streams[0] if streams else {}
        fps = _parse_frame_rate(stream.get("avg_frame_rate")) or _parse_frame_rate(stream.get("r_frame_rate"))
        result = {
            "width": max(0, int(stream.get("width") or 0)),
            "height": max(0, int(stream.get("height") or 0)),
            "fps": max(0.0, fps),
            "bit_rate": max(0, int(stream.get("bit_rate") or 0)),
        }
        if cache_key is not None:
            with _VIDEO_PROFILE_CACHE_LOCK:
                _VIDEO_PROFILE_CACHE[cache_key] = result
                if len(_VIDEO_PROFILE_CACHE) > 1500:
                    for stale_key in list(_VIDEO_PROFILE_CACHE)[:200]:
                        _VIDEO_PROFILE_CACHE.pop(stale_key, None)
                _VIDEO_PROFILE_CACHE_SAVE_COUNTER += 1
                if _VIDEO_PROFILE_CACHE_SAVE_COUNTER >= 16:
                    _save_video_profile_cache()
                    _VIDEO_PROFILE_CACHE_SAVE_COUNTER = 0
        return result
    except (ValueError, TypeError, json.JSONDecodeError, IndexError):
        return {"width": 0, "height": 0, "fps": 0.0, "bit_rate": 0}

def _clip_quality_score(profile, duration, framing, width=WIDTH, height=HEIGHT):
    """Puntuación técnica orientativa, calibrada a la resolución de salida."""
    profile_width = max(0, int(profile.get("width", 0)))
    profile_height = max(0, int(profile.get("height", 0)))
    source_fps = max(0.0, float(profile.get("fps", 0.0)))
    pixels = profile_width * profile_height
    target_pixels = max(1, int(width) * int(height))
    min_pixels = 640 * 360
    if pixels <= min_pixels:
        resolution_score = 0.0
    else:
        resolution_score = max(0.0, min(1.0,
            math.log2(pixels / min_pixels) / max(0.001, math.log2(max(target_pixels, min_pixels + 1) / min_pixels))))
    fps_score = max(0.0, min(1.0, (source_fps - 15.0) / 45.0))
    aspect = profile_width / profile_height if profile_width and profile_height else int(width) / int(height)
    target_aspect = int(width) / int(height)
    aspect_fit = math.exp(-abs(math.log(max(0.05, aspect) / target_aspect)))
    if framing == "Fondo desenfocado":
        aspect_score = 0.70 + 0.30 * aspect_fit
    else:
        aspect_score = aspect_fit
    duration_score = min(1.0, max(0.0, float(duration)) / 6.0)
    return 0.57 * resolution_score + 0.15 * fps_score + 0.23 * aspect_score + 0.05 * duration_score

def _order_for_visual_variety(items, target_aspect=None):
    """Ordena clips por calidad y variedad evitando cálculos repetidos por iteración."""
    if not items:
        return []
    target_aspect = float(target_aspect or (WIDTH / HEIGHT))

    # Calcula una vez las propiedades usadas por cada comparación greedy.
    # Antes se recalculaban orientación, ratio y logaritmos en cada vuelta y,
    # además, list.remove() recorría la lista por segunda vez para quitar el elegido.
    features = []
    first_index = 0
    first_key = None
    for index, item in enumerate(items):
        profile = item["profile"]
        width = profile.get("width", 0)
        height = profile.get("height", 0)
        ratio = width / max(1, height) if width else target_aspect
        if not width or not height:
            orientation = "unknown"
        elif ratio < 0.78:
            orientation = "portrait"
        elif ratio > 1.22:
            orientation = "landscape"
        else:
            orientation = "square"
        base_score = float(item["score"])
        tie_key = (base_score, float(item["duration"]), item["path"].name.casefold())
        if first_key is None or tie_key > first_key:
            first_key = tie_key
            first_index = index
        features.append({
            "ratio_log": math.log(max(0.05, ratio)),
            "orientation": orientation,
            "score": base_score,
            "name": item["path"].name.casefold(),
        })

    ordered_indices = [first_index]
    selected = [False] * len(items)
    selected[first_index] = True
    while len(ordered_indices) < len(items):
        previous = features[ordered_indices[-1]]
        previous_orientation = previous["orientation"]
        previous_log = previous["ratio_log"]
        best_index = -1
        best_key = None
        for index, feature in enumerate(features):
            if selected[index]:
                continue
            # log(a/b) = log(a)-log(b): evita un log() por candidato y vuelta.
            ratio_difference = min(1.0, abs(feature["ratio_log"] - previous_log) / 1.5)
            orientation_bonus = 0.075 if feature["orientation"] != previous_orientation else 0.0
            order_score = feature["score"] + orientation_bonus + 0.035 * ratio_difference
            candidate_key = (order_score, feature["score"], feature["name"])
            # Comparación estricta conserva el desempate estable por orden original.
            if best_key is None or candidate_key > best_key:
                best_key = candidate_key
                best_index = index
        if best_index < 0:  # Defensa ante una lista inconsistente.
            break
        selected[best_index] = True
        ordered_indices.append(best_index)
    return [items[index] for index in ordered_indices]

def _duration_prefix_sums(items):
    """Suma duraciones acumuladas para resolver cobertura en O(n), no O(n²)."""
    totals = [0.0]
    for item in items:
        totals.append(totals[-1] + float(item["duration"]))
    return totals

def _allocate_unique_takes(items, target_duration):
    """Reparte duración mediante water-filling en O(n log n), sin iterar 70 veces."""
    capacities = [max(0.0, float(item["duration"])) for item in items]
    if not capacities:
        return []
    target_duration = max(0.0, float(target_duration))
    total_capacity = sum(capacities)
    if total_capacity <= target_duration + 1e-6:
        return capacities

    # Encuentra el nivel común de recorte con una pasada sobre capacidades
    # ordenadas. Evita 70 sumas completas dentro de una búsqueda binaria.
    sorted_capacities = sorted(capacities)
    remaining = target_duration
    active_count = len(sorted_capacities)
    previous = 0.0
    level = 0.0
    for capacity in sorted_capacities:
        rise_cost = (capacity - previous) * active_count
        if remaining >= rise_cost:
            remaining -= rise_cost
            active_count -= 1
            previous = capacity
            level = capacity
            if active_count == 0:
                break
        else:
            level = previous + remaining / active_count
            break
    takes = [min(capacity, level) for capacity in capacities]

    # Corrige residuos de coma flotante sin superar la capacidad de una fuente.
    delta = target_duration - sum(takes)
    if abs(delta) > 1e-7:
        for index, capacity in enumerate(capacities):
            room = capacity - takes[index] if delta > 0 else takes[index]
            adjustment = min(abs(delta), max(0.0, room))
            takes[index] += adjustment if delta > 0 else -adjustment
            delta += -adjustment if delta > 0 else adjustment
            if abs(delta) <= 1e-7:
                break
    return takes

def _frame_quality_cache_key(path, timestamp) -> str | None:
    """Construye una clave invalidable cuando cambia el archivo de origen."""
    try:
        source = Path(path).expanduser().resolve(strict=False)
        stat = source.stat()
        moment = float(timestamp)
        if not math.isfinite(moment):
            return None
        return json.dumps(
            [str(source), stat.st_size, stat.st_mtime_ns, getattr(stat, "st_ino", 0), round(moment, 3)],
            ensure_ascii=False, separators=(",", ":"),
        )
    except (OSError, TypeError, ValueError, OverflowError):
        return None


def _load_frame_quality_cache() -> None:
    """Carga puntuaciones técnicas verificadas; la caché nunca bloquea el análisis."""
    global _FRAME_QUALITY_CACHE_LOADED
    with _FRAME_QUALITY_CACHE_LOCK:
        if _FRAME_QUALITY_CACHE_LOADED:
            return
        _FRAME_QUALITY_CACHE_LOADED = True
        payload = _FRAME_QUALITY_CACHE_STORE.load()
        if not isinstance(payload, dict):
            return
        for key, value in list(payload.items())[-_FRAME_QUALITY_CACHE_MAX:]:
            if not isinstance(key, str):
                continue
            try:
                score = float(value)
            except (TypeError, ValueError, OverflowError):
                continue
            if math.isfinite(score) and 0.0 <= score <= 1.0:
                _FRAME_QUALITY_CACHE[key] = score


def _save_frame_quality_cache() -> None:
    """Persiste una ventana acotada de puntuaciones de fotogramas."""
    with _FRAME_QUALITY_CACHE_LOCK:
        payload = dict(list(_FRAME_QUALITY_CACHE.items())[-_FRAME_QUALITY_CACHE_MAX:])
    _FRAME_QUALITY_CACHE_STORE.save(payload)


def _cached_frame_quality(cache_key: str | None) -> float | None:
    if cache_key is None:
        return None
    _load_frame_quality_cache()
    with _FRAME_QUALITY_CACHE_LOCK:
        cached = _FRAME_QUALITY_CACHE.pop(cache_key, None)
        if cached is not None:
            _FRAME_QUALITY_CACHE[cache_key] = cached
        return cached


def _remember_frame_quality(cache_key: str | None, score: float) -> None:
    global _FRAME_QUALITY_CACHE_SAVE_COUNTER
    if cache_key is None:
        return
    should_save = False
    with _FRAME_QUALITY_CACHE_LOCK:
        _FRAME_QUALITY_CACHE.pop(cache_key, None)
        _FRAME_QUALITY_CACHE[cache_key] = score
        while len(_FRAME_QUALITY_CACHE) > _FRAME_QUALITY_CACHE_MAX:
            _FRAME_QUALITY_CACHE.pop(next(iter(_FRAME_QUALITY_CACHE)))
        _FRAME_QUALITY_CACHE_SAVE_COUNTER += 1
        if _FRAME_QUALITY_CACHE_SAVE_COUNTER >= 32:
            _FRAME_QUALITY_CACHE_SAVE_COUNTER = 0
            should_save = True
    if should_save:
        _save_frame_quality_cache()


def _sample_frame_quality(path, timestamp):
    """Puntúa un fotograma y reutiliza el resultado mientras la fuente no cambie."""
    cache_key = _frame_quality_cache_key(path, timestamp)
    cached_score = _cached_frame_quality(cache_key)
    if cached_score is not None:
        return cached_score

    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        return None
    try:
        proc = subprocess.run(
            [ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin", "-ss", f"{max(0.0, timestamp):.3f}",
             "-i", str(path), "-frames:v", "1", "-vf", "scale=96:96:force_original_aspect_ratio=decrease",
             "-f", "image2pipe", "-vcodec", "png", "pipe:1"],
            capture_output=True, timeout=4,
        )
        if proc.returncode != 0 or not proc.stdout:
            return None
        from PIL import Image, ImageFilter, ImageStat
        with Image.open(io.BytesIO(proc.stdout)) as opened:
            gray = opened.convert("L").resize((64, 64))
            stats = ImageStat.Stat(gray)
            brightness = stats.mean[0]
            contrast = stats.stddev[0]
            edges = ImageStat.Stat(gray.filter(ImageFilter.FIND_EDGES)).mean[0]
        pixels = list(gray.tobytes())
        laplacian_values = []
        for y in range(1, 63):
            row_offset = y * 64
            for x in range(1, 63):
                index = row_offset + x
                laplacian_values.append(
                    4 * pixels[index]
                    - pixels[index - 1]
                    - pixels[index + 1]
                    - pixels[index - 64]
                    - pixels[index + 64]
                )
        laplacian_mean = sum(laplacian_values) / max(1, len(laplacian_values))
        laplacian_variance = sum(
            (value - laplacian_mean) ** 2 for value in laplacian_values
        ) / max(1, len(laplacian_values))
        sharpness_score = min(1.0, math.sqrt(max(0.0, laplacian_variance)) / 55.0)
        exposure = max(0.0, 1.0 - abs(brightness - 120.0) / 130.0)
        contrast_score = min(1.0, contrast / 75.0)
        detail_score = min(1.0, edges / 48.0)
        score = (
            0.32 * exposure
            + 0.22 * contrast_score
            + 0.27 * detail_score
            + 0.19 * sharpness_score
        )
        if cache_key == _frame_quality_cache_key(path, timestamp):
            _remember_frame_quality(cache_key, score)
        return score
    except Exception:
        return None

def _choose_segment_start(path, source_duration, take, log, source_offset=0.0):
    """Elige el mejor inicio entre muestras técnicas y puntos de cambio de escena."""
    source_duration = max(0.0, float(source_duration))
    source_offset = max(0.0, float(source_offset))
    max_start = max(0.0, source_duration - float(take))
    if max_start <= 0.12:
        return source_offset
    if not Path(path).is_file():
        fallback = round(max_start * 0.5, 3)
        log(
            f"No se pudo analizar {Path(path).name}; se usa el punto medio "
            "determinista del fragmento disponible."
        )
        return source_offset + fallback
    relative_candidates = {0.0, max_start * 0.5, max_start}
    # Los cambios de escena aportan puntos de inicio naturales; se acota el análisis
    # para mantener el tiempo de procesamiento razonable.
    if source_offset == 0.0:
        for point in _detect_scene_boundaries(path, source_duration):
            if point <= max_start:
                relative_candidates.add(point)
            shifted = point - min(0.25, max_start * 0.1)
            if 0.0 <= shifted <= max_start:
                relative_candidates.add(shifted)
    candidates = sorted(relative_candidates)
    if len(candidates) > 6:
        stride = (len(candidates) - 1) / 5
        candidates = [candidates[round(i * stride)] for i in range(6)]
    scored = []
    sample_offset = min(max(0.05, take * 0.45), max(0.05, take - 0.05))
    for start in candidates:
        timestamp = source_offset + min(source_duration - 0.02, start + sample_offset)
        score = _sample_frame_quality(path, timestamp)
        if score is not None:
            scored.append((score, start))
    if not scored:
        fallback = round(max_start * 0.5, 3)
        log(
            f"No se pudo medir la calidad de fotogramas de {Path(path).name}; "
            "se usa el punto medio determinista del fragmento disponible."
        )
        return source_offset + fallback
    best_score, best_start = max(scored, key=lambda item: item[0])
    log(f"Análisis de {Path(path).name}: fragmento elegido por escena/exposición/detalle (puntuación {best_score:.2f}).")
    return source_offset + best_start


# El caché pertenece a este módulo y se persiste al cerrar el proceso.
import atexit
atexit.register(_save_video_profile_cache)
atexit.register(_save_frame_quality_cache)
