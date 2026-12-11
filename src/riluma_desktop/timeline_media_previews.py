"""Generación local y cacheada de miniaturas y formas de onda para la timeline."""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import os
from pathlib import Path
import uuid

import av
from PIL import Image, ImageOps

from PySide6.QtCore import QObject, QRunnable, Signal

from audio_visual_analysis import render_audio_waveform
from riluma_backend.domain.timeline_models import TimelineAsset


THUMBNAIL_COUNT = 8
THUMBNAIL_WIDTH = 112
THUMBNAIL_HEIGHT = 58
WAVEFORM_WIDTH = 1200
WAVEFORM_HEIGHT = 46


@dataclass(frozen=True, slots=True)
class AssetPreviewPaths:
    """Rutas persistentes para los recursos visuales de un medio."""

    fingerprint: str
    thumbnail_path: str = ""
    waveform_path: str = ""
    error: str = ""


def asset_preview_fingerprint(asset: TimelineAsset) -> str:
    """Crea una clave que cambia cuando cambia el archivo fuente o su tipo."""
    path = Path(asset.path).expanduser().resolve(strict=False)
    try:
        stat = path.stat()
        state = f"{path}|{stat.st_size}|{stat.st_mtime_ns}|{asset.media_type}"
    except OSError:
        state = f"{path}|missing|{asset.media_type}"
    return hashlib.sha256(state.encode("utf-8")).hexdigest()[:24]


def asset_preview_paths(
    asset: TimelineAsset,
    cache_directory: str | Path,
) -> AssetPreviewPaths:
    """Devuelve los destinos deterministas de caché para un medio."""
    fingerprint = asset_preview_fingerprint(asset)
    directory = Path(cache_directory).expanduser() / "timeline-media"
    thumbnail = ""
    waveform = ""
    if asset.media_type in {"video", "image"}:
        thumbnail = str(directory / f"thumb-{fingerprint}.png")
    if asset.media_type in {"video", "audio"}:
        waveform = str(directory / f"wave-{fingerprint}.png")
    return AssetPreviewPaths(fingerprint, thumbnail, waveform)


def _valid_cached_file(path: str) -> bool:
    try:
        candidate = Path(path)
        return candidate.is_file() and candidate.stat().st_size > 100
    except OSError:
        return False


def _atomic_image_write(target: Path, render) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(
        f".{target.stem}-{uuid.uuid4().hex}.tmp.png"
    )
    try:
        render(temporary)
        if not temporary.is_file() or temporary.stat().st_size <= 100:
            raise RuntimeError("El recurso multimedia generado está vacío.")
        os.replace(temporary, target)
    finally:
        try:
            temporary.unlink(missing_ok=True)
        except OSError:
            pass


