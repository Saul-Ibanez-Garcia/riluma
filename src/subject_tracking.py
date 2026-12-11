#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Detección local, identidad temporal y encuadre vertical de sujetos/objetos.

Usa YOLOS-tiny (COCO) si hay pesos locales. Asocia IDs efímeros dentro de cada
toma mediante geometría y firma cromática compacta; no identifica personas.
En ausencia del modelo, se conserva el encuadre CLIP y la saliencia disponibles.
"""
from __future__ import annotations

import hashlib
import importlib.util
import math
import os
import re
import subprocess
import sys
import threading
from collections import OrderedDict
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

from torch_runtime import configure_torch_cpu_runtime

MODEL_DIRECTORY_NAME = "yolos-tiny"
MODEL_REPOSITORY = "hustvl/yolos-tiny"
MODEL_REVISION = "1a00cc14a139ff40bac9aa00c745915cb7b5b751"
MODEL_WEIGHTS_SHA256 = "5a6a017a20cb522dd347271fa5bd670467e456176aaccd940090e50985ac6e74"
MODEL_REQUIRED_FILES = ("config.json", "preprocessor_config.json", "model.safetensors")
TARGET_ASPECT = 9.0 / 16.0

_MODEL_LOCK = threading.RLock()
_MODEL_CACHE: tuple[Any, Any, Any, str] | None = None
_MODEL_CACHE_PATH: str | None = None
_WEIGHT_VERIFICATION_CACHE: dict[tuple[str, int, int], bool] = {}
_FRAME_CACHE: OrderedDict[tuple[Any, ...], list[dict[str, Any]]] = OrderedDict()
_FRAME_CACHE_LOCK = threading.RLock()
_FRAME_CACHE_LIMIT = 512


def _finite(value: Any, fallback: float = 0.0) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return fallback
    return number if math.isfinite(number) else fallback

# Mapeo ligero de palabras frecuentes de narración a las clases COCO de YOLOS.
# No intenta inferir identidades ni atributos sensibles; solo categorías de objetos.
_LABEL_HINTS = {
    "persona": "person", "personas": "person", "gente": "person",
    "presentador": "person", "presentadora": "person", "hombre": "person",
    "mujer": "person", "niño": "person", "niña": "person", "persona": "person",
    "bicicleta": "bicycle", "bici": "bicycle", "auto": "car", "coche": "car",
    "carro": "car", "automóvil": "car", "moto": "motorcycle", "motocicleta": "motorcycle",
    "avión": "airplane", "avion": "airplane", "autobús": "bus", "camión": "truck",
    "barco": "boat", "pájaro": "bird", "pajaro": "bird", "ave": "bird",
    "gato": "cat", "perro": "dog", "caballo": "horse", "vaca": "cow",
    "mochila": "backpack", "sombrilla": "umbrella", "bolso": "handbag",
    "maleta": "suitcase", "pelota": "sports ball", "balón": "sports ball",
    "balon": "sports ball", "cometa": "kite", "patineta": "skateboard",
    "botella": "bottle", "vaso": "cup", "taza": "cup", "tenedor": "fork",
    "cuchillo": "knife", "cuchara": "spoon", "plato": "bowl", "plátano": "banana",
    "platano": "banana", "manzana": "apple", "sándwich": "sandwich", "sandwich": "sandwich",
    "naranja": "orange", "brócoli": "broccoli", "brocoli": "broccoli",
    "zanahoria": "carrot", "pizza": "pizza", "pastel": "cake", "silla": "chair",
    "sofá": "couch", "sofa": "couch", "planta": "potted plant", "cama": "bed",
    "mesa": "dining table", "televisión": "tv", "television": "tv", "pantalla": "tv",
    "laptop": "laptop", "computadora": "laptop", "ordenador": "laptop",
    "ratón": "mouse", "mouse": "mouse", "control": "remote", "teclado": "keyboard",
    "celular": "cell phone", "teléfono": "cell phone", "telefono": "cell phone",
    "microondas": "microwave", "horno": "oven", "tostadora": "toaster",
    "fregadero": "sink", "refrigerador": "refrigerator", "libro": "book",
    "reloj": "clock", "florero": "vase", "tijeras": "scissors", "peluche": "teddy bear",
    "cepillo": "toothbrush",
}


def _module_available(name: str) -> bool:
    try:
        return importlib.util.find_spec(name) is not None
    except (ImportError, ModuleNotFoundError, ValueError):
        return False


def _candidate_model_directories(configured_path: str | Path | None = None) -> list[Path]:
    values = [os.environ.get("RILUMA_YOLOS_MODEL", ""), str(configured_path or "")]
    candidates = [Path(value).expanduser() for value in values if value.strip()]
    home = Path.home()
    candidates.extend((
        home / ".cache" / "riluma" / "models" / MODEL_DIRECTORY_NAME,
        home / ".local" / "share" / "Riluma" / "models" / MODEL_DIRECTORY_NAME,
    ))
    for variable in ("LOCALAPPDATA", "APPDATA"):
        root = os.environ.get(variable)
        if root:
            candidates.append(Path(root) / "Riluma" / "models" / MODEL_DIRECTORY_NAME)
    module_root = Path(__file__).resolve().parent
    source_root = module_root.parent
    candidates.extend((
        source_root / "models" / MODEL_DIRECTORY_NAME,
        module_root / "models" / MODEL_DIRECTORY_NAME,
    ))
    bundled_root = getattr(sys, "_MEIPASS", None)
    if bundled_root:
        candidates.append(Path(bundled_root) / "models" / MODEL_DIRECTORY_NAME)
    hf_home = Path(os.environ.get("HF_HOME", home / ".cache" / "huggingface"))
    snapshots = hf_home / "hub" / "models--hustvl--yolos-tiny" / "snapshots"
    if snapshots.is_dir():
        try:
            candidates.extend(sorted(
                (entry for entry in snapshots.iterdir() if entry.is_dir()),
                key=lambda entry: entry.stat().st_mtime,
                reverse=True,
            ))
        except OSError:
            pass
    return candidates


def _verify_weights(path: Path) -> bool:
    try:
        stat = path.stat()
    except OSError:
        return False
    key = (str(path.resolve(strict=False)), stat.st_size, stat.st_mtime_ns)
    with _MODEL_LOCK:
        cached = _WEIGHT_VERIFICATION_CACHE.get(key)
    if cached is not None:
        return cached
    digest = hashlib.sha256()
    try:
        with path.open("rb") as stream:
            for chunk in iter(lambda: stream.read(4 * 1024 * 1024), b""):
                digest.update(chunk)
        valid = digest.hexdigest() == MODEL_WEIGHTS_SHA256
    except OSError:
        valid = False
    with _MODEL_LOCK:
        _WEIGHT_VERIFICATION_CACHE[key] = valid
        if len(_WEIGHT_VERIFICATION_CACHE) > 16:
            _WEIGHT_VERIFICATION_CACHE.pop(next(iter(_WEIGHT_VERIFICATION_CACHE)))
    return valid


def is_subject_model_directory(path: str | Path | None, *, verify_hash: bool = False) -> bool:
    if not path:
        return False
    directory = Path(path).expanduser()
    if not directory.is_dir() or not all((directory / name).is_file() for name in MODEL_REQUIRED_FILES):
        return False
    return not verify_hash or _verify_weights(directory / "model.safetensors")


def find_local_subject_model(configured_path: str | Path | None = None) -> Path | None:
    seen: set[str] = set()
    for candidate in _candidate_model_directories(configured_path):
        try:
            resolved = candidate.resolve(strict=False)
            key = os.path.normcase(str(resolved))
            if key in seen:
                continue
            seen.add(key)
            if is_subject_model_directory(resolved):
                return resolved
        except OSError:
            continue
    return None


def _load_detector(model_dir: Path):
    global _MODEL_CACHE, _MODEL_CACHE_PATH
    weight_path = model_dir / "model.safetensors"
    try:
        weight_stat = weight_path.stat()
        path_key = f"{model_dir.resolve(strict=False)}|{weight_stat.st_size}|{weight_stat.st_mtime_ns}"
    except OSError:
        path_key = str(model_dir.resolve(strict=False))
    with _MODEL_LOCK:
        if _MODEL_CACHE is not None and _MODEL_CACHE_PATH == path_key:
            return _MODEL_CACHE
        try:
            import torch
            from transformers import YolosForObjectDetection, YolosImageProcessor
        except ImportError as exc:
            raise RuntimeError("La detección de objetos necesita PyTorch y Transformers.") from exc
        configure_torch_cpu_runtime(torch)
        if not is_subject_model_directory(model_dir, verify_hash=True):
            raise RuntimeError("Los pesos YOLOS no están completos o su SHA-256 no coincide.")
        processor = YolosImageProcessor.from_pretrained(str(model_dir), local_files_only=True)
        model = YolosForObjectDetection.from_pretrained(str(model_dir), local_files_only=True)
        if torch.cuda.is_available():
            device = "cuda"
        elif hasattr(torch.backends, "mps") and torch.backends.mps.is_available():
            device = "mps"
        else:
            device = "cpu"
        model.to(device)
        model.eval()
        _MODEL_CACHE = (torch, model, processor, device)
        _MODEL_CACHE_PATH = path_key
        return _MODEL_CACHE


def _extract_frame(path: Path, timestamp: float, ffmpeg: str):
    from PIL import Image

    command = [
        ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin", "-ss", f"{max(0.0, timestamp):.3f}",
        "-i", str(path), "-frames:v", "1", "-vf",
        "scale=640:640:force_original_aspect_ratio=decrease", "-f", "image2pipe",
        "-vcodec", "png", "pipe:1",
    ]
    result = subprocess.run(command, capture_output=True, timeout=18)
    if result.returncode != 0 or not result.stdout:
        detail = (result.stderr or b"").decode("utf-8", "replace")[-250:]
        raise RuntimeError(f"No se pudo extraer el fotograma para seguimiento: {detail}")
    from io import BytesIO
    with Image.open(BytesIO(result.stdout)) as image:
        return image.convert("RGB").copy()


def _cache_key(path: Path, timestamp: float, model_dir: Path) -> tuple[Any, ...]:
    try:
        stat = path.stat()
        weights = model_dir / "model.safetensors"
        try:
            model_stat = weights.stat()
            model_signature = (model_stat.st_size, model_stat.st_mtime_ns)
        except OSError:
            model_signature = (0, 0)
        return (str(path.resolve(strict=False)), stat.st_size, stat.st_mtime_ns,
                str(model_dir.resolve(strict=False)), model_signature, round(float(timestamp), 2))
    except OSError:
        return (str(path), 0, 0, str(model_dir), round(float(timestamp), 2))


def _infer_detections(images: Sequence[Any], model_dir: Path, cancel_event=None) -> list[list[dict[str, Any]]]:
    if not images:
        return []
    torch, model, processor, device = _load_detector(model_dir)
    outputs_by_image = []
    with torch.inference_mode():
        for start in range(0, len(images), 6):
            _check_cancel(cancel_event)
            batch = list(images[start:start + 6])
            inputs = processor(images=batch, return_tensors="pt")
            inputs = {key: value.to(device) for key, value in inputs.items()}
            outputs = model(**inputs)
            sizes = torch.tensor([[image.height, image.width] for image in batch], device=outputs.logits.device)
            predictions = processor.post_process_object_detection(
                outputs, threshold=0.24, target_sizes=sizes,
            )
            for image, prediction in zip(batch, predictions):
                detections = []
                for score, label, box in zip(
                    prediction.get("scores", []), prediction.get("labels", []), prediction.get("boxes", []),
                ):
                    confidence = float(score.detach().cpu().item())
                    if confidence < 0.28:
                        continue
                    label_id = int(label.detach().cpu().item())
                    raw_label = model.config.id2label.get(label_id, model.config.id2label.get(str(label_id), ""))
                    name = str(raw_label).strip().casefold()
                    if not name or name == "n/a":
                        continue
                    x0, y0, x1, y1 = [float(value) for value in box.detach().cpu().tolist()]
                    x0, x1 = sorted((max(0.0, min(image.width, x0)), max(0.0, min(image.width, x1))))
                    y0, y1 = sorted((max(0.0, min(image.height, y0)), max(0.0, min(image.height, y1))))
                    if x1 - x0 < 3 or y1 - y0 < 3:
                        continue
                    box_area = ((x1 - x0) / image.width) * ((y1 - y0) / image.height)
                    if not 0.006 <= box_area <= 0.97:
                        continue
                    normalized_box = [x0 / image.width, y0 / image.height, x1 / image.width, y1 / image.height]
                    detections.append({
                        "label": name, "score": confidence,
                        "box": normalized_box,
                        "center": [((x0 + x1) / 2.0) / image.width, ((y0 + y1) / 2.0) / image.height],
                        "area": box_area,
                        "appearance": _appearance_signature(image, normalized_box),
                    })
                outputs_by_image.append(detections)
    return outputs_by_image


def _check_cancel(cancel_event) -> None:
    if cancel_event is not None and cancel_event.is_set():
        raise RuntimeError("Seguimiento de sujetos cancelado.")


def _narration_label_hints(text: str) -> set[str]:
    tokens = set(re.findall(r"[a-záéíóúüñ]+", str(text or "").casefold()))
    return {label for word, label in _LABEL_HINTS.items() if word in tokens}


def _crop_anchor_to_image_point(image_size: tuple[int, int], focus: tuple[float, float] | None,
                                target_aspect: float = TARGET_ASPECT) -> tuple[float, float]:
    width, height = image_size
    if not focus:
        return 0.5, 0.5
    fx = max(0.0, min(1.0, float(focus[0])))
    fy = max(0.0, min(1.0, float(focus[1])))
    aspect = width / max(1, height)
    if aspect >= target_aspect:
        crop_width = height * target_aspect
        span = max(0.0, width - crop_width)
        return max(0.0, min(1.0, (fx * span + crop_width / 2) / width)), 0.5
    crop_height = width / target_aspect
    span = max(0.0, height - crop_height)
    return 0.5, max(0.0, min(1.0, (fy * span + crop_height / 2) / height))


def _box_iou(left: Sequence[float], right: Sequence[float]) -> float:
    x0 = max(float(left[0]), float(right[0]))
    y0 = max(float(left[1]), float(right[1]))
    x1 = min(float(left[2]), float(right[2]))
    y1 = min(float(left[3]), float(right[3]))
    intersection = max(0.0, x1 - x0) * max(0.0, y1 - y0)
    area_left = max(0.0, float(left[2]) - float(left[0])) * max(0.0, float(left[3]) - float(left[1]))
    area_right = max(0.0, float(right[2]) - float(right[0])) * max(0.0, float(right[3]) - float(right[1]))
    union = area_left + area_right - intersection
    return intersection / union if union > 1e-9 else 0.0


def _appearance_signature(image: Any, box: Sequence[float]) -> list[float]:
    """Firma cromática compacta para reidentificar objetos entre muestras.

    Es una ayuda de continuidad, no reconocimiento facial ni identificación
    biométrica. Solo resume el color promedio por bandas HSV de la región.
    """
    try:
        from PIL import Image
        width, height = image.size
        x0 = max(0, min(width - 1, int(float(box[0]) * width)))
        y0 = max(0, min(height - 1, int(float(box[1]) * height)))
        x1 = max(x0 + 1, min(width, int(math.ceil(float(box[2]) * width))))
        y1 = max(y0 + 1, min(height, int(math.ceil(float(box[3]) * height))))
        crop = image.crop((x0, y0, x1, y1)).convert("HSV").resize((16, 16), Image.Resampling.BILINEAR)
        raw_pixels = crop.tobytes()
        pixel_count = len(raw_pixels) // 3
        # Histogramas de 8 bandas H, 4 S y 4 V: 16 números normalizados.
        bins = [0] * 16
        for offset in range(0, len(raw_pixels), 3):
            hue, saturation, value = raw_pixels[offset:offset + 3]
            bins[min(7, int(hue * 8 / 256))] += 1
            bins[8 + min(3, int(saturation * 4 / 256))] += 1
            bins[12 + min(3, int(value * 4 / 256))] += 1
        count = max(1, pixel_count)
        return [round(value / count, 5) for value in bins]
    except Exception:
        return []


def _appearance_similarity(left: Any, right: Any) -> float | None:
    if not isinstance(left, (list, tuple)) or not isinstance(right, (list, tuple)) or len(left) != len(right) or not left:
        return None
    try:
        first = [max(0.0, float(value)) for value in left]
        second = [max(0.0, float(value)) for value in right]
    except (TypeError, ValueError, OverflowError):
        return None
    if not all(math.isfinite(value) for value in first + second):
        return None
    # Intersección de histogramas por canal; tres histogramas suman 3.
    channel_ranges = (range(0, 8), range(8, 12), range(12, 16))
    comparisons = []
    for indices in channel_ranges:
        total_left = sum(first[index] for index in indices)
        total_right = sum(second[index] for index in indices)
        if total_left <= 1e-9 and total_right <= 1e-9:
            continue
        if total_left <= 1e-9 or total_right <= 1e-9:
            comparisons.append(0.0)
            continue
        comparisons.append(sum(min(first[index], second[index]) for index in indices)
                            / max(total_left, total_right))
    if not comparisons:
        return None
    similarity = sum(comparisons) / len(comparisons)
    return max(0.0, min(1.0, similarity))


def _associate_detection_tracks(
    detections_by_frame: Sequence[Sequence[Mapping[str, Any]]], *, max_gap: int = 3,
    minimum_score: float = 0.22,
) -> list[list[dict[str, Any]]]:
    """Asigna IDs temporales estables mediante movimiento, IoU y apariencia.

    El identificador solo vive dentro de una toma. La asociación es greedy y
    determinista, suficiente para estabilizar el objetivo entre muestras sin
    introducir un segundo modelo de tracking.
    """
    frames: list[list[dict[str, Any]]] = []
    tracks: dict[str, dict[str, Any]] = {}
    next_id = 1
    for frame_index, raw_frame in enumerate(detections_by_frame):
        current = [dict(item) for item in raw_frame if isinstance(item, Mapping)]
        active = [
            (track_id, track) for track_id, track in tracks.items()
            if frame_index - int(track["last_index"]) <= max(1, int(max_gap))
        ]
        pairs: list[tuple[float, str, int]] = []
        for track_id, track in active:
            last = track["history"][-1][1]
            previous = track["history"][-2][1] if len(track["history"]) > 1 else last
            last_index = int(track["last_index"])
            gap = max(1, frame_index - last_index)
            last_center = last.get("center", (0.5, 0.5))
            previous_center = previous.get("center", last_center)
            predicted = (
                float(last_center[0]) + (float(last_center[0]) - float(previous_center[0])) * min(2.0, gap / max(1, last_index - int(track["history"][-2][0])))
                if len(track["history"]) > 1 else float(last_center[0]),
                float(last_center[1]) + (float(last_center[1]) - float(previous_center[1])) * min(2.0, gap / max(1, last_index - int(track["history"][-2][0])))
                if len(track["history"]) > 1 else float(last_center[1]),
            )
            for detection_index, detection in enumerate(current):
                if str(detection.get("label", "")) != str(last.get("label", "")):
                    continue
                center = detection.get("center", (0.5, 0.5))
                distance = math.hypot(float(center[0]) - predicted[0], float(center[1]) - predicted[1])
                if distance > 0.48 + 0.04 * min(gap, 3):
                    continue
                spatial = math.exp(-distance / (0.17 + 0.025 * min(gap, 3)))
                overlap = _box_iou(detection.get("box", (0, 0, 0, 0)), last.get("box", (0, 0, 0, 0)))
                area_left = max(1e-6, float(last.get("area", 1e-3)))
                area_right = max(1e-6, float(detection.get("area", 1e-3)))
                area_similarity = math.exp(-abs(math.log(area_right / area_left)))
                appearance = _appearance_similarity(detection.get("appearance"), last.get("appearance"))
                if appearance is None:
                    score = 0.52 * spatial + 0.32 * overlap + 0.16 * area_similarity
                else:
                    score = 0.38 * spatial + 0.25 * overlap + 0.22 * appearance + 0.15 * area_similarity
                pairs.append((score, track_id, detection_index))
        assigned_tracks: set[str] = set()
        assigned_detections: set[int] = set()
        for score, track_id, detection_index in sorted(pairs, reverse=True):
            if score < float(minimum_score) or track_id in assigned_tracks or detection_index in assigned_detections:
                continue
            detection = current[detection_index]
            detection["track_id"] = track_id
            track = tracks[track_id]
            track["history"].append((frame_index, detection))
            track["history"] = track["history"][-2:]
            track["last_index"] = frame_index
            track["hits"] += 1
            assigned_tracks.add(track_id)
            assigned_detections.add(detection_index)
        for detection_index, detection in enumerate(current):
            if detection_index in assigned_detections:
                continue
            track_id = f"subject-{next_id}"
            next_id += 1
            detection["track_id"] = track_id
            tracks[track_id] = {
                "history": [(frame_index, detection)], "last_index": frame_index, "hits": 1,
            }
        frames.append(current)
    return frames


def _detection_score(detection: Mapping[str, Any], target: tuple[float, float],
                     preferred_labels: set[str], previous: Mapping[str, Any] | None = None) -> float:
    confidence = max(0.0, min(1.0, float(detection.get("score", 0.0))))
    area = max(0.0, min(1.0, float(detection.get("area", 0.0))))
    center = detection.get("center", (0.5, 0.5))
    distance = math.hypot(float(center[0]) - target[0], float(center[1]) - target[1])
    proximity = math.exp(-3.2 * distance)
    size_score = math.sqrt(area)
    preferred = 1.0 if detection.get("label") in preferred_labels and preferred_labels else 0.0
    score = 0.36 * confidence + 0.19 * size_score + 0.30 * proximity + 0.15 * preferred
    if previous is not None:
        if detection.get("label") == previous.get("label"):
            continuity = 0.42 * _box_iou(detection.get("box", (0, 0, 0, 0)), previous.get("box", (0, 0, 0, 0)))
            old_center = previous.get("center", (0.5, 0.5))
            motion_distance = math.hypot(float(center[0]) - float(old_center[0]), float(center[1]) - float(old_center[1]))
            continuity += 0.20 * math.exp(-2.5 * motion_distance)
            if detection.get("track_id") and previous.get("track_id"):
                continuity += 0.58 if detection.get("track_id") == previous.get("track_id") else -0.35
            appearance = _appearance_similarity(detection.get("appearance"), previous.get("appearance"))
            if appearance is not None:
                continuity += 0.16 * appearance
            score += continuity
        else:
            score *= 0.12
    return score


def _rank_initial_subject_tracks(
    associated_frames: Sequence[Sequence[Mapping[str, Any]]],
    target: tuple[float, float],
    preferred_labels: set[str],
) -> list[dict[str, Any]]:
    """Ordena sujetos por intención inicial y persistencia temporal.

    Solo compiten las identidades presentes en el primer fotograma con detección:
    evita que un objeto que aparece mucho después secuestre el encuadre. Entre
    esos candidatos, la permanencia, la cobertura y la confianza pesan tanto
    como la cercanía al foco inicial; un falso positivo aislado no gana solo
    por ser grande o estar centrado.
    """
    observations: dict[str, list[tuple[int, Mapping[str, Any]]]] = {}
    for frame_index, frame in enumerate(associated_frames):
        for detection in frame:
            track_id = str(detection.get("track_id", ""))
            if track_id:
                observations.setdefault(track_id, []).append((frame_index, detection))

    first_nonempty = next((index for index, frame in enumerate(associated_frames) if frame), None)
    if first_nonempty is None:
        return []
    frame_denominator = max(1, len(associated_frames) - 1)
    initial_labels = {
        str(item.get("label", ""))
        for item in associated_frames[first_nonempty]
        if str(item.get("track_id", "")) in observations
    }
    has_preferred_candidate = bool(preferred_labels.intersection(initial_labels))
    ranked: list[dict[str, Any]] = []
    for track_id, rows in observations.items():
        rows.sort(key=lambda row: row[0])
        first_index, first_detection = rows[0]
        if first_index != first_nonempty:
            continue
        if has_preferred_candidate and str(first_detection.get("label", "")) not in preferred_labels:
            continue
        confidences = [
            max(0.0, min(1.0, _finite(detection.get("score", 0.0))))
            for _, detection in rows
        ]
        persistence = len(rows) / max(1, len(associated_frames))
        temporal_coverage = (rows[-1][0] - rows[0][0]) / frame_denominator
        initial_fit = _detection_score(first_detection, target, preferred_labels)
        mean_confidence = sum(confidences) / max(1, len(confidences))
        # El ajuste inicial respeta el foco semántico; la persistencia impide
        # que una detección fugaz domine una identidad estable.
        quality = (
            0.46 * initial_fit
            + 0.16 * mean_confidence
            + 0.24 * persistence
            + 0.14 * temporal_coverage
        )
        ranked.append({
            "track_id": track_id,
            "quality": round(max(0.0, min(1.0, quality)), 4),
            "initial_fit": round(max(0.0, min(1.0, initial_fit)), 4),
            "mean_confidence": round(mean_confidence, 4),
            "persistence": round(persistence, 4),
            "temporal_coverage": round(temporal_coverage, 4),
            "observations": len(rows),
            "first_index": first_index,
            "label": str(first_detection.get("label", "object")),
        })
    ranked.sort(
        key=lambda item: (
            item["quality"], item["persistence"], item["temporal_coverage"],
            item["mean_confidence"], item["track_id"],
        ),
        reverse=True,
    )
    return ranked


def _center_to_crop_anchor(center: Sequence[float], image_size: tuple[int, int],
                           target_aspect: float = TARGET_ASPECT) -> tuple[float, float]:
    width, height = image_size
    cx = max(0.0, min(1.0, float(center[0])))
    cy = max(0.0, min(1.0, float(center[1])))
    aspect = width / max(1, height)
    if aspect >= target_aspect:
        crop_width = height * target_aspect
        span = max(1e-9, width - crop_width)
        return max(0.0, min(1.0, (cx * width - crop_width / 2) / span)), 0.5
    crop_height = width / target_aspect
    span = max(1e-9, height - crop_height)
    return 0.5, max(0.0, min(1.0, (cy * height - crop_height / 2) / span))


def _smooth_subject_centers(
    centers: Sequence[tuple[float, float]],
    confidences: Sequence[float],
    sample_fractions: Sequence[float],
    duration: float,
) -> list[tuple[float, float]]:
    """Suaviza el encuadre respetando el tiempo real entre muestras.

    La respuesta aumenta cuando el sujeto se mueve deprisa y se vuelve más
    estable cuando la detección es débil. Esto evita que muestras irregulares
    produzcan saltos o un retardo uniforme en todos los planos.
    """
    if not centers:
        return []
    clip_duration = max(0.1, _finite(duration, 0.1))
    smoothed = [(max(0.0, min(1.0, float(centers[0][0]))),
                 max(0.0, min(1.0, float(centers[0][1]))))]
    for index in range(1, len(centers)):
        previous = smoothed[-1]
        current = centers[index]
        previous_fraction = _finite(sample_fractions[index - 1], (index - 1) / max(1, len(centers) - 1))
        current_fraction = _finite(sample_fractions[index], index / max(1, len(centers) - 1))
        delta_time = max(0.001, (current_fraction - previous_fraction) * clip_duration)
        distance = math.hypot(float(current[0]) - previous[0], float(current[1]) - previous[1])
        speed = distance / delta_time
        confidence = max(0.0, min(1.0, _finite(confidences[index] if index < len(confidences) else 0.0)))
        if confidence < 0.35:
            time_constant = 0.34
        else:
            time_constant = 0.24 / (1.0 + min(2.5, speed) * 0.55)
        alpha = 1.0 - math.exp(-delta_time / max(0.04, time_constant))
        smoothed.append((
            max(0.0, min(1.0, previous[0] + alpha * (float(current[0]) - previous[0]))),
            max(0.0, min(1.0, previous[1] + alpha * (float(current[1]) - previous[1]))),
        ))
    return smoothed


def _track_detections(
    detections_by_frame: Sequence[Sequence[Mapping[str, Any]]],
    image_sizes: Sequence[tuple[int, int]],
    semantic_focus: tuple[float, float] | None = None,
    semantic_text: str = "",
    sample_fractions: Sequence[float] | None = None,
    duration: float = 1.0,
) -> dict[str, Any] | None:
    """Sigue un sujeto durante toda la toma, interpola oclusiones breves y suaviza la ruta.

    Cada fotograma puede estar vacío: los puntos perdidos se interpolan entre
    detecciones válidas, evitando que el recorte se congele durante una oclusión.
    """
    if not detections_by_frame or len(detections_by_frame) != len(image_sizes):
        return None
    frame_count = len(detections_by_frame)
    if sample_fractions is None or len(sample_fractions) != frame_count:
        fractions = [index / max(1, frame_count - 1) for index in range(frame_count)]
    else:
        fractions = [max(0.0, min(1.0, float(value))) for value in sample_fractions]
    preferred_labels = _narration_label_hints(semantic_text)
    first_target = _crop_anchor_to_image_point(image_sizes[0], semantic_focus)

    associated_frames = _associate_detection_tracks(detections_by_frame)
    ranked_tracks = _rank_initial_subject_tracks(associated_frames, first_target, preferred_labels)
    selected_track_id = ranked_tracks[0]["track_id"] if ranked_tracks else None
    if not selected_track_id:
        return None

    # Se mantiene la misma identidad en toda la toma. Si la detección se pierde,
    # el punto se interpola; no se cambia a otra persona/objeto de la misma clase.
    chosen: list[Mapping[str, Any] | None] = []
    for frame in associated_frames:
        selected = next((item for item in frame if item.get("track_id") == selected_track_id), None)
        chosen.append(selected)

    valid_indices = [index for index, item in enumerate(chosen) if item is not None]
    if not valid_indices:
        return None

    raw_centers: list[tuple[float, float]] = []
    raw_confidences: list[float] = []
    for index, item in enumerate(chosen):
        if item is not None:
            center = item.get("center", (0.5, 0.5))
            raw_centers.append((float(center[0]), float(center[1])))
            raw_confidences.append(max(0.0, min(1.0, float(item.get("score", 0.0)))))
            continue
        before = max((valid for valid in valid_indices if valid < index), default=None)
        after = min((valid for valid in valid_indices if valid > index), default=None)
        if before is not None and after is not None:
            left = chosen[before].get("center", (0.5, 0.5))
            right = chosen[after].get("center", (0.5, 0.5))
            span = max(1e-9, fractions[after] - fractions[before])
            progress = (fractions[index] - fractions[before]) / span
            raw_centers.append((
                float(left[0]) + (float(right[0]) - float(left[0])) * progress,
                float(left[1]) + (float(right[1]) - float(left[1])) * progress,
            ))
        else:
            nearest = before if before is not None else after
            nearest_center = chosen[nearest].get("center", (0.5, 0.5))
            raw_centers.append((float(nearest_center[0]), float(nearest_center[1])))
        raw_confidences.append(0.0)

    # Mediana local contra falsos saltos y suavizado adaptativo en tiempo real.
    denoised: list[tuple[float, float]] = list(raw_centers)
    for index in range(1, frame_count - 1):
        neighborhood = raw_centers[index - 1:index + 2]
        xs = sorted(point[0] for point in neighborhood)
        ys = sorted(point[1] for point in neighborhood)
        denoised[index] = (xs[1], ys[1])
    smoothed = _smooth_subject_centers(denoised, raw_confidences, fractions, duration)

    raw_boxes: list[list[float]] = []
    raw_areas: list[float] = []
    for index, item in enumerate(chosen):
        if item is not None:
            box = [max(0.0, min(1.0, float(value))) for value in item.get("box", (0, 0, 1, 1))]
            raw_boxes.append(box)
            raw_areas.append(max(0.0, min(1.0, float(item.get("area", 0.0)))))
            continue
        before = max((valid for valid in valid_indices if valid < index), default=None)
        after = min((valid for valid in valid_indices if valid > index), default=None)
        if before is not None and after is not None:
            span = max(1e-9, fractions[after] - fractions[before])
            progress = (fractions[index] - fractions[before]) / span
            left_box = chosen[before].get("box", (0, 0, 1, 1))
            right_box = chosen[after].get("box", left_box)
            box = [float(a) + (float(b) - float(a)) * progress for a, b in zip(left_box, right_box)]
            area_left = float(chosen[before].get("area", 0.0))
            area_right = float(chosen[after].get("area", area_left))
            area = area_left + (area_right - area_left) * progress
        else:
            nearest = before if before is not None else after
            box = list(chosen[nearest].get("box", (0, 0, 1, 1)))
            area = float(chosen[nearest].get("area", 0.0))
        raw_boxes.append([max(0.0, min(1.0, float(value))) for value in box])
        raw_areas.append(max(0.0, min(1.0, area)))

    clip_duration = max(0.1, float(duration))
    raw_samples = [
        {
            "time": fractions[index] * clip_duration,
            "center": smoothed[index],
            "box": raw_boxes[index],
            "area": raw_areas[index],
            "confidence": raw_confidences[index],
            "image_size": image_sizes[index],
        }
        for index in range(frame_count)
    ]
    selected_labels = [str(chosen[index].get("label", "objeto")) for index in valid_indices]
    label = max(set(selected_labels), key=selected_labels.count)
    valid_confidences = [raw_confidences[index] for index in valid_indices]
    appearance_rows = [
        chosen[index].get("appearance")
        for index in valid_indices
        if chosen[index] is not None
        and isinstance(chosen[index].get("appearance"), (list, tuple))
        and len(chosen[index].get("appearance")) == 16
    ]
    appearance_signature = []
    if len(appearance_rows) >= 2:
        try:
            appearance_signature = [
                round(sum(float(row[dimension]) for row in appearance_rows) / len(appearance_rows), 5)
                for dimension in range(16)
            ]
            if not all(math.isfinite(value) and value >= 0.0 for value in appearance_signature):
                appearance_signature = []
        except (TypeError, ValueError, OverflowError):
            appearance_signature = []
    appearance_confidence = (
        round(
            (len(appearance_rows) / max(1, len(valid_indices)))
            * (sum(valid_confidences) / max(1, len(valid_confidences))),
            3,
        )
        if appearance_signature else 0.0
    )
    selected_summary = next((item for item in ranked_tracks if item["track_id"] == selected_track_id), {})
    try:
        from intelligent_composition import compose_subject_keyframes
        keyframes, composition = compose_subject_keyframes(raw_samples, label=label)
    except Exception:
        # El motor conserva el recorte anterior si el análisis de composición
        # no tiene suficientes datos o el módulo opcional no puede inicializarse.
        anchors = [_center_to_crop_anchor(center, size) for center, size in zip(smoothed, image_sizes)]
        keyframes = [
            {"time": round(fractions[index] * clip_duration, 4),
             "x": round(anchor[0], 5), "y": round(anchor[1], 5),
             "confidence": round(raw_confidences[index], 3)}
            for index, anchor in enumerate(anchors)
        ]
        composition = {"shot_scale": "unknown", "lead_room": "center", "headroom": "standard"}
    anchors = [(float(point.get("x", 0.5)), float(point.get("y", 0.5))) for point in keyframes]
    middle_index = min(range(frame_count), key=lambda value: abs(fractions[value] - 0.5))
    try:
        from action_story_director import build_action_story_profile
        action_story = build_action_story_profile(keyframes, label=label, narration_text=semantic_text)
    except Exception:
        action_story = {"action": "unclassified", "direction": "unknown", "confidence": 0.0}
    return {
        "start": anchors[0], "middle": anchors[middle_index], "end": anchors[-1],
        "label": label,
        "track_id": str(selected_track_id),
        "confidence": sum(valid_confidences) / len(valid_confidences),
        "source": "yolos_temporal_tracking",
        "identity_tracking": True,
        "keyframes": keyframes,
        "sample_count": frame_count,
        "detected_count": len(valid_indices),
        "interpolated_count": frame_count - len(valid_indices),
        "identity_persistence": round(len(valid_indices) / max(1, frame_count), 3),
        "track_quality": float(selected_summary.get("quality", 0.0)),
        "track_temporal_coverage": float(selected_summary.get("temporal_coverage", 0.0)),
        "track_mean_confidence": float(selected_summary.get("mean_confidence", 0.0)),
        "track_selection_reason": "semantic_focus_plus_temporal_persistence",
        "appearance_signature": appearance_signature,
        "appearance_confidence": appearance_confidence,
        "composition": composition,
        "action_story": action_story,
    }


def _sample_offsets(
    take: float, *, target_interval: float | None = None,
    minimum: int = 3, maximum: int = 17,
    motion_strength: float = 0.0, uncertainty: float = 0.0,
) -> list[float]:
    """Distribuye muestras según duración y movimiento medido del plano.

    Los planos rápidos reciben más muestras para reducir saltos entre cajas;
    los estáticos conservan una densidad menor para limitar el coste de YOLOS.
    """
    duration = max(0.15, float(take))
    if target_interval is None:
        motion = max(0.0, min(1.0, _finite(motion_strength)))
        uncertainty_value = max(0.0, min(1.0, _finite(uncertainty)))
        if motion >= 0.48 or uncertainty_value >= 0.45:
            target_interval = 0.38
        elif motion >= 0.22 or uncertainty_value >= 0.25:
            target_interval = 0.56
        else:
            target_interval = 0.68
    target_interval = max(0.20, min(2.5, _finite(target_interval, 0.82)))
    minimum = max(2, min(17, int(minimum)))
    maximum = max(minimum, min(17, int(maximum)))
    count = max(minimum, min(maximum, int(math.ceil(duration / target_interval)) + 1))
    edge = min(0.045, duration * 0.035)
    if count <= 1 or duration <= 2 * edge:
        return [duration * index / max(1, count - 1) for index in range(count)]
    usable = duration - 2 * edge
    return [edge + usable * index / (count - 1) for index in range(count)]


def track_montage_subjects(
    montage_plan: Sequence[Mapping[str, Any]], log: Callable[[str], None],
    cancel_event=None, *, model_dir: str | Path | None = None,
    ffmpeg: str | None = None, detector_fn: Callable[..., list[list[dict[str, Any]]]] | None = None,
) -> list[dict[str, Any] | None]:
    """Analiza muestras densas por toma y devuelve una trayectoria de recorte.

    Usa entre 3 y 9 fotogramas por clip según su duración. Los resultados se
    almacenan en caché y una inferencia fallida nunca bloquea la exportación.
    """
    if not montage_plan:
        return []
    configured = model_dir or os.environ.get("RILUMA_YOLOS_MODEL", "")
    resolved = find_local_subject_model(configured)
    if resolved is None:
        log("Seguimiento de personas/objetos: no se encontró YOLOS local; se conserva el encuadre CLIP y saliencia.")
        return [None] * len(montage_plan)
    if not _module_available("torch") or not _module_available("transformers"):
        log("Seguimiento de personas/objetos: faltan PyTorch/Transformers; se conserva el encuadre existente.")
        return [None] * len(montage_plan)
    binary = ffmpeg or __import__("shutil").which("ffmpeg")
    if not binary:
        log("Seguimiento de personas/objetos: FFmpeg no está disponible; se conserva el encuadre existente.")
        return [None] * len(montage_plan)

    detector = detector_fn
    if detector is None:
        detector = lambda images, directory, event: _infer_detections(images, directory, event)
    size_lists: list[list[tuple[int, int] | None]] = []
    key_lists: list[list[tuple[Any, ...] | None]] = []
    fraction_lists: list[list[float]] = []
    focus_lists: list[tuple[float, float] | None] = []
    text_lists: list[str] = []
    detections_per_clip: list[list[list[dict[str, Any]]]] = []
    pending_images: list[Any] = []
    pending_refs: list[tuple[int, int]] = []
    total_samples = 0

    def flush_pending() -> None:
        if not pending_images:
            return
        _check_cancel(cancel_event)
        inferred = detector(pending_images, resolved, cancel_event) or []
        for result_index, (clip_index, frame_index) in enumerate(pending_refs):
            detections = inferred[result_index] if result_index < len(inferred) else []
            detections_per_clip[clip_index][frame_index] = detections
            key = key_lists[clip_index][frame_index]
            payload = {
                "detections": [dict(obj) for obj in detections],
                "image_size": list(size_lists[clip_index][frame_index] or (640, 360)),
            }
            with _FRAME_CACHE_LOCK:
                _FRAME_CACHE[key] = payload
                _FRAME_CACHE.move_to_end(key)
                while len(_FRAME_CACHE) > _FRAME_CACHE_LIMIT:
                    _FRAME_CACHE.popitem(last=False)
        pending_images.clear()
        pending_refs.clear()

    try:
        for index, item in enumerate(montage_plan):
            _check_cancel(cancel_event)
            path = Path(str(item.get("path", ""))).expanduser()
            start = max(0.0, float(item.get("start", 0.0)))
            take = max(0.15, float(item.get("take", 1.0)))
            try:
                motion_strength = max(0.0, min(1.0, float(item.get("motion_strength", 0.0))))
            except (TypeError, ValueError, OverflowError):
                motion_strength = 0.0
            try:
                uncertainty = max(0.0, min(1.0, float(item.get("tracking_uncertainty", 0.0))))
            except (TypeError, ValueError, OverflowError):
                uncertainty = 0.0
            offsets = _sample_offsets(take, motion_strength=motion_strength, uncertainty=uncertainty)
            fractions = [offset / take for offset in offsets]
            size_lists.append([None] * len(offsets))
            key_lists.append([None] * len(offsets))
            fraction_lists.append(fractions)
            detections_per_clip.append([[] for _ in offsets])
            total_samples += len(offsets)
            semantic = item.get("semantic_focus") if isinstance(item.get("semantic_focus"), Mapping) else None
            focus = None
            if semantic:
                try:
                    focus = (float(semantic.get("x", 0.5)), float(semantic.get("y", 0.5)))
                except (TypeError, ValueError):
                    focus = None
            focus_lists.append(focus)
            text_lists.append(str(item.get("semantic_text") or item.get("narration") or item.get("text") or ""))
            for frame_index, offset in enumerate(offsets):
                timestamp = start + offset
                key = _cache_key(path, timestamp, resolved)
                key_lists[index][frame_index] = key
                with _FRAME_CACHE_LOCK:
                    cached = _FRAME_CACHE.get(key)
                    if cached is not None:
                        _FRAME_CACHE.move_to_end(key)
                if cached is not None:
                    detections_per_clip[index][frame_index] = [
                        dict(obj) for obj in cached.get("detections", [])
                    ]
                    size_lists[index][frame_index] = tuple(cached.get("image_size", (640, 360)))
                else:
                    image = _extract_frame(path, timestamp, binary)
                    size_lists[index][frame_index] = image.size
                    pending_images.append(image)
                    pending_refs.append((index, frame_index))
                    # Limita memoria aunque el montaje incluya cientos de tomas.
                    if len(pending_images) >= 24:
                        flush_pending()

        log(f"Seguimiento inteligente: analizando {total_samples} fotogramas en {len(montage_plan)} tomas (3–9 por toma)…")
        flush_pending()

        results: list[dict[str, Any] | None] = []
        tracked = 0
        detected = 0
        interpolated = 0
        for index, item in enumerate(montage_plan):
            _check_cancel(cancel_event)
            sizes = [size if size else (640, 360) for size in size_lists[index]]
            result = _track_detections(
                detections_per_clip[index], sizes, focus_lists[index], text_lists[index],
                sample_fractions=fraction_lists[index], duration=float(item.get("take", 1.0)),
            )
            results.append(result)
            if result:
                tracked += 1
                detected += int(result.get("detected_count", 0))
                interpolated += int(result.get("interpolated_count", 0))
        if tracked:
            identity_count = sum(1 for item in results if item and item.get("track_id"))
            composition_count = sum(1 for item in results if item and item.get("composition", {}).get("shot_scale") not in (None, "unknown"))
            mean_quality = sum(float(item.get("track_quality", 0.0)) for item in results if item) / tracked
            log(
                f"Seguimiento temporal e identidad: trayectoria estable en {identity_count}/{len(montage_plan)} tomas; "
                f"{detected} detecciones válidas y {interpolated} puntos interpolados; "
                f"calidad media de asociación {mean_quality:.2f}."
            )
            log(f"Composición inteligente: encuadre con lead room/headroom calculado en {composition_count} toma(s).")
        else:
            log("Seguimiento inteligente: no hubo detecciones fiables; se conserva el encuadre semántico.")
        return results
    except Exception as exc:
        if cancel_event is not None and cancel_event.is_set():
            raise
        log(f"Aviso: el seguimiento YOLOS no pudo completarse ({type(exc).__name__}: {exc}); se conserva el encuadre anterior.")
        return [None] * len(montage_plan)


__all__ = [
    "MODEL_DIRECTORY_NAME", "MODEL_REPOSITORY", "MODEL_REVISION", "MODEL_WEIGHTS_SHA256",
    "is_subject_model_directory", "find_local_subject_model", "track_montage_subjects",
    "_narration_label_hints", "_crop_anchor_to_image_point", "_center_to_crop_anchor",
    "_box_iou", "_appearance_signature", "_appearance_similarity", "_associate_detection_tracks",
    "_detection_score", "_rank_initial_subject_tracks", "_track_detections", "_sample_offsets",
]
