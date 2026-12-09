from __future__ import annotations

from pathlib import Path

from preferences_service import PreferencesService


class FakeStore:
    def __init__(self, values=None):
        self.values = dict(values or {})
    def value(self, key, default=None, _type=None):
        return self.values.get(key, default)


def test_preferences_restore_normalizes_types_and_model_fallback(tmp_path: Path):
    store = FakeStore({
        "options/subtitles": "false", "options/music_volume": "0.2",
        "options/shot_duration": "20", "options/whisper_prompt": "x" * 700,
        "options/semantic_model_path": str(tmp_path / "invalid"),
    })
    detected = tmp_path / "clip-model"
    result = PreferencesService.restore(store, tmp_path, lambda _path: str(detected))
    assert result.options["subtitles"] is False
    assert result.options["music_volume"] == 0.2
    assert result.options["shot_duration"] == 8.0
    assert len(result.options["whisper_prompt"]) == 650
    assert result.options["semantic_model_path"] == str(detected)


def test_preferences_restore_accepts_complete_local_clip_model(tmp_path: Path):
    model = tmp_path / "model"
    model.mkdir()
    (model / "config.json").write_text("{}", encoding="utf-8")
    (model / "model.safetensors").write_text("weights", encoding="utf-8")
    store = FakeStore({"options/semantic_model_path": str(model)})
    result = PreferencesService.restore(store, tmp_path, lambda _path: "fallback")
    assert result.options["semantic_model_path"] == str(model)


def test_preferences_as_bool_handles_common_values():
    assert PreferencesService.as_bool(True) is True
    assert PreferencesService.as_bool("YES") is True
    assert PreferencesService.as_bool("off") is False


def test_preferences_migrate_old_automatic_mode_to_autodirector(tmp_path: Path):
    store = FakeStore({"options/montage_order": "Automático (calidad y variedad)"})
    result = PreferencesService.restore(store, tmp_path, lambda _path: "")
    assert result.options["montage_order"] == "AutoDirector (edición inteligente)"
