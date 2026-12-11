from __future__ import annotations

from pathlib import Path

import pytest

import scene_director as director


def test_assign_scene_plan_uses_global_matching_and_unique_sources(tmp_path: Path) -> None:
    first = tmp_path / "first.mp4"
    second = tmp_path / "second.mp4"
    first.touch()
    second.touch()
    segments = [
        {"start": 0.0, "end": 3.0, "text": "Narración del video: bosque."},
        {"start": 3.0, "end": 6.0, "text": "Narración del video: ciudad."},
    ]
    items = [
        {"path": first, "scene_candidates": [{"offset": 1.0, "scores": [10.0, 9.0]}]},
        {"path": second, "scene_candidates": [{"offset": 2.0, "scores": [9.0, 0.0]}]},
    ]

    plan = director.assign_scene_plan(segments, items)

    assert [entry["clip_name"] for entry in plan] == ["second.mp4", "first.mp4"]
    assert [entry["start"] for entry in plan] == [0.0, 3.0]
    assert len({entry["clip_path"] for entry in plan}) == 2
    assert plan[0]["narration"] == "bosque"


def test_assign_scene_plan_marks_low_absolute_similarity_for_review(tmp_path: Path) -> None:
    source = tmp_path / "unrelated.mp4"
    segments = [{"start": 0.0, "end": 3.0, "text": "Narración del video: bosque."}]
    items = [{
        "path": source,
        "scene_candidates": [{"offset": 1.0, "scores": [0.18]}],
    }]

    plan = director.assign_scene_plan(segments, items)

    assert len(plan) == 1
    assert plan[0]["match_status"] == "no_sufficient_candidate"
    assert plan[0]["match_sufficient"] is False
    assert plan[0]["review_recommended"] is True
    assert plan[0]["best_available_score"] == pytest.approx(0.18)
    assert plan[0]["match_threshold"] == pytest.approx(0.25)


def test_assign_scene_plan_reports_when_global_uniqueness_assigns_weak_match(tmp_path: Path) -> None:
    weak = tmp_path / "weak.mp4"
    strong = tmp_path / "strong.mp4"
    segments = [{"start": 0.0, "end": 3.0, "text": "Narración del video: bosque."}]
    items = [
        {"path": weak, "scene_candidates": [{"offset": 1.0, "scores": [0.18]}]},
        {"path": strong, "scene_candidates": [{"offset": 1.0, "scores": [0.42]}]},
    ]

    plan = director.assign_scene_plan(segments, items)

    assert plan[0]["match_status"] == "matched"
    assert plan[0]["match_sufficient"] is True
    assert plan[0]["best_available_score"] == pytest.approx(0.42)


def test_resolve_trim_range_clamps_and_recovers_too_short_ranges(tmp_path: Path) -> None:
    clip = tmp_path / "clip.mp4"

    assert director._resolve_trim_range(clip, 10.0, {str(clip): {"start": -2, "end": 12}}) == (0.0, 10.0)
    assert director._resolve_trim_range(clip, 10.0, {str(clip): [3.0, 3.1]}) == (0.0, 10.0)
    assert director._resolve_trim_range(clip, 10.0, {str(clip): [2.0, 8.0]}) == (2.0, 8.0)


def test_candidate_score_ignores_invalid_values() -> None:
    assert director._candidate_score({"scores": ["bad"]}, 0) is None
    assert director._candidate_score({"scores": [0.25]}, 0) == 0.25
    assert director._candidate_score({"scores": []}, 0) is None


def test_analyze_scene_plan_orchestrates_transcription_clips_and_semantic_matching(
    tmp_path: Path, monkeypatch,
) -> None:
    import semantic_montage

    audio = tmp_path / "narration.wav"
    model = tmp_path / "clip-model"
    clip = tmp_path / "source.mp4"
    audio.touch()
    clip.touch()
    model.mkdir()
    (model / "config.json").write_text("{}", encoding="utf-8")

    class FakeCore:
        @staticmethod
        def find_ffmpeg():
            return "/usr/bin/ffmpeg"

        @staticmethod
        def find_ffprobe():
            return "/usr/bin/ffprobe"

        @staticmethod
        def probe_media(path, _kind):
            return (2.0, {"audio"}) if Path(path) == audio else (8.0, {"video"})

        @staticmethod
        def transcribe_words(*_args, **_kwargs):
            return [{"word": "bosque", "start": 0.0, "end": 0.5}]

        @staticmethod
        def deduplicate_identical_files(files, *_args, **_kwargs):
            return files

        @staticmethod
        def deduplicate_visually_similar_files(files, *_args, **_kwargs):
            return files

        @staticmethod
        def probe_video_profile(_path):
            return {"width": 720, "height": 1280, "fps": 30.0}

        @staticmethod
        def _clip_quality_score(*_args, **_kwargs):
            return 0.8

    monkeypatch.setattr(
        semantic_montage, "score_sources",
        lambda items, *_args, **_kwargs: [{"start": 0.0, "end": 2.0, "text": "Narración del video: bosque."}],
    )

    result = director.analyze_scene_plan(
        FakeCore(), str(audio), [str(clip)], str(model), "naturaleza", 2.0,
        "Rellenar", 720, 1280, {str(clip): {"start": 1.0, "end": 6.0}},
        lambda _message: None,
    )

    assert result["audio_duration"] == 2.0
    assert result["source_count"] == 1
    assert result["assigned_scene_count"] == 1
    assert result["scenes"][0]["clip_offset"] == 1.0
    assert result["scenes"][0]["narration"] == "bosque"
