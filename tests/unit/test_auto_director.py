from __future__ import annotations

from pathlib import Path

import auto_director


def _model_dir(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    (path / "config.json").write_text('{"model_type":"clip"}', encoding="utf-8")
    (path / "model.safetensors").write_bytes(b"weights")
    return path


def test_find_local_clip_model_prefers_configured_model(tmp_path: Path, monkeypatch) -> None:
    configured = _model_dir(tmp_path / "configured")
    default = _model_dir(tmp_path / ".cache" / "riluma" / "models" / auto_director.MODEL_DIRECTORY_NAME)
    monkeypatch.setattr(auto_director.Path, "home", lambda: tmp_path)

    assert auto_director.find_local_clip_model(configured) == configured.resolve()
    assert default.is_dir()


def test_find_local_clip_model_discovers_default_directory(tmp_path: Path, monkeypatch) -> None:
    model = _model_dir(tmp_path / ".cache" / "riluma" / "models" / auto_director.MODEL_DIRECTORY_NAME)
    monkeypatch.setattr(auto_director.Path, "home", lambda: tmp_path)
    monkeypatch.delenv("RILUMA_CLIP_MODEL", raising=False)
    monkeypatch.delenv("LOCALAPPDATA", raising=False)
    monkeypatch.delenv("APPDATA", raising=False)
    monkeypatch.delenv("HF_HOME", raising=False)

    assert auto_director.find_local_clip_model() == model.resolve()


def test_configure_auto_director_activates_semantic_mode(tmp_path: Path) -> None:
    model = _model_dir(tmp_path / "clip-model")
    settings = {
        "montage_order": auto_director.AUTO_DIRECTOR_MODE,
        "semantic_model_path": str(model),
    }
    logs: list[str] = []

    active = auto_director.configure_auto_director(
        settings, logs.append,
        model_finder=lambda _configured: model,
        runtime_check=lambda: True,
    )

    assert active is True
    assert settings["montage_order"] == auto_director.SEMANTIC_MODE
    assert settings["semantic_model_path"] == str(model.resolve())
    assert settings["manual_order"] is False
    assert settings["_autodirector_active"] is True
    assert any("AutoDirector activado" in message for message in logs)


def test_configure_auto_director_falls_back_when_model_is_missing() -> None:
    settings = {"montage_order": auto_director.AUTO_DIRECTOR_MODE, "semantic_model_path": ""}
    logs: list[str] = []

    active = auto_director.configure_auto_director(
        settings, logs.append,
        model_finder=lambda _configured: None,
        runtime_check=lambda: True,
    )

    assert active is False
    assert settings["montage_order"] == auto_director.LEGACY_AUTO_MODE
    assert settings["_autodirector_requested"] is True
    assert settings["_autodirector_fallback"] is True
    assert any("no se encontró un modelo CLIP" in message for message in logs)


def test_configure_auto_director_falls_back_when_ai_dependencies_are_missing(tmp_path: Path) -> None:
    model = _model_dir(tmp_path / "clip-model")
    settings = {"montage_order": auto_director.AUTO_DIRECTOR_MODE, "semantic_model_path": str(model)}

    active = auto_director.configure_auto_director(
        settings, model_finder=lambda _configured: model, runtime_check=lambda: False,
    )

    assert active is False
    assert settings["montage_order"] == auto_director.LEGACY_AUTO_MODE
    assert settings["_autodirector_active"] is False


def test_non_autodirector_mode_is_not_modified() -> None:
    settings = {"montage_order": "Orden de la lista", "semantic_model_path": "custom"}

    active = auto_director.configure_auto_director(settings, model_finder=lambda _path: None)

    assert active is False
    assert settings == {"montage_order": "Orden de la lista", "semantic_model_path": "custom"}


def test_find_local_clip_model_discovers_model_bundled_with_desktop(tmp_path: Path, monkeypatch) -> None:
    internal = tmp_path / "Riluma" / "_internal"
    internal.mkdir(parents=True)
    fake_module = internal / "auto_director.py"
    fake_module.write_text("# frozen module location", encoding="utf-8")
    bundled = _model_dir(internal / "models" / auto_director.MODEL_DIRECTORY_NAME)

    monkeypatch.setattr(auto_director, "__file__", str(fake_module))
    monkeypatch.delenv("RILUMA_CLIP_MODEL", raising=False)
    monkeypatch.delenv("LOCALAPPDATA", raising=False)
    monkeypatch.delenv("APPDATA", raising=False)
    monkeypatch.setattr(auto_director.Path, "home", lambda: tmp_path / "empty-home")

    assert auto_director.find_local_clip_model() == bundled.resolve()
