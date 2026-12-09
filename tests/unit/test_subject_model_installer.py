from __future__ import annotations

import hashlib
import importlib.util
from pathlib import Path


def _load_installer():
    root = Path(__file__).resolve().parents[2]
    spec = importlib.util.spec_from_file_location("install_subject_model", root / "tools" / "install_subject_model.py")
    module = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(module)
    return module


def test_subject_installer_pins_revision_and_expected_weight_digest() -> None:
    installer = _load_installer()
    assert installer.REPO_ID == "hustvl/yolos-tiny"
    assert installer.REVISION == "1a00cc14a139ff40bac9aa00c745915cb7b5b751"
    assert len(installer.MODEL_SHA256) == 64
    assert "model.safetensors" in installer.REQUIRED


def test_subject_installer_verifies_model_file_hash(tmp_path) -> None:
    installer = _load_installer()
    (tmp_path / "config.json").write_text("{}", encoding="utf-8")
    (tmp_path / "preprocessor_config.json").write_text("{}", encoding="utf-8")
    weights = tmp_path / "model.safetensors"
    weights.write_bytes(b"test-weights")
    expected = hashlib.sha256(b"test-weights").hexdigest()
    assert installer.sha256(weights) == expected
    try:
        installer.verify_model(tmp_path)
    except RuntimeError as exc:
        assert "SHA-256" in str(exc)
    else:
        raise AssertionError("the installer must reject a model with a mismatched digest")


def test_subject_installer_uses_snapshot_download_with_pinned_revision(tmp_path, monkeypatch):
    import sys
    from types import SimpleNamespace

    installer = _load_installer()
    calls = []
    verify_calls = {"count": 0}

    def fake_snapshot_download(**kwargs):
        calls.append(kwargs)
        directory = Path(kwargs["local_dir"])
        directory.mkdir(parents=True, exist_ok=True)
        for name in installer.REQUIRED:
            (directory / name).write_bytes(b"placeholder")

    def fake_verify(_directory):
        verify_calls["count"] += 1
        if verify_calls["count"] == 1:
            raise RuntimeError("missing model")

    monkeypatch.setitem(sys.modules, "huggingface_hub", SimpleNamespace(snapshot_download=fake_snapshot_download))
    monkeypatch.setattr(installer, "verify_model", fake_verify)
    installer.install_model(tmp_path / "yolos")

    assert calls and calls[0]["revision"] == installer.REVISION
    assert calls[0]["repo_id"] == installer.REPO_ID
    assert calls[0]["allow_patterns"] == installer.FILES
    assert verify_calls["count"] == 2
