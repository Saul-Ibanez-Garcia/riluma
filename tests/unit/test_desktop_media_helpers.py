from __future__ import annotations

import shutil
import subprocess

import pytest
from PIL import Image

from riluma_desktop.media_helpers import prepare_image_clip


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="FFmpeg no está instalado")
def test_prepare_image_clip_creates_short_h264_video(tmp_path):
    source = tmp_path / "foto.png"
    Image.new("RGB", (640, 480), (30, 80, 160)).save(source)

    clip = prepare_image_clip(
        source,
        tmp_path / "work",
        ffmpeg=shutil.which("ffmpeg") or "ffmpeg",
        index=1,
        duration=2.0,
    )

    assert clip.is_file()
    assert clip.stat().st_size > 0
    ffprobe = shutil.which("ffprobe")
    if ffprobe:
        result = subprocess.run(
            [ffprobe, "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=codec_name,width,height", "-of", "csv=p=0", str(clip)],
            capture_output=True,
            text=True,
            check=True,
        )
        assert result.stdout.strip().startswith("h264,640,480")
