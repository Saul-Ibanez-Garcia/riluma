from __future__ import annotations

from pathlib import Path

import pytest
from PIL import Image

from watermark_assets import create_watermark_asset


def test_create_text_watermark_writes_transparent_png(tmp_path: Path) -> None:
    output = tmp_path / "watermark.png"

    width, height = create_watermark_asset(
        "Texto", "Riluma Intelligent Studio", "", 0.5, 25,
        output, video_width=1080, video_height=1920,
    )

    assert output.is_file()
    assert width > 0 and height > 0
    with Image.open(output) as watermark:
        assert watermark.mode == "RGBA"
        assert watermark.getchannel("A").getextrema() == (0, 127)


def test_create_image_watermark_scales_to_video_dimensions(tmp_path: Path) -> None:
    source = tmp_path / "source.png"
    output = tmp_path / "watermark.png"
    Image.new("RGBA", (1000, 500), (255, 0, 0, 255)).save(source)

    width, height = create_watermark_asset(
        "Imagen", "", source, 0.8, 20, output,
        video_width=1000, video_height=1000,
    )

    assert output.is_file()
    assert width <= 200
    assert height <= 220


def test_create_text_watermark_rejects_empty_text(tmp_path: Path) -> None:
    with pytest.raises(RuntimeError, match="Escribe el texto"):
        create_watermark_asset("Texto", "   ", "", 0.8, 20, tmp_path / "out.png")
