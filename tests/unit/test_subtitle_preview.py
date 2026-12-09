from pathlib import Path
from types import SimpleNamespace

import pytest

import subtitle_preview


def test_preview_requires_ffmpeg(monkeypatch, tmp_path: Path):
    monkeypatch.setattr(subtitle_preview, "find_ffmpeg", lambda: None)
    with pytest.raises(RuntimeError, match="No se encontró FFmpeg"):
        subtitle_preview.render_subtitle_preview(tmp_path / "sample.png")


def test_preview_uses_generated_ass_and_synthetic_background(monkeypatch, tmp_path: Path):
    calls = []
    def fake_run(command, **kwargs):
        calls.append(command)
        Path(command[-1]).write_bytes(b"png-sample")
        return SimpleNamespace(returncode=0, stdout="", stderr="")
    monkeypatch.setattr(subtitle_preview.subprocess, "run", fake_run)
    target = tmp_path / "preview.png"
    result = subtitle_preview.render_subtitle_preview(target, ffmpeg="/usr/bin/ffmpeg", width=640, height=960)
    assert result == str(target.resolve())
    assert target.read_bytes() == b"png-sample"
    assert "lavfi" in calls[0]
    assert "subtitles=filename=" in " ".join(calls[0])


def test_preview_retries_first_frame_for_short_source(monkeypatch, tmp_path: Path):
    source = tmp_path / "clip.mp4"
    source.touch()
    calls = []
    def fake_run(command, **kwargs):
        calls.append(command)
        if len(calls) == 1:
            return SimpleNamespace(returncode=1, stdout="", stderr="no frame")
        Path(command[-1]).write_bytes(b"frame")
        return SimpleNamespace(returncode=0, stdout="", stderr="")
    monkeypatch.setattr(subtitle_preview.subprocess, "run", fake_run)
    result = subtitle_preview.render_subtitle_preview(
        tmp_path / "out.png", source_video=source, ffmpeg="ffmpeg", framing="Rellenar y recortar",
    )
    assert Path(result).read_bytes() == b"frame"
    assert len(calls) == 2
    assert "eq(n,0)" in " ".join(calls[1])


def test_preview_reports_ffmpeg_failure(monkeypatch, tmp_path: Path):
    monkeypatch.setattr(subtitle_preview.subprocess, "run", lambda *_a, **_k: SimpleNamespace(returncode=1, stdout="", stderr="bad filter"))
    with pytest.raises(RuntimeError, match="bad filter"):
        subtitle_preview.render_subtitle_preview(tmp_path / "out.png", ffmpeg="ffmpeg")
