from __future__ import annotations

from pathlib import Path

import pytest

from render_pipeline_composition import (
    build_audio_filter_parts,
    build_video_filter_parts,
    calculate_join_timing,
    should_use_xfade,
)
from render_pipeline_models import ExportProfile, ProgressReporter, SourceAnalysis


def test_export_profile_applies_intermediate_crf_and_encoder_budget(monkeypatch) -> None:
    from render_pipeline_models import resolve_video_encoder_threads

    monkeypatch.setenv("RILUMA_FFMPEG_THREADS", "3")
    profile = ExportProfile.from_settings({"width": 720, "height": 1280, "fps": 30, "crf": 20})

    assert profile.width == 720
    assert profile.height == 1280
    assert profile.fps == 30
    assert profile.crf == 20
    assert profile.intermediate_crf == 19
    assert profile.encoder_threads == 3
    assert profile.effective_encoder_threads == 3
    assert resolve_video_encoder_threads(cpu_count=16, configured_value="3") == 3


def test_video_encoder_budget_scales_conservatively_with_available_cpus() -> None:
    from render_pipeline_models import resolve_video_encoder_threads

    assert resolve_video_encoder_threads(cpu_count=1, configured_value="") == 1
    assert resolve_video_encoder_threads(cpu_count=2, configured_value="") == 1
    assert resolve_video_encoder_threads(cpu_count=4, configured_value="") == 2
    assert resolve_video_encoder_threads(cpu_count=8, configured_value="") == 4
    assert resolve_video_encoder_threads(cpu_count=64, configured_value="") == 8


def test_video_encoder_budget_falls_back_when_cpu_affinity_is_unsupported(monkeypatch) -> None:
    import os
    from render_pipeline_models import resolve_video_encoder_threads

    def unsupported_affinity(_process_id):
        raise NotImplementedError

    monkeypatch.delenv("RILUMA_FFMPEG_THREADS", raising=False)
    monkeypatch.setattr(os, "sched_getaffinity", unsupported_affinity, raising=False)
    monkeypatch.setattr(os, "cpu_count", lambda: 6)

    assert resolve_video_encoder_threads() == 3


def test_video_encoder_budget_rejects_invalid_override() -> None:
    from render_pipeline_models import resolve_video_encoder_threads

    for invalid in ("many", "0", "33", "-2"):
        with pytest.raises(RuntimeError, match="RILUMA_FFMPEG_THREADS"):
            resolve_video_encoder_threads(cpu_count=8, configured_value=invalid)


@pytest.mark.parametrize(
    ("settings", "message"),
    [
        ({"crf": 15}, "CRF"),
        ({"width": 319, "height": 640}, "resolución"),
        ({"width": 640, "height": 641}, "resolución"),
        ({"fps": 29}, "FPS"),
    ],
)
def test_export_profile_rejects_invalid_settings(settings, message) -> None:
    with pytest.raises(RuntimeError, match=message):
        ExportProfile.from_settings(settings)


def test_progress_reporter_is_monotonic_and_clamped() -> None:
    calls = []
    reporter = ProgressReporter(lambda value, label: calls.append((value, label)))

    reporter(30, "first")
    reporter(12, "second")
    reporter(150, "third")

    assert calls == [(30, "first"), (30, "second"), (99, "third")]


def test_progress_reporter_ignores_observer_errors() -> None:
    reporter = ProgressReporter(lambda _value, _label: (_ for _ in ()).throw(RuntimeError("observer")))

    reporter(10, "progress")


def test_xfade_requires_each_transition_to_fit_both_segments() -> None:
    assert should_use_xfade([3.0, 3.0, 3.0], [{"duration": 0.5}, {"duration": 0.8}])
    assert not should_use_xfade([0.4, 3.0], [{"duration": 0.5}])
    assert not should_use_xfade([3.0, 3.0], [])


def test_join_timing_uses_applied_transition_duration_only() -> None:
    joined, padding = calculate_join_timing(8.0, 1.5, 7.0, 30, True)
    assert joined == pytest.approx(6.5)
    assert padding == pytest.approx(0.5)

    joined, padding = calculate_join_timing(6.0, 1.0, 7.0, 30, False)
    assert joined == pytest.approx(6.0)
    assert padding == pytest.approx(1.0)


