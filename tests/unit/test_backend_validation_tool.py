from __future__ import annotations

import importlib.util
from pathlib import Path


def _load_validation_tool():
    tool_path = Path(__file__).resolve().parents[2] / "tools" / "validate_backend.py"
    spec = importlib.util.spec_from_file_location("riluma_validate_backend", tool_path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_validation_allows_linux_packaging_desktop_manifests(tmp_path, monkeypatch):
    tool = _load_validation_tool()
    source_root = tmp_path / "src"
    source_root.mkdir()
    (source_root / "engine.py").write_text("VALUE = 1\n", encoding="utf-8")
    launcher = tmp_path / "packaging" / "linux" / "appimage" / "Riluma.desktop"
    launcher.parent.mkdir(parents=True)
    launcher.write_text("[Desktop Entry]\nName=Riluma\n", encoding="utf-8")

    monkeypatch.setattr(tool, "ROOT", tmp_path)
    monkeypatch.setattr(tool, "SOURCE_ROOT", source_root)

    assert tool.find_forbidden_ui_references() == []


def test_validation_still_rejects_qml_and_non_packaging_desktop_files(tmp_path, monkeypatch):
    tool = _load_validation_tool()
    source_root = tmp_path / "src"
    source_root.mkdir()
    (source_root / "layout.qml").write_text("import QtQuick\n", encoding="utf-8")
    (tmp_path / "unexpected.desktop").write_text("[Desktop Entry]\n", encoding="utf-8")

    monkeypatch.setattr(tool, "ROOT", tmp_path)
    monkeypatch.setattr(tool, "SOURCE_ROOT", source_root)

    problems = tool.find_forbidden_ui_references()
    assert any("layout.qml" in problem for problem in problems)
    assert any("unexpected.desktop" in problem for problem in problems)
