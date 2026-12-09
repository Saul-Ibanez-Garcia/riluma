#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Reconocimiento de voz con Faster-Whisper y pistas de vocabulario."""
from __future__ import annotations

import gc
import inspect
import os
import re
import threading
import sys
from pathlib import Path

from media_runtime import _check_cancel

_MODEL_LOCK = threading.RLock()
_MODEL_CACHE = None
_MODEL_CACHE_KEY: tuple[str, str] | None = None

MODEL_SIZES = ("small", "medium", "large-v3-turbo", "large-v3")
LANGUAGE_CODES = ("auto", "es", "en", "pt", "ru", "fr", "de", "zh", "ja", "it")


def _normalize_model_size(value: object) -> str:
    model = str(value or "medium").strip().lower()
    return model if model in MODEL_SIZES else "medium"


def _normalize_language(value: object) -> str | None:
    language = str(value or "es").strip().lower()
    if language == "auto":
        return None
    return language if language in LANGUAGE_CODES else "es"


def _normalize_prompt(value: object) -> tuple[str | None, str | None]:
    """Returns an initial prompt and compact hotwords, each strictly bounded."""
    raw = str(value or "").replace("\x00", " ")
    raw = re.sub(r"[\r\n\t]+", ", ", raw)
    raw = re.sub(r"\s+", " ", raw).strip(" ,;.")
    if not raw:
        return None, None
    raw = raw[:650]
    # Keep the prompt itself language-neutral: a Spanish instruction could
    # bias an English/Portuguese recording when the user changes audio language.
    initial_prompt = raw.rstrip(".") + "."
    terms = []
    seen = set()
    for item in re.split(r"[,;|]", raw):
        term = item.strip()
        key = term.casefold()
        if term and key not in seen:
            terms.append(term)
            seen.add(key)
    hotwords = ", ".join(terms[:24])[:350] or None
    return initial_prompt, hotwords


def find_bundled_whisper_model() -> Path | None:
    """Busca Whisper Medium dentro de una distribución PyInstaller o una instalación local."""
    candidates: list[Path] = []
    bundle_root = getattr(sys, "_MEIPASS", None)
    if bundle_root:
        candidates.append(Path(bundle_root) / "models" / "whisper-medium")
    if getattr(sys, "frozen", False):
        candidates.append(Path(sys.executable).resolve().parent / "models" / "whisper-medium")
    project_root = Path(__file__).resolve().parent.parent
    candidates.append(project_root / "models" / "whisper-medium")

    seen: set[str] = set()
    for candidate in candidates:
        resolved = candidate.resolve(strict=False)
        key = os.path.normcase(str(resolved))
        if key in seen:
            continue
        seen.add(key)
        if (resolved / "model.bin").is_file() and (resolved / "config.json").is_file():
            return resolved
    return None


def _get_model(model_size: str, log):
    """Loads at most one model in memory; downloaded weights persist in cache."""
    global _MODEL_CACHE, _MODEL_CACHE_KEY
    from faster_whisper import WhisperModel

    configured_model = os.environ.get("RILUMA_WHISPER_MODEL", "").strip()
    bundled_model = find_bundled_whisper_model() if not configured_model and model_size == "medium" else None
    local_model = configured_model or (str(bundled_model) if bundled_model else "")
    if local_model:
        model_path = Path(local_model).expanduser()
        if not (model_path / "model.bin").is_file():
            raise RuntimeError(
                "La ruta configurada para el modelo Whisper no contiene model.bin:\n"
                f"{model_path}"
            )
        source = str(model_path.resolve())
        label = "Whisper Medium incluido" if bundled_model and not configured_model else f"modelo local ({model_path.name})"
    else:
        source = model_size
        label = {
            "small": "Small",
            "medium": "Medium",
            "large-v3-turbo": "Large-v3 Turbo",
            "large-v3": "Large-v3",
        }[model_size]

    cache_base = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")).expanduser()
    download_root = cache_base / "riluma" / "whisper"
    download_root.mkdir(parents=True, exist_ok=True)
    cache_key = (source, str(download_root))

    with _MODEL_LOCK:
        if _MODEL_CACHE is not None and _MODEL_CACHE_KEY == cache_key:
            return _MODEL_CACHE, label
        # Keep only one model resident: Large-v3 can use several GB of RAM.
        _MODEL_CACHE = None
        _MODEL_CACHE_KEY = None
        gc.collect()
        log(f"Cargando Whisper {label} en CPU (INT8)…")
        if not local_model:
            log("El modelo se descarga automáticamente la primera vez; las siguientes transcripciones reutilizan la caché local.")
        try:
            model = WhisperModel(
                source,
                device="cpu",
                compute_type="int8",
                cpu_threads=max(1, min(8, os.cpu_count() or 4)),
                num_workers=1,
                download_root=str(download_root),
            )
        except Exception as exc:
            if model_size in ("large-v3", "large-v3-turbo") and not local_model:
                model_name = "Large-v3 Turbo" if model_size == "large-v3-turbo" else "Large-v3"
                raise RuntimeError(
                    f"No se pudo cargar Whisper {model_name}. Comprueba que haya espacio libre "
                    "y conexión a Internet para descargar el modelo; también puedes probar Medium. "
                    f"Detalle: {exc}"
                ) from exc
            raise RuntimeError(f"No se pudo cargar Whisper {label}: {exc}") from exc
        _MODEL_CACHE = model
        _MODEL_CACHE_KEY = cache_key
        return model, label


