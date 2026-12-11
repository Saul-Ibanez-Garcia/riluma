from __future__ import annotations

from fractions import Fraction
from pathlib import Path
from types import SimpleNamespace

from PIL import Image
import pytest

import riluma_desktop.timeline_media_previews as previews
from riluma_backend.domain.timeline_models import TimelineAsset


def _make_image(path: Path, color=(220, 30, 40), size=(24, 16)) -> None:
    Image.new("RGB", size, color).save(path, format="PNG")


def test_asset_preview_paths_are_stable_and_fingerprint_tracks_file_changes(tmp_path: Path):
    source = tmp_path / "source.png"
    _make_image(source)
    asset = TimelineAsset("image", str(source), "image", 5.0)

    first = previews.asset_preview_paths(asset, tmp_path / "cache")
    same = previews.asset_preview_paths(asset, tmp_path / "cache")
    assert first == same
    assert first.thumbnail_path.endswith(f"thumb-{first.fingerprint}.png")
    assert first.waveform_path == ""

    source.write_bytes(source.read_bytes() + b"changed")
    changed = previews.asset_preview_paths(asset, tmp_path / "cache")
    assert changed.fingerprint != first.fingerprint


def test_image_asset_thumbnail_is_generated_and_reused(tmp_path: Path):
    source = tmp_path / "still.png"
    _make_image(source, size=(64, 32))
    asset = TimelineAsset("still", str(source), "image", 4.0)

    result = previews.prepare_asset_preview(asset, tmp_path / "cache")
    thumbnail = Image.open(result.thumbnail_path)
    assert thumbnail.size == (
        previews.THUMBNAIL_WIDTH,
        previews.THUMBNAIL_HEIGHT,
    )

    before = Path(result.thumbnail_path).stat().st_mtime_ns
    second = previews.prepare_asset_preview(asset, tmp_path / "cache")
    after = Path(second.thumbnail_path).stat().st_mtime_ns
    assert second == result
    assert after == before


def test_video_asset_generates_thumbnail_strip_and_embedded_audio_waveform(
    monkeypatch, tmp_path: Path,
):
    source = tmp_path / "video.mp4"
    source.write_bytes(b"fake video")

    class FakeFrame:
        def __init__(self, time: float):
            self.time = time
            self.pts = int(time)
            self.time_base = Fraction(1, 1)

        def to_image(self):
            color = (int(self.time * 40) % 255, 80, 120)
            return Image.new("RGB", (32, 18), color)

    class FakeStream:
        index = 0
        duration = 4
        time_base = Fraction(1, 1)

    class FakeContainer:
        def __init__(self):
            self.streams = SimpleNamespace(
                video=[FakeStream()],
                audio=[object()],
            )
            self.duration = 4_000_000
            self.seek_position = 0
            self.closed = False

        def seek(self, offset, **_kwargs):
            self.seek_position = float(offset)

        def decode(self, **_kwargs):
            return (
                FakeFrame(float(second))
                for second in range(5)
                if second >= self.seek_position
            )

        def close(self):
            self.closed = True

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            self.close()

    containers = []

    def fake_open(_path):
        container = FakeContainer()
        containers.append(container)
        return container

    waveform_calls = []

    def fake_waveform(_source, destination, *, width, height):
        waveform_calls.append((width, height))
        Image.new("RGBA", (width, height), (88, 119, 239, 200)).save(
            destination,
            format="PNG",
        )

    monkeypatch.setattr(previews.av, "open", fake_open)
    monkeypatch.setattr(previews, "render_audio_waveform", fake_waveform)

    asset = TimelineAsset(
        "video",
        str(source),
        "video",
        4.0,
        width=32,
        height=18,
    )
    result = previews.prepare_asset_preview(asset, tmp_path / "cache")

    strip = Image.open(result.thumbnail_path)
    assert strip.size == (
        previews.THUMBNAIL_WIDTH * previews.THUMBNAIL_COUNT,
        previews.THUMBNAIL_HEIGHT,
    )
    assert Image.open(result.waveform_path).size == (
        previews.WAVEFORM_WIDTH,
        previews.WAVEFORM_HEIGHT,
    )
    assert waveform_calls == [(previews.WAVEFORM_WIDTH, previews.WAVEFORM_HEIGHT)]
    assert containers[0].closed

    # Una segunda ejecución reutiliza ambos PNG; solo verifica si existe audio.
    second = previews.prepare_asset_preview(asset, tmp_path / "cache")
    assert second == result
    assert len(waveform_calls) == 1
    assert len(containers) == 2


def test_audio_asset_generates_waveform_without_video_thumbnail(
    monkeypatch, tmp_path: Path,
):
    source = tmp_path / "audio.wav"
    source.write_bytes(b"fake audio")
    calls = []

    def fake_waveform(media, destination, *, width, height):
        calls.append(Path(media))
        Image.new("RGBA", (width, height), (88, 119, 239, 200)).save(
            destination,
            format="PNG",
        )

    monkeypatch.setattr(previews, "render_audio_waveform", fake_waveform)
    asset = TimelineAsset("audio", str(source), "audio", 8.0)

    result = previews.prepare_asset_preview(asset, tmp_path / "cache")

    assert result.thumbnail_path == ""
    assert Path(result.waveform_path).is_file()
    assert calls == [source]


def test_missing_asset_fails_without_creating_partial_cache(tmp_path: Path):
    asset = TimelineAsset(
        "missing",
        str(tmp_path / "missing.mp4"),
        "video",
        4.0,
    )
    with pytest.raises(FileNotFoundError):
        previews.prepare_asset_preview(asset, tmp_path / "cache")
    cache_directory = tmp_path / "cache"
    if cache_directory.exists():
        assert not list(cache_directory.rglob("*.tmp.png"))



def test_waveform_failure_is_non_fatal_and_returns_partial_preview(
    monkeypatch, tmp_path: Path,
):
    source = tmp_path / "audio.wav"
    source.write_bytes(b"fake audio")

    def fail_waveform(*_args, **_kwargs):
        raise RuntimeError("ffmpeg unavailable")

    monkeypatch.setattr(previews, "render_audio_waveform", fail_waveform)
    asset = TimelineAsset("audio", str(source), "audio", 8.0)

    result = previews.prepare_asset_preview(asset, tmp_path / "cache")

    assert result.thumbnail_path == ""
    assert result.waveform_path == ""
    assert "Forma de onda" in result.error
    assert "ffmpeg unavailable" in result.error
