from __future__ import annotations

import builtins
import sys
import threading
import types

import pytest

import transcription


def test_model_language_and_prompt_normalization():
    assert transcription._normalize_model_size(" LARGE-V3-TURBO ") == "large-v3-turbo"
    assert transcription._normalize_model_size("unknown") == "medium"
    assert transcription._normalize_language("auto") is None
    assert transcription._normalize_language("ES") == "es"
    assert transcription._normalize_language("xx") == "es"
    prompt, hotwords = transcription._normalize_prompt("  Riluma\nWhisper; RILUMA | Proyecto  ")
    assert prompt == "Riluma, Whisper; RILUMA | Proyecto."
    assert hotwords == "Riluma, Whisper, Proyecto"
    assert transcription._normalize_prompt(" \n ") == (None, None)


def test_transcribe_words_uses_word_timestamps_and_optional_hotwords(monkeypatch):
    class FakeModel:
        def transcribe(self, audio, *, hotwords=None, **kwargs):
            self.call = (audio, hotwords, kwargs)
            item = types.SimpleNamespace(word=" Hola", start=0.1, end=0.6)
            segment = types.SimpleNamespace(words=[item])
            info = types.SimpleNamespace(language="es", language_probability=0.98)
            return [segment], info

    model = FakeModel()
    monkeypatch.setitem(sys.modules, "faster_whisper", types.SimpleNamespace(WhisperModel=object))
    monkeypatch.setattr(transcription, "_get_model", lambda _size, _log: (model, "Fake"))
    logs = []
    words = transcription.transcribe_words(
        "/tmp/audio.wav", logs.append, model_size="large-v3-turbo", language="auto",
        prompt="Riluma, proyecto", accuracy="high",
    )
    assert words == [{"start": 0.1, "end": 0.6, "word": "Hola"}]
    audio, hotwords, options = model.call
    assert audio == "/tmp/audio.wav"
    assert hotwords == "Riluma, proyecto"
    assert options["language"] is None
    assert options["word_timestamps"] is True
    assert options["beam_size"] == 7
    assert options["best_of"] == 5
    assert any("Idioma reconocido: es" in line for line in logs)
    assert any("1 palabras" in line for line in logs)


def test_transcribe_words_handles_old_faster_whisper_without_hotwords(monkeypatch):
    class FakeModel:
        def transcribe(self, audio, language=None, word_timestamps=False, **kwargs):
            self.call = (audio, language, word_timestamps, kwargs)
            word = types.SimpleNamespace(word="hola", start=0.0, end=0.4)
            return [types.SimpleNamespace(words=[word])], types.SimpleNamespace(language=None)

    model = FakeModel()
    monkeypatch.setitem(sys.modules, "faster_whisper", types.SimpleNamespace(WhisperModel=object))
    monkeypatch.setattr(transcription, "_get_model", lambda *_args: (model, "Fake"))
    result = transcription.transcribe_words("a.wav", lambda _m: None, language="es", prompt="Riluma")
    assert result[0]["word"] == "hola"
    assert "hotwords" not in model.call[3]


def test_transcribe_words_rejects_missing_dependency(monkeypatch):
    original_import = builtins.__import__

    def import_without_faster_whisper(name, globals=None, locals=None, fromlist=(), level=0):
        if name == "faster_whisper":
            raise ModuleNotFoundError(
                "No module named 'faster_whisper'",
                name="faster_whisper",
            )
        return original_import(name, globals, locals, fromlist, level)

    monkeypatch.delitem(sys.modules, "faster_whisper", raising=False)
    monkeypatch.setattr(builtins, "__import__", import_without_faster_whisper)

    with pytest.raises(RuntimeError, match="faster-whisper"):
        transcription.transcribe_words("a.wav", lambda _m: None)


def test_transcribe_words_checks_cancellation_before_model(monkeypatch):
    cancelled = threading.Event()
    cancelled.set()
    monkeypatch.setitem(sys.modules, "faster_whisper", types.SimpleNamespace(WhisperModel=object))
    with pytest.raises(Exception):
        transcription.transcribe_words("a.wav", lambda _m: None, cancel_event=cancelled)


def test_transcribe_words_rejects_empty_transcription(monkeypatch):
    class FakeModel:
        def transcribe(self, audio, **kwargs):
            return [], types.SimpleNamespace(language="es", language_probability=1.0)
    monkeypatch.setitem(sys.modules, "faster_whisper", types.SimpleNamespace(WhisperModel=object))
    monkeypatch.setattr(transcription, "_get_model", lambda *_args: (FakeModel(), "Fake"))
    with pytest.raises(RuntimeError, match="No se detectaron palabras"):
        transcription.transcribe_words("a.wav", lambda _m: None)


def test_words_to_plain_text_normalizes_spacing_and_punctuation():
    words = [{"word": " Hola"}, {"word": " mundo "}, {"word": ","}, {"word": " ¿cómo"}, {"word": " estás?"}]
    assert transcription._words_to_plain_text(words) == "Hola mundo, ¿cómo estás?"


def test_bundled_whisper_model_is_discovered_inside_pyinstaller_meipass(monkeypatch, tmp_path):
    bundle_root = tmp_path / "_internal"
    model_dir = bundle_root / "models" / "whisper-medium"
    model_dir.mkdir(parents=True)
    (model_dir / "model.bin").write_bytes(b"model")
    (model_dir / "config.json").write_text("{}", encoding="utf-8")
    monkeypatch.setattr(transcription.sys, "_MEIPASS", str(bundle_root), raising=False)
    monkeypatch.setattr(transcription.sys, "frozen", True, raising=False)

    assert transcription.find_bundled_whisper_model() == model_dir.resolve()


def test_default_medium_uses_bundled_whisper_without_downloading(monkeypatch, tmp_path):
    bundle_root = tmp_path / "_internal"
    model_dir = bundle_root / "models" / "whisper-medium"
    model_dir.mkdir(parents=True)
    (model_dir / "model.bin").write_bytes(b"model")
    (model_dir / "config.json").write_text("{}", encoding="utf-8")
    calls = []

    class FakeWhisperModel:
        def __init__(self, source, **kwargs):
            calls.append((source, kwargs))

    monkeypatch.delenv("RILUMA_WHISPER_MODEL", raising=False)
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    monkeypatch.setattr(transcription.sys, "_MEIPASS", str(bundle_root), raising=False)
    monkeypatch.setitem(sys.modules, "faster_whisper", types.SimpleNamespace(WhisperModel=FakeWhisperModel))

    _model, label = transcription._get_model("medium", lambda _message: None)

    assert label == "Whisper Medium incluido"
    assert calls[0][0] == str(model_dir.resolve())
