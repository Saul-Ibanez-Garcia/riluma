from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest

from riluma_backend.application.timeline_editor import TimelineEditor
from riluma_backend.application.timeline_renderer import (
    TimelineRenderError,
    _atempo_filters,
    build_timeline_render_command,
)
from riluma_backend.domain.timeline_models import (
    TimelineAsset,
    TimelineClip,
    TimelineDocument,
    TimelineTrack,
    AudioKeyframe, EffectKeyframe, SpeedKeyframe, TimelineTransition, TimelineEffect,
)


def make_document(tmp_path: Path) -> TimelineDocument:
    video_a = tmp_path / "video-a.mp4"
    video_b = tmp_path / "video-b.mp4"
    image = tmp_path / "title.png"
    music = tmp_path / "music.wav"
    narration = tmp_path / "narration.wav"
    for source in (video_a, video_b, image, music, narration):
        source.write_bytes(b"media")

    assets = (
        TimelineAsset("video-a", str(video_a), "video", 8.0),
        TimelineAsset("video-b", str(video_b), "video", 6.0),
        TimelineAsset("image", str(image), "image", 5.0),
        TimelineAsset("music", str(music), "audio", 10.0),
        TimelineAsset("narration", str(narration), "audio", 5.0),
    )
    video_track = TimelineTrack(
        "video-1", "Vídeo 1", "video", 0,
        clips=(
            TimelineClip("clip-a", "video-a", "video-1", 0.0, 1.0, 5.0),
            TimelineClip("clip-b", "video-b", "video-1", 4.0, 0.0, 4.0, playback_rate=2.0),
        ),
    )
    overlay_track = TimelineTrack(
        "overlay-1", "Superposición 1", "overlay", 1,
        clips=(TimelineClip("title", "image", "overlay-1", 2.0, 0.0, 3.0),),
    )
    audio_track = TimelineTrack(
        "audio-1", "Audio 1", "audio", 2,
        clips=(
            TimelineClip("music-clip", "music", "audio-1", 0.0, 0.0, 8.0),
            TimelineClip("voice-clip", "narration", "audio-1", 1.0, 0.0, 4.0),
        ),
    )
    return TimelineDocument(
        "Test", width=1280, height=720, frame_rate=25.0,
        assets=assets, tracks=(video_track, overlay_track, audio_track),
    )


def audio_probe(_path: str) -> tuple[float, set[str]]:
    return 10.0, {"video", "audio"}


def test_builds_multipista_video_audio_and_overlays(tmp_path: Path):
    document = make_document(tmp_path)

    command = build_timeline_render_command(
        document, tmp_path / "output.mp4",
        ffmpeg_path="ffmpeg", audio_probe=audio_probe,
    )
    command_text = " ".join(command)
    graph = command[command.index("-filter_complex") + 1]

    assert command[0] == "ffmpeg"
    assert "-map" in command
    assert "[0:v:0]" in graph
    assert "[1:v:0]" in graph
    assert "[2:v:0]" in graph
    assert graph.index("[2:v:0]") < graph.index("[0:v:0]") < graph.index("[1:v:0]")
    assert "[0:a:0]" in graph
    assert "[3:a:0]" in graph
    assert "[4:a:0]" in graph
    assert "overlay=" in graph
    assert "amix=inputs=4" in graph
    assert "setpts=(PTS-STARTPTS)/2+4/TB" in graph
    assert "-c:v libx264" in command_text
    assert "-c:a aac" in command_text
    assert str(tmp_path / "output.mp4") in command_text


def test_builds_silent_video_without_audio_mapping(tmp_path: Path):
    source = tmp_path / "picture.png"
    source.write_bytes(b"image")
    asset = TimelineAsset("picture", str(source), "image", 3.0)
    track = TimelineTrack(
        "video-1", "Vídeo 1", "video", 0,
        clips=(TimelineClip("picture-clip", "picture", "video-1", 0.0, 0.0, 3.0),),
    )
    document = TimelineDocument.empty("Silent")
    document = TimelineDocument(
        "Silent", assets=(asset,), tracks=(track,), width=1280, height=720,
    )

    command = build_timeline_render_command(
        document, tmp_path / "silent.mp4", ffmpeg_path="ffmpeg",
    )

    assert "-an" in command
    assert "[aout]" not in command[command.index("-filter_complex") + 1]