def test_join_timing_ignores_sub_frame_padding() -> None:
    joined, padding = calculate_join_timing(6.99, 0.0, 7.0, 24, False)
    assert joined == pytest.approx(6.99)
    assert padding == 0.0


def test_video_filter_applies_overlays_before_the_closing_video() -> None:
    profile = ExportProfile(720, 1280, 30, 20, 19)
    filters, has_video_filter = build_video_filter_parts(
        {"watermark_position": "Abajo derecha"}, profile,
        Path("subtitles.ass"), Path("watermark.png"), 4, 3, 0.5, 10.0,
    )

    graph = ";".join(filters)
    assert has_video_filter
    assert "subtitles=filename=" in graph
    assert "overlay=" in graph
    assert "[3:v]" in graph and "[closingv]" in graph
    assert graph.index("overlay=") < graph.index("[closingv]")


def test_audio_filter_builds_ducking_and_closing_audio_mix() -> None:
    source = SourceAnalysis(
        audio=Path("narration.wav"),
        music=Path("music.wav"),
        closing_video=Path("outro.mp4"),
        duration=8.0,
        closing_duration=2.0,
        closing_has_audio=True,
        total_duration=10.0,
        narration_words=None,
        music_beats=[],
        valid_clips=[],
    )

    filters = build_audio_filter_parts({"music_ducking": True, "music_volume": 0.2}, source, 2, 4)
    graph = ";".join(filters)

    assert "sidechaincompress=" in graph
    assert "highpass=f=72" in graph
    assert "afftdn=nr=4" in graph
    assert "deesser=i=0.16" in graph
    assert "equalizer=f=2850" in graph
    assert "acompressor=threshold=0.18" in graph
    assert "release=440" in graph
    assert "loudnorm=I=-14.5" in graph
    assert "adelay=8000" in graph
    assert "amix=inputs=3" in graph
    assert "atrim=duration=10.000" in graph


def test_audio_filter_adapts_ducking_to_narration_cadence() -> None:
    from audio_direction import recommend_music_ducking

    source = SourceAnalysis(
        audio=Path("narration.wav"), music=Path("music.wav"), closing_video=None,
        duration=4.0, closing_duration=0.0, closing_has_audio=False,
        total_duration=4.0,
        narration_words=[
            {"word": f"palabra{index}", "start": index * 0.25, "end": index * 0.25 + 0.22}
            for index in range(12)
        ],
        music_beats=[], valid_clips=[],
    )
    profile = recommend_music_ducking(source.narration_words)
    graph = ";".join(build_audio_filter_parts({"music_ducking": True}, source, 2, None))
    expected = (
        f"sidechaincompress=threshold={profile.threshold:.4f}:ratio={profile.ratio:.2f}:"
        f"attack={profile.attack_ms}:release={profile.release_ms}:"
    )
    assert expected in graph
    assert profile.basis == "whisper_timestamps"


def test_audio_filter_without_music_uses_limiter_on_narration() -> None:
    source = SourceAnalysis(
        audio=Path("narration.wav"),
        music=None,
        closing_video=None,
        duration=5.0,
        closing_duration=0.0,
        closing_has_audio=False,
        total_duration=5.0,
        narration_words=None,
        music_beats=[],
        valid_clips=[],
    )

    graph = ";".join(build_audio_filter_parts({}, source, None, None))
    assert "[narr]alimiter" in graph
    assert "amix=" not in graph


def test_video_segment_filter_animates_focus_smoothly_when_tracking_subject() -> None:
    from render_helpers import _video_segment_filter

    filter_value = _video_segment_filter(
        "Rellenar y recortar", width=1080, height=1920, fps=30,
        focus_x=0.2, focus_y=0.4, focus_x_end=0.8, focus_y_end=0.6,
        duration=4.0,
    )

    assert "crop=1080:1920" in filter_value
    assert "t/4.0000" in filter_value
    assert "(in_w-out_w)*" in filter_value
    assert "(in_h-out_h)*" in filter_value


