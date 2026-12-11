from __future__ import annotations

import json
from pathlib import Path

import pytest

from semantic_calibration import (
    _split_by_source_group,
    calibrate_semantic_threshold,
    load_calibration_manifest,
)


def _labeled_video_scores(video_count: int = 15) -> list[dict]:
    samples = []
    for index in range(video_count):
        group_id = f"video-{index:02d}"
        samples.append({
            "sample_id": f"{group_id}-relevant",
            "group_id": group_id,
            "score": 0.55 + (index % 3) * 0.01,
            "relevant": True,
        })
        samples.append({
            "sample_id": f"{group_id}-unrelated",
            "group_id": group_id,
            "score": 0.10 + (index % 3) * 0.01,
            "relevant": False,
        })
    return samples


def test_calibration_splits_complete_source_videos_and_reports_holdout_metrics() -> None:
    samples = _labeled_video_scores()
    training, validation = _split_by_source_group(samples, 10, 0.20)

    training_groups = {item["group_id"] for item in training}
    validation_groups = {item["group_id"] for item in validation}
    assert training_groups
    assert validation_groups
    assert training_groups.isdisjoint(validation_groups)

    report = calibrate_semantic_threshold(samples, minimum_per_class=10)

    assert report["split_strategy"] == "deterministic_group_holdout_by_source_video"
    assert report["training_sample_count"] == 24
    assert report["validation_sample_count"] == 6
    assert report["validation_source_group_count"] == 3
    assert report["threshold"] == pytest.approx(0.33, abs=0.02)
    assert report["training_metrics"]["balanced_accuracy"] == 1.0
    assert report["validation_metrics"]["balanced_accuracy"] == 1.0
    assert report["dataset_fingerprint_sha256"]


def test_calibration_rejects_insufficient_grouped_validation_samples() -> None:
    with pytest.raises(ValueError, match="separados por video"):
        calibrate_semantic_threshold(
            _labeled_video_scores(video_count=12),
            minimum_per_class=10,
        )


def test_calibration_rejects_unbalanced_or_small_class() -> None:
    samples = [
        {"sample_id": f"p-{index}", "group_id": f"p-{index}", "score": 0.5, "relevant": True}
        for index in range(15)
    ]
    with pytest.raises(ValueError, match="muestras de cada clase"):
        calibrate_semantic_threshold(samples, minimum_per_class=10)


def test_calibration_requires_source_groups_to_prevent_validation_leakage() -> None:
    samples = _labeled_video_scores()
    for sample in samples:
        sample.pop("group_id")

    with pytest.raises(ValueError, match="group_id"):
        calibrate_semantic_threshold(samples)


def test_calibration_rejects_non_finite_similarity() -> None:
    samples = _labeled_video_scores()
    samples[0]["score"] = float("nan")
    with pytest.raises(ValueError, match="Similitud CLIP inválida"):
        calibrate_semantic_threshold(samples)


def test_calibration_manifest_resolves_local_media_and_groups_by_source(tmp_path: Path) -> None:
    media = tmp_path / "assets"
    media.mkdir()
    first_video = media / "first.mp4"
    first_video.write_bytes(b"local-video-placeholder")
    manifest = tmp_path / "calibration.json"
    manifest.write_text(json.dumps({
        "schema_version": 1,
        "samples": [
            {
                "id": "one",
                "video_path": "assets/first.mp4",
                "timestamp": 1.5,
                "narration": "La persona camina por el bosque.",
                "relevant": True,
            },
            {
                "id": "two",
                "video_path": "assets/first.mp4",
                "timestamp": 3.5,
                "narration": "Un gráfico muestra cifras financieras.",
                "relevant": False,
            },
        ],
    }), encoding="utf-8")

    samples = load_calibration_manifest(manifest)

    assert samples[0]["video_path"] == first_video.resolve()
    assert samples[0]["group_id"] == samples[1]["group_id"]
    assert "narration" in samples[0]
    assert "video_path" in samples[0]


def test_calibration_manifest_can_group_copies_of_same_original_video(tmp_path: Path) -> None:
    first_video = tmp_path / "first-copy.mp4"
    second_video = tmp_path / "second-copy.mp4"
    first_video.write_bytes(b"copy-a")
    second_video.write_bytes(b"copy-b")
    manifest = tmp_path / "calibration.json"
    manifest.write_text(json.dumps({
        "schema_version": 1,
        "samples": [
            {
                "id": "first",
                "video_path": "first-copy.mp4",
                "group_id": "original-source-one",
                "timestamp": 1.0,
                "narration": "La persona camina.",
                "relevant": True,
            },
            {
                "id": "second",
                "video_path": "second-copy.mp4",
                "group_id": "original-source-one",
                "timestamp": 2.0,
                "narration": "Una montaña nevada.",
                "relevant": False,
            },
        ],
    }), encoding="utf-8")

    samples = load_calibration_manifest(manifest)

    assert samples[0]["group_id"] == samples[1]["group_id"]


def test_calibration_manifest_rejects_missing_local_media(tmp_path: Path) -> None:
    manifest = tmp_path / "calibration.json"
    manifest.write_text(json.dumps({
        "schema_version": 1,
        "samples": [{
            "id": "missing",
            "video_path": "missing.mp4",
            "timestamp": 0.5,
            "narration": "Bosque",
            "relevant": True,
        }],
    }), encoding="utf-8")
    with pytest.raises(ValueError, match="No existe el video"):
        load_calibration_manifest(manifest)
