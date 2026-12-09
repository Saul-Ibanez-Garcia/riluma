from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import build


def test_macos_packaging_script_and_documentation_exist() -> None:
    script = ROOT / "packaging" / "macos" / "build_macos.sh"
    assert script.is_file()
    assert (ROOT / "packaging" / "macos" / "README.md").is_file()
    assert (ROOT / "docs" / "PACKAGING_MACOS.md").is_file()
    source = script.read_text(encoding="utf-8")
    assert '"$(uname -s)" != "Darwin"' in source
    assert "iconutil -c icns" in source
    assert "ditto -c -k --sequesterRsrc --keepParent" in source
    assert "--no-ai" in source


def test_macos_bundle_output_paths_use_standard_app_layout(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setattr(build.sys, "platform", "darwin")
    monkeypatch.setattr(sys, "argv", ["build.py"])
    args = build.parse_args()
    args.name = "Riluma"
    args.onefile = False

    output, executable, resources = build.resolve_distribution_paths(args, tmp_path)

    assert output == tmp_path / "Riluma.app"
    assert executable == tmp_path / "Riluma.app" / "Contents" / "MacOS" / "Riluma"
    assert resources == tmp_path / "Riluma.app" / "Contents" / "Resources"


def test_macos_rejects_onefile_bundle_mode(monkeypatch) -> None:
    import pytest

    monkeypatch.setattr(build.sys, "platform", "darwin")
    monkeypatch.setattr(sys, "argv", ["build.py", "--onefile"])
    with pytest.raises(SystemExit, match="modo onedir"):
        build.main()


def test_macos_torch_uses_pypi_not_linux_cpu_index(monkeypatch, tmp_path: Path) -> None:
    requirements = tmp_path / "requirements-ai.txt"
    requirements.write_text("transformers==4.57.6\nsafetensors>=0.5.3\n", encoding="utf-8")
    monkeypatch.setattr(build, "AI_REQUIREMENTS", requirements)
    monkeypatch.setattr(build.sys, "platform", "darwin")
    calls = []
    monkeypatch.setattr(build, "run", lambda command, **kwargs: calls.append(command))

    build._install_ai_dependencies(Path("/fake/python"))

    assert len(calls) == 4
    torch_install = calls[0]
    assert "--index-url" in torch_install
    assert build.PYPI_INDEX in torch_install
    assert build.PYTORCH_CPU_INDEX not in torch_install
    assert "torch>=2.9,<3" in torch_install


def test_macos_documentation_explains_both_architectures_and_signing() -> None:
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    installation = (ROOT / "docs" / "INSTALLATION.md").read_text(encoding="utf-8")
    packaging = (ROOT / "docs" / "PACKAGING_MACOS.md").read_text(encoding="utf-8")

    assert "Apple Silicon (arm64)" in readme
    assert "Intel (x86_64)" in readme
    assert "build_macos.sh" in installation
    assert "notarización" in packaging.lower()