def test_video_segment_filter_tracking_expression_renders_with_ffmpeg(tmp_path: Path) -> None:
    import shutil
    import subprocess

    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        pytest.skip("FFmpeg no está instalado en este entorno.")
    from render_helpers import _video_segment_filter

    output = tmp_path / "tracking-filter.mp4"
    filter_value = _video_segment_filter(
        "Rellenar y recortar", width=360, height=640, fps=30,
        focus_x=0.15, focus_y=0.4, focus_x_end=0.85, focus_y_end=0.6,
        duration=1.0,
    )
    result = subprocess.run([
        ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
        "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=30:duration=0.8",
        "-vf", filter_value, "-c:v", "libx264", "-pix_fmt", "yuv420p",
        "-t", "0.8", str(output),
    ], capture_output=True, text=True, timeout=30)

    assert result.returncode == 0, result.stderr
    assert output.is_file() and output.stat().st_size > 0


def test_video_segment_filter_uses_piecewise_keyframed_subject_path() -> None:
    from render_helpers import _video_segment_filter

    filter_value = _video_segment_filter(
        "Rellenar y recortar", width=360, height=640, fps=30, duration=3.0,
        focus_x=0.2, focus_x_end=0.8,
        focus_keyframes=[
            {"time": 0.0, "x": 0.15, "y": 0.4},
            {"time": 1.0, "x": 0.45, "y": 0.5},
            {"time": 2.0, "x": 0.85, "y": 0.55},
        ],
    )
    assert "lt(t,1.00000)" in filter_value
    assert "lt(t,2.00000)" in filter_value
    assert "crop=360:640" in filter_value