def test_video_without_embedded_audio_is_not_mapped(tmp_path: Path):
    document = make_document(tmp_path)
    command = build_timeline_render_command(
        document, tmp_path / "output.mp4",
        ffmpeg_path="ffmpeg",
        audio_probe=lambda _path: (8.0, {"video"}),
    )
    graph = command[command.index("-filter_complex") + 1]

    assert "[0:a:0]" not in graph
    assert "[1:a:0]" not in graph
    assert "[aout]" in graph  # Explicit audio tracks remain active.


def test_muted_video_and_audio_tracks_suppress_embedded_audio(tmp_path: Path):
    source = tmp_path / "video.mp4"
    source.write_bytes(b"video")
    asset = TimelineAsset("video", str(source), "video", 4.0)
    video_track = TimelineTrack(
        "video-1", "Vídeo 1", "video", 0, muted=True,
        clips=(TimelineClip("video-clip", "video", "video-1", 0, 0, 4),),
    )
    muted_track = TimelineTrack(
        "audio-1", "Audio 1", "audio", 1, muted=True,
        clips=(TimelineClip("muted-audio", "video", "audio-1", 0, 0, 4),),
    )
    document = TimelineDocument("Muted", assets=(asset,), tracks=(video_track, muted_track))

    command = build_timeline_render_command(
        document, tmp_path / "muted.mp4", ffmpeg_path="ffmpeg",
        audio_probe=lambda _path: (4.0, {"video", "audio"}),
    )
    graph = command[command.index("-filter_complex") + 1]

    assert "[0:a:0]" not in graph
    assert "-an" in command  # The video remains visible, but its embedded audio is muted.


def test_renders_text_clips_on_overlay_and_subtitle_tracks(tmp_path: Path):
    with pytest.raises(TimelineRenderError, match="vacía"):
        build_timeline_render_command(
            TimelineDocument.empty("Empty"), tmp_path / "empty.mp4", ffmpeg_path="ffmpeg",
        )

    video_source = tmp_path / "video.png"
    video_source.write_bytes(b"media")
    video_asset = TimelineAsset("image", str(video_source), "image", 4.0)
    title_asset = TimelineAsset(
        "title", "", "text", 3.0,
        text_content="Riluma: edición,\ntexto y vídeo",
        font_size=72, font_color="#FFFFFF", outline_color="#000000",
        outline_width=3.0, alignment="center",
    )
    subtitle_asset = TimelineAsset(
        "subtitle", "", "text", 4.0,
        text_content="Subtítulo de prueba",
        font_size=42, background_color="#000000",
    )
    video = TimelineTrack(
        "video-1", "Vídeo 1", "video", 0,
        clips=(TimelineClip("visual", "image", "video-1", 0, 0, 4),),
    )
    title = TimelineTrack(
        "overlay-1", "Títulos", "overlay", 1,
        clips=(TimelineClip("title-clip", "title", "overlay-1", 0.5, 0, 3),),
    )
    subtitle = TimelineTrack(
        "subtitle-1", "Subtítulos", "subtitle", 2,
        clips=(TimelineClip("subtitle-clip", "subtitle", "subtitle-1", 1, 0, 2),),
    )
    document = TimelineDocument(
        "Text", assets=(video_asset, title_asset, subtitle_asset),
        tracks=(video, title, subtitle), width=1280, height=720,
    )

    command = build_timeline_render_command(
        document, tmp_path / "text.mp4", ffmpeg_path="ffmpeg",
    )
    graph = command[command.index("-filter_complex") + 1]

    assert "drawtext=" in graph
    assert "Riluma\\: edición\\," in graph
    assert "Subtítulo de prueba" in graph
    assert "fontcolor=0xFFFFFF" in graph
    assert "box=1" in graph
    assert "gte(t,0.5)*lt(t,3.5)" in graph
    assert graph.index("drawtext=text='Subtítulo") < graph.index("drawtext=text='Riluma")


def test_rejects_output_path_that_would_overwrite_a_source(tmp_path: Path):
    document = make_document(tmp_path)

    with pytest.raises(TimelineRenderError, match="sobrescribir"):
        build_timeline_render_command(
            document, tmp_path / "video-a.mp4",
            ffmpeg_path="ffmpeg", audio_probe=audio_probe,
        )


