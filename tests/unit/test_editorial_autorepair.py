from __future__ import annotations

from pathlib import Path

from editorial_autorepair import repair_srt_file, repair_srt_text
from reel_evaluator import _evaluate_subtitles
from render_pipeline_assets import prepare_render_assets
from render_pipeline_models import ExportProfile, SourceAnalysis


def _srt() -> str:
    return (
        "1\n00:00:00,000 --> 00:00:01,200\n"
        "Esta es una frase de subtítulos demasiado larga para leerse en una sola línea en móvil\n\n"
        "2\n00:00:01,120 --> 00:00:02,000\n"
        "La segunda frase termina aquí.\n"
    )


def test_repair_srt_wraps_long_lines_and_resolves_only_small_overlaps() -> None:
    original = _srt()
    repaired, report = repair_srt_text(original, 3.0)

    assert report["status"] == "applied_with_warnings"
    assert report["repair_count"] >= 2
    assert "Esta es una frase de subtítulos" in repaired
    assert "--> 00:00:01,105" in repaired
    assert report["warnings_before"]
    assert any("caracteres por segundo" in warning for warning in report["warnings_after"])
    assert not any("más de 2 líneas" in warning for warning in report["warnings_after"])
    normalized_repaired = " ".join(repaired.split())
    assert "Esta es una frase de subtítulos demasiado larga para leerse" in normalized_repaired


def test_large_overlaps_are_left_for_human_review() -> None:
    original = (
        "1\n00:00:00,000 --> 00:00:01,500\nVoz uno\n\n"
        "2\n00:00:01,000 --> 00:00:02,000\nVoz dos\n"
    )
    repaired, report = repair_srt_text(original, 3.0)

    assert "00:00:01,500" in repaired
    assert report["repair_count"] == 0
    assert report["status"] == "manual_review"
    assert report["manual_review"]
    assert report["warnings_after"]


def test_repair_srt_file_never_overwrites_user_source(tmp_path: Path) -> None:
    source = tmp_path / "captions.srt"
    output = tmp_path / "captions_repaired.srt"
    original = _srt()
    source.write_text(original, encoding="utf-8")

    report = repair_srt_file(source, output, 3.0)

    assert source.read_text(encoding="utf-8") == original
    assert output.is_file()
    assert output.read_text(encoding="utf-8-sig") != original
    assert report["source_preserved"] is True
    assert report["scope"] == "subtitle_overlay_only"


def test_subtitle_evaluator_uses_exact_repaired_text_without_leaking_it() -> None:
    repaired, repair_report = repair_srt_text(_srt(), 3.0)
    settings = {
        "subtitle_srt_path": "/private/captions.srt",
        "_riluma_effective_subtitle_text": repaired,
        "_riluma_subtitle_repair_report": repair_report,
        "_riluma_subtitle_profile": {
            "enabled": True,
            "mode": "Archivo SRT",
            "position": "Abajo",
            "style": "Clásico",
            "font_scale": 1.0,
        },
    }
    result = _evaluate_subtitles(settings, 3.0)

    assert result["status"] == "warning"
    assert result["cue_count"] == 2
    assert any("caracteres por segundo" in warning for warning in result["warnings"])
    assert result["automatic_repair"]["repair_count"] >= 2
    assert result["automatic_repair"]["source_preserved"] is True
    assert repaired not in str(result)
    assert "/private" not in str(result)


def test_render_asset_preparation_uses_repaired_overlay_and_keeps_original(tmp_path: Path) -> None:
    source_srt = tmp_path / "captions.srt"
    original = _srt()
    source_srt.write_text(original, encoding="utf-8")
    temp_assets = tmp_path / "assets"
    temp_assets.mkdir()
    source = SourceAnalysis(
        audio=tmp_path / "narration.wav",
        music=None,
        closing_video=None,
        duration=3.0,
        closing_duration=0.0,
        closing_has_audio=False,
        total_duration=3.0,
        narration_words=None,
        music_beats=[],
        valid_clips=[],
    )
    settings = {
        "subtitles": True,
        "subtitle_mode": "Archivo SRT",
        "subtitle_srt_path": str(source_srt),
        "subtitle_position": "Abajo",
        "subtitle_style": "Clásico",
        "subtitle_font_scale": 1.0,
    }
    assets = prepare_render_assets(
        temp_assets, source, settings, ExportProfile(360, 640, 24, 24, 23), lambda _message: None,
    )

    assert assets.subtitle_path.is_file()
    assert "\\N" in assets.subtitle_path.read_text(encoding="utf-8-sig")
    assert source_srt.read_text(encoding="utf-8") == original
    assert settings["_riluma_subtitle_repair_report"]["repair_count"] >= 2
    assert settings["_riluma_effective_subtitle_text"]


def test_render_asset_preparation_can_disable_editorial_autorepair(tmp_path: Path) -> None:
    source_srt = tmp_path / "captions.srt"
    original = _srt()
    source_srt.write_text(original, encoding="utf-8")
    temp_assets = tmp_path / "assets"
    temp_assets.mkdir()
    source = SourceAnalysis(
        audio=tmp_path / "narration.wav", music=None, closing_video=None,
        duration=3.0, closing_duration=0.0, closing_has_audio=False,
        total_duration=3.0, narration_words=None, music_beats=[], valid_clips=[],
    )
    settings = {
        "subtitles": True, "subtitle_mode": "Archivo SRT",
        "subtitle_srt_path": str(source_srt), "auto_repair_editorial": False,
        "subtitle_position": "Abajo", "subtitle_style": "Clásico",
    }
    assets = prepare_render_assets(
        temp_assets, source, settings, ExportProfile(360, 640, 24, 24, 23), lambda _message: None,
    )
    assert assets.subtitle_path.is_file()
    assert "\\N" not in assets.subtitle_path.read_text(encoding="utf-8-sig")
    assert "_riluma_subtitle_repair_report" not in settings
    assert source_srt.read_text(encoding="utf-8") == original
