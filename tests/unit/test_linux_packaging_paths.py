from pathlib import Path


REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
LINUX_PACKAGING = REPOSITORY_ROOT / "packaging" / "linux"


def test_linux_distribution_uses_two_independent_entrypoints() -> None:
    flatpak_script = LINUX_PACKAGING / "build-flatpak.sh"
    appimage_script = LINUX_PACKAGING / "build-appimage.sh"
    common_library = LINUX_PACKAGING / "lib" / "common.sh"

    assert flatpak_script.is_file()
    assert appimage_script.is_file()
    assert common_library.is_file()
    assert not (LINUX_PACKAGING / "build-linux.sh").exists()
    assert (REPOSITORY_ROOT / "build.py").is_file()

    flatpak_source = flatpak_script.read_text(encoding="utf-8")
    appimage_source = appimage_script.read_text(encoding="utf-8")
    assert "flatpak-builder" in flatpak_source
    assert "build-bundle" in flatpak_source
    assert "podman" in appimage_source or "docker" in appimage_source
    assert "Riluma-x86_64.AppImage" in appimage_source
    assert "build-linux.sh" not in flatpak_source + appimage_source


def test_linux_shared_builder_resolves_project_root_and_pins_ffmpeg() -> None:
    common_source = (LINUX_PACKAGING / "lib" / "common.sh").read_text(encoding="utf-8")

    assert 'RILUMA_PROJECT_ROOT="$(cd -- "$script_dir/../.." && pwd -P)"' in common_source
    assert 'RILUMA_FFMPEG_RELEASE_TAG="autobuild-2026-12-02-15-56"' in common_source
    assert 'RILUMA_FFMPEG_ASSET_NAME="ffmpeg-N-129461-ga2c031c450-linux64-gpl.tar.xz"' in common_source
    assert 'RILUMA_FFMPEG_CHECKSUMS_NAME="checksums.sha256"' in common_source
    assert 'filename == asset' in common_source
    assert '[[ "$actual_hash" != "$expected_hash" ]]' in common_source
    assert "tar --warning=no-timestamp" in common_source
    assert 'RILUMA_BUILD_WORKDIR:-$default_work_parent/riluma-linux-build-${UID}' in common_source


def test_flatpak_script_uses_a_local_state_directory_on_the_workspace_filesystem() -> None:
    flatpak_source = (LINUX_PACKAGING / "build-flatpak.sh").read_text(encoding="utf-8")

    assert 'FLATPAK_STATE_DIR="$RILUMA_WORK_ROOT/flatpak-state"' in flatpak_source
    assert 'FLATPAK_BUILD_DIR="$RILUMA_WORK_ROOT/flatpak-build"' in flatpak_source
    assert '--state-dir="$FLATPAK_STATE_DIR"' in flatpak_source
    assert "state_device=\"$(stat -c '%d' \"$FLATPAK_STATE_DIR\")\"" in flatpak_source
    assert "target_device=\"$(stat -c '%d' \"$FLATPAK_BUILD_DIR\")\"" in flatpak_source
    assert '"$RILUMA_SOURCE_STAGE/packaging/linux/flatpak/$RILUMA_APP_ID.yml"' in flatpak_source


def test_appimage_script_builds_only_inside_ubuntu_container() -> None:
    appimage_source = (LINUX_PACKAGING / "build-appimage.sh").read_text(encoding="utf-8")
    dockerfile = (LINUX_PACKAGING / "appimage" / "Dockerfile").read_text(encoding="utf-8")

    assert 'APPIMAGE_BUILDER_IMAGE="riluma-appimage-builder:ubuntu-22.04"' in appimage_source
    assert '"$CONTAINER_ENGINE" build' in appimage_source
    assert '"$CONTAINER_ENGINE" "${container_arguments[@]}" "$APPIMAGE_BUILDER_IMAGE"' in appimage_source
    assert "RILUMA_SKIP_TESTS=$RILUMA_SKIP_TESTS" in appimage_source
    assert "Riluma-x86_64.AppImage" in appimage_source
    assert "libwayland-cursor0" in dockerfile
    assert "libgtk-3-0" in dockerfile
    assert "libswresample" not in dockerfile  # PyAV trae la biblioteca en av.libs.

    appimage_builder = (LINUX_PACKAGING / "appimage" / "build-in-container.sh").read_text(encoding="utf-8")
    app_run = (LINUX_PACKAGING / "appimage" / "AppRun").read_text(encoding="utf-8")
    assert 'AV_LIB_DEST="$APPDIR/usr/lib/riluma/_internal/av.libs"' in appimage_builder
    assert 'libswresample-*.so*' in appimage_builder
    assert 'TORCH_LIB_DIR="$BUNDLE_INTERNAL/torch/lib"' in appimage_builder
    assert '[[ -f "$TORCH_LIB_DIR/libtorch.so" ]]' in appimage_builder
    assert 'LD_LIBRARY_PATH="$TORCH_LIB_DIR:$AV_LIB_DIR:$BUNDLE_INTERNAL' in appimage_builder
    assert 'QT_PLUGIN_DIR="$BUNDLE_INTERNAL/PySide6/Qt/plugins"' in appimage_builder
    assert 'platforms/libqxcb.so' in appimage_builder
    assert 'platforms/libqwayland.so' in appimage_builder
    assert '--plugin qt' not in appimage_builder
    assert 'download_verified_tool "linuxdeploy-plugin-qt' not in appimage_builder
    assert 'rm -f "$TOOLS_ROOT/linuxdeploy-plugin-qt-x86_64.AppImage"' in appimage_builder
    assert '"$BUNDLE_LIB/torch/lib:$BUNDLE_LIB/av.libs:$BUNDLE_LIB:' in app_run


def test_linux_entrypoints_share_only_one_ffmpeg_preparation_implementation() -> None:
    for script_name in ("build-flatpak.sh", "build-appimage.sh"):
        script = (LINUX_PACKAGING / script_name).read_text(encoding="utf-8")
        assert "source \"$SCRIPT_DIR/lib/common.sh\"" in script
        assert "riluma_prepare_ffmpeg" in script
        assert "riluma_stage_sources" in script


def test_both_linux_entrypoints_support_skip_tests_and_help() -> None:
    for script_name in ("build-flatpak.sh", "build-appimage.sh"):
        script = (LINUX_PACKAGING / script_name).read_text(encoding="utf-8")
        assert "--skip-tests" in script
        assert "riluma_parse_skip_tests" in script
    common_source = (LINUX_PACKAGING / "lib" / "common.sh").read_text(encoding="utf-8")
    assert "-h|--help" in common_source


def test_flatpak_manifest_source_points_to_staged_project_root() -> None:
    manifest = LINUX_PACKAGING / "flatpak" / "io.riluma.Riluma.yml"
    content = manifest.read_text(encoding="utf-8")

    assert "path: ../../.." in content
