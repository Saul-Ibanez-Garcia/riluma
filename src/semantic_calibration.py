#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Calibración local y reproducible del umbral de similitud CLIP.

El conjunto de calibración contiene pares fotograma/narración etiquetados por
una persona. El módulo puntúa esos pares con el mismo modelo y la misma
combinación de encuadre global/regional que utiliza el planificador.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import shutil
import sys
from pathlib import Path
from typing import Any, Sequence

DEFAULT_MINIMUM_PER_CLASS = 10
MINIMUM_SIMILARITY_ENV = "RILUMA_CLIP_MIN_SIMILARITY"
CALIBRATION_SCHEMA_VERSION = 1


def _finite(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return number if math.isfinite(number) else None


def _source_group_fingerprint(video: Path) -> str:
    """Firma portable ligera del contenido; no registra la ruta local."""
    stat = video.stat()
    signature = hashlib.sha256(str(stat.st_size).encode("ascii"))
    with video.open("rb") as stream:
        signature.update(stream.read(65536))
        if stat.st_size > 65536:
            stream.seek(max(0, stat.st_size - 65536))
            signature.update(stream.read(65536))
    return signature.hexdigest()[:24]


def _normalize_manifest_sample(raw: Any, root: Path, index: int) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise ValueError(f"La muestra {index} debe ser un objeto JSON.")
    raw_video_path = str(raw.get("video_path", "")).strip()
    if not raw_video_path:
        raise ValueError(f"La muestra {index} no contiene video_path.")
    video = Path(raw_video_path).expanduser()
    if not video.is_absolute():
        video = root / video
    video = video.resolve(strict=False)
    if not video.is_file():
        raise ValueError(f"No existe el video de la muestra {index}: {video.name}")
    timestamp = _finite(raw.get("timestamp"))
    if timestamp is None or timestamp < 0.0:
        raise ValueError(f"timestamp inválido en la muestra {index}.")
    narration = str(raw.get("narration", "")).strip()
    if not narration or len(narration) > 2000:
        raise ValueError(f"La narración de la muestra {index} debe tener entre 1 y 2000 caracteres.")
    relevant = raw.get("relevant")
    if not isinstance(relevant, bool):
        raise ValueError(f"relevant debe ser true o false en la muestra {index}.")
    raw_group_id = str(raw.get("group_id", "")).strip()
    group_id = (
        hashlib.sha256(raw_group_id.encode("utf-8")).hexdigest()[:24]
        if raw_group_id else _source_group_fingerprint(video)
    )
    return {
        "sample_id": str(raw.get("id", f"sample-{index:04d}"))[:80],
        "video_path": video,
        "group_id": group_id,
        "timestamp": timestamp,
        "narration": narration,
        "relevant": relevant,
    }


def load_calibration_manifest(path: str | Path) -> list[dict[str, Any]]:
    manifest_path = Path(path).expanduser().resolve(strict=False)
    try:
        payload = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"No se pudo leer el manifiesto de calibración: {exc}") from exc
    if not isinstance(payload, dict) or payload.get("schema_version") != CALIBRATION_SCHEMA_VERSION:
        raise ValueError("El manifiesto debe usar schema_version 1.")
    raw_samples = payload.get("samples")
    if not isinstance(raw_samples, list) or not raw_samples:
        raise ValueError("El manifiesto debe contener una lista samples no vacía.")
    samples = [
        _normalize_manifest_sample(item, manifest_path.parent, index + 1)
        for index, item in enumerate(raw_samples)
    ]
    identifiers = [sample["sample_id"] for sample in samples]
    if len(set(identifiers)) != len(identifiers):
        raise ValueError("Cada muestra debe tener un id único.")
    return samples