def test_rejects_non_mp4_output_and_odd_frame_size(tmp_path: Path):
    document = make_document(tmp_path)
    with pytest.raises(TimelineRenderError, match="MP4"):
        build_timeline_render_command(
            document, tmp_path / "output.mov",
            ffmpeg_path="ffmpeg", audio_probe=audio_probe,
        )

    odd_document = TimelineDocument(
        "Odd", width=1279, height=719,
        assets=document.assets, tracks=document.tracks,
    )
    with pytest.raises(TimelineRenderError, match="pares"):
        build_timeline_render_command(
            odd_document, tmp_path / "odd.mp4",
            ffmpeg_path="ffmpeg", audio_probe=audio_probe,
        )


def test_atempo_splits_filter_for_supported_ffmpeg_ranges():
    assert _atempo_filters(1.0) == []
    assert _atempo_filters(4.0) == ["atempo=2", "atempo=2"]
    assert _atempo_filters(0.25) == ["atempo=0.5", "atempo=0.5"]
    assert _atempo_filters(1.5) == ["atempo=1.5"]



def make_still_document(tmp_path: Path) -> TimelineDocument:
    source = tmp_path / "still.png"
    source.write_bytes(b"image")
    asset = TimelineAsset("still", str(source), "image", 2.0)
    track = TimelineTrack(
        "video-1", "Vídeo 1", "video", 0,
        clips=(TimelineClip("still-clip", "still", "video-1", 0.0, 0.0, 2.0),),
    )
    return TimelineDocument(
        "Still", width=128, height=72, frame_rate=12.0,
        assets=(asset,), tracks=(track,),
    )


class FakeTimelineRuntime:
    def __init__(self, probe, runner):
        self._probe = probe
        self._runner = runner

    def find_ffmpeg(self):
        return "ffmpeg"

    def probe_media(self, path, preferred_stream=None):
        return self._probe(path, preferred_stream)

    def run(self, command, on_log, **kwargs):
        return self._runner(command, on_log, **kwargs)


def test_render_publishes_only_a_verified_completed_mp4(tmp_path: Path):
    from riluma_backend.application.timeline_renderer import render_timeline_document

    document = make_still_document(tmp_path)
    output = tmp_path / "result.mp4"
    progress = []

    runtime = FakeTimelineRuntime(
        probe=lambda _path, _stream: (2.0, {"video"}),
        runner=lambda command, _log, **_kwargs: Path(command[-1]).write_bytes(b"complete"),
    )
    rendered = render_timeline_document(
        document, output, runtime=runtime,
        progress_callback=lambda value, message: progress.append(value),
    )

    assert rendered == output.resolve()
    assert output.read_bytes() == b"complete"
    assert progress[-1] == 100
    assert not list(tmp_path.glob(".result.*.tmp.mp4"))


def test_failed_render_preserves_existing_destination_and_removes_temporary(
    tmp_path: Path,
):
    from riluma_backend.application.timeline_renderer import render_timeline_document

    document = make_still_document(tmp_path)
    output = tmp_path / "result.mp4"
    output.write_bytes(b"previous export")

    def fail_after_partial_output(command, _log, **_kwargs):
        Path(command[-1]).write_bytes(b"partial")
        raise RuntimeError("FFmpeg error")

    runtime = FakeTimelineRuntime(
        probe=lambda _path, _stream: (2.0, {"video"}),
        runner=fail_after_partial_output,
    )
    with pytest.raises(RuntimeError, match="FFmpeg error"):
        render_timeline_document(document, output, runtime=runtime)

    assert output.read_bytes() == b"previous export"
    assert not list(tmp_path.glob(".result.*.tmp.mp4"))


def test_render_rejects_missing_audio_stream_before_publishing(tmp_path: Path):
    from riluma_backend.application.timeline_renderer import render_timeline_document

    document = make_document(tmp_path)
    output = tmp_path / "result.mp4"

    runtime = FakeTimelineRuntime(
        probe=lambda _path, preferred_stream=None: (
            document.duration,
            {"video"} if preferred_stream == "video" else {"video", "audio"},
        ),
        runner=lambda command, _log, **_kwargs: Path(command[-1]).write_bytes(b"video only"),
    )
    with pytest.raises(TimelineRenderError, match="pista de audio esperada"):
        render_timeline_document(document, output, runtime=runtime)

    assert not output.exists()
    assert not list(tmp_path.glob(".result.*.tmp.mp4"))


