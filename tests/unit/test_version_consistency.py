from pathlib import Path
import re

from reel_constants import APP_VERSION


def test_version_constants_and_package_metadata_are_consistent() -> None:
    root = Path(__file__).resolve().parents[2]
    project_metadata = (root / "pyproject.toml").read_text(encoding="utf-8")
    package_version = re.search(r'^version\s*=\s*"([^"]+)"', project_metadata, re.MULTILINE).group(1)
    license_expression = re.search(r'^license\s*=\s*"([^"]+)"', project_metadata, re.MULTILINE).group(1)
    version_file = (root / "src" / "VERSION").read_text(encoding="utf-8").strip()
    license_text = (root / "LICENSE").read_text(encoding="utf-8")

    assert APP_VERSION == package_version == version_file == "0.1.0"
    assert license_expression == "GPL-3.0-or-later"
    assert "GNU GENERAL PUBLIC LICENSE" in license_text
    assert "any later version" in license_text
