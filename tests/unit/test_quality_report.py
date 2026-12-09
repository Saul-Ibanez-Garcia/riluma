from __future__ import annotations

import json
from pathlib import Path

import quality_report


def test_quality_report_builds_checks_without_leaking_absolute_path(
    tmp_path: Path, monkeypatch,
) -> None:
    output = tmp_path / "private-user-video.mp4"
    output.write_bytes(b"valid-test-file")
    monkeypatch.setattr(quality_report, "probe_media", lambda _path: (12.0, {"video", "audio"}))
    monkeypatch.setattr(quality_report, "probe_video_profile", lambda _path: {
        "width": 1080, "height": 1920, "fps": 30.0, "bit_rate": 4_000_000,
    })
    monkeypatch.setattr(quality_report, "probe_stream_durations", lambda _path: {
        "audio": 12.0, "video": 12.01,
    })
    monkeypatch.setattr(quality_report, "measure_audio_loudness", lambda *_args, **_kwargs: {
        "integrated_lufs": -16.2, "true_peak_dbfs": -1.0,
    })

    report_path, report = quality_report.write_export_quality_report(output, {
        "width": 1080, "height": 1920, "fps": 30,
        "_riluma_quality_director": {
            "schema_version": 1,
            "status": "pass",
            "checks": [{"name": "black_segments", "status": "info", "detail": "Posible pausa visual intencional."}],
            "repairs": [],
            "editorial_auto_repair": {
                "status": "applied", "repair_count": 2, "source_preserved": True,
                "scope": "subtitle_overlay_only", "repairs": [], "manual_review": [],
            },
            "editorial_evaluation": {
                "status": "pass",
                "subtitles": {"status": "pass", "warnings": [], "position_note": "Posición registrada."},
            },
            "scene_auto_repair": {
                "status": "applied", "replacement_count": 1,
                "replacements": [{"scene_index": 2, "before_score": 21.0, "after_score": 58.0}],
                "source_preserved": True, "scope": "individual_segments_before_join",
            },
        },
    })

    assert report_path.is_file()
    assert report["schema_version"] == 6
    assert report["status"] == "pass"
    assert report["warning_count"] == 0
    assert report["audio_quality"] == {"integrated_lufs": -16.2, "true_peak_dbfs": -1.0}
    assert report["quality_director"]["status"] == "pass"
    assert report["editorial_evaluation"]["status"] == "pass"
    assert report["editorial_auto_repair"]["status"] == "applied"
    assert report["editorial_auto_repair"]["source_preserved"] is True
    assert report["scene_auto_repair"]["replacement_count"] == 1
    assert report["scene_auto_repair"]["source_preserved"] is True
    assert next(item for item in report["checks"] if item["name"] == "editorial_subtitle_timing")["status"] == "pass"
    assert next(item for item in report["checks"] if item["name"] == "director_black_segments")["status"] == "info"
    serialized = json.dumps(report)
    assert str(tmp_path) not in serialized
    assert json.loads(report_path.read_text(encoding="utf-8")) == report


def test_quality_report_marks_unmeasurable_stream_alignment_as_incomplete(
    tmp_path: Path, monkeypatch,
) -> None:
    output = tmp_path / "video.mp4"
    output.write_bytes(b"valid-test-file")
    monkeypatch.setattr(quality_report, "probe_media", lambda _path: (1.0, {"video"}))
    monkeypatch.setattr(quality_report, "probe_video_profile", lambda _path: {
        "width": 720, "height": 1280, "fps": 30.0, "bit_rate": 1_000_000,
    })
    monkeypatch.setattr(quality_report, "probe_stream_durations", lambda _path: (_ for _ in ()).throw(RuntimeError("no probe")))

    report_path, report = quality_report.write_export_quality_report(output, {
        "width": 720, "height": 1280, "fps": 30,
        "_riluma_audio_metrics": {"integrated_lufs": None, "true_peak_dbfs": None},
    })

    assert report_path.is_file()
    assert report["status"] == "warning"
    assert report["not_checked_count"] >= 1
    assert report["not_checked_count"] >= 1
    assert next(item for item in report["checks"] if item["name"] == "audio_track")["status"] == "warning"