def test_clip_transform_is_applied_to_the_visual_render_graph(tmp_path: Path):
    from dataclasses import replace

    document = make_document(tmp_path)
    track = document.tracks[0]
    transformed_clip = replace(
        track.clips[0],
        position_x=125,
        position_y=-40,
        scale_x=1.5,
        scale_y=0.75,
        rotation_degrees=30,
        opacity=0.6,
    )
    transformed_track = replace(
        track, clips=(transformed_clip, *track.clips[1:]),
    )
    transformed_document = replace(
        document,
        tracks=(transformed_track, *document.tracks[1:]),
    )

    command = build_timeline_render_command(
        transformed_document,
        tmp_path / "transformed.mp4",
        ffmpeg_path="ffmpeg",
        audio_probe=audio_probe,
    )
    graph = command[command.index("-filter_complex") + 1]

    assert "trunc(iw*(1.5)/2)*2" in graph
    assert "trunc(ih*(0.75)/2)*2" in graph
    assert "rotate=0.523598776" in graph
    assert "colorchannelmixer=aa=0.6" in graph
    assert "overlay=x='(W-w)/2+(125)':y='(H-h)/2+(-40)'" in graph

def test_render_graph_interpolates_animated_transform_properties(tmp_path: Path):
    from riluma_backend.domain.timeline_models import TransformKeyframe

    document = make_document(tmp_path)
    track = document.tracks[0]
    animated = replace(
        track.clips[0],
        keyframes=(
            TransformKeyframe(
                0.0, position_x=0, position_y=0, scale_x=1,
                scale_y=1, rotation_degrees=0, opacity=1,
                interpolation="ease_in_out",
            ),
            TransformKeyframe(
                3.0, position_x=120, position_y=-60, scale_x=1.5,
                scale_y=0.75, rotation_degrees=45, opacity=0.4,
            ),
        ),
    )
    animated_track = replace(
        track, clips=(animated, *track.clips[1:]),
    )
    animated_document = replace(
        document, tracks=(animated_track, *document.tracks[1:]),
    )

    command = build_timeline_render_command(
        animated_document, tmp_path / "animated.mp4",
        ffmpeg_path="ffmpeg", audio_probe=audio_probe,
    )
    graph = command[command.index("-filter_complex") + 1]

    assert "eval=frame" in graph
    assert "rotate=a=" in graph
    assert "geq=lum=" in graph
    assert "a='alpha(X,Y)*(" in graph
    assert "overlay=x='" in graph
    assert "if(lt((t-" in graph
    assert "if(lt((T-" in graph
    assert "1-2*(1-(" in graph



def test_render_graph_applies_alpha_fade_to_the_incoming_crossfade_clip(tmp_path: Path):
    document = make_document(tmp_path)
    video_track = document.tracks[0]
    outgoing, incoming = video_track.clips
    incoming = replace(incoming, timeline_start=outgoing.timeline_end - 0.6)
    updated_track = replace(video_track, clips=(outgoing, incoming))
    document = replace(
        document,
        tracks=(updated_track, *document.tracks[1:]),
        transitions=(
            TimelineTransition("crossfade-1", outgoing.clip_id, incoming.clip_id, duration_seconds=0.6),
        ),
    )

    command = build_timeline_render_command(
        document, tmp_path / "crossfade.mp4",
        ffmpeg_path="ffmpeg", audio_probe=audio_probe,
    )
    graph = command[command.index("-filter_complex") + 1]

    assert "fade=t=in:st=3.4:d=0.6:alpha=1" in graph
    assert "afade=t=out:st=3.4:d=0.6:curve=tri" in graph
    assert "afade=t=in:st=0:d=0.6:curve=tri" in graph
    assert graph.index("[0:v:0]") < graph.index("[1:v:0]")

