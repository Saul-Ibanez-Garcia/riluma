from __future__ import annotations

from pathlib import Path

import pytest

from riluma_backend.application.timeline_preview import (
    build_preview_segment_document,
    render_timeline_preview_incremental,
)
from riluma_backend.domain.timeline_models import (
    TimelineAsset,
    TimelineClip,
    TimelineDocument,
    TimelineTrack,
)


class FakeTimelineRuntime:
    def __init__(self) -> None:
        self.run_calls: list[tuple[tuple[str, ...], float]] = []

    def find_ffmpeg(self) -> str:
        return "ffmpeg"

    def probe_media(self, path, preferred_stream=None):
        source = Path(path)
        try:
            duration = float(source.read_text(encoding="utf-8"))
        except (UnicodeDecodeError, ValueError):
            if source.suffix.lower() == ".mp4":
                return 4.0, {"video", "audio"}
            return 1.0, {"video"}
        return duration, {"video", "audio"}

    def run(
        self,
        command,
        on_log,
        cancel_event=None,
        progress_callback=None,
        progress_duration=None,
        progress_start=0.0,
        progress_end=100.0,
    ):
        output = Path(command[-1])
        output.parent.mkdir(parents=True, exist_ok=True)
        duration = float(progress_duration or 1.0)
        output.write_text(str(duration), encoding="utf-8")
        self.run_calls.append((tuple(command), duration))
        if progress_callback is not None:
            progress_callback(round(progress_end), "Terminado")


def make_document(
    tmp_path: Path,
    *,
    overlay_source_start: float = 0.0,
) -> TimelineDocument:
    video_path = tmp_path / "main.mp4"
    overlay_path = tmp_path / "overlay.png"
    if not video_path.exists():
        video_path.write_bytes(b"video-source")
    if not overlay_path.exists():
        overlay_path.write_bytes(b"overlay-source")
    video = TimelineAsset("video-asset", str(video_path), "video", 4.0)
    overlay = TimelineAsset("overlay-asset", str(overlay_path), "image", 2.0)
    video_track = TimelineTrack(
        "video-1",
        "Vídeo 1",
        "video",
        0,
        clips=(
            TimelineClip("main-clip", "video-asset", "video-1", 0.0, 0.0, 4.0),
        ),
    )
    overlay_track = TimelineTrack(
        "overlay-1",
        "Superposición",
        "overlay",
        1,
        clips=(
            TimelineClip(
                "overlay-clip", "overlay-asset", "overlay-1",
                2.2, overlay_source_start, overlay_source_start + 1.0,
            ),
        ),
    )
    return TimelineDocument(
        "Proyecto",
        width=1920,
        height=1080,
        frame_rate=30.0,
        assets=(video, overlay),
        tracks=(video_track, overlay_track),
    )


def test_preview_segment_crops_clips_to_the_requested_interval(tmp_path: Path):
    source = tmp_path / "source.mp4"
    source.write_bytes(b"video")
    asset = TimelineAsset("asset", str(source), "video", 12.0)
    track = TimelineTrack(
        "video-1",
        "Vídeo 1",
        "video",
        0,
        clips=(
            TimelineClip("clip", "asset", "video-1", 1.0, 3.0, 9.0, playback_rate=2.0),
        ),
    )
    document = TimelineDocument(
        "Proyecto", assets=(asset,), tracks=(track,),
    )

    segment = build_preview_segment_document(
        document, 2.0, 4.0, cache_directory=tmp_path / "cache",
    )

    video_clip = next(
        clip for item in segment.tracks for clip in item.clips
        if clip.clip_id == "clip"
    )
    assert video_clip.timeline_start == 0.0
    assert video_clip.source_start == 5.0
    assert video_clip.source_end == 9.0
    assert segment.duration == pytest.approx(2.0)
    assert document.duration == pytest.approx(4.0)
    assert any(asset.media_type == "audio" for asset in segment.assets)


def test_incremental_preview_reuses_unchanged_segments_after_an_edit(tmp_path: Path):
    runtime = FakeTimelineRuntime()
    cache = tmp_path / "persistent-cache"
    output = tmp_path / "preview.mp4"
    first_document = make_document(tmp_path)

    first_result = render_timeline_preview_incremental(
        first_document,
        output,
        runtime=runtime,
        cache_directory=cache,
        segment_seconds=2.0,
    )

    assert first_result == output.resolve()
    assert output.is_file()
    assert len(runtime.run_calls) == 3  # two fragments and one concatenation

    edited_document = make_document(tmp_path, overlay_source_start=0.2)
    logs: list[str] = []
    second_result = render_timeline_preview_incremental(
        edited_document,
        output,
        runtime=runtime,
        cache_directory=cache,
        segment_seconds=2.0,
        log=logs.append,
    )

    assert second_result == output.resolve()
    assert len(runtime.run_calls) == 5  # one changed fragment and one concatenation
    assert any("Bloque 1/2: reutilizado" in message for message in logs)
    assert any("Bloque 2/2: renderizando" in message for message in logs)


@pytest.mark.parametrize("segment_seconds", [0, -1, float("inf"), float("nan")])
def test_incremental_preview_rejects_invalid_segment_duration(
    tmp_path: Path, segment_seconds: float,
):
    runtime = FakeTimelineRuntime()
    document = make_document(tmp_path)

    with pytest.raises(ValueError, match="fragmento"):
        render_timeline_preview_incremental(
            document,
            tmp_path / "preview.mp4",
            runtime=runtime,
            cache_directory=tmp_path / "cache",
            segment_seconds=segment_seconds,
        )
