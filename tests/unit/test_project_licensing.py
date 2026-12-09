from pathlib import Path


def test_project_license_and_third_party_notices_are_present() -> None:
    root = Path(__file__).resolve().parents[2]
    license_text = (root / "LICENSE").read_text(encoding="utf-8")
    notices = (root / "THIRD_PARTY_NOTICES.md").read_text(encoding="utf-8")
    pyproject = (root / "pyproject.toml").read_text(encoding="utf-8")

    assert "GNU GENERAL PUBLIC LICENSE" in license_text
    assert "Version 3" in license_text
    assert "GPL-3.0-or-later" in pyproject
    assert "THIRD_PARTY_NOTICES.md" in pyproject
    assert "FFmpeg" in notices
    assert "clip" in notices.lower()


def test_desktop_builds_include_project_and_third_party_licenses() -> None:
    root = Path(__file__).resolve().parents[2]
    build_script = (root / "build.py").read_text(encoding="utf-8")
    flatpak_builder = (root / "packaging/linux/flatpak/build-app.sh").read_text(encoding="utf-8")
    appimage_builder = (root / "packaging/linux/appimage/build-in-container.sh").read_text(encoding="utf-8")

    for name in ("LICENSE", "THIRD_PARTY_NOTICES.md", "LICENSES"):
        assert name in build_script
        assert name in flatpak_builder
        assert name in appimage_builder