def test_audio_clip_and_track_volume_fades_and_automation_are_rendered(tmp_path: Path):
    document = make_document(tmp_path)
    audio_track = document.tracks[2]
    music, narration = audio_track.clips
    music = replace(
        music,
        volume=0.8,
        fade_in_seconds=1.0,
        fade_out_seconds=2.0,
        audio_keyframes=(
            AudioKeyframe(0.5, 0.4, "ease_in"),
            AudioKeyframe(4.0, 0.7),
        ),
    )
    audio_track = replace(
        audio_track,
        volume=0.5,
        clips=(music, narration),
    )
    document = replace(
        document,
        tracks=(*document.tracks[:2], audio_track),
    )

    command = build_timeline_render_command(
        document,
        tmp_path / "audio-controls.mp4",
        ffmpeg_path="ffmpeg",
        audio_probe=audio_probe,
    )
    graph = command[command.index("-filter_complex") + 1]

    assert "[3:a:0]" in graph
    assert "volume='if(lt(t,0.5),0.4," in graph
    assert "afade=t=in:st=0:d=1:curve=tri" in graph
    assert "afade=t=out:st=6:d=2:curve=tri" in graph
    assert "amix=inputs=4" in graph

def test_renderer_applies_noise_reduction_normalization_and_neural_voice_denoising(
    tmp_path: Path,
):
    document = make_document(tmp_path)
    model = tmp_path / "rnnoise.rnnn"
    model.write_bytes(b"local-model")
    audio_track = document.tracks[2]
    music, narration = audio_track.clips
    music = replace(
        music,
        audio_normalize=True,
        audio_target_lufs=-14.0,
        audio_noise_reduction=0.5,
        voice_denoise_model_path=str(model),
    )
    audio_track = replace(audio_track, clips=(music, narration))
    document = replace(
        document,
        tracks=(*document.tracks[:2], audio_track),
    )

    command = build_timeline_render_command(
        document, tmp_path / "processed-audio.mp4",
        ffmpeg_path="ffmpeg", audio_probe=audio_probe,
    )
    graph = command[command.index("-filter_complex") + 1]

    assert "afftdn=nr=15:nf=-30:tn=1" in graph
    assert f"arnndn=m='{str(model)}'" in graph
    assert "loudnorm=I=-14:TP=-1.5:LRA=11" in graph
    assert "alimiter=limit=0.95" in graph


def test_renderer_builds_voice_sidechain_for_music_tracks(tmp_path: Path):
    document = make_document(tmp_path)
    audio_track = document.tracks[2]
    music, narration = audio_track.clips
    music_track = TimelineTrack(
        "music-track", "Música", "audio", 2,
        (replace(music, track_id="music-track"),),
        audio_role="music",
        ducking_enabled=True,
        ducking_threshold=0.03,
        ducking_ratio=6.0,
        ducking_attack_ms=28,
        ducking_release_ms=520,
    )
    voice_track = TimelineTrack(
        "voice-track", "Narración", "audio", 3,
        (replace(narration, track_id="voice-track"),),
        audio_role="voice",
    )
    document = replace(
        document,
        tracks=(*document.tracks[:2], music_track, voice_track),
    )

    command = build_timeline_render_command(
        document, tmp_path / "ducked-mix.mp4",
        ffmpeg_path="ffmpeg", audio_probe=audio_probe,
    )
    graph = command[command.index("-filter_complex") + 1]

    assert "sidechaincompress=threshold=0.03:ratio=6:attack=28:release=520:makeup=1:mix=0.748811357" in graph
    assert "amix=inputs=2" in graph
    assert "alimiter=limit=0.95" in graph


def test_renderer_does_not_duck_music_without_a_voice_bus(tmp_path: Path):
    document = make_document(tmp_path)
    music_track = replace(
        document.tracks[2],
        audio_role="music",
        ducking_enabled=True,
    )
    document = replace(
        document,
        tracks=(*document.tracks[:2], music_track),
    )
    command = build_timeline_render_command(
        document, tmp_path / "music-only.mp4",
        ffmpeg_path="ffmpeg", audio_probe=audio_probe,
    )
    graph = command[command.index("-filter_complex") + 1]
    assert "sidechaincompress=" not in graph