def _encode_calibration_batch(torch, model, processor, device, samples, ffmpeg):
    from semantic_montage import _extract_frame, _pad_image_for_clip, _portrait_focus_crops

    images = [
        _extract_frame(sample["video_path"], sample["timestamp"], ffmpeg)
        for sample in samples
    ]
    image_inputs = processor(
        images=[_pad_image_for_clip(image) for image in images],
        return_tensors="pt",
    )
    text_inputs = processor(
        text=[sample["narration"] for sample in samples],
        return_tensors="pt",
        padding=True,
        truncation=True,
    )
    image_inputs = {key: value.to(device) for key, value in image_inputs.items()}
    text_inputs = {key: value.to(device) for key, value in text_inputs.items()}
    global_vectors = model.get_image_features(**image_inputs)
    text_vectors = model.get_text_features(**text_inputs)
    global_vectors = global_vectors / global_vectors.norm(dim=-1, keepdim=True).clamp(min=1e-12)
    text_vectors = text_vectors / text_vectors.norm(dim=-1, keepdim=True).clamp(min=1e-12)

    crop_groups = [_portrait_focus_crops(image) for image in images]
    crops = [
        _pad_image_for_clip(crop)
        for group in crop_groups
        for crop, _x, _y in group
    ]
    crop_inputs = processor(images=crops, return_tensors="pt")
    crop_inputs = {key: value.to(device) for key, value in crop_inputs.items()}
    crop_vectors = model.get_image_features(**crop_inputs)
    crop_vectors = crop_vectors / crop_vectors.norm(dim=-1, keepdim=True).clamp(min=1e-12)

    similarities = []
    cursor = 0
    with torch.inference_mode():
        global_scores = (global_vectors * text_vectors).sum(dim=-1)
        for index, group in enumerate(crop_groups):
            count = len(group)
            regional_scores = torch.matmul(crop_vectors[cursor:cursor + count], text_vectors[index])
            regional_score = torch.max(regional_scores)
            combined = 0.62 * global_scores[index] + 0.38 * regional_score
            similarities.append(float(combined.detach().cpu().item()))
            cursor += count
    return similarities


def score_labeled_samples(
    samples: Sequence[dict[str, Any]],
    model_path: str | Path,
    ffmpeg: str | None = None,
    batch_size: int = 6,
) -> list[dict[str, Any]]:
    """Calcula CLIP local sobre pares etiquetados; no conserva texto ni rutas."""
    executable = ffmpeg or shutil.which("ffmpeg")
    if not executable:
        raise RuntimeError("FFmpeg es necesario para extraer fotogramas de calibración.")
    if batch_size < 1 or batch_size > 12:
        raise ValueError("batch_size debe estar entre 1 y 12.")
    from semantic_montage import _load_model

    torch, model, processor, device = _load_model(str(model_path))
    scored = []
    with torch.inference_mode():
        for start in range(0, len(samples), batch_size):
            batch = list(samples[start:start + batch_size])
            values = _encode_calibration_batch(
                torch, model, processor, device, batch, executable,
            )
            for sample, score in zip(batch, values):
                scored.append({
                    "sample_id": sample["sample_id"],
                    "group_id": sample["group_id"],
                    "score": score,
                    "relevant": sample["relevant"],
                })
    return scored


def _threshold_candidates(scores: Sequence[float]) -> list[float]:
    unique = sorted(set(scores))
    candidates = {-1.0, 1.0}
    candidates.update((left + right) / 2.0 for left, right in zip(unique, unique[1:]))
    return sorted(candidates)


def _classification_metrics(
    samples: Sequence[dict[str, Any]],
    threshold: float,
) -> dict[str, float | int]:
    true_positive = false_positive = true_negative = false_negative = 0
    for sample in samples:
        predicted = float(sample["score"]) >= threshold
        actual = bool(sample["relevant"])
        if predicted and actual:
            true_positive += 1
        elif predicted:
            false_positive += 1
        elif actual:
            false_negative += 1
        else:
            true_negative += 1
    precision = true_positive / max(1, true_positive + false_positive)
    recall = true_positive / max(1, true_positive + false_negative)
    specificity = true_negative / max(1, true_negative + false_positive)
    f1 = 2.0 * precision * recall / max(1e-12, precision + recall)
    balanced_accuracy = (recall + specificity) / 2.0
    accuracy = (true_positive + true_negative) / max(1, len(samples))
    return {
        "true_positive": true_positive,
        "false_positive": false_positive,
        "true_negative": true_negative,
        "false_negative": false_negative,
        "precision": round(precision, 5),
        "recall": round(recall, 5),
        "specificity": round(specificity, 5),
        "f1": round(f1, 5),
        "balanced_accuracy": round(balanced_accuracy, 5),
        "accuracy": round(accuracy, 5),
    }


