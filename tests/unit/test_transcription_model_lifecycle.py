from __future__ import annotations

import threading
import types
from pathlib import Path

import pytest

import transcription


@pytest.fixture(autouse=True)
def reset_model_cache():
    with transcription._MODEL_LOCK:
        transcription._MODEL_CACHE = None
        transcription._MODEL_CACHE_KEY = None
    yield
    with transcription._MODEL_LOCK:
        transcription._MODEL_CACHE = None
        transcription._MODEL_CACHE_KEY = None


def test_model_loader_caches_one_model_for_same_source_and_cache_root(monkeypatch, tmp_path: Path) -> None:
    calls = []
    class FakeWhisperModel:
        def __init__(self, source, **kwargs):
            calls.append((source, kwargs))
    monkeypatch.setitem(__import__("sys").modules, "faster_whisper", types.SimpleNamespace(WhisperModel=FakeWhisperModel))
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    first, first_label = transcription._get_model("large-v3-turbo", lambda _message: None)
    second, second_label = transcription._get_model("large-v3-turbo", lambda _message: None)
    assert first is second
    assert first_label == second_label == "Large-v3 Turbo"
    assert len(calls) == 1
    assert calls[0][1]["device"] == "cpu"
    assert calls[0][1]["compute_type"] == "int8"
    assert calls[0][1]["download_root"].endswith("riluma/whisper")


def test_model_loader_uses_local_path_and_requires_model_bin(monkeypatch, tmp_path: Path) -> None:
    local = tmp_path / "whisper-model"
    local.mkdir()
    monkeypatch.setenv("RILUMA_WHISPER_MODEL", str(local))
    monkeypatch.setitem(__import__("sys").modules, "faster_whisper", types.SimpleNamespace(WhisperModel=object))
    with pytest.raises(RuntimeError, match="model.bin"):
        transcription._get_model("medium", lambda _message: None)


def test_model_loader_wraps_large_model_failure_with_guidance(monkeypatch, tmp_path: Path) -> None:
    class FailingModel:
        def __init__(self, *_args, **_kwargs):
            raise OSError("download blocked")
    monkeypatch.setitem(__import__("sys").modules, "faster_whisper", types.SimpleNamespace(WhisperModel=FailingModel))
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    with pytest.raises(RuntimeError, match="Large-v3 Turbo") as caught:
        transcription._get_model("large-v3-turbo", lambda _message: None)
    assert "conexión a Internet" in str(caught.value)


def test_model_loader_wraps_medium_model_failure(monkeypatch, tmp_path: Path) -> None:
    class FailingModel:
        def __init__(self, *_args, **_kwargs):
            raise OSError("invalid model")
    monkeypatch.setitem(__import__("sys").modules, "faster_whisper", types.SimpleNamespace(WhisperModel=FailingModel))
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    with pytest.raises(RuntimeError, match="No se pudo cargar Whisper Medium"):
        transcription._get_model("medium", lambda _message: None)


def test_collect_word_timestamps_skips_empty_words_and_preserves_timing() -> None:
    words = [
        types.SimpleNamespace(word=" Hola ", start=0.1, end=0.3),
        types.SimpleNamespace(word="  ", start=0.3, end=0.4),
        types.SimpleNamespace(word="mundo", start=0.4, end=0.8),
    ]
    segments = [types.SimpleNamespace(words=words)]
    result = transcription._collect_word_timestamps(segments, None)
    assert result == [
        {"start": 0.1, "end": 0.3, "word": "Hola"},
        {"start": 0.4, "end": 0.8, "word": "mundo"},
    ]


def test_collect_word_timestamps_honors_cancellation() -> None:
    cancelled = threading.Event(); cancelled.set()
    with pytest.raises(Exception):
        transcription._collect_word_timestamps([types.SimpleNamespace(words=[])], cancelled)


def test_build_transcription_options_handles_models_without_hotwords() -> None:
    class Model:
        def transcribe(self, audio, language=None, word_timestamps=False):
            pass
    kwargs, beam = transcription._build_transcription_options(Model(), "es", "balanced", "prompt", "Riluma")
    assert beam == 5
    assert kwargs["initial_prompt"] == "prompt"
    assert "hotwords" not in kwargs


def test_transcription_result_logging_handles_unknown_language_and_probability() -> None:
    logs = []
    transcription._log_transcription_result(logs.append, [], types.SimpleNamespace(language=None, language_probability=None))
    assert logs == ["Subtítulos detectados: 0 palabras."]


def test_words_to_plain_text_ignores_non_dictionary_entries() -> None:
    assert transcription._words_to_plain_text(["bad", {"word": " Hola"}, {"word": ","}, {"word": "mundo "}]) == "Hola, mundo"