def test_renderer_segments_variable_video_and_audio_speed_curves(tmp_path: Path):
    document = make_document(tmp_path)
    video_track = document.tracks[0]
    audio_track = document.tracks[2]
    video_clip = replace(
        video_track.clips[0],
        speed_keyframes=(
            SpeedKeyframe(0.0, 1.0),
            SpeedKeyframe(4.0, 2.0),
        ),
    )
    music_clip = replace(
        audio_track.clips[0],
        speed_keyframes=(
            SpeedKeyframe(0.0, 0.75),
            SpeedKeyframe(8.0, 1.5),
        ),
    )
    document = replace(
        document,
        tracks=(
            replace(video_track, clips=(video_clip, video_track.clips[1])),
            document.tracks[1],
            replace(audio_track, clips=(music_clip, audio_track.clips[1])),
        ),
    )

    command = build_timeline_render_command(
        document, tmp_path / "velocity-ramps.mp4",
        ffmpeg_path="ffmpeg", audio_probe=audio_probe,
    )
    graph = command[command.index("-filter_complex") + 1]

    assert "[0:v:0]split=12" in graph
    assert "concat=n=12:v=1:a=0" in graph
    assert "[3:a:0]asplit=12" in graph
    assert "concat=n=12:v=0:a=1" in graph
    assert "atempo=" in graph
    assert "setpts=PTS-STARTPTS+0/TB" in graph



def test_render_graph_applies_per_clip_color_grading_filters(tmp_path: Path):
    document = make_document(tmp_path)
    video_track = document.tracks[0]
    graded_clip = replace(
        video_track.clips[0],
        exposure_ev=1.5,
        contrast=1.25,
        saturation=1.4,
        temperature=35.0,
        tint=-20.0,
        highlights=30.0,
        shadows=-25.0,
    )
    graded_document = replace(
        document,
        tracks=(
            replace(video_track, clips=(graded_clip, *video_track.clips[1:])),
            *document.tracks[1:],
        ),
    )
    command = build_timeline_render_command(
        graded_document,
        tmp_path / "graded.mp4",
        ffmpeg_path="ffmpeg",
        audio_probe=audio_probe,
    )
    graph = command[command.index("-filter_complex") + 1]
    assert "exposure=exposure=1.5:black=0" in graph
    assert "eq=contrast=1.25:saturation=1.4" in graph
    assert "colorbalance=" in graph
    assert "curves=all='0/0 0.25/0.2125 0.5/0.5 0.75/0.795 1/1'" in graph


def test_renderer_applies_clip_effects_in_stack_order_and_skips_disabled_effects(tmp_path: Path):
    document = make_document(tmp_path)
    track = document.tracks[0]
    clip = replace(
        track.clips[0],
        effects=(
            TimelineEffect("blur", "gaussian_blur", {"sigma": 3.0}),
            TimelineEffect("sharpen", "sharpen", {"amount": 1.4}),
            TimelineEffect("gray", "grayscale", {"amount": 0.75}),
            TimelineEffect("sepia", "sepia", {"amount": 0.5}),
            TimelineEffect("grain", "film_grain", {"amount": 8.0}),
            TimelineEffect("vignette", "vignette", {"amount": 0.6}),
            TimelineEffect("disabled", "invert", enabled=False),
        ),
    )
    effected = replace(
        document,
        tracks=(replace(track, clips=(clip, *track.clips[1:])), *document.tracks[1:]),
    )
    command = build_timeline_render_command(
        effected, tmp_path / "effects.mp4", ffmpeg_path="ffmpeg", audio_probe=audio_probe,
    )
    graph = command[command.index("-filter_complex") + 1]
    ordered = [
        "gblur=sigma=3:steps=2",
        "unsharp=5:5:1.4:5:5:0.0",
        "hue=s=0.25",
        "colorchannelmixer=rr=",
        "noise=alls=8:allf=t+u",
        "vignette=angle=",
    ]
    positions = [graph.index(token) for token in ordered]
    assert positions == sorted(positions)
    assert "negate" not in graph


def test_renderer_can_export_flip_and_invert_effects_on_image_clips(tmp_path: Path):
    document = make_document(tmp_path)
    overlay = document.tracks[1]
    clip = replace(
        overlay.clips[0],
        effects=(
            TimelineEffect("horizontal", "horizontal_flip"),
            TimelineEffect("vertical", "vertical_flip"),
            TimelineEffect("invert", "invert"),
            TimelineEffect("hue", "hue", {"degrees": -25.0}),
        ),
    )
    effected = replace(
        document,
        tracks=(document.tracks[0], replace(overlay, clips=(clip,)), document.tracks[2]),
    )
    command = build_timeline_render_command(
        effected, tmp_path / "flipped.mp4", ffmpeg_path="ffmpeg", audio_probe=audio_probe,
    )
    graph = command[command.index("-filter_complex") + 1]
    assert "hflip" in graph
    assert "vflip" in graph
    assert "negate" in graph
    assert "hue=h=-25" in graph



