#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Fachada de aplicación para convertir narración en subtítulos SRT."""
from __future__ import annotations

from threading import Event
from typing import Any, Callable, Mapping

try:
    from .subtitle_timing import word_timestamps_to_srt
except ImportError:
    from subtitle_timing import word_timestamps_to_srt


class TranscriptionService:
    """Orquesta el caso de uso de transcripción mediante un puerto inyectable."""

    @staticmethod
    def transcribe_to_srt(
        audio_path: str,
        on_log: Callable[[str], None],
        options: Mapping[str, Any] | None = None,
        cancel_event: Event | None = None,
        transcription_port=None,
    ) -> str:
        from riluma_backend.application.use_cases import TranscribeNarration
        from riluma_backend.domain.models import TranscriptionSettings
        from riluma_backend.infrastructure.adapters import FasterWhisperAdapter

        settings = options or {}
        transcription_settings = TranscriptionSettings(
            model_size=str(settings.get("whisper_model", "medium")),
            language=str(settings.get("whisper_language", "es")),
            prompt=str(settings.get("whisper_prompt", "")),
            accuracy=str(settings.get("whisper_accuracy", "balanced")),
        )
        use_case = TranscribeNarration(transcription_port or FasterWhisperAdapter())
        words = use_case.execute(audio_path, transcription_settings, on_log, cancel_event)
        return word_timestamps_to_srt([word.to_mapping() for word in words])


__all__ = ["TranscriptionService"]
