from __future__ import annotations

import logging
from pathlib import Path
from types import SimpleNamespace

import pytest

import render_pipeline_sources as sources
import render_pipeline_assets as assets
import render_pipeline_segments as segments
import render_pipeline_join as joining
import render_pipeline_final as final
import render_pipeline_verification as verification
from render_pipeline_models import (
    ExportProfile, JoinResult, MontagePreparation, RenderAssets,
    RenderedSegments, SourceAnalysis,
)


PROFILE = ExportProfile(360, 640, 24, 24, 23)


def make_source(tmp_path: Path, *, closing: Path | None = None, music: Path | None = None,
                closing_has_audio: bool = False) -> SourceAnalysis:
    audio = tmp_path / "narration.wav"
    audio.write_bytes(b"audio")
    clip = tmp_path / "clip.mp4"
    clip.write_bytes(b"video")
    if closing:
        closing.write_bytes(b"closing")
    if music:
        music.write_bytes(b"music")
    return SourceAnalysis(
        audio=audio, music=music, closing_video=closing, duration=2.0,
        closing_duration=1.0 if closing else 0.0, closing_has_audio=closing_has_audio,
        total_duration=3.0 if closing else 2.0, narration_words=None,
        music_beats=[], valid_clips=[(clip, 4.0)],
    )


def test_resolve_source_paths_detects_watermark_collision(tmp_path: Path) -> None:
    audio = tmp_path / "voice.wav"
    clip = tmp_path / "clip.mp4"
    audio.touch(); clip.touch()
    with pytest.raises(RuntimeError, match="no puede coincidir"):
        sources._resolve_source_paths(audio, None, [clip], audio, {
            "watermark_enabled": True, "watermark_mode": "Imagen", "watermark_image": str(tmp_path / "logo.png"),
        }, None)


def test_analyze_narration_requires_clip_model_for_semantic_mode(tmp_path: Path) -> None:
    with pytest.raises(RuntimeError, match="modelo CLIP"):
        sources._analyze_narration(tmp_path / "voice.wav", 4, {}, lambda _msg: None, None, True)


def test_analyze_narration_uses_transcription_and_sets_delivery_text(monkeypatch, tmp_path: Path) -> None:
    words = [{"start": 0.0, "end": 0.4, "word": "Hola"}]
    monkeypatch.setattr(sources, "transcribe_words", lambda *_args, **_kwargs: words)
    monkeypatch.setattr(sources, "_words_to_plain_text", lambda _words: "Hola")
    settings = {"auto_transitions": True}
    result = sources._analyze_narration(tmp_path / "voice.wav", 4, settings, lambda _msg: None, None, False)
    assert result == words
    assert settings["_delivery_transcript_text"] == "Hola"


