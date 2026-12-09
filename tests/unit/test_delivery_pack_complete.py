from __future__ import annotations

import json
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

import delivery_pack as delivery


def test_clean_text_removes_markup_and_normalizes_spacing() -> None:
    assert delivery._clean_text("  <b>Hola</b> &amp; [i]mundo[/i] !  ") == "Hola & mundo!"


def test_srt_text_removes_timestamps_markup_and_consecutive_duplicates(tmp_path: Path) -> None:
    path = tmp_path / "captions.srt"
    path.write_text(
        "\ufeff1\n00:00:00,000 --> 00:00:01,000\nHola <b>mundo</b>\n\n"
        "2\n00:00:01,000 --> 00:00:02,000\nHola mundo\n\n"
        "3\n00:00:02,000 --> 00:00:03,000\nAdiós\n",
        encoding="utf-8",
    )
    assert delivery._srt_text(path) == "Hola mundo Adiós"


def test_transcript_from_settings_supports_srt_manual_cached_and_missing(tmp_path: Path) -> None:
    srt = tmp_path / "text.srt"
    srt.write_text("1\n00:00:00,000 --> 00:00:02,000\nHola mundo\n", encoding="utf-8")
    assert delivery.transcript_from_settings({"subtitle_mode": "Archivo SRT", "subtitle_srt_path": str(srt)}) == ("Hola mundo", "srt")
    assert delivery.transcript_from_settings({"subtitle_mode": "Texto manual", "manual_subtitle_text": "  Texto  "}) == ("Texto", "manual")
    assert delivery.transcript_from_settings({"_delivery_transcript_text": "Texto cacheado"}) == ("Texto cacheado", "whisper")
    assert delivery.transcript_from_settings({"subtitle_mode": "Archivo SRT", "subtitle_srt_path": str(tmp_path / "none.srt")}) == ("", "srt_unavailable")
    assert delivery.transcript_from_settings(None) == ("", "not_available")


def test_suggested_hashtags_respects_limits_and_filters_stopwords() -> None:
    assert delivery.suggested_hashtags("", 0) == []
    tags = delivery.suggested_hashtags("Ciencia ciencia para curiosidades curiosidades espacio espacio", 5)
    assert tags[:2] == ["#Ciencia", "#Curiosidades"]
    assert "#para" not in tags
    assert len(tags) <= 5


def test_suggest_title_uses_transcript_and_filename_fallback(tmp_path: Path) -> None:
    audio = tmp_path / "voz-finalizada-mi historia.wav"
    assert delivery._suggest_title(audio, "La primera frase. La segunda frase.") == "La primera frase"
    assert "mi historia" in delivery._suggest_title(audio, "")
    assert delivery._suggest_title(tmp_path / "audio.wav", "") == "Reel sin título: revisar antes de publicar"


def test_suggest_title_truncates_long_text() -> None:
    title = delivery._suggest_title(Path("voice.wav"), "palabra " * 30)
    assert len(title) <= 82
    assert title.endswith("…")


@pytest.mark.parametrize(("value", "expected"), [("30000/1001", 29.97002997), ("25", 25.0), ("0/0", None), ("N/A", None), ("bad", None), (None, None)])
def test_rate_parses_valid_and_invalid_values(value, expected) -> None:
    assert delivery._rate(value) == pytest.approx(expected) if expected is not None else delivery._rate(value) is None


def test_inventory_entry_handles_missing_blank_and_existing_file(tmp_path: Path) -> None:
    assert delivery._inventory_entry("source", "") is None
    assert delivery._inventory_entry("source", None) is None
    missing = delivery._inventory_entry("clip", tmp_path / "missing.mp4")
    assert missing["exists"] is False
    assert missing["rights_status"] == "pending_manual_verification"
    source = tmp_path / "source.mp4"
    source.write_bytes(b"source")
    found = delivery._inventory_entry("clip", source)
    assert found["exists"] is True
    assert found["size_bytes"] == 6
    assert found["license_name"] is None


def test_probe_output_handles_success_and_invalid_json(monkeypatch, tmp_path: Path) -> None:
    payload = {"format": {"duration": "3"}, "streams": []}
    monkeypatch.setattr(delivery.subprocess, "run", lambda *_args, **_kwargs: SimpleNamespace(returncode=0, stdout=json.dumps(payload), stderr=""))
    result, error = delivery._probe_output("ffprobe", tmp_path / "out.mp4")
    assert result == payload and error == ""
    monkeypatch.setattr(delivery.subprocess, "run", lambda *_args, **_kwargs: SimpleNamespace(returncode=0, stdout="not json", stderr=""))
    result, error = delivery._probe_output("ffprobe", tmp_path / "out.mp4")
    assert result is None and "JSON válido" in error


