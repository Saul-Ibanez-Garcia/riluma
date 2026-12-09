from __future__ import annotations

from pathlib import Path

import media_runtime


def test_find_ffmpeg_and_ffprobe_in_pyinstaller_bundle(tmp_path, monkeypatch):
    bundle = tmp_path / "_internal"
    bin_dir = bundle / "bin"
    bin_dir.mkdir(parents=True)
    suffix = ".exe" if media_runtime.os.name == "nt" else ""
    ffmpeg = bin_dir / f"ffmpeg{suffix}"
    ffprobe = bin_dir / f"ffprobe{suffix}"
    ffmpeg.write_bytes(b"fake-ffmpeg")
    ffprobe.write_bytes(b"fake-ffprobe")

    monkeypatch.setattr(media_runtime.sys, "_MEIPASS", str(bundle), raising=False)
    monkeypatch.setattr(media_runtime.sys, "frozen", True, raising=False)
    monkeypatch.setattr(media_runtime.shutil, "which", lambda _name: None)

    assert media_runtime.find_ffmpeg() == str(ffmpeg)
    assert media_runtime.find_ffprobe() == str(ffprobe)


def test_find_ffprobe_companion_next_to_bundled_ffmpeg(tmp_path, monkeypatch):
    bundle = tmp_path / "bundle"
    bundle.mkdir()
    suffix = ".exe" if media_runtime.os.name == "nt" else ""
    ffmpeg = bundle / f"ffmpeg{suffix}"
    ffprobe = bundle / f"ffprobe{suffix}"
    ffmpeg.write_bytes(b"fake-ffmpeg")
    ffprobe.write_bytes(b"fake-ffprobe")

    monkeypatch.setattr(media_runtime.sys, "_MEIPASS", str(bundle), raising=False)
    monkeypatch.setattr(media_runtime.sys, "frozen", True, raising=False)
    monkeypatch.setattr(media_runtime.shutil, "which", lambda _name: None)

    assert media_runtime.find_ffprobe() == str(ffprobe)