def _fit_thumbnail(image: Image.Image) -> Image.Image:
    converted = ImageOps.exif_transpose(image).convert("RGB")
    fitted = ImageOps.contain(
        converted,
        (THUMBNAIL_WIDTH, THUMBNAIL_HEIGHT),
        method=Image.Resampling.LANCZOS,
    )
    canvas = Image.new("RGB", (THUMBNAIL_WIDTH, THUMBNAIL_HEIGHT), (20, 25, 29))
    canvas.paste(
        fitted,
        ((THUMBNAIL_WIDTH - fitted.width) // 2,
         (THUMBNAIL_HEIGHT - fitted.height) // 2),
    )
    return canvas


def _render_image_thumbnail(source: Path, destination: Path) -> None:
    with Image.open(source) as image:
        strip = _fit_thumbnail(image)
        strip.save(destination, format="PNG", optimize=True)


def _video_duration(container, stream, fallback: float | None) -> float:
    if stream.duration is not None and stream.time_base is not None:
        duration = float(stream.duration * stream.time_base)
        if duration > 0:
            return duration
    if container.duration:
        duration = float(container.duration) / 1_000_000.0
        if duration > 0:
            return duration
    return max(0.0, float(fallback or 0.0))


def _frame_seconds(frame) -> float | None:
    try:
        if frame.time is not None:
            return float(frame.time)
    except (AttributeError, TypeError, ValueError, OverflowError):
        pass
    try:
        if frame.pts is not None and frame.time_base is not None:
            return float(frame.pts * frame.time_base)
    except (AttributeError, TypeError, ValueError, OverflowError):
        pass
    return None


def _render_video_thumbnail_strip(
    source: Path,
    destination: Path,
    *,
    fallback_duration: float | None,
) -> bool:
    """Extrae fotogramas dispersos mediante seeks; devuelve si hay audio."""
    frames: list[Image.Image] = []
    container = av.open(str(source))
    try:
        video_streams = list(container.streams.video)
        if not video_streams:
            raise RuntimeError("El archivo no contiene vídeo.")
        has_audio = bool(list(container.streams.audio))
        stream = video_streams[0]
        duration = _video_duration(container, stream, fallback_duration)
        if duration <= 0:
            raise RuntimeError("No se pudo determinar la duración del vídeo.")

        for index in range(THUMBNAIL_COUNT):
            target_seconds = duration * (index + 0.5) / THUMBNAIL_COUNT
            if stream.time_base is not None:
                offset = max(0, int(target_seconds / float(stream.time_base)))
            else:
                offset = max(0, int(target_seconds * 1_000_000))
            container.seek(offset, stream=stream, backward=True, any_frame=False)

            selected = None
            for frame in container.decode(video=stream.index):
                selected = frame
                frame_time = _frame_seconds(frame)
                if frame_time is None or frame_time >= target_seconds:
                    break
            if selected is not None:
                frames.append(_fit_thumbnail(selected.to_image()))

        if not frames:
            raise RuntimeError("No fue posible decodificar fotogramas del vídeo.")
    finally:
        container.close()

    strip = Image.new(
        "RGB",
        (THUMBNAIL_WIDTH * THUMBNAIL_COUNT, THUMBNAIL_HEIGHT),
        (20, 25, 29),
    )
    for index in range(THUMBNAIL_COUNT):
        frame = frames[min(index, len(frames) - 1)]
        strip.paste(frame, (index * THUMBNAIL_WIDTH, 0))
    strip.save(destination, format="PNG", optimize=True)
    return has_audio


def prepare_asset_preview(
    asset: TimelineAsset,
    cache_directory: str | Path,
) -> AssetPreviewPaths:
    """Genera por separado miniaturas y ondas, conservando resultados parciales."""
    source = Path(asset.path).expanduser().resolve(strict=True)
    paths = asset_preview_paths(asset, cache_directory)
    thumbnail = paths.thumbnail_path
    waveform = paths.waveform_path
    errors: list[str] = []
    video_has_audio = asset.media_type == "audio"
    thumbnail_generated = False

    if thumbnail and not _valid_cached_file(thumbnail):
        target = Path(thumbnail)
        try:
            if asset.media_type == "image":
                _atomic_image_write(
                    target,
                    lambda temporary: _render_image_thumbnail(source, temporary),
                )
            elif asset.media_type == "video":
                detected_audio = False

                def render(temporary: Path) -> None:
                    nonlocal detected_audio
                    detected_audio = _render_video_thumbnail_strip(
                        source,
                        temporary,
                        fallback_duration=asset.duration_seconds,
                    )

                _atomic_image_write(target, render)
                video_has_audio = detected_audio
                thumbnail_generated = True
        except Exception as exc:
            errors.append(f"Miniatura: {exc}")

    if (
        asset.media_type == "video"
        and _valid_cached_file(thumbnail)
        and not thumbnail_generated
    ):
        try:
            with av.open(str(source)) as container:
                video_has_audio = bool(list(container.streams.audio))
        except Exception as exc:
            errors.append(f"Pista de audio: {exc}")

    if waveform and video_has_audio and not _valid_cached_file(waveform):
        try:
            _atomic_image_write(
                Path(waveform),
                lambda temporary: render_audio_waveform(
                    source,
                    temporary,
                    width=WAVEFORM_WIDTH,
                    height=WAVEFORM_HEIGHT,
                ),
            )
        except Exception as exc:
            errors.append(f"Forma de onda: {exc}")

    return AssetPreviewPaths(
        paths.fingerprint,
        thumbnail if _valid_cached_file(thumbnail) else "",
        waveform if _valid_cached_file(waveform) else "",
        "; ".join(errors),
    )


class _AssetPreviewSignals(QObject):
    completed = Signal(str, str, str, str, str)


class TimelineAssetPreviewTask(QRunnable):
    """Prepara miniaturas y formas de onda sin bloquear el hilo de Qt."""

    def __init__(self, asset: TimelineAsset, cache_directory: str | Path) -> None:
        super().__init__()
        self.asset = asset
        self.cache_directory = Path(cache_directory)
        self.fingerprint = asset_preview_fingerprint(asset)
        self.signals = _AssetPreviewSignals()

    def run(self) -> None:
        thumbnail = ""
        waveform = ""
        error = ""
        try:
            result = prepare_asset_preview(self.asset, self.cache_directory)
            thumbnail = result.thumbnail_path
            waveform = result.waveform_path
            error = result.error
        except Exception as exc:
            error = f"{type(exc).__name__}: {exc}"
        self.signals.completed.emit(
            self.asset.asset_id,
            self.fingerprint,
            thumbnail,
            waveform,
            error,
        )


__all__ = [
    "AssetPreviewPaths",
    "TimelineAssetPreviewTask",
    "asset_preview_fingerprint",
    "asset_preview_paths",
    "prepare_asset_preview",
]
