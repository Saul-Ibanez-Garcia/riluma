#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Selección y orden semántico opcional basada en CLIP local.

No descarga modelos ni envía medios a servicios remotos. El usuario selecciona
un directorio de modelo CLIP que ya tenga en disco. Transformers y Torch son
opciones; el modo convencional no depende de ellos.
"""
from __future__ import annotations

import hashlib
from bisect import bisect_left, bisect_right, insort
import io
import json
import math
import os
import re
import subprocess
import threading
from concurrent.futures import ThreadPoolExecutor
from collections import OrderedDict
from pathlib import Path

from torch_runtime import configure_torch_cpu_runtime
from typing import Any
from narrative_structure import analyze_narrative_arc

try:
    from .semantic_transcript import DEFAULT_SEGMENT_SECONDS as _SEGMENT_SECONDS, transcript_segments
    from .semantic_assignment import order_sources_for_story, _maximum_weight_assignment
except ImportError:
    from semantic_transcript import DEFAULT_SEGMENT_SECONDS as _SEGMENT_SECONDS, transcript_segments
    from semantic_assignment import order_sources_for_story, _maximum_weight_assignment

try:
    from .riluma_backend.infrastructure.cache_store import semantic_cache_store
except ImportError:
    from riluma_backend.infrastructure.cache_store import semantic_cache_store
_SEMANTIC_CACHE_VERSION = 3
_SEMANTIC_CACHE_MAX_ENTRIES = 128
_SEMANTIC_CACHE_MAX_BYTES = 12 * 1024 * 1024
_SEMANTIC_CACHE: OrderedDict[tuple, dict[str, Any]] = OrderedDict()
_SEMANTIC_CACHE_LOCK = threading.RLock()
_SEMANTIC_CACHE_LOADED = False
_SEMANTIC_CACHE_STORE = semantic_cache_store()


def _semantic_cache_path() -> Path:
    """Ruta semántica dedicada; nunca comparte datos con perfiles FFprobe."""
    return _SEMANTIC_CACHE_STORE.path


def _validate_cached_candidates(value: Any) -> list[dict[str, Any]] | None:
    """Rechaza entradas dañadas sin convertir la caché en requisito del backend."""
    if not isinstance(value, list) or len(value) > 64:
        return None
    cleaned = []
    try:
        for candidate in value:
            if not isinstance(candidate, dict):
                return None
            offset = float(candidate["offset"])
            scores = candidate.get("scores", [])
            if not isinstance(scores, list) or len(scores) > 20000:
                return None
            scores = [float(score) for score in scores]
            if not math.isfinite(offset) or any(not math.isfinite(score) for score in scores):
                return None
            cleaned_candidate = {"offset": max(0.0, offset), "scores": scores}
            visual_quality = candidate.get("visual_quality")
            if visual_quality is not None:
                visual_quality = float(visual_quality)
                if not math.isfinite(visual_quality) or not 0.0 <= visual_quality <= 1.0:
                    return None
                cleaned_candidate["visual_quality"] = visual_quality
            focuses = candidate.get("focuses")
            if focuses is not None:
                if not isinstance(focuses, list) or len(focuses) > 200:
                    return None
                if scores and len(focuses) != len(scores):
                    return None
                cleaned_focuses = []
                for focus in focuses:
                    if not isinstance(focus, (list, tuple)) or len(focus) != 2:
                        return None
                    x, y = float(focus[0]), float(focus[1])
                    if not math.isfinite(x) or not math.isfinite(y):
                        return None
                    if not 0.0 <= x <= 1.0 or not 0.0 <= y <= 1.0:
                        return None
                    cleaned_focuses.append([x, y])
                cleaned_candidate["focuses"] = cleaned_focuses
            cleaned.append(cleaned_candidate)
    except (KeyError, TypeError, ValueError, OverflowError):
        return None
    return cleaned


def _load_semantic_cache() -> None:
    """Carga resultados CLIP desde su namespace independiente."""
    global _SEMANTIC_CACHE_LOADED
    with _SEMANTIC_CACHE_LOCK:
        if _SEMANTIC_CACHE_LOADED:
            return
        _SEMANTIC_CACHE_LOADED = True
        payload = _SEMANTIC_CACHE_STORE.load()
        if not isinstance(payload, dict) or payload.get("version") != _SEMANTIC_CACHE_VERSION:
            return
        entries = payload.get("entries", [])
        if not isinstance(entries, list):
            return
        for entry in entries[-_SEMANTIC_CACHE_MAX_ENTRIES:]:
            if not isinstance(entry, dict) or not isinstance(entry.get("key"), list):
                continue
            key = entry["key"]
            if len(key) != 8 or any(not isinstance(part, (str, int, float)) for part in key):
                continue
            candidates = _validate_cached_candidates(entry.get("scene_candidates"))
            if candidates is not None:
                _SEMANTIC_CACHE[tuple(key)] = {"scene_candidates": candidates}
        while len(_SEMANTIC_CACHE) > _SEMANTIC_CACHE_MAX_ENTRIES:
            _SEMANTIC_CACHE.popitem(last=False)


def _save_semantic_cache() -> None:
    """Guarda puntajes CLIP (no fotogramas ni pesos) mediante persistencia atómica."""
    with _SEMANTIC_CACHE_LOCK:
        entries = []
        for key, value in list(_SEMANTIC_CACHE.items())[-_SEMANTIC_CACHE_MAX_ENTRIES:]:
            candidates = _validate_cached_candidates(value.get("scene_candidates", []))
            if candidates is not None:
                entries.append({"key": list(key), "scene_candidates": candidates})
    payload = {"version": _SEMANTIC_CACHE_VERSION, "entries": entries}
    if _SEMANTIC_CACHE_STORE.save(payload):
        return
    # Si supera el límite, conserva las entradas más recientes sin crecer sin control.
    while len(entries) > 1:
        entries.pop(0)
        if _SEMANTIC_CACHE_STORE.save({"version": _SEMANTIC_CACHE_VERSION, "entries": entries}):
            return


def _model_cache_signature(model_dir: Path) -> str:
    """Invalida resultados si cambia configuración, tokenizador o pesos CLIP locales."""
    names = {
        "config.json", "preprocessor_config.json", "processor_config.json",
        "tokenizer.json", "tokenizer_config.json", "special_tokens_map.json",
        "vocab.json", "merges.txt", "model.safetensors.index.json",
        "pytorch_model.bin.index.json", "model.safetensors", "pytorch_model.bin",
    }
    details = []
    try:
        candidates = [path for path in model_dir.iterdir()
                      if path.is_file() and (path.name in names or path.suffix.lower() in {".safetensors", ".bin"})]
    except OSError:
        candidates = []
    for path in sorted(candidates, key=lambda item: item.name.casefold()):
        try:
            stat = path.stat()
            details.append((path.name, stat.st_size, stat.st_mtime_ns))
        except OSError:
            continue
    return hashlib.sha256(json.dumps(details, separators=(",", ":")).encode("utf-8")).hexdigest()[:20]


def _extract_frame(path: Path, timestamp: float, ffmpeg: str):
    """Decodifica un único fotograma como imagen PIL, acotando tamaño y tiempo."""
    try:
        proc = subprocess.run(
            [ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin", "-ss", f"{max(0.0, timestamp):.3f}",
             "-i", str(path), "-frames:v", "1", "-vf",
             "scale=224:224:force_original_aspect_ratio=decrease",
             "-f", "image2pipe", "-vcodec", "png", "pipe:1"],
            capture_output=True, timeout=15,
        )
        if proc.returncode != 0 or not proc.stdout:
            detail = (proc.stderr or b"").decode("utf-8", "replace")[-500:]
            raise RuntimeError(f"No se pudo extraer un fotograma de {path.name}: {detail}")
        from PIL import Image
        with Image.open(io.BytesIO(proc.stdout)) as image:
            return image.convert("RGB").copy()
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(f"El análisis semántico tardó demasiado en {path.name}.") from exc


def _pad_image_for_clip(image: Any):
    """Ajusta una imagen a cuadrado sin recortar contenido ni usar barras negras."""
    from PIL import Image

    width, height = image.size
    side = max(1, max(width, height))
    scale = min(1.0, 224.0 / side)
    resized = image.resize((max(1, int(round(width * scale))),
                            max(1, int(round(height * scale)))), Image.Resampling.LANCZOS)
    canvas = Image.new("RGB", (224, 224), (112, 112, 112))
    left = (224 - resized.width) // 2
    top = (224 - resized.height) // 2
    canvas.paste(resized, (left, top))
    return canvas


def _portrait_focus_crops(image: Any, target_aspect: float = 9.0 / 16.0):
    """Devuelve tres encuadres verticales candidatos y su posición de recorte.

    CLIP evalúa el contenido de cada región frente a cada tramo de narración.
    No se añaden modelos ni descargas: se reutilizan los pesos CLIP ya cargados.
    Las posiciones son coordenadas del filtro crop (0 = inicio, 1 = final).
    """
    width, height = image.size
    if width < 8 or height < 8:
        return [(image.copy(), 0.5, 0.5)]
    aspect = width / max(1, height)
    if aspect >= target_aspect:
        crop_width = min(width, max(8, int(round(height * target_aspect))))
        span = max(0, width - crop_width)
        if span < 4:
            return [(image.copy(), 0.5, 0.5)]
        placements = (0.5, 0.0, 1.0)
        return [
            (image.crop((int(round(span * anchor)), 0,
                         int(round(span * anchor)) + crop_width, height)), anchor, 0.5)
            for anchor in placements
        ]
    crop_height = min(height, max(8, int(round(width / target_aspect))))
    span = max(0, height - crop_height)
    if span < 4:
        return [(image.copy(), 0.5, 0.5)]
    placements = (0.5, 0.0, 1.0)
    return [
        (image.crop((0, int(round(span * anchor)), width,
                     int(round(span * anchor)) + crop_height)), 0.5, anchor)
        for anchor in placements
    ]


def _frame_visual_quality(image: Any) -> float:
    """Estima exposición, contraste y detalle del fotograma CLIP ya decodificado.

    Es una señal auxiliar, no un clasificador de belleza: evita favorecer
    fotogramas casi negros/sobreexpuestos o sin detalle, pero conserva la
    relevancia semántica como criterio principal. Trabaja sobre la misma imagen
    que ya se extrae para CLIP, por lo que no lanza otro proceso FFmpeg.
    """
    from PIL import ImageFilter, ImageStat

    grayscale = image.convert("L")
    # Si el propio video contiene bandas letterbox casi negras en los bordes,
    # se excluyen de esta métrica auxiliar; el fotograma se conserva completo
    # para CLIP y para los encuadres regionales.
    pixels = grayscale.load()
    frame_width, frame_height = grayscale.size

    def dark_column(x: int) -> bool:
        return sum(pixels[x, y] <= 3 for y in range(frame_height)) >= frame_height * 0.995

    def dark_row(y: int) -> bool:
        return sum(pixels[x, y] <= 3 for x in range(frame_width)) >= frame_width * 0.995

    left, right, top, bottom = 0, frame_width, 0, frame_height
    while left < right - 32 and dark_column(left):
        left += 1
    while right > left + 32 and dark_column(right - 1):
        right -= 1
    while top < bottom - 32 and dark_row(top):
        top += 1
    while bottom > top + 32 and dark_row(bottom - 1):
        bottom -= 1
    if right - left >= 32 and bottom - top >= 32:
        grayscale = grayscale.crop((left, top, right, bottom))
    grayscale = grayscale.resize((64, 64))
    statistics = ImageStat.Stat(grayscale)
    brightness = float(statistics.mean[0])
    contrast = float(statistics.stddev[0])
    edge_detail = float(ImageStat.Stat(grayscale.filter(ImageFilter.FIND_EDGES)).mean[0])

    exposure_score = max(0.0, min(1.0, 1.0 - abs(brightness - 118.0) / 145.0))
    contrast_score = max(0.0, min(1.0, contrast / 68.0))
    detail_score = max(0.0, min(1.0, edge_detail / 52.0))
    # La exposición pesa más; una escena deliberadamente suave no debe
    # descartarse solo por tener pocos bordes.
    quality = 0.46 * exposure_score + 0.29 * contrast_score + 0.25 * detail_score
    return round(max(0.0, min(1.0, quality)), 4)


def _load_model(model_path: str):
    path = Path(str(model_path or "")).expanduser()
    if not str(model_path or "").strip() or not path.is_dir():
        raise RuntimeError("Para usar el montaje semántico, selecciona una carpeta local de modelo CLIP.")
    if not (path / "config.json").is_file():
        raise RuntimeError("La carpeta seleccionada no parece un modelo Transformers. Debe contener config.json y los archivos del modelo CLIP.")
    try:
        import torch
        from transformers import CLIPModel, CLIPProcessor
    except ImportError as exc:
        raise RuntimeError(
            "El modo semántico necesita las dependencias opcionales Torch y Transformers. "
            "Instala requirements-ai.txt en el entorno de la aplicación y vuelve a abrirla."
        ) from exc
    try:
        processor = CLIPProcessor.from_pretrained(str(path), local_files_only=True)
        model = CLIPModel.from_pretrained(str(path), local_files_only=True)
    except Exception as exc:
        raise RuntimeError(
            "No se pudo cargar el modelo CLIP local. Asegúrate de haber descargado todos sus archivos "
            f"y de que sean compatibles con Transformers. Detalle: {exc}"
        ) from exc
    configure_torch_cpu_runtime(torch)
    requested_device = os.environ.get("RILUMA_CLIP_DEVICE", "auto").lower().strip()
    if requested_device not in {"auto", "cpu", "cuda", "mps"}:
        raise RuntimeError("RILUMA_CLIP_DEVICE debe ser auto, cpu, cuda o mps.")
    cuda_available = torch.cuda.is_available()
    mps_backend = getattr(getattr(torch, "backends", None), "mps", None)
    mps_available = bool(mps_backend and mps_backend.is_available())
    if requested_device == "cuda" and not cuda_available:
        raise RuntimeError("Se solicitó GPU CUDA para CLIP, pero Torch no detecta una GPU compatible. Usa auto, mps o cpu.")
    if requested_device == "mps" and not mps_available:
        raise RuntimeError("Se solicitó Apple Metal (MPS) para CLIP, pero no está disponible. Usa auto o cpu.")
    if requested_device in {"cuda", "mps"}:
        device = requested_device
    elif requested_device == "auto" and cuda_available:
        device = "cuda"
    elif requested_device == "auto" and mps_available:
        device = "mps"
    else:
        device = "cpu"
    model.to(device)
    model.eval()
    return torch, model, processor, device


def _parse_scene_offsets(showinfo: str, source_offset: float, duration: float,
                         min_gap: float = 0.18) -> list[float]:
    """Convierte los pts_time de showinfo en tiempos relativos al recorte."""
    offset = max(0.0, float(source_offset))
    length = max(0.0, float(duration))
    values = []
    for match in re.finditer(r"pts_time:\s*(-?\d+(?:\.\d+)?)", showinfo or ""):
        try:
            stamp = float(match.group(1))
        except ValueError:
            continue
        # La detección usa -ss antes de -i y conserva los PTS de origen.
        # Por eso todos los tiempos se convierten respecto del inicio del recorte.
        relative = stamp - offset if offset > 0 else stamp
        relative = min(length, max(0.0, relative))
        if relative <= 0.12 or relative >= length - 0.12:
            continue
        if not values or all(abs(relative - item) >= min_gap for item in values):
            values.append(relative)
    return sorted(values)


def _detect_scene_offsets(path: Path, source_offset: float, duration: float,
                          ffmpeg: str, max_points: int = 12) -> list[float]:
    """Usa el detector scene de FFmpeg para proponer puntos internos del recorte."""
    if duration < 0.6:
        return []
    # Busca medio segundo antes del recorte y conserva los PTS originales.
    # El seek de entrada evita decodificar desde el principio de archivos largos;
    # el preroll permite al filtro scene observar fotogramas previos al intervalo,
    # y el seek de salida fija el inicio exacto del tramo que queremos analizar.
    seek_start = max(0.0, float(source_offset) - 0.5)
    command = [
        ffmpeg, "-hide_banner", "-nostdin",
        "-ss", f"{seek_start:.3f}", "-i", str(path), "-copyts",
        "-ss", f"{max(0.0, source_offset):.3f}", "-t", f"{duration:.3f}", "-vf",
        "select='gt(scene,0.28)',showinfo", "-an", "-f", "null", "-",
    ]
    try:
        proc = subprocess.run(command, capture_output=True, timeout=min(30, max(8, duration * 1.5)))
    except (OSError, subprocess.TimeoutExpired):
        return []
    text = (proc.stderr or b"").decode("utf-8", "replace")
    points = _parse_scene_offsets(text, source_offset, duration)
    if len(points) > max_points:
        indices = sorted({round(i * (len(points) - 1) / (max_points - 1)) for i in range(max_points)})
        points = [points[index] for index in indices]
    return points


def _ordered_candidate_offsets(scene_candidates, uniform, length):
    ordered, ordered_sorted = [], []
    for raw_value in scene_candidates + uniform:
        value = min(length - 0.05, max(0.05, float(raw_value)))
        position = bisect_left(ordered_sorted, value)
        too_close_left = position > 0 and value - ordered_sorted[position - 1] < 0.16
        too_close_right = position < len(ordered_sorted) and ordered_sorted[position] - value < 0.16
        if not too_close_left and not too_close_right:
            ordered.append(value)
            insort(ordered_sorted, value)
    return ordered


def _select_prioritized_candidates(ordered, scene_candidates, uniform, max_candidates):
    indexed = sorted((value, index) for index, value in enumerate(ordered))

    def first_nearby(value):
        left = bisect_left(indexed, (value - 0.03, -1))
        right = bisect_right(indexed, (value + 0.03, len(ordered) + 1))
        matches = [entry for entry in indexed[left:right] if abs(entry[0] - value) < 0.03]
        return min(matches, key=lambda entry: entry[1])[0] if matches else None

    selected = []
    for candidates, target_count in ((scene_candidates, max_candidates // 2), (uniform, max_candidates)):
        for value in candidates:
            match = first_nearby(value)
            if match is not None and all(abs(match - old) >= 0.16 for old in selected):
                selected.append(match)
            if len(selected) >= target_count:
                break
    return selected[:max_candidates]


def _candidate_offsets(path: Path, source_offset: float, duration: float,
                       ffmpeg: str, max_candidates: int = 8) -> list[float]:
    """Combina límites de escena con muestras distribuidas por todo el recorte."""
    length = max(0.2, float(duration))
    if length <= 1.0:
        return sorted({round(length * part, 3) for part in (0.2, 0.5, 0.8)})
    scene_points = _detect_scene_offsets(path, source_offset, length, ffmpeg)
    scene_candidates = [
        min(length - 0.08, point + min(0.18, length * 0.025)) for point in scene_points
    ]
    uniform = [length * part for part in (0.08, 0.22, 0.38, 0.50, 0.62, 0.78, 0.92)]
    ordered = _ordered_candidate_offsets(scene_candidates, uniform, length)
    if len(ordered) > max_candidates:
        ordered = _select_prioritized_candidates(ordered, scene_candidates, uniform, max_candidates)
    return sorted(round(value, 3) for value in ordered)

def _source_cache_details(item, model_dir, model_signature, text_hash):
    path = Path(item["path"]).resolve(strict=False)
    stat = path.stat()
    source_offset = max(0.0, float(item.get("source_offset", 0.0)))
    length = max(0.2, float(item.get("duration", item.get("source_duration", 1.0))))
    key = (
        str(path), stat.st_size, stat.st_mtime_ns, model_dir,
        model_signature, text_hash, round(source_offset, 3), round(length, 3),
    )
    return path, key, source_offset, length


def _cached_scene_candidates(key):
    with _SEMANTIC_CACHE_LOCK:
        cached = _SEMANTIC_CACHE.get(key)
        if cached is None:
            return None
        _SEMANTIC_CACHE.move_to_end(key)
        return [dict(candidate) for candidate in cached.get("scene_candidates", [])]


def _prepare_source_records(items, model_dir_path, model_signature, text_hash, log, cancel_event):
    """Construye claves estables de caché y separa las fuentes pendientes."""
    model_dir = str(model_dir_path)
    source_records, pending_sources = [], []
    for index, item in enumerate(items, start=1):
        _raise_if_cancelled(cancel_event)
        try:
            path, key, source_offset, length = _source_cache_details(
                item, model_dir, model_signature, text_hash,
            )
        except (OSError, TypeError, ValueError) as exc:
            raise RuntimeError(f"No se pudo leer el video {item.get('path')}: {exc}") from exc
        candidates = _cached_scene_candidates(key)
        record_index = len(source_records)
        source_records.append({
            "item": item, "path": path, "key": key,
            "source_offset": source_offset, "length": length,
            "scene_candidates": candidates or [],
        })
        if candidates is None:
            pending_sources.append((record_index, path, source_offset, length))
        if index % 8 == 0 or index == len(items):
            log(f"Preparando análisis semántico: {index}/{len(items)} fuentes…")
    return source_records, pending_sources

def _raise_if_cancelled(cancel_event):
    if cancel_event is not None and cancel_event.is_set():
        raise RuntimeError("Análisis semántico cancelado.")


def _analysis_worker_count(default=3, maximum=4):
    configured = os.environ.get("RILUMA_ANALYSIS_WORKERS", str(default)).strip()
    try:
        return max(1, min(maximum, int(configured)))
    except (TypeError, ValueError):
        return default


def _find_source_candidates(pending_sources, source_records, ffmpeg, cancel_event, log):
    """Detecta cortes en paralelo, acotando la concurrencia para no saturar CPU/IO."""
    if not pending_sources:
        return []

    def find_candidates(pending):
        record_index, path, source_offset, length = pending
        _raise_if_cancelled(cancel_event)
        return record_index, _candidate_offsets(path, source_offset, length, ffmpeg)

    missing_frames = []
    workers = min(_analysis_worker_count(), len(pending_sources))
    with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="ReelsSceneScan") as executor:
        for completed, (record_index, offsets) in enumerate(executor.map(find_candidates, pending_sources), 1):
            _raise_if_cancelled(cancel_event)
            record = source_records[record_index]
            candidates = [{"offset": offset, "scores": []} for offset in offsets]
            record["scene_candidates"] = candidates
            for candidate_index, candidate in enumerate(candidates):
                missing_frames.append((
                    record_index, candidate_index, record["path"],
                    record["source_offset"] + candidate["offset"],
                ))
            if completed % 4 == 0 or completed == len(pending_sources):
                log(f"Análisis semántico por escenas: {completed}/{len(pending_sources)} fuentes nuevas…")
    return missing_frames


def _extract_image_features(torch, model, processor, device, missing_frames, ffmpeg, cancel_event):
    """Extrae embeddings globales y de tres encuadres verticales por fotograma.
    configure_torch_cpu_runtime(torch)

    El embedding global conserva el contexto; los regionales encuentran qué
    franja del fotograma representa mejor cada idea narrada. Se mantienen los
    lotes pequeños para que el modo CPU no consuma memoria excesiva.
    """
    image_features = {}
    visual_quality = {}
    regional_features = {}
    regional_focuses = {}
    workers = min(_analysis_worker_count(), len(missing_frames))

    def extract_task(frame):
        _source_index, _candidate_index, frame_path, timestamp = frame
        _raise_if_cancelled(cancel_event)
        return _extract_frame(frame_path, timestamp, ffmpeg)

    with ThreadPoolExecutor(max_workers=max(1, workers), thread_name_prefix="ReelsFrameExtract") as executor:
        with torch.inference_mode():
            for batch_start in range(0, len(missing_frames), 6):
                _raise_if_cancelled(cancel_event)
                batch = missing_frames[batch_start:batch_start + 6]
                images = list(executor.map(extract_task, batch))
                inputs = processor(images=[_pad_image_for_clip(image) for image in images], return_tensors="pt")
                inputs = {key: value.to(device) for key, value in inputs.items()}
                vectors = model.get_image_features(**inputs)
                vectors = vectors / vectors.norm(dim=-1, keepdim=True).clamp(min=1e-12)

                crop_jobs = []
                for output_index, (source_index, candidate_index, _path, _timestamp) in enumerate(batch):
                    key = (source_index, candidate_index)
                    image_features[key] = vectors[output_index].detach().cpu()
                    visual_quality[key] = _frame_visual_quality(images[output_index])
                    crops = _portrait_focus_crops(images[output_index])
                    regional_focuses[key] = [(float(x), float(y)) for _crop, x, y in crops]
                    crop_jobs.extend((key, crop_index, crop) for crop_index, (crop, _x, _y) in enumerate(crops))

                for crop_start in range(0, len(crop_jobs), 12):
                    _raise_if_cancelled(cancel_event)
                    crop_batch = crop_jobs[crop_start:crop_start + 12]
                    crop_images = [_pad_image_for_clip(entry[2]) for entry in crop_batch]
                    crop_inputs = processor(images=crop_images, return_tensors="pt")
                    crop_inputs = {key: value.to(device) for key, value in crop_inputs.items()}
                    crop_vectors = model.get_image_features(**crop_inputs)
                    crop_vectors = crop_vectors / crop_vectors.norm(dim=-1, keepdim=True).clamp(min=1e-12)
                    for row, (key, crop_index, _crop) in enumerate(crop_batch):
                        regional_features.setdefault(key, [None] * len(regional_focuses[key]))[crop_index] = (
                            crop_vectors[row].detach().cpu()
                        )

    return image_features, visual_quality, regional_features, regional_focuses


def _extract_text_features(torch, model, processor, device, segment_texts, cancel_event):
    """Calcula los vectores del texto narrativo en lotes y conserva el orden."""
    configure_torch_cpu_runtime(torch)
    text_features = []
    with torch.inference_mode():
        for batch_start in range(0, len(segment_texts), 32):
            _raise_if_cancelled(cancel_event)
            batch = segment_texts[batch_start:batch_start + 32]
            inputs = processor(text=batch, return_tensors="pt", padding=True, truncation=True)
            inputs = {key: value.to(device) for key, value in inputs.items()}
            vectors = model.get_text_features(**inputs)
            vectors = vectors / vectors.norm(dim=-1, keepdim=True).clamp(min=1e-12)
            text_features.append(vectors.detach().cpu())
    return torch.cat(text_features, dim=0).T.contiguous()


def _collect_image_score_jobs(source_records, image_features):
    score_jobs, score_vectors, fresh_record_indices = [], [], []
    for source_index, record in enumerate(source_records):
        if _cached_scene_candidates(record["key"]) is not None:
            record["scene_candidates"] = _cached_scene_candidates(record["key"])
            continue
        fresh_record_indices.append(source_index)
        for candidate_index, _candidate in enumerate(record["scene_candidates"]):
            vector = image_features.get((source_index, candidate_index))
            if vector is not None:
                score_vectors.append(vector.reshape(-1))
                score_jobs.append((source_index, candidate_index))
    return score_jobs, score_vectors, fresh_record_indices


def _apply_image_text_similarities(
    torch, source_records, score_jobs, score_vectors, text_matrix,
    regional_features=None, regional_focuses=None,
):
    if not score_vectors:
        return
    regional_features = regional_features or {}
    regional_focuses = regional_focuses or {}
    image_matrix = torch.stack(score_vectors, dim=0)
    global_score_matrix = torch.matmul(image_matrix, text_matrix)
    for row_index, (source_index, candidate_index) in enumerate(score_jobs):
        candidate = source_records[source_index]["scene_candidates"][candidate_index]
        global_scores = global_score_matrix[row_index]
        key = (source_index, candidate_index)
        regions = regional_features.get(key) or []
        focuses = regional_focuses.get(key) or []
        if regions and focuses and len(regions) == len(focuses) and all(item is not None for item in regions):
            region_matrix = torch.stack(regions, dim=0)
            region_scores = torch.matmul(region_matrix, text_matrix)
            best_scores, best_indices = torch.max(region_scores, dim=0)
            # El contexto completo conserva más peso; la región añade un encuadre
            # relacionado con la idea hablada sin convertir el recorte en un zoom arbitrario.
            combined = 0.62 * global_scores + 0.38 * best_scores
            selected_focuses = [
                [float(focuses[int(region_index)][0]), float(focuses[int(region_index)][1])]
                for region_index in best_indices.tolist()
            ]
            candidate["focuses"] = selected_focuses
        else:
            combined = global_scores
        candidate["scores"] = [float(value) for value in combined.tolist()]


def _apply_visual_quality_scores(source_records, visual_quality):
    """Asocia la métrica visual al mismo candidato ya comparado por CLIP."""
    for (source_index, candidate_index), raw_score in visual_quality.items():
        if source_index < 0 or source_index >= len(source_records):
            continue
        candidates = source_records[source_index].get("scene_candidates", [])
        if candidate_index < 0 or candidate_index >= len(candidates):
            continue
        try:
            score = float(raw_score)
        except (TypeError, ValueError, OverflowError):
            continue
        if math.isfinite(score):
            candidates[candidate_index]["visual_quality"] = max(0.0, min(1.0, score))


def _cache_fresh_scene_candidates(source_records, fresh_record_indices):
    with _SEMANTIC_CACHE_LOCK:
        for source_index in fresh_record_indices:
            record = source_records[source_index]
            _SEMANTIC_CACHE[record["key"]] = {
                "scene_candidates": [dict(candidate) for candidate in record["scene_candidates"]]
            }
            _SEMANTIC_CACHE.move_to_end(record["key"])
        while len(_SEMANTIC_CACHE) > _SEMANTIC_CACHE_MAX_ENTRIES:
            _SEMANTIC_CACHE.popitem(last=False)


def _score_and_cache_features(
    torch, source_records, image_features, text_matrix, visual_quality=None,
    regional_features=None, regional_focuses=None,
):
    """Calcula similitudes globales/regionales, calidad y caché de candidatos."""
    jobs, vectors, fresh_records = _collect_image_score_jobs(source_records, image_features)
    _apply_image_text_similarities(
        torch, source_records, jobs, vectors, text_matrix,
        regional_features=regional_features, regional_focuses=regional_focuses,
    )
    _apply_visual_quality_scores(source_records, visual_quality or {})
    _cache_fresh_scene_candidates(source_records, fresh_records)

def _score_candidates_for_source(record, segment_count):
    candidates = record["scene_candidates"]
    if not candidates:
        candidates = [{
            "offset": min(record["length"] / 2.0, record["length"] - 0.01),
            "scores": [0.0] * segment_count,
        }]
    scores = []
    for segment_index in range(segment_count):
        available = [
            float(candidate["scores"][segment_index])
            for candidate in candidates
            if len(candidate.get("scores", [])) > segment_index
        ]
        scores.append(max(available, default=0.0))
    return candidates, scores


def _apply_source_selection_scores(items):
    relevances = [item["semantic_relevance"] for item in items]
    low, high = min(relevances), max(relevances)
    for item in items:
        normalized = 0.5 if high - low < 1e-5 else (item["semantic_relevance"] - low) / (high - low)
        technical = max(0.0, min(1.0, float(item.get("score", 0.5))))
        item["selection_score"] = 0.72 * normalized + 0.28 * technical


def _finalize_source_scores(source_records, segments, items, log):
    """Añade métricas semánticas y de calidad técnica a las fuentes originales."""
    per_source = []
    for record in source_records:
        candidates, scores = _score_candidates_for_source(record, len(segments))
        ranked = sorted(scores, reverse=True)
        coverage_count = min(4, len(ranked))
        coverage = sum(ranked[:coverage_count]) / max(1, coverage_count)
        item = record["item"]
        visual_scores = [
            float(candidate["visual_quality"])
            for candidate in candidates
            if candidate.get("visual_quality") is not None
        ]
        item.update({
            "scene_candidates": candidates,
            "semantic_scores": scores,
            "visual_quality": (sum(visual_scores) / len(visual_scores)) if visual_scores else None,
            "semantic_coverage": float(coverage),
            "semantic_relevance": float(0.70 * coverage + 0.30 * max(scores, default=-1.0)),
        })
        per_source.append(item)
    _apply_source_selection_scores(per_source)
    sample_count = sum(len(item.get("scene_candidates", [])) for item in per_source)
    quality_count = sum(
        1 for item in per_source for candidate in item.get("scene_candidates", [])
        if candidate.get("visual_quality") is not None
    )
    log(
        f"CLIP comparó {len(items)} fuentes y {sample_count} escenas/fotogramas candidatos "
        f"con {len(segments)} tramos de narración mediante el modelo local; "
        f"se compararon encuadres verticales por región y {quality_count} candidatos recibieron "
        "puntuación de exposición, contraste y detalle."
    )
    return per_source

def _run_semantic_inference(source_records, missing_frames, segments, model_dir, ffmpeg, cancel_event):
    if not missing_frames:
        return False
    torch, model, processor, device = _load_model(str(model_dir))
    image_features, visual_quality, regional_features, regional_focuses = _extract_image_features(
        torch, model, processor, device, missing_frames, ffmpeg, cancel_event,
    )
    text_matrix = _extract_text_features(
        torch, model, processor, device, [segment["text"] for segment in segments], cancel_event,
    )
    _score_and_cache_features(
        torch, source_records, image_features, text_matrix, visual_quality,
        regional_features=regional_features, regional_focuses=regional_focuses,
    )
    _save_semantic_cache()
    return True


def score_sources(items: list[dict[str, Any]], words: list[dict[str, Any]], target_duration: float,
                  context: str, model_path: str, log, cancel_event=None,
                  segment_seconds: float = _SEGMENT_SECONDS) -> list[dict[str, Any]]:
    """Coordina segmentación, caché, inferencia CLIP y puntuación por fuente."""
    if not items:
        raise RuntimeError("No hay fuentes que comparar mediante CLIP.")
    _raise_if_cancelled(cancel_event)
    ffmpeg = __import__("shutil").which("ffmpeg")
    if not ffmpeg:
        raise RuntimeError("FFmpeg es necesario para extraer fotogramas del análisis semántico.")
    segments = transcript_segments(words, target_duration, context, segment_seconds=segment_seconds)
    narrative_arc = analyze_narrative_arc(segments)
    if narrative_arc["ordering_warning_count"]:
        log(
            f"Análisis narrativo: {narrative_arc['ordering_warning_count']} posible(s) "
            "incoherencia(s) de orden; se anotan para revisión sin reordenar el guion automáticamente."
        )
    else:
        log(
            f"Análisis narrativo: {narrative_arc['linguistic_cue_scene_count']} "
            "segmento(s) contienen señales retóricas explícitas."
        )
    model_dir = Path(model_path).expanduser().resolve(strict=False)
    _load_semantic_cache()
    text_hash = hashlib.sha256("\n".join(segment["text"] for segment in segments).encode("utf-8")).hexdigest()
    source_records, pending = _prepare_source_records(
        items, model_dir, _model_cache_signature(model_dir), text_hash, log, cancel_event,
    )
    missing_frames = _find_source_candidates(pending, source_records, ffmpeg, cancel_event, log)
    analyzed = _run_semantic_inference(
        source_records, missing_frames, segments, model_dir, ffmpeg, cancel_event,
    )
    if not analyzed:
        log("Caché semántica local: se reutilizan los puntajes de escenas; no es necesario volver a cargar CLIP.")
    _raise_if_cancelled(cancel_event)
    _finalize_source_scores(source_records, segments, items, log)
    return segments



try:
    from .semantic_transcript import DEFAULT_SEGMENT_SECONDS as _SEGMENT_SECONDS, transcript_segments
    from .semantic_assignment import order_sources_for_story, _maximum_weight_assignment
except ImportError:
    from semantic_transcript import DEFAULT_SEGMENT_SECONDS as _SEGMENT_SECONDS, transcript_segments
    from semantic_assignment import order_sources_for_story, _maximum_weight_assignment


__all__ = ["transcript_segments", "score_sources", "order_sources_for_story", "_parse_scene_offsets", "_candidate_offsets", "_maximum_weight_assignment"]