def test_probe_output_handles_process_errors_and_unexpected_shape(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setattr(delivery.subprocess, "run", lambda *_args, **_kwargs: (_ for _ in ()).throw(OSError("missing binary")))
    result, error = delivery._probe_output("ffprobe", tmp_path / "out.mp4")
    assert result is None and "missing binary" in error
    monkeypatch.setattr(delivery.subprocess, "run", lambda *_args, **_kwargs: SimpleNamespace(returncode=2, stderr="bad file", stdout=""))
    result, error = delivery._probe_output("ffprobe", tmp_path / "out.mp4")
    assert result is None and "bad file" in error
    monkeypatch.setattr(delivery.subprocess, "run", lambda *_args, **_kwargs: SimpleNamespace(returncode=0, stdout="[]", stderr=""))
    result, error = delivery._probe_output("ffprobe", tmp_path / "out.mp4")
    assert result is None and "estructura inesperada" in error


def test_probe_output_handles_timeout(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setattr(delivery.subprocess, "run", lambda *_args, **_kwargs: (_ for _ in ()).throw(subprocess.TimeoutExpired("ffprobe", 45)))
    result, error = delivery._probe_output("ffprobe", tmp_path / "out.mp4")
    assert result is None and "FFprobe" in error


def test_make_thumbnail_success_and_failure(monkeypatch, tmp_path: Path) -> None:
    destination = tmp_path / "thumb.jpg"
    def success(*_args, **_kwargs):
        destination.write_bytes(b"jpg")
        return SimpleNamespace(returncode=0, stderr="")
    monkeypatch.setattr(delivery.subprocess, "run", success)
    assert delivery._make_thumbnail("ffmpeg", tmp_path / "video.mp4", destination, 10) == (True, "")
    monkeypatch.setattr(delivery.subprocess, "run", lambda *_args, **_kwargs: SimpleNamespace(returncode=1, stderr="bad decode"))
    ok, error = delivery._make_thumbnail("ffmpeg", tmp_path / "video.mp4", destination, 0.5)
    assert not ok and "bad decode" in error


def test_make_thumbnail_catches_timeout(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setattr(delivery.subprocess, "run", lambda *_args, **_kwargs: (_ for _ in ()).throw(subprocess.TimeoutExpired("ffmpeg", 45)))
    ok, error = delivery._make_thumbnail("ffmpeg", tmp_path / "video.mp4", tmp_path / "thumb.jpg", 3)
    assert not ok and "miniatura" in error


def test_output_stream_validators_cover_missing_and_malformed_metadata() -> None:
    checks, errors, warnings, media = [], [], [], {}
    assert not delivery._validate_video_stream([], {}, media, checks, errors, warnings)
    delivery._validate_audio_stream([], media, checks, errors)
    assert len(errors) == 2
    checks, errors, warnings, media = [], [], [], {}
    delivery._validate_video_stream([{"codec_type": "video", "width": 0, "height": 0}], {"width": 720, "height": 1280}, media, checks, errors, warnings)
    assert any("dimensiones inválidas" in error for error in errors)


def test_video_stream_warns_about_orientation_and_target_resolution() -> None:
    checks, errors, warnings, media = [], [], [], {}
    delivery._validate_video_stream(
        [{"codec_type": "video", "codec_name": "h264", "width": 1920, "height": 1080, "avg_frame_rate": "30/1"}],
        {"width": 720, "height": 1280}, media, checks, errors, warnings,
    )
    assert media["is_vertical"] is False
    assert len(warnings) == 2
    assert media["video_codec"] == "h264"


def test_audio_stream_records_codec_details() -> None:
    checks, errors, media = [], [], {}
    delivery._validate_audio_stream([{"codec_name": "aac", "sample_rate": "48000", "channels": 2}], media, checks, errors)
    assert media["audio_codec"] == "aac"
    assert media["audio_channels"] == 2
    assert not errors


@pytest.mark.parametrize(("duration", "warning_count", "error_count"), [(0, 0, 1), (2.5, 1, 0), (200, 1, 0), (15, 0, 0)])
def test_export_duration_validation(duration, warning_count, error_count) -> None:
    checks, errors, warnings = [], [], []
    delivery._validate_export_duration(duration, checks, errors, warnings)
    assert len(warnings) == warning_count
    assert len(errors) == error_count


def test_inspect_export_returns_failure_for_missing_or_invalid_metadata(monkeypatch, tmp_path: Path) -> None:
    output = tmp_path / "out.mp4"
    result = delivery._inspect_export(output, {}, "ffmpeg", "ffprobe", tmp_path / "thumb.jpg")
    assert result[2] and result[2][0] == "El archivo MP4 de salida no existe o está vacío."
    output.write_bytes(b"video")
    monkeypatch.setattr(delivery, "_probe_output", lambda *_args: (None, "ffprobe error"))
    media, checks, errors, warnings = delivery._inspect_export(output, {}, "ffmpeg", "ffprobe", tmp_path / "thumb.jpg")
    assert errors == ["ffprobe error"]
    assert checks[-1]["check"] == "ffprobe"


def test_inspect_export_records_streams_and_thumbnail_warning(monkeypatch, tmp_path: Path) -> None:
    output = tmp_path / "out.mp4"
    output.write_bytes(b"video")
    monkeypatch.setattr(delivery, "_probe_output", lambda *_args: ({
        "format": {"duration": "2.0", "format_name": "mp4"},
        "streams": [{"codec_type": "video", "codec_name": "h264", "width": 720, "height": 1280, "avg_frame_rate": "30/1"}],
    }, ""))
    monkeypatch.setattr(delivery, "_make_thumbnail", lambda *_args: (False, "thumb failed"))
    media, checks, errors, warnings = delivery._inspect_export(output, {"width": 720, "height": 1280}, "ffmpeg", "ffprobe", tmp_path / "thumb.jpg")
    assert media["video_streams"] == 1
    assert errors == ["El archivo no contiene pista de audio; revisa la narración y la mezcla."]
    assert "thumb failed" in warnings
    assert any(check["check"] == "thumbnail" and check["status"] == "warning" for check in checks)


def test_build_transcript_draft_warns_for_missing_srt_and_missing_transcript(tmp_path: Path) -> None:
    warnings = []
    transcript, source, title, description, basis = delivery._build_transcript_draft(
        {"subtitle_mode": "Archivo SRT", "subtitle_srt_path": str(tmp_path / "gone.srt")},
        tmp_path / "voice.wav", warnings,
    )
    assert transcript == "" and source == "srt_unavailable"
    assert "Audio de origen: voice" in description
    assert basis == "nombre_de_archivo; completar_manualmente"
    assert len(warnings) == 2


def test_build_transcript_draft_truncates_long_transcript() -> None:
    warnings = []
    transcript, _source, _title, description, basis = delivery._build_transcript_draft(
        {"subtitle_mode": "Texto manual", "manual_subtitle_text": "palabra " * 110},
        Path("voice.wav"), warnings,
    )
    assert len(description) <= 700
    assert description.endswith("…")
    assert basis == "texto manual proporcionado"
    assert not warnings


def test_collect_assets_and_missing_warning(tmp_path: Path) -> None:
    narration = tmp_path / "voice.wav"
    source = tmp_path / "clip.mp4"
    missing = tmp_path / "missing.mp3"
    narration.write_bytes(b"audio")
    source.write_bytes(b"video")
    assets = delivery._collect_source_assets(narration, [source, missing], None, None, None)
    assert len(assets) == 3
    warnings = []
    delivery._append_missing_asset_warning(assets, warnings)
    assert warnings and "missing.mp3" in warnings[0]


def test_report_builders_require_human_review() -> None:
    qc = delivery._build_qc_report("passed", {"size_bytes": 10}, [], [], [])
    publication = delivery._build_publication_report(Path("out.mp4"), "platform", "title", "desc", "text", "manual", "manual")
    inventory = delivery._build_inventory_report([])
    assert qc["quality_status"] == "passed"
    assert publication["human_review_required"] is True
    assert publication["ready_to_publish"] is False
    assert publication["facts_verified"] is False
    assert inventory["manual_review_required"] is True


def test_atomic_json_creates_parent_and_replaces_file(tmp_path: Path) -> None:
    path = tmp_path / "nested" / "report.json"
    delivery._atomic_json(path, {"ok": True})
    assert json.loads(path.read_text(encoding="utf-8")) == {"ok": True}
    assert not list(path.parent.glob("*.tmp"))