def _dataset_fingerprint(samples: Sequence[dict[str, Any]]) -> str:
    fingerprint_data = [
        [
            round(float(item["score"]), 8),
            bool(item["relevant"]),
            str(item.get("group_id", "")),
        ]
        for item in samples
    ]
    serialized = json.dumps(fingerprint_data, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


def _split_by_source_group(
    samples: Sequence[dict[str, Any]],
    minimum_per_class: int,
    validation_fraction: float,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Separa videos completos; fotogramas del mismo origen nunca cruzan el corte."""
    if not 0.10 <= validation_fraction <= 0.40:
        raise ValueError("validation_fraction debe estar entre 0.10 y 0.40.")

    groups: dict[str, list[dict[str, Any]]] = {}
    for index, item in enumerate(samples):
        group_id = str(item.get("group_id") or item.get("sample_id") or f"sample-{index}")
        groups.setdefault(group_id, []).append(item)

    total_counts = {
        label: sum(bool(item["relevant"]) == label for item in samples)
        for label in (True, False)
    }
    validation_targets = {
        label: max(2, int(math.ceil(total_counts[label] * validation_fraction)))
        for label in (True, False)
    }
    if any(
        total_counts[label] - validation_targets[label] < minimum_per_class
        for label in (True, False)
    ):
        raise ValueError(
            "Calibración insuficiente para mantener entrenamiento y validación separados por video. "
            f"Aporta más de {minimum_per_class} muestras de cada clase."
        )

    validation_groups: set[str] = set()
    validation_counts = {True: 0, False: 0}
    stable_groups = sorted(
        groups,
        key=lambda group_id: hashlib.sha256(group_id.encode("utf-8")).hexdigest(),
    )
    for group_id in stable_groups:
        if all(validation_counts[label] >= validation_targets[label] for label in (True, False)):
            break
        group_counts = {
            label: sum(bool(item["relevant"]) == label for item in groups[group_id])
            for label in (True, False)
        }
        would_leave_enough_training = all(
            total_counts[label] - validation_counts[label] - group_counts[label]
            >= minimum_per_class
            for label in (True, False)
        )
        improves_validation = any(
            validation_counts[label] < validation_targets[label] and group_counts[label] > 0
            for label in (True, False)
        )
        if would_leave_enough_training and improves_validation:
            validation_groups.add(group_id)
            for label in (True, False):
                validation_counts[label] += group_counts[label]

    training = [
        item for group_id, entries in groups.items()
        if group_id not in validation_groups
        for item in entries
    ]
    validation = [
        item for group_id, entries in groups.items()
        if group_id in validation_groups
        for item in entries
    ]
    training_counts = {
        label: sum(bool(item["relevant"]) == label for item in training)
        for label in (True, False)
    }
    validation_counts = {
        label: sum(bool(item["relevant"]) == label for item in validation)
        for label in (True, False)
    }
    if any(training_counts[label] < minimum_per_class for label in (True, False)):
        raise ValueError(
            "No se pudo formar un grupo de entrenamiento suficiente sin dividir "
            "fotogramas del mismo video. Añade más videos etiquetados."
        )
    if any(validation_counts[label] < 2 for label in (True, False)):
        raise ValueError(
            "No se pudo formar una validación independiente por video con ambas clases. "
            "Añade más videos etiquetados."
        )
    return training, validation


def _choose_best_threshold(samples: Sequence[dict[str, Any]]) -> tuple[float, dict[str, Any]]:
    candidates = _threshold_candidates([item["score"] for item in samples])
    ranked = [
        (_classification_metrics(samples, threshold), threshold)
        for threshold in candidates
    ]
    best_metrics, best_threshold = max(
        ranked,
        key=lambda item: (
            item[0]["balanced_accuracy"],
            item[0]["precision"],
            -abs(item[1] - 0.25),
        ),
    )
    return best_threshold, best_metrics


def calibrate_semantic_threshold(
    labeled_scores: Sequence[dict[str, Any]],
    minimum_per_class: int = DEFAULT_MINIMUM_PER_CLASS,
    validation_fraction: float = 0.20,
) -> dict[str, Any]:
    """Ajusta en videos de entrenamiento y evalúa en videos reservados."""
    if minimum_per_class < 2:
        raise ValueError("Se requieren al menos dos muestras por clase para entrenar.")
    normalized = []
    for index, item in enumerate(labeled_scores):
        if not isinstance(item, dict) or not isinstance(item.get("relevant"), bool):
            raise ValueError(f"Etiqueta inválida en la muestra {index + 1}.")
        group_id = str(item.get("group_id", "")).strip()
        if not group_id:
            raise ValueError(
                f"La muestra {index + 1} necesita group_id para evitar fuga entre entrenamiento y validación."
            )
        score = _finite(item.get("score"))
        if score is None or not -1.0 <= score <= 1.0:
            raise ValueError(f"Similitud CLIP inválida en la muestra {index + 1}.")
        normalized.append({
            "sample_id": str(item.get("sample_id", f"sample-{index + 1}")),
            "group_id": group_id,
            "score": score,
            "relevant": item["relevant"],
        })

    positives = sum(bool(item["relevant"]) for item in normalized)
    negatives = len(normalized) - positives
    training, validation = _split_by_source_group(
        normalized, minimum_per_class, validation_fraction,
    )
    best_threshold, training_metrics = _choose_best_threshold(training)
    validation_metrics = _classification_metrics(validation, best_threshold)
    return {
        "threshold": round(best_threshold, 5),
        "optimization_metric": "balanced_accuracy",
        "split_strategy": "deterministic_group_holdout_by_source_video",
        "sample_count": len(normalized),
        "training_sample_count": len(training),
        "validation_sample_count": len(validation),
        "relevant_count": positives,
        "not_relevant_count": negatives,
        "training_metrics": training_metrics,
        "validation_metrics": validation_metrics,
        "dataset_fingerprint_sha256": _dataset_fingerprint(normalized),
        "validation_source_group_count": len({
            item["group_id"] for item in validation
        }),
        "generalization_note": (
            "El umbral se optimiza con videos de entrenamiento y se informa por separado "
            "sobre videos reservados completos. Mantén una colección de prueba externa "
            "para validar otros dominios, cámaras, idiomas y tipos de contenido."
        ),
        "environment_assignment": f"{MINIMUM_SIMILARITY_ENV}={best_threshold:.5f}",
    }


def _write_report(report: dict[str, Any], destination: str | Path) -> Path:
    path = Path(destination).expanduser().resolve(strict=False)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return path


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Calibra localmente el umbral CLIP con fotogramas y narraciones etiquetados."
    )
    parser.add_argument("manifest", help="Manifiesto JSON local de pares fotograma/narración.")
    parser.add_argument("--model-path", required=True, help="Directorio local del modelo CLIP.")
    parser.add_argument("--output", default="semantic-calibration-report.json")
    parser.add_argument("--minimum-per-class", type=int, default=DEFAULT_MINIMUM_PER_CLASS,
                        help="Muestras mínimas por clase en entrenamiento, después de reservar videos.")
    parser.add_argument("--validation-fraction", type=float, default=0.20,
                        help="Fracción aproximada de videos completos reservada para validación.")
    parser.add_argument("--batch-size", type=int, default=6)
    args = parser.parse_args(argv)
    try:
        samples = load_calibration_manifest(args.manifest)
        scores = score_labeled_samples(
            samples, args.model_path, batch_size=args.batch_size,
        )
        report = calibrate_semantic_threshold(
            scores, args.minimum_per_class, args.validation_fraction,
        )
        output = _write_report(report, args.output)
    except (OSError, RuntimeError, ValueError) as exc:
        print(f"Error de calibración semántica: {exc}", file=sys.stderr)
        return 2
    print(f"Umbral recomendado: {report['threshold']:.5f}")
    print(f"Balanced accuracy de entrenamiento: {report['training_metrics']['balanced_accuracy']:.3f}")
    print(f"Balanced accuracy de validación: {report['validation_metrics']['balanced_accuracy']:.3f}")
    print(f"Muestras: {report['sample_count']} ({report['relevant_count']} relevantes, {report['not_relevant_count']} no relevantes)")
    print(f"Configuración: {report['environment_assignment']}")
    print(f"Informe agregado: {output}")
    return 0


__all__ = [
    "load_calibration_manifest",
    "score_labeled_samples",
    "calibrate_semantic_threshold",
    "main",
]


if __name__ == "__main__":
    raise SystemExit(main())
