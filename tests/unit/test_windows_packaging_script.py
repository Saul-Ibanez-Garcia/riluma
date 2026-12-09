from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_windows_build_script_is_grouped_under_packaging_windows() -> None:
    script = ROOT / "packaging" / "windows" / "compilar_windows.bat"

    assert script.is_file()
    assert (ROOT / "packaging" / "windows" / "README.md").is_file()
    assert not (ROOT / "compilar_windows.bat").exists()


def test_windows_build_script_resolves_repository_root_from_its_location() -> None:
    script = ROOT / "packaging" / "windows" / "compilar_windows.bat"
    source = script.read_text(encoding="utf-8")

    assert 'set "RILUMA_ROOT=%~dp0..\\.."' in source
    assert 'pushd "%RILUMA_ROOT%"' in source
    assert '"%RILUMA_ROOT%\\build.py"' in source
    assert 'src\\VERSION' in source


def test_windows_build_script_documented_in_project_guides() -> None:
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    installation = (ROOT / "docs" / "INSTALLATION.md").read_text(encoding="utf-8")

    assert r".\packaging\windows\compilar_windows.bat" in readme
    assert r".\packaging\windows\compilar_windows.bat" in installation
