#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Generación asíncrona y con caché de formas de onda de audio."""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import os
from pathlib import Path
import threading
from typing import Callable

try:
    from .audio_visual_analysis import render_audio_waveform
except ImportError:
    from audio_visual_analysis import render_audio_waveform


@dataclass(frozen=True)
class WaveformStart:
    state: str
    path: str = ""
    error: str = ""
    thread: threading.Thread | None = None


class WaveformService:
    """Resuelve la ruta cacheada y renderiza una forma de onda PNG."""

    def start(
        self,
        kind: str,
        media_path: str,
        cache_directory: str | Path,
        generation: int,
        on_ready: Callable[[str, int, str, str], None],
        on_log: Callable[[str], None],
    ) -> WaveformStart:
        if kind not in ("narration", "music"):
            return WaveformStart("invalid")
        audio = Path(media_path).expanduser() if media_path else None
        if not audio or not audio.is_file():
            return WaveformStart("missing")
        try:
            stat = audio.stat()
            digest = hashlib.sha256(
                f"{kind}|{audio.resolve(strict=False)}|{stat.st_size}|{stat.st_mtime_ns}".encode("utf-8")
            ).hexdigest()[:24]
            wave_dir = Path(cache_directory).expanduser() / "waveforms"
            target = wave_dir / f"{kind}-{digest}.png"
            if target.is_file() and target.stat().st_size > 100:
                return WaveformStart("cached", path=str(target))
        except OSError as exc:
            return WaveformStart("error", error=str(exc))

        def worker() -> None:
            temporary = wave_dir / f".{target.stem}-{generation}.tmp.png"
            try:
                wave_dir.mkdir(parents=True, exist_ok=True)
                render_audio_waveform(audio, temporary)
                os.replace(temporary, target)
                result = str(target)
            except Exception as exc:
                result = ""
                on_log(f"Forma de onda de {kind} no disponible: {exc}")
            finally:
                try:
                    temporary.unlink(missing_ok=True)
                except OSError:
                    pass
            on_ready(kind, generation, str(audio), result)

        thread = threading.Thread(
            target=worker, name=f"RilumaWaveform-{kind}", daemon=True
        )
        thread.start()
        return WaveformStart("started", thread=thread)


__all__ = ["WaveformService", "WaveformStart"]
