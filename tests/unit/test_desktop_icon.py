from __future__ import annotations

import os
import sys
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import build


def test_application_icon_assets_exist_and_have_expected_dimensions() -> None:
    assert build.APP_ICON_SVG.is_file()
    assert build.APP_ICON_PNG.is_file()
    assert build.DEFAULT_WINDOWS_ICON.is_file()
    with Image.open(build.APP_ICON_PNG) as image:
        assert image.format == "PNG"
        assert image.size == (512, 512)
    with Image.open(build.DEFAULT_WINDOWS_ICON) as image:
        assert image.format == "ICO"
        assert {(16, 16), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)} <= image.info["sizes"]



def test_application_icon_has_transparent_outer_background_and_preserves_dark_tile() -> None:
    with Image.open(build.APP_ICON_PNG) as image:
        rgba = image.convert("RGBA")
        assert rgba.size == (512, 512)
        assert rgba.getpixel((0, 0))[3] == 0
        assert rgba.getpixel((511, 0))[3] == 0
        assert rgba.getpixel((0, 511))[3] == 0
        assert rgba.getpixel((511, 511))[3] == 0
        # The black rounded-square tile is part of the supplied logo, not the removable white matte.
        assert rgba.getpixel((256, 256))[3] == 255


def test_desktop_window_and_application_use_the_shared_icon_resource() -> None:
    source = (ROOT / "src" / "riluma_desktop" / "main.py").read_text(encoding="utf-8")
    assert "def application_icon() -> QIcon:" in source
    assert 'self.setWindowIcon(self._application_icon)' in source
    assert 'app.setWindowIcon(icon)' in source
    assert 'Path(bundle_root) / "riluma_desktop" / "assets" / "riluma_icon.png"' in source


def test_wheel_manifest_includes_svg_png_and_ico_resources() -> None:
    pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert '[tool.setuptools.package-data]' in pyproject
    assert 'riluma_desktop = ["assets/*.svg", "assets/*.png", "assets/*.ico"]' in pyproject


def test_pyinstaller_bundles_assets_and_uses_windows_ico_by_default() -> None:
    source = (ROOT / "build.py").read_text(encoding="utf-8")
    assert '"--add-data", f"{DESKTOP_ASSETS}{os.pathsep}riluma_desktop/assets"' in source
    assert 'if build_icon is None and os.name == "nt":' in source
    assert 'build_icon = DEFAULT_WINDOWS_ICON' in source
    assert "write_linux_desktop_installer" not in source


def test_linux_distribution_has_separate_flatpak_and_appimage_scripts() -> None:
    linux_packaging = ROOT / "packaging" / "linux"
    assert not (ROOT / "compilar_linux.sh").exists()
    assert not (linux_packaging / "build-linux.sh").exists()
    assert (linux_packaging / "build-flatpak.sh").is_file()
    assert (linux_packaging / "build-appimage.sh").is_file()
    assert (linux_packaging / "lib" / "common.sh").is_file()
    assert (linux_packaging / "flatpak" / "io.riluma.Riluma.yml").is_file()
    assert (linux_packaging / "appimage" / "AppRun").is_file()

    flatpak_build = (linux_packaging / "build-flatpak.sh").read_text(encoding="utf-8")
    assert "flatpak-builder" in flatpak_build
    assert "build-bundle" in flatpak_build
    assert "podman" not in flatpak_build

    appimage_build = (linux_packaging / "build-appimage.sh").read_text(encoding="utf-8")
    assert "podman" in appimage_build or "docker" in appimage_build
    assert "Riluma-x86_64.AppImage" in appimage_build
    assert "flatpak-builder" not in appimage_build

    common_build = (linux_packaging / "lib" / "common.sh").read_text(encoding="utf-8")
    assert 'RILUMA_FFMPEG_RELEASE_TAG="autobuild-2026-12-02-15-56"' in common_build
    assert 'RILUMA_FFMPEG_ASSET_NAME="ffmpeg-N-129461-ga2c031c450-linux64-gpl.tar.xz"' in common_build
    assert 'RILUMA_FFMPEG_CHECKSUMS_NAME="checksums.sha256"' in common_build
    assert 'filename == asset' in common_build
    assert '[[ "$actual_hash" != "$expected_hash" ]]' in common_build

    appimage_builder = (linux_packaging / "appimage" / "build-in-container.sh").read_text(encoding="utf-8")
    assert "download_verified_tool" in appimage_builder
    assert "LINUXDEPLOY_SHA256=" in appimage_builder
    assert "LINUXDEPLOY_QT_SHA256=" not in appimage_builder
    assert 'download_verified_tool "linuxdeploy-plugin-qt' not in appimage_builder
    assert "--plugin qt" not in appimage_builder
    assert "APPIMAGETOOL_SHA256=" in appimage_builder


def test_linux_launchers_require_bundled_media_tools() -> None:
    flatpak_launcher = (ROOT / "packaging" / "linux" / "flatpak" / "launcher.sh").read_text(encoding="utf-8")
    appimage_launcher = (ROOT / "packaging" / "linux" / "appimage" / "AppRun").read_text(encoding="utf-8")
    assert "RILUMA_REQUIRE_BUNDLED_MEDIA=1" in flatpak_launcher
    assert "RILUMA_REQUIRE_BUNDLED_MEDIA=1" in appimage_launcher
    assert 'export LD_LIBRARY_PATH="$BUNDLE_LIB/torch/lib:$BUNDLE_LIB/av.libs:$BUNDLE_LIB:$HERE/usr/lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"' in appimage_launcher


def test_brand_icon_is_left_of_name_with_compact_spacing_and_no_layout_rework() -> None:
    source = (ROOT / "src" / "riluma_desktop" / "main.py").read_text(encoding="utf-8")
    assert 'brand_row = QHBoxLayout()' in source
    assert 'brand_row.setContentsMargins(0, 0, 0, 0)' in source
    assert 'brand_row.setSpacing(10)' in source
    assert 'brand_icon.setFixedSize(40, 40)' in source
    assert 'brand_row.addWidget(brand_icon, 0, Qt.AlignmentFlag.AlignVCenter)' in source
    assert 'brand_row.addWidget(brand, 0, Qt.AlignmentFlag.AlignVCenter)' in source
    assert 'root.addLayout(brand_row)' in source
    assert 'QLabel#brandIcon' in source
    # The rest of the original UX remains in the same vertical layout and order.
    assert 'root.setContentsMargins(26, 24, 26, 20)' in source
    assert 'subtitle = QLabel("Generador inteligente de videos cortos para Instagram, Facebook y YouTube.")' in source
    assert 'QTableWidget(0, 2)' in source
    assert 'self.generate_button = QPushButton("Generar video")' in source
