from __future__ import annotations

import subprocess
from pathlib import Path

import quality_director


def test_parse_quality_intervals_from_ffmpeg_output() -> None:
    output = """
    [blackdetect @ 0x1] black_start:1.000 black_end:2.000 black_duration:1.000
    [freezedetect @ 0x2] lavfi.freezedetect.freeze_start: 3.000
    [freezedetect @ 0x2] lavfi.freezedetect.freeze_duration: 3.500
    [freezedetect @ 0x2] lavfi.freezedetect.freeze_end: 6.500
    [silencedetect @ 0x3] silence_start: 7.000
    [silencedetect @ 0x3] silence_end: 10.000 | silence_duration: 3.000
    """
    parsed = quality_director._parse_intervals(output)
    assert parsed["black"] == [{"start": 1.0, "end": 2.0, "duration": 1.0}]
    assert parsed["freeze"] == [{"start": 3.0, "end": 6.5, "duration": 3.5}]
    assert parsed["silence"] == [{"start": 7.0, "end": 10.0, "duration": 3.0}]


def test_inspection_classifies_black_frames_as_warning_and_freezes_as_info(monkeypatch) -> None:
    fake = subprocess.CompletedProcess(
        args=["ffmpeg"], returncode=0, stdout="", stderr=(
            "black_start:4.000 black_end:5.000 black_duration:1.000\n"
            "freeze_start:6.000\nfreeze_duration:3.200\nfreeze_end:9.200\n"
            "silence_start:7.000\nsilence_end:10.000 | silence_duration:3.000\n"
        ),
    )
    monkeypatch.setattr(quality_director.subprocess, "run", lambda *_a, **_k: fake)
    checks, intervals = quality_director._inspect_render(Path("render.mp4"), "ffmpeg", 12.0)
    by_name = {item["name"]: item for item in checks}
    assert by_name["decode_integrity"]["status"] == "pass"
    assert by_name["black_segments"]["status"] == "warning"
    assert by_name["possible_freezes"]["status"] == "info"
    assert by_name["audio_silence"]["status"] == "info"
    assert len(intervals["black"]) == 1


def test_repair_peak_replaces_original_only_after_verified_improvement(tmp_path: Path, monkeypatch) -> None:
    output = tmp_path / "render.mp4"
    output.write_bytes(b"original")

    def fake_run(command, **_kwargs):
        Path(command[-1]).write_bytes(b"limited")
        return subprocess.CompletedProcess(args=command, returncode=0, stdout="", stderr="")

    monkeypatch.setattr(quality_director.subprocess, "run", fake_run)
    monkeypatch.setattr(quality_director, "probe_media", lambda _path: (8.0, {"video", "audio"}))
    monkeypatch.setattr(quality_director, "measure_audio_loudness", lambda *_a, **_k: {
        "integrated_lufs": -15.8, "true_peak_dbfs": -1.2,
    })

    repair, metrics = quality_director._repair_excessive_peak(
        output, "ffmpeg", 8.0, {"integrated_lufs": -14.0, "true_peak_dbfs": -0.1},
    )
    assert repair["status"] == "applied"
    assert metrics["true_peak_dbfs"] == -1.2
    assert output.read_bytes() == b"limited"
    assert not list(tmp_path.glob("*.quality-fix-*.mp4"))


def test_repair_peak_preserves_original_when_limiter_does_not_improve(tmp_path: Path, monkeypatch) -> None:
    output = tmp_path / "render.mp4"
    output.write_bytes(b"original")

    def fake_run(command, **_kwargs):
        Path(command[-1]).write_bytes(b"not-improved")
        return subprocess.CompletedProcess(args=command, returncode=0, stdout="", stderr="")

    monkeypatch.setattr(quality_director.subprocess, "run", fake_run)
    monkeypatch.setattr(quality_director, "probe_media", lambda _path: (8.0, {"video", "audio"}))
    monkeypatch.setattr(quality_director, "measure_audio_loudness", lambda *_a, **_k: {
        "integrated_lufs": -14.0, "true_peak_dbfs": -0.2,
    })

    repair, metrics = quality_director._repair_excessive_peak(
        output, "ffmpeg", 8.0, {"integrated_lufs": -14.0, "true_peak_dbfs": -0.1},
    )
    assert repair["status"] == "not_applied"
    assert metrics is None
    assert output.read_bytes() == b"original"
    assert not list(tmp_path.glob("*.quality-fix-*.mp4"))


def test_peak_inside_safety_margin_does_not_reencode(tmp_path: Path) -> None:
    output = tmp_path / "render.mp4"
    output.write_bytes(b"original")
    repair, metrics = quality_director._repair_excessive_peak(
        output, "ffmpeg", 8.0, {"integrated_lufs": -15.0, "true_peak_dbfs": -1.0},
    )
    assert repair["status"] == "not_needed"
    assert metrics is None
    assert output.read_bytes() == b"original"


def test_quality_director_preserves_bounded_iterative_repair_summary_without_paths(tmp_path: Path, monkeypatch) -> None:
    import reel_evaluator

    output = tmp_path / "render.mp4"
    output.write_bytes(b"test-video")
    monkeypatch.setattr(quality_director, "probe_media", lambda _path: (8.0, {"video", "audio"}))
    monkeypatch.setattr(quality_director, "find_ffmpeg", lambda: None)
    monkeypatch.setattr(quality_director, "measure_audio_loudness", lambda *_a, **_k: {
        "integrated_lufs": -16.0, "true_peak_dbfs": -1.0,
    })
    monkeypatch.setattr(reel_evaluator, "evaluate_editorial_quality", lambda *_a, **_k: {
        "schema_version": 2, "status": "pass", "visual_interest": {},
        "opening_hook": {}, "subtitles": {"warnings": []},
    })
    secret_path = str(tmp_path / "private-user-source.mp4")
    settings = {"_riluma_scene_repair_report": {
        "schema_version": 2, "status": "iteration_limit_reached",
        "attempted_scene_count": 2, "replacement_count": 1,
        "iteration_count": 2, "max_iterations": 2,
        "initial_montage_score": 31.0, "final_montage_score": 44.5,
        "score_improvement": 13.5, "initial_weak_scene_count": 3,
        "final_weak_scene_count": 2, "measured_scene_count": 4,
        "stop_reason": "iteration_limit_reached",
        "iteration_history": [{
            "iteration": 1, "scene_index": 2, "action": "replaced",
            "scene_score_before": 12.0, "scene_score_after": 58.0,
            "montage_score_before": 31.0, "montage_score_after": 42.5,
            "reason": "Mejora medida.", "path": secret_path,
        }],
        "pending_weak_scenes": [{"scene_index": 4, "score": 20.0, "alternative_count": 2, "path": secret_path}],
        "replacements": [], "kept_original": [], "source_preserved": True,
        "scope": "iterative_individual_segments_before_join", "re_evaluated": True,
    }}

    result = quality_director.run_quality_director(output, settings)
    assert result["editorial_score"]["status"] == "measured"
    assert result["editorial_score"]["overall_score_0_100"] is not None
    summary = result["scene_auto_repair"]
    assert summary["iteration_count"] == 2
    assert summary["max_iterations"] == 2
    assert summary["initial_montage_score"] == 31.0
    assert summary["final_montage_score"] == 44.5
    assert summary["score_improvement"] == 13.5
    assert summary["pending_weak_scenes"][0]["scene_index"] == 4
    assert secret_path not in str(summary)