def _build_transcription_options(model, selected_language, accuracy, initial_prompt, hotwords):
    beam_size = 7 if accuracy == "high" else 5
    kwargs = {
        "language": selected_language,
        "word_timestamps": True,
        "vad_filter": True,
        "beam_size": beam_size,
        "best_of": 5,
        "patience": 1.2 if accuracy == "high" else 1.0,
        "temperature": [0.0, 0.2, 0.4] if accuracy == "high" else [0.0, 0.2],
        "condition_on_previous_text": True,
    }
    if initial_prompt:
        kwargs["initial_prompt"] = initial_prompt
    try:
        if hotwords and "hotwords" in inspect.signature(model.transcribe).parameters:
            kwargs["hotwords"] = hotwords
    except (TypeError, ValueError):
        pass
    return kwargs, beam_size


def _collect_word_timestamps(segments, cancel_event):
    words = []
    for segment in segments:
        _check_cancel(cancel_event)
        for item in (segment.words or []):
            word = (item.word or "").strip()
            if word:
                words.append({"start": float(item.start), "end": float(item.end), "word": word})
    return words


def _log_transcription_context(log, label, language, accuracy, beam_size, initial_prompt):
    selected_language = "automático" if language is None else language
    profile = "máxima precisión" if accuracy == "high" else "equilibrado"
    log(f"Reconocimiento: {label} · idioma {selected_language} · perfil {profile} · beam {beam_size}.")
    if initial_prompt:
        log("Se aplicará el vocabulario contextual para orientar nombres propios y términos específicos.")


def _log_transcription_result(log, words, info):
    detected = getattr(info, "language", None)
    probability = getattr(info, "language_probability", None)
    if detected:
        suffix = f" (confianza {float(probability):.0%})" if isinstance(probability, (int, float)) else ""
        log(f"Idioma reconocido: {detected}{suffix}.")
    log(f"Subtítulos detectados: {len(words)} palabras.")


def transcribe_words(
    audio,
    log,
    cancel_event=None,
    *,
    model_size: str = "medium",
    language: str = "es",
    prompt: str = "",
    accuracy: str = "balanced",
):
    """Transcribes audio and returns normalized word-level timestamps."""
    _check_cancel(cancel_event)
    try:
        from faster_whisper import WhisperModel  # noqa: F401 - dependency check
    except ImportError as exc:
        raise RuntimeError(
            "faster-whisper no está disponible en esta instalación de Riluma. "
            "Reinstala el paquete o utiliza subtítulos manuales/SRT."
        ) from exc

    selected_model = _normalize_model_size(model_size)
    selected_language = _normalize_language(language)
    selected_accuracy = "high" if str(accuracy or "balanced").strip().lower() == "high" else "balanced"
    initial_prompt, hotwords = _normalize_prompt(prompt)

    # CTranslate2 comparte el modelo residente, por lo que la inferencia se serializa.
    with _MODEL_LOCK:
        model, label = _get_model(selected_model, log)
        kwargs, beam_size = _build_transcription_options(
            model, selected_language, selected_accuracy, initial_prompt, hotwords,
        )
        _log_transcription_context(log, label, selected_language, selected_accuracy, beam_size, initial_prompt)
        try:
            segments, info = model.transcribe(str(audio), **kwargs)
            words = _collect_word_timestamps(segments, cancel_event)
        except Exception as exc:
            _check_cancel(cancel_event)
            raise RuntimeError(f"Falló el reconocimiento con Whisper {label}: {exc}") from exc

    if not words:
        raise RuntimeError(
            "No se detectaron palabras en la narración. Prueba con un audio más claro, "
            "selecciona el idioma correcto o desactiva los subtítulos."
        )
    _log_transcription_result(log, words, info)
    return words


def _words_to_plain_text(words):
    """Conserva el texto de Whisper para el paquete de publicación sin retranscribir."""
    tokens = [str(item.get("word", "") or "").strip() for item in (words or []) if isinstance(item, dict)]
    text = re.sub(r"\s+([,.;:!?…])", r"\1", " ".join(token for token in tokens if token))
    text = re.sub(r"([¿¡])\s+", r"\1", text)
    return re.sub(r"\s+", " ", text).strip()
