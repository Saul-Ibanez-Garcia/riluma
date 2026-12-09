#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Creación de activos de marca de agua para los vídeos exportados."""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from reel_constants import WIDTH, HEIGHT


def _font_candidates() -> list[str]:
    if os.name == "nt":
        return [r"C:\Windows\Fonts\arialbd.ttf", r"C:\Windows\Fonts\arial.ttf"]
    if __import__("sys").platform == "darwin":
        return [
            "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
            "/System/Library/Fonts/Supplemental/Arial.ttf",
        ]
    return [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/liberation2/LiberationSans-Bold.ttf",
    ]


def _pillow_modules():
    try:
        from PIL import Image, ImageDraw, ImageFont
    except ImportError as exc:
        raise RuntimeError("Pillow no está disponible en esta instalación de Riluma.") from exc
    return Image, ImageDraw, ImageFont


def _load_font(font_size: int, image_font: Any):
    for candidate in _font_candidates():
        try:
            return image_font.truetype(candidate, font_size)
        except OSError:
            continue
    return image_font.load_default()


def _build_image_watermark(image_path: str | Path | None, target_width: int, max_height: int):
    Image, _draw, _font = _pillow_modules()

    image_file = Path(image_path) if image_path else None
    if not image_file or not image_file.is_file():
        raise RuntimeError("Selecciona una imagen válida para la marca de agua.")
    try:
        with Image.open(image_file) as opened:
            watermark = opened.convert("RGBA")
    except Exception as exc:
        raise RuntimeError(f"No se pudo abrir la imagen de marca de agua: {exc}") from exc

    source_width, source_height = watermark.size
    if source_width < 1 or source_height < 1:
        raise RuntimeError("La imagen de marca de agua está vacía o no tiene dimensiones válidas.")
    scale = min(target_width / source_width, max_height / source_height)
    new_size = (max(1, round(source_width * scale)), max(1, round(source_height * scale)))
    return watermark.resize(new_size, Image.Resampling.LANCZOS)


def _fit_font_to_words(text: str, target_width: int, content_width: int, initial_size: int):
    Image, ImageDraw, ImageFont = _pillow_modules()
    probe = Image.new("RGBA", (max(1, target_width), 4), (0, 0, 0, 0))
    probe_draw = ImageDraw.Draw(probe)
    font_size = initial_size
    font = _load_font(font_size, ImageFont)
    words = text.split()
    while font_size > 6 and any(
        probe_draw.textbbox((0, 0), word, font=font, stroke_width=1)[2] > content_width
        for word in words
    ):
        font_size -= 1
        font = _load_font(font_size, ImageFont)
    return probe_draw, font, font_size


def _wrap_watermark_text(text: str, font: Any, content_width: int, probe_draw: Any) -> list[str]:
    lines: list[str] = []
    current = ""
    for word in text.split():
        candidate = word if not current else f"{current} {word}"
        width = probe_draw.textbbox((0, 0), candidate, font=font, stroke_width=1)[2]
        if current and width > content_width:
            lines.append(current)
            current = word
        else:
            current = candidate
    if current:
        lines.append(current)
    if len(lines) > 4:
        lines = lines[:4]
        lines[-1] = lines[-1].rstrip(" .…") + "…"
    return lines


def _build_text_watermark(text_value: str, target_width: int, font_size: int):
    Image, ImageDraw, _font = _pillow_modules()
    text = str(text_value or "").strip()
    if not text:
        raise RuntimeError("Escribe el texto que quieres usar como marca de agua.")
    if len(text) > 100:
        raise RuntimeError("La marca de agua de texto admite un máximo de 100 caracteres.")

    content_width = max(12, target_width - 14)
    probe_draw, font, fitted_size = _fit_font_to_words(
        text, target_width, content_width, font_size
    )
    lines = _wrap_watermark_text(text, font, content_width, probe_draw)
    measure = ImageDraw.Draw(Image.new("RGBA", (target_width, 1), (0, 0, 0, 0)))
    line_boxes = [measure.textbbox((0, 0), line, font=font, stroke_width=1) for line in lines]
    widths = [max(1, box[2] - box[0]) for box in line_boxes]
    heights = [max(1, box[3] - box[1]) for box in line_boxes]
    line_gap = max(2, round(fitted_size * 0.15))
    padding = max(3, round(fitted_size * 0.15))
    image_width = min(target_width, max(widths, default=1) + 2 * padding)
    image_height = sum(heights) + max(0, len(lines) - 1) * line_gap + 2 * padding
    watermark = Image.new("RGBA", (max(1, image_width), max(1, image_height)), (0, 0, 0, 0))
    drawer = ImageDraw.Draw(watermark)

    y = padding
    for line, box, line_height in zip(lines, line_boxes, heights):
        drawer.text(
            (padding - box[0], y - box[1]),
            line,
            font=font,
            fill=(255, 255, 255, 255),
            stroke_width=max(1, round(fitted_size * 0.045)),
            stroke_fill=(0, 0, 0, 220),
        )
        y += line_height + line_gap
    return watermark


def _apply_opacity(watermark: Any, opacity: float) -> Any:
    alpha = watermark.getchannel("A").point(lambda value: int(value * opacity))
    watermark.putalpha(alpha)
    return watermark


def create_watermark_asset(
    mode,
    text_value,
    image_path,
    opacity,
    size_percent,
    output_path,
    video_width=WIDTH,
    video_height=HEIGHT,
):
    """Renderiza una marca de agua transparente dimensionada respecto al vídeo."""
    opacity = max(0.05, min(1.0, float(opacity)))
    size_percent = max(5.0, min(40.0, float(size_percent)))
    video_width = max(64, int(video_width))
    video_height = max(64, int(video_height))
    target_width = max(24, round(video_width * size_percent / 100.0))
    max_height = round(video_height * 0.22)

    if mode == "Imagen":
        watermark = _build_image_watermark(image_path, target_width, max_height)
    else:
        font_size = max(6, round(46 * size_percent / 25.0 * video_width / 1080.0))
        watermark = _build_text_watermark(text_value, target_width, font_size)

    watermark = _apply_opacity(watermark, opacity)
    watermark.save(output_path, format="PNG", optimize=True)
    return watermark.size


__all__ = ["create_watermark_asset"]
