from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtWidgets import QApplication

from riluma_backend.domain.timeline_models import (
    TimelineAsset,
    TimelineDocument,
)
from riluma_desktop.editor_window import RilumaEditorWindow


@pytest.fixture(scope="module")
def qapp():
    application = QApplication.instance() or QApplication([])
    yield application


def build_window_with_selected_clip():
    window = RilumaEditorWindow()
    window.player = None
    window.video_widget = None
    asset = TimelineAsset(
        "asset-1", "/media/clip.mp4", "video", 10.0,
        width=1920, height=1080, frame_rate=30.0,
    )
    window._editor.add_asset(asset)
    window._editor.insert_clip(
        "video-1", "asset-1", 0.0, 0.0, 8.0, clip_id="clip-1",
    )
    window._selected_clip_id = "clip-1"
    window._refresh_timeline()
    return window


def test_inspector_edits_and_undoes_clip_transform(qapp):
    window = build_window_with_selected_clip()
    try:
        assert window.position_x_spin.isEnabled()
        assert window.scale_x_spin.value() == 100.0
        assert window.opacity_spin.value() == 100.0

        window.position_x_spin.setValue(135.0)
        window.position_y_spin.setValue(-40.0)
        window.scale_x_spin.setValue(150.0)
        window.scale_y_spin.setValue(80.0)
        window.rotation_spin.setValue(25.0)
        window.opacity_spin.setValue(65.0)
        window._apply_clip_transform()

        clip = window._selected_clip()
        assert clip is not None
        assert (
            clip.position_x,
            clip.position_y,
            clip.scale_x,
            clip.scale_y,
            clip.rotation_degrees,
            clip.opacity,
        ) == (135.0, -40.0, 1.5, 0.8, 25.0, 0.65)
        assert window._editor.can_undo

        window._undo()
        restored = window._selected_clip()
        assert restored is not None
        assert (
            restored.position_x,
            restored.position_y,
            restored.scale_x,
            restored.scale_y,
            restored.rotation_degrees,
            restored.opacity,
        ) == (0.0, 0.0, 1.0, 1.0, 0.0, 1.0)
    finally:
        window.close()


def test_inspector_is_disabled_without_a_visual_clip(qapp):
    window = RilumaEditorWindow()
    try:
        for spin in window._transform_spins:
            assert not spin.isEnabled()
        assert not window.reset_transform_button.isEnabled()
    finally:
        window.close()


def test_reset_button_restores_default_transform_values(qapp):
    window = build_window_with_selected_clip()
    try:
        window._editor.set_clip_transform(
            "clip-1",
            position_x=50,
            position_y=30,
            scale_x=1.5,
            scale_y=1.5,
            rotation_degrees=90,
            opacity=0.4,
        )
        window._refresh_timeline()

        window._reset_selected_clip_transform()

        clip = window._selected_clip()
        assert clip is not None
        assert (
            clip.position_x, clip.position_y,
            clip.scale_x, clip.scale_y,
            clip.rotation_degrees, clip.opacity,
        ) == (0.0, 0.0, 1.0, 1.0, 0.0, 1.0)
    finally:
        window.close()


def test_inspector_creates_interpolated_keyframes_and_removes_them(qapp):
    window = build_window_with_selected_clip()
    try:
        window._add_current_keyframe()
        assert len(window._selected_clip().keyframes) == 1

        window._playhead_seconds = 4.0
        window._refresh_transform_inspector()
        window.position_x_spin.setValue(120.0)
        window._apply_clip_transform()

        clip = window._selected_clip()
        assert clip is not None
        assert len(clip.keyframes) == 2
        assert clip.transform_at(2.0).position_x == pytest.approx(60.0)
        assert window.keyframe_count_label.text().startswith("2 fotograma")

        window._remove_current_keyframe()
        clip = window._selected_clip()
        assert clip is not None
        assert len(clip.keyframes) == 1
        assert clip.keyframes[0].time_seconds == 0.0
    finally:
        window.close()


def test_reset_transform_removes_animation_too(qapp):
    window = build_window_with_selected_clip()
    try:
        window._add_current_keyframe()
        window._playhead_seconds = 2.0
        window._refresh_transform_inspector()
        window.position_x_spin.setValue(100.0)
        window._apply_clip_transform()

        window._reset_selected_clip_transform()
        clip = window._selected_clip()
        assert clip is not None
        assert clip.keyframes == ()
        assert clip.position_x == 0.0
    finally:
        window.close()



def test_inspector_selects_easing_for_current_keyframe(qapp):
    window = build_window_with_selected_clip()
    try:
        window._add_current_keyframe()
        window._playhead_seconds = 4.0
        window._refresh_transform_inspector()
        window.position_x_spin.setValue(120.0)
        window._apply_clip_transform()

        window._playhead_seconds = 0.0
        window._refresh_transform_inspector()
        assert window.keyframe_interpolation_combo.isEnabled()

        index = window.keyframe_interpolation_combo.findData("ease_in_out")
        window.keyframe_interpolation_combo.setCurrentIndex(index)

        clip = window._selected_clip()
        assert clip is not None
        assert clip.keyframes[0].interpolation == "ease_in_out"
        assert clip.transform_at(1.0).position_x == pytest.approx(15.0)
    finally:
        window.close()
