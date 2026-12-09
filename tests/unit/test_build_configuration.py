from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import build


def test_compiler_enables_local_ai_by_default(monkeypatch) -> None:
    monkeypatch.setattr(sys, "argv", ["build.py"])
    args = build.parse_args()
    assert args.no_ai is False
    assert args.include_ai is False
    assert args.model_dir is None
    assert args.subject_model_dir is None
    assert args.whisper_model_dir is None


def test_compiler_allows_explicit_light_build(monkeypatch) -> None:
    monkeypatch.setattr(sys, "argv", ["build.py", "--no-ai"])
    args = build.parse_args()
    assert args.no_ai is True


def test_bundled_clip_and_subject_models_are_default_build_assets() -> None:
    assert build.CLIP_MODEL_RELATIVE == Path("models") / "clip-vit-base-patch32"
    assert build.SUBJECT_MODEL_RELATIVE == Path("models") / "yolos-tiny"
    assert build.AI_REQUIREMENTS.name == "requirements-ai.txt"
    assert build.SUBJECT_MODEL_INSTALLER.name == "install_subject_model.py"
    assert build.WHISPER_MODEL_INSTALLER.name == "install_whisper_model.py"
    assert build.WHISPER_MODEL_RELATIVE == Path("models") / "whisper-medium"


def test_compiler_collects_motion_identity_story_and_composition_modules():
    root = Path(__file__).resolve().parents[2]
    source = (root / "build.py").read_text(encoding="utf-8")
    assert '"--hidden-import", "action_story_director"' in source
    assert '"--hidden-import", "intelligent_composition"' in source


def test_linux_build_rejects_the_removed_standalone_distribution(monkeypatch):
    import pytest

    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.delenv("RILUMA_LINUX_PACKAGE_BUILD", raising=False)
    with pytest.raises(SystemExit, match="compilación Linux independiente fue retirada"):
        build.main()


def test_pyinstaller_excludes_unused_qtnetwork_from_linux_bundle() -> None:
    assert build.PYINSTALLER_EXCLUDED_MODULES == ("PySide6.QtNetwork",)
    source = (ROOT / "build.py").read_text(encoding="utf-8")
    assert '"--collect-all", "PySide6"' not in source
    assert 'command.extend(["--exclude-module", excluded_module])' in source