def test_video_segment_filter_keyframes_render_with_ffmpeg(tmp_path: Path) -> None:
    import shutil
    import subprocess

    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        pytest.skip("FFmpeg no está instalado en este entorno.")
    from render_helpers import _video_segment_filter

    output = tmp_path / "tracking-keyframes.mp4"
    filter_value = _video_segment_filter(
        "Rellenar y recortar", width=360, height=640, fps=30, duration=1.0,
        focus_keyframes=[
            {"time": 0.0, "x": 0.1, "y": 0.5},
            {"time": 0.35, "x": 0.5, "y": 0.4},
            {"time": 0.7, "x": 0.9, "y": 0.6},
        ],
    )
    result = subprocess.run([
        ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
        "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=30:duration=0.9",
        "-vf", filter_value, "-c:v", "libx264", "-pix_fmt", "yuv420p",
        "-t", "0.9", str(output),
    ], capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr
    assert output.is_file() and output.stat().st_size > 0


def test_audio_director_filter_graph_renders_with_ffmpeg(tmp_path: Path) -> None:
    import shutil
    import subprocess

    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        pytest.skip("FFmpeg no está instalado en este entorno.")
    source = SourceAnalysis(
        audio=Path("voice.wav"), music=Path("music.wav"), closing_video=None,
        duration=1.2, closing_duration=0.0, closing_has_audio=False,
        total_duration=1.2, narration_words=None, music_beats=[], valid_clips=[],
    )
    graph = ";".join(build_audio_filter_parts(
        {"music_ducking": True, "music_volume": 0.12}, source, 2, None
    ))
    output = tmp_path / "audio-director.wav"
    command = [
        ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
        "-f", "lavfi", "-i", "color=c=black:s=64x64:r=25:d=1.2",
        "-f", "lavfi", "-i", "sine=frequency=220:sample_rate=48000:duration=1.2",
        "-f", "lavfi", "-i", "sine=frequency=660:sample_rate=48000:duration=1.2",
        "-filter_complex", graph, "-map", "[aout]", "-t", "1.2", str(output),
    ]
    result = subprocess.run(command, capture_output=True, text=True, timeout=45)
    assert result.returncode == 0, result.stderr
    assert output.is_file() and output.stat().st_size > 1000


def test_audio_filter_compatibility_mode_omits_optional_voice_filters() -> None:
    source = SourceAnalysis(
        audio=Path("voice.wav"), music=None, closing_video=None,
        duration=2.0, closing_duration=0.0, closing_has_audio=False,
        total_duration=2.0, narration_words=None, music_beats=[], valid_clips=[],
    )
    graph = ";".join(build_audio_filter_parts({"_audio_compatibility": True}, source, None, None))
    assert "afftdn=" not in graph
    assert "deesser=" not in graph
    assert "acompressor=" in graph
    assert "highpass=f=72" in graph


def test_audio_filter_graph_renders_with_voice_clarity_and_music_ducking(tmp_path: Path) -> None:
    import shutil
    import subprocess

    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        pytest.skip("FFmpeg no está instalado en este entorno.")
    source = SourceAnalysis(
        audio=Path("voice.wav"), music=Path("music.wav"), closing_video=None,
        duration=1.4, closing_duration=0.0, closing_has_audio=False,
        total_duration=1.4, narration_words=None, music_beats=[], valid_clips=[],
    )
    graph = ";".join(build_audio_filter_parts(
        {"music_ducking": True, "music_volume": 0.10}, source, 2, None
    ))
    output = tmp_path / "audio-director-clarity.wav"
    command = [
        ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
        "-f", "lavfi", "-i", "sine=frequency=220:sample_rate=48000:duration=1.4",
        "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo:d=1.4",
        "-f", "lavfi", "-i", "sine=frequency=660:sample_rate=48000:duration=1.4",
        "-filter_complex", graph, "-map", "[aout]", "-t", "1.4", str(output),
    ]
    result = subprocess.run(command, capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stderr
    assert output.is_file() and output.stat().st_size > 1000


def test_audio_filter_compatibility_probe_disables_only_missing_optional_filters(monkeypatch) -> None:
    from types import SimpleNamespace
    import render_pipeline_final as final

    monkeypatch.setattr(
        final.subprocess, "run",
        lambda *_args, **_kwargs: SimpleNamespace(
            returncode=0,
            stdout=" T.. acompressor Audio compressor\n TSC sidechaincompress Sidechain compressor\n",
        ),
    )
    logs = []
    settings = {"music_ducking": True}
    result = final._audio_filter_compatibility_settings("ffmpeg", settings, logs.append)
    assert result["_audio_compatibility"] is True
    assert settings == {"music_ducking": True}
    assert any("afftdn" in message and "deesser" in message for message in logs)


def test_audio_filter_compatibility_probe_keeps_advanced_filters_when_available(monkeypatch) -> None:
    from types import SimpleNamespace
    import render_pipeline_final as final

    monkeypatch.setattr(
        final.subprocess, "run",
        lambda *_args, **_kwargs: SimpleNamespace(
            returncode=0,
            stdout=(
                " TSC afftdn Denoise audio samples\n"
                " T.. deesser Apply de-essing\n"
                " TSC sidechaincompress Sidechain compressor\n"
            ),
        ),
    )
    settings = {"music_ducking": True}
    assert final._audio_filter_compatibility_settings("ffmpeg", settings, lambda _message: None) is settings


def test_adaptive_audio_ducking_filter_graph_renders_with_ffmpeg(tmp_path: Path) -> None:
    import shutil
    import subprocess

    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        pytest.skip("FFmpeg no está instalado en este entorno.")
    words = [
        {"word": f"palabra{index}", "start": index * 0.24, "end": index * 0.24 + 0.20}
        for index in range(6)
    ]
    source = SourceAnalysis(
        audio=Path("voice.wav"), music=Path("music.wav"), closing_video=None,
        duration=1.4, closing_duration=0.0, closing_has_audio=False,
        total_duration=1.4, narration_words=words, music_beats=[], valid_clips=[],
    )
    graph = ";".join(build_audio_filter_parts(
        {"music_ducking": True, "music_volume": 0.12}, source, 2, None
    ))
    output = tmp_path / "adaptive-audio-director.wav"
    result = subprocess.run([
        ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
        "-f", "lavfi", "-i", "sine=frequency=220:sample_rate=48000:duration=1.4",
        "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo:d=1.4",
        "-f", "lavfi", "-i", "sine=frequency=660:sample_rate=48000:duration=1.4",
        "-filter_complex", graph, "-map", "[aout]", "-t", "1.4", str(output),
    ], capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stderr
    assert output.is_file() and output.stat().st_size > 1000