def test_analyze_narration_handles_optional_transcription_failure(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setattr(sources, "transcribe_words", lambda *_args, **_kwargs: (_ for _ in ()).throw(RuntimeError("whisper unavailable")))
    logs = []
    result = sources._analyze_narration(tmp_path / "voice.wav", 4, {"auto_transitions": True}, logs.append, None, False)
    assert result is None
    assert any("se usará el análisis visual y musical" in item for item in logs)


def test_inspect_closing_video_validates_streams_and_reports_audio(monkeypatch, tmp_path: Path) -> None:
    closing = tmp_path / "closing.mp4"
    closing.touch()
    monkeypatch.setattr(sources, "probe_media", lambda *_args: (2.5, {"video", "audio"}))
    logs = []
    duration, has_audio = sources._inspect_closing_video(closing, logs.append)
    assert duration == 2.5 and has_audio
    assert any("audio original" in line for line in logs)
    monkeypatch.setattr(sources, "probe_media", lambda *_args: (0.0, {"audio"}))
    with pytest.raises(RuntimeError, match="pista de video válida"):
        sources._inspect_closing_video(closing, lambda _msg: None)


def test_inspect_music_requires_audio_and_returns_beat_analysis(monkeypatch, tmp_path: Path) -> None:
    music = tmp_path / "music.wav"
    music.touch()
    monkeypatch.setattr(sources, "probe_media", lambda *_args: (3.0, {"audio"}))
    monkeypatch.setattr(sources, "analyze_music_beats", lambda *_args, **_kwargs: [0.5, 1.0])
    assert sources._inspect_music(music, 2, lambda _msg: None, None, "ffmpeg") == [0.5, 1.0]
    monkeypatch.setattr(sources, "probe_media", lambda *_args: (3.0, {"video"}))
    with pytest.raises(RuntimeError, match="no contiene una pista de audio"):
        sources._inspect_music(music, 2, lambda _msg: None, None, "ffmpeg")


def test_collect_unique_clips_filters_duplicate_missing_and_invalid(monkeypatch, tmp_path: Path) -> None:
    good = tmp_path / "good.mp4"; good.touch()
    invalid = tmp_path / "invalid.mp4"; invalid.touch()
    missing = tmp_path / "missing.mp4"
    monkeypatch.setattr(sources, "probe_media", lambda path, *_args: (0.2, {"audio"}) if path == invalid else (3.0, {"video"}))
    monkeypatch.setattr(sources, "deduplicate_identical_files", lambda items, *_args, **_kwargs: items)
    monkeypatch.setattr(sources, "deduplicate_visually_similar_files", lambda items, *_args, **_kwargs: items)
    logs = []
    result = sources._collect_unique_clips([good, good, invalid, missing], None, logs.append, None)
    assert result == [(good, 3.0)]
    assert any("duplicada" in line for line in logs)
    assert any("no existe" in line for line in logs)


def test_collect_unique_clips_rejects_all_duplicates(monkeypatch, tmp_path: Path) -> None:
    clip = tmp_path / "clip.mp4"; clip.touch()
    monkeypatch.setattr(sources, "probe_media", lambda *_args: (3.0, {"video"}))
    monkeypatch.setattr(sources, "deduplicate_identical_files", lambda *_args, **_kwargs: [])
    with pytest.raises(RuntimeError, match="duplicados binarios"):
        sources._collect_unique_clips([clip], None, lambda _msg: None, None)


def test_prepare_render_assets_creates_watermark_and_subtitle(monkeypatch, tmp_path: Path) -> None:
    source = make_source(tmp_path)
    calls = []
    monkeypatch.setattr(assets, "create_watermark_asset", lambda *args, **kwargs: calls.append((args, kwargs)))
    monkeypatch.setattr(assets, "create_ass_from_manual_lines", lambda *args, **kwargs: Path(args[2]).write_text("ass"))
    settings = {
        "watermark_enabled": True, "watermark_mode": "Texto", "watermark_text": "RILUMA",
        "subtitles": True, "subtitle_mode": "Texto manual", "manual_subtitle_text": "Hola",
    }
    result = assets.prepare_render_assets(tmp_path, source, settings, PROFILE, lambda _msg: None)
    assert result.watermark_path == tmp_path / "watermark.png"
    assert result.subtitle_path.is_file()
    assert calls


def test_prepare_subtitles_supports_srt_and_whisper(monkeypatch, tmp_path: Path) -> None:
    source = make_source(tmp_path)
    calls = []
    monkeypatch.setattr(assets, "create_ass_from_srt", lambda *args, **kwargs: calls.append(("srt", args, kwargs)))
    srt_result = assets._prepare_subtitles(tmp_path, source, {"subtitle_mode": "Archivo SRT", "subtitle_srt_path": "captions.srt"}, PROFILE, lambda _msg: None)
    assert srt_result == tmp_path / "subtitles.ass"
    words = [{"word": "Hola", "start": 0, "end": 1}]
    monkeypatch.setattr(assets, "transcribe_words", lambda *_args, **_kwargs: words)
    monkeypatch.setattr(assets, "_words_to_plain_text", lambda _words: "Hola")
    monkeypatch.setattr(assets, "create_ass", lambda *args, **kwargs: calls.append(("whisper", args, kwargs)))
    settings = {"subtitle_mode": "Automáticos (Whisper)"}
    assets._prepare_subtitles(tmp_path, source, settings, PROFILE, lambda _msg: None)
    assert settings["_delivery_transcript_text"] == "Hola"
    assert {item[0] for item in calls} == {"srt", "whisper"}


def test_build_segment_command_uses_filter_complex_for_blurred_framing(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setattr(segments, "_video_segment_filter", lambda *_args, **_kwargs: "[vout]scale=360:640")
    monkeypatch.setattr(segments, "build_clip_effect_filter", lambda *_args, **_kwargs: "eq=contrast=1")
    command = segments._build_segment_command("ffmpeg", tmp_path / "clip.mp4", tmp_path / "piece.mp4", 1, 2, "Fondo desenfocado", {}, PROFILE, 22)
    assert "-filter_complex" in command
    assert "-filter_complex_threads" in command
    assert "[vfx]" in command[command.index("-filter_complex") + 1]
    assert command[command.index("-threads:v") + 1] == str(PROFILE.effective_encoder_threads)
    safe = segments._build_compatibility_command("ffmpeg", tmp_path / "clip.mp4", tmp_path / "piece.mp4", 1, 2, "Rellenar", {}, PROFILE, 22)
    assert "-vf" in safe
    assert "-filter_threads" in safe
    assert safe[safe.index("-threads:v") + 1] == str(PROFILE.effective_encoder_threads)


def test_render_clip_segments_falls_back_to_compatibility_command(monkeypatch, tmp_path: Path) -> None:
    clip = tmp_path / "clip.mp4"
    montage = MontagePreparation(
        montage_plan=[{"path": clip, "start": 0.5, "take": 1.5}], transition_plan=[], clip_effects=[],
    )
    source = make_source(tmp_path)
    calls = []
    def run_segment(command, *_args, **_kwargs):
        calls.append(command)
        if len(calls) == 1:
            raise RuntimeError("unsupported filter")
    monkeypatch.setattr(segments, "run", run_segment)
    result = segments.render_clip_segments(tmp_path, "ffmpeg", source, montage, {}, PROFILE, lambda *_args: None, lambda _msg: None)
    assert len(calls) == 2
    assert "-vf" in calls[1]
    assert result.durations == [1.5]
    assert result.pieces[0].name == "clip_0000.mp4"


def test_join_rendered_segments_falls_back_to_clean_concat(monkeypatch, tmp_path: Path) -> None:
    pieces = [tmp_path / "one.mp4", tmp_path / "two.mp4"]
    segments_result = RenderedSegments(pieces, [2.0, 2.0], 4.0)
    montage = MontagePreparation([{"path": pieces[0]}], [{"duration": 0.3, "type": "fade"}], [])
    calls = []
    monkeypatch.setattr(joining, "should_use_xfade", lambda *_args: True)
    monkeypatch.setattr(joining, "build_transition_graph", lambda *_args: ("[graph]", 3.7))
    def run(command, *_args, **_kwargs):
        calls.append(command)
        if len(calls) == 1:
            raise RuntimeError("xfade unsupported")
    monkeypatch.setattr(joining, "run", run)
    logs = []
    result = joining.join_rendered_segments(tmp_path, "ffmpeg", segments_result, montage, 4, PROFILE, lambda *_args: None, logs.append)
    assert len(calls) == 2
    assert (tmp_path / "concat.txt").is_file()
    assert "cortes limpios" in " ".join(logs)
    assert not result.xfade_succeeded
    assert result.main_padding == 0


def test_join_rendered_segments_uses_xfade_when_supported(monkeypatch, tmp_path: Path) -> None:
    items = RenderedSegments([tmp_path / "one.mp4", tmp_path / "two.mp4"], [3.0, 3.0], 6.0)
    montage = MontagePreparation([], [{"duration": 0.5, "type": "crossfade"}], [])
    commands = []
    monkeypatch.setattr(joining, "should_use_xfade", lambda *_args: True)
    monkeypatch.setattr(joining, "build_transition_graph", lambda *_args: ("graph", 5.5))
    monkeypatch.setattr(joining, "run", lambda command, *_args, **_kwargs: commands.append(command))
    result = joining.join_rendered_segments(tmp_path, "ffmpeg", items, montage, 5.5, PROFILE, lambda *_args: None, lambda _msg: None)
    assert result.xfade_succeeded
    assert commands[0][commands[0].index("-filter_complex") + 1] == "graph"
    assert "-filter_complex_threads" in commands[0]
    assert commands[0][commands[0].index("-threads:v") + 1] == str(PROFILE.effective_encoder_threads)


def test_join_concatenation_escapes_spaces_in_media_paths(tmp_path: Path, monkeypatch) -> None:
    piece = tmp_path / "clip one.mp4"
    result = RenderedSegments([piece], [2.0], 2.0)
    commands = []
    monkeypatch.setattr(joining, "run", lambda command, *_args, **_kwargs: commands.append(command))
    joining._concatenate_with_clean_cuts(tmp_path, "ffmpeg", tmp_path / "joined.mp4", result, 2.0, lambda *_args: None, lambda _msg: None)
    assert "clip one.mp4" in (tmp_path / "concat.txt").read_text(encoding="utf-8")
    assert commands


def test_normalize_closing_video_requires_source() -> None:
    source = SourceAnalysis(Path("a.wav"), None, None, 1, 0, False, 1, None, [], [])
    with pytest.raises(ValueError, match="No hay video de cierre"):
        final._normalize_closing_video(Path("/tmp"), "ffmpeg", source, {}, PROFILE, lambda *_args: None, lambda _msg: None)


def test_normalize_closing_video_bounds_filter_and_encoder_threads(monkeypatch, tmp_path: Path) -> None:
    source = make_source(tmp_path, closing=tmp_path / "closing.mp4")
    commands = []
    monkeypatch.setattr(final, "_video_segment_filter", lambda *_args, **_kwargs: "scale=360:640")
    monkeypatch.setattr(final, "run", lambda command, *_args, **_kwargs: commands.append(command))

    result = final._normalize_closing_video(
        tmp_path, "ffmpeg", source, {}, PROFILE, lambda *_args: None, lambda _msg: None,
    )

    command = commands[0]
    assert result == tmp_path / "closing_normalized.mp4"
    assert "-filter_threads" in command
    assert command[command.index("-threads:v") + 1] == str(PROFILE.effective_encoder_threads)


def test_render_final_composition_builds_command_with_music_and_overlay(monkeypatch, tmp_path: Path) -> None:
    source = make_source(tmp_path, music=tmp_path / "music.wav")
    assets_result = RenderAssets(tmp_path / "subtitles.ass", tmp_path / "watermark.png")
    join_result = JoinResult(tmp_path / "joined.mp4", True, 2.0, 0.0)
    monkeypatch.setattr(final, "build_video_filter_parts", lambda *_args: (["video-filter"], True))
    monkeypatch.setattr(final, "build_audio_filter_parts", lambda *_args: ["audio-filter"])
    monkeypatch.setattr(final, "run", lambda command, *_args, **_kwargs: command)
    commands = []
    monkeypatch.setattr(final, "run", lambda command, *_args, **_kwargs: commands.append(command))
    final.render_final_composition(
        tmp_path, "ffmpeg", join_result.joined_path, source, {}, PROFILE, assets_result, join_result,
        tmp_path / "output.mp4", lambda *_args: None, lambda _msg: None,
    )
    command = commands[0]
    assert str(source.music) in command
    assert str(assets_result.watermark_path) in command
    assert "-filter_complex" in command
    assert "-filter_complex_threads" in command
    assert command[command.index("-threads:v") + 1] == str(PROFILE.effective_encoder_threads)
    assert str(tmp_path / "output.mp4") in command


def test_measure_exported_audio_logs_metrics_and_tolerates_failures(monkeypatch, tmp_path: Path) -> None:
    logs, progress = [], []
    monkeypatch.setattr(verification, "measure_audio_loudness", lambda *_args: {"integrated_lufs": -10.0, "true_peak_dbfs": -0.2})
    result = verification._measure_exported_audio(tmp_path / "out.mp4", lambda *args: progress.append(args), logs.append)
    assert result["integrated_lufs"] == -10.0
    assert any("se aleja del objetivo" in line for line in logs)
    assert any("cerca de 0 dBFS" in line for line in logs)
    monkeypatch.setattr(verification, "measure_audio_loudness", lambda *_args: (_ for _ in ()).throw(RuntimeError("measurement error")))
    logs.clear()
    result = verification._measure_exported_audio(tmp_path / "out.mp4", lambda *_args: None, logs.append)
    assert "integrated_lufs" in result
    assert any("no se pudo medir" in line for line in logs)


def test_verify_rendered_output_rejects_missing_streams(monkeypatch, tmp_path: Path) -> None:
    source = make_source(tmp_path)
    monkeypatch.setattr(verification, "probe_media", lambda *_args: (2.0, {"video"}))
    with pytest.raises(RuntimeError, match="no contiene las pistas"):
        verification.verify_rendered_output(tmp_path / "out.mp4", source, PROFILE, {}, lambda *_args: None, lambda _msg: None)


def test_verify_rendered_output_rejects_duration_and_resolution(monkeypatch, tmp_path: Path) -> None:
    source = make_source(tmp_path)
    monkeypatch.setattr(verification, "probe_media", lambda *_args: (9.0, {"video", "audio"}))
    with pytest.raises(RuntimeError, match="duración final"):
        verification.verify_rendered_output(tmp_path / "out.mp4", source, PROFILE, {}, lambda *_args: None, lambda _msg: None)
    monkeypatch.setattr(verification, "probe_media", lambda *_args: (source.total_duration, {"video", "audio"}))
    monkeypatch.setattr(verification, "probe_video_profile", lambda *_args: {"width": 720, "height": 1280})
    with pytest.raises(RuntimeError, match="resolución final"):
        verification.verify_rendered_output(tmp_path / "out.mp4", source, PROFILE, {}, lambda *_args: None, lambda _msg: None)


def test_verify_rendered_output_rejects_wrong_frame_rate(monkeypatch, tmp_path: Path) -> None:
    source = make_source(tmp_path)
    output = tmp_path / "out.mp4"
    output.write_bytes(b"video")
    monkeypatch.setattr(verification, "probe_media", lambda *_args: (source.total_duration, {"video", "audio"}))
    monkeypatch.setattr(verification, "probe_video_profile", lambda *_args: {
        "width": PROFILE.width, "height": PROFILE.height, "fps": 30.0,
    })
    with pytest.raises(RuntimeError, match="frecuencia final"):
        verification.verify_rendered_output(
            output, source, PROFILE, {}, lambda *_args: None, lambda _msg: None,
        )


def test_verify_rendered_output_accepts_fractional_ntsc_frame_rate(monkeypatch, tmp_path: Path) -> None:
    source = make_source(tmp_path)
    output = tmp_path / "out.mp4"
    output.write_bytes(b"video")
    monkeypatch.setattr(verification, "probe_media", lambda *_args: (source.total_duration, {"video", "audio"}))
    monkeypatch.setattr(verification, "probe_video_profile", lambda *_args: {
        "width": PROFILE.width, "height": PROFILE.height, "fps": 23.976,
    })
    monkeypatch.setattr(verification, "_measure_exported_audio", lambda *_args: {
        "integrated_lufs": -16.0, "true_peak_dbfs": -1.0,
    })
    verification.verify_rendered_output(
        output, source, PROFILE, {}, lambda *_args: None, lambda _msg: None,
    )


def test_verify_rendered_output_success_records_metrics(monkeypatch, tmp_path: Path) -> None:
    source = make_source(tmp_path)
    output = tmp_path / "out.mp4"; output.write_bytes(b"video")
    monkeypatch.setattr(verification, "probe_media", lambda *_args: (source.total_duration, {"video", "audio"}))
    monkeypatch.setattr(verification, "probe_video_profile", lambda *_args: {"width": PROFILE.width, "height": PROFILE.height})
    monkeypatch.setattr(verification, "_measure_exported_audio", lambda *_args: {"integrated_lufs": -16, "true_peak_dbfs": -1})
    settings, logs, progress = {}, [], []
    verification.verify_rendered_output(output, source, PROFILE, settings, lambda *args: progress.append(args), logs.append)
    assert settings["_riluma_audio_metrics"]["integrated_lufs"] == -16
    assert any("Informe de exportación verificado" in line for line in logs)
    assert progress


def test_segment_commands_apply_cinematic_color_grade_in_both_paths(tmp_path: Path) -> None:
    grade = {
        "matched": True, "brightness": 0.02, "contrast": 1.04, "saturation": 1.03,
    }
    effect = {"color_grade": grade}
    normal = segments._build_segment_command(
        "ffmpeg", tmp_path / "clip.mp4", tmp_path / "normal.mp4", 0, 2,
        "Rellenar", effect, PROFILE, 22,
    )
    normal_filter = normal[normal.index("-vf") + 1]
    assert "eq=brightness=0.02000:contrast=1.04000:saturation=1.03000" in normal_filter

    safe = segments._build_compatibility_command(
        "ffmpeg", tmp_path / "clip.mp4", tmp_path / "safe.mp4", 0, 2,
        "Fondo desenfocado", effect, PROFILE, 22,
    )
    safe_graph = safe[safe.index("-filter_complex") + 1]
    assert "[vout]eq=brightness=0.02000:contrast=1.04000:saturation=1.03000:eval=frame[vgraded]" in safe_graph
    assert "-map" in safe and "[vgraded]" in safe