def test_visual_preset_uses_existing_color_and_effect_render_chain(tmp_path: Path):
    editor = TimelineEditor(make_document(tmp_path))
    editor.apply_clip_visual_preset("clip-a", "warm_cinematic")

    command = build_timeline_render_command(
        editor.document,
        tmp_path / "preset-output.mp4",
        ffmpeg_path="ffmpeg",
        audio_probe=audio_probe,
    )
    graph = command[command.index("-filter_complex") + 1]

    assert "colorbalance=" in graph
    assert "vignette=angle=" in graph
    assert "unsharp=" in graph



def test_renderer_builds_a_real_glow_branch_and_applies_editable_alpha_masks(tmp_path: Path):
    document = make_document(tmp_path)
    track = document.tracks[0]
    clip = replace(
        track.clips[0],
        effects=(
            TimelineEffect("blur-before", "gaussian_blur", {"sigma": 2.0}),
            TimelineEffect("glow", "glow", {"amount": 0.7, "radius": 14.0, "threshold": 0.6}),
            TimelineEffect("ellipse", "ellipse_mask", {
                "center_x": 0.5, "center_y": 0.5, "width": 0.84, "height": 0.78,
                "feather": 0.1, "invert": 0.0,
            }),
            TimelineEffect("rect", "rectangle_mask", {
                "center_x": 0.5, "center_y": 0.5, "width": 0.92, "height": 0.9,
                "feather": 0.04, "invert": 1.0,
            }),
            TimelineEffect("invert-after", "invert"),
        ),
    )
    effected = replace(document, tracks=(
        replace(track, clips=(clip, *track.clips[1:])), *document.tracks[1:],
    ))
    command = build_timeline_render_command(
        effected, tmp_path / "glow-masks.mp4", ffmpeg_path="ffmpeg", audio_probe=audio_probe,
    )
    graph = command[command.index("-filter_complex") + 1]
    assert "split=2[vfx_glow_base_" in graph
    assert "lutyuv=y='if(gte(val,153),val,0)'" in graph
    assert "gblur=sigma=14:steps=2" in graph
    assert "blend=all_mode=screen:all_opacity=0.7" in graph
    assert "geq=lum='lum(X,Y)':cb='cb(X,Y)':cr='cr(X,Y)'" in graph
    assert "sqrt(pow(" in graph
    assert "max(abs(" in graph
    assert "alpha(X,Y)*" in graph
    assert graph.index("gblur=sigma=2:steps=2") < graph.index("split=2[vfx_glow_base_")
    assert graph.index("blend=all_mode=screen") < graph.index("sqrt(pow(")
    assert graph.index("alpha(X,Y)*") < graph.index("negate")


def test_renderer_uses_animated_mask_parameters_and_configurable_glow_blend(tmp_path: Path):
    document = make_document(tmp_path)
    track = document.tracks[0]
    clip = track.clips[0]
    glow = TimelineEffect(
        "soft-glow", "glow",
        {"amount": 0.55, "radius": 10.0, "threshold": 0.6},
        blend_mode="softlight",
    )
    mask = TimelineEffect(
        "animated-mask", "ellipse_mask",
        {"center_x": 0.5, "center_y": 0.5, "width": 0.8, "height": 0.8, "feather": 0.08, "invert": 0.0},
        keyframes=(
            EffectKeyframe(0.5, {"center_x": 0.2, "width": 0.4, "feather": 0.0}),
            EffectKeyframe(2.5, {"center_x": 0.8, "width": 1.0, "feather": 0.2}, "ease_in_out"),
        ),
    )
    updated = replace(clip, effects=(glow, mask))
    effected = replace(
        document,
        tracks=(replace(track, clips=(updated, *track.clips[1:])), *document.tracks[1:]),
    )
    command = build_timeline_render_command(
        effected, tmp_path / "animated-mask.mp4", ffmpeg_path="ffmpeg", audio_probe=audio_probe,
    )
    graph = command[command.index("-filter_complex") + 1]

    assert "blend=all_mode=softlight:all_opacity=0.55" in graph
    assert "T-" in graph
    assert "if(lt((T-" in graph
    assert "sqrt(pow(" in graph
    assert "1-(" in graph
