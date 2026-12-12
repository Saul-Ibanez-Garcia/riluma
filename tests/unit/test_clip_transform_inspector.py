from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QPixmap
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from riluma_backend.domain.timeline_models import (
    TimelineAsset,
    TimelineDocument,
)
from riluma_desktop.editor_window import (
    RilumaEditorWindow,
    TransformHandlesOverlay,
)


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



def build_transform_overlay(qapp):
    window = build_window_with_selected_clip()
    clip = window._selected_clip()
    assert clip is not None
    overlay = TransformHandlesOverlay()
    overlay.resize(640, 360)
    overlay.set_state(
        clip.clip_id,
        clip.transform_at(0.0),
        window.timeline_document.width,
        window.timeline_document.height,
        enabled=True,
    )
    overlay.transform_committed.connect(window._apply_monitor_transform)
    overlay.show()
    qapp.processEvents()
    return window, overlay


def test_monitor_handles_drag_clip_position(qapp):
    window, overlay = build_transform_overlay(qapp)
    try:
        center = overlay._center_point().toPoint()
        QTest.mousePress(overlay, Qt.MouseButton.LeftButton, pos=center)
        target = center + QPoint(30, 15)
        QTest.mouseMove(overlay, target, 20)
        QTest.mouseRelease(overlay, Qt.MouseButton.LeftButton, pos=target)

        clip = window._selected_clip()
        assert clip is not None
        assert clip.position_x > 0
        assert clip.position_y > 0
        assert window._editor.can_undo
    finally:
        overlay.close()
        window.close()


def test_monitor_corner_handle_changes_clip_scale(qapp):
    window, overlay = build_transform_overlay(qapp)
    try:
        center = overlay._center_point()
        corner = overlay._corners()[2]
        target = QPoint(
            round(center.x() + (corner.x() - center.x()) * 1.2),
            round(center.y() + (corner.y() - center.y()) * 1.2),
        )
        start = corner.toPoint()
        QTest.mousePress(overlay, Qt.MouseButton.LeftButton, pos=start)
        QTest.mouseMove(overlay, target, 20)
        QTest.mouseRelease(overlay, Qt.MouseButton.LeftButton, pos=target)

        clip = window._selected_clip()
        assert clip is not None
        assert clip.scale_x == pytest.approx(1.2, abs=0.03)
        assert clip.scale_y == pytest.approx(1.2, abs=0.03)
    finally:
        overlay.close()
        window.close()


def test_monitor_rotation_handle_rotates_clip(qapp):
    window, overlay = build_transform_overlay(qapp)
    try:
        start = overlay._rotation_handle().toPoint()
        center = overlay._center_point()
        import math

        radius = math.hypot(start.x() - center.x(), start.y() - center.y())
        angle = math.atan2(start.y() - center.y(), start.x() - center.x())
        target = QPoint(
            round(center.x() + radius * math.cos(angle + math.radians(35))),
            round(center.y() + radius * math.sin(angle + math.radians(35))),
        )
        QTest.mousePress(overlay, Qt.MouseButton.LeftButton, pos=start)
        QTest.mouseMove(overlay, target, 20)
        QTest.mouseRelease(overlay, Qt.MouseButton.LeftButton, pos=target)

        clip = window._selected_clip()
        assert clip is not None
        assert clip.rotation_degrees == pytest.approx(35.0, abs=2.0)
    finally:
        overlay.close()
        window.close()


def test_monitor_handles_edit_the_current_keyframe(qapp):
    window = build_window_with_selected_clip()
    try:
        window._add_current_keyframe()
        window._playhead_seconds = 4.0
        window._refresh_transform_inspector()
        window._add_current_keyframe()

        window._playhead_seconds = 2.0
        window._refresh_transform_inspector()
        window._apply_monitor_transform(
            "clip-1", 80.0, -25.0, 1.4, 0.8, 15.0,
        )

        clip = window._selected_clip()
        assert clip is not None
        frame = next(item for item in clip.keyframes if item.time_seconds == 2.0)
        assert (
            frame.position_x, frame.position_y,
            frame.scale_x, frame.scale_y, frame.rotation_degrees,
        ) == (80.0, -25.0, 1.4, 0.8, 15.0)
        assert len(clip.keyframes) == 3
        assert window._editor.can_undo
    finally:
        window.close()


def test_monitor_handles_are_hidden_for_locked_tracks(qapp):
    window = build_window_with_selected_clip()
    try:
        from dataclasses import replace
        from riluma_backend.application.timeline_editor import TimelineEditor

        locked_track = replace(window.timeline_document.tracks[0], locked=True)
        locked_document = replace(
            window.timeline_document,
            tracks=(locked_track, *window.timeline_document.tracks[1:]),
        )
        window._editor = TimelineEditor(locked_document)
        window._refresh_timeline()

        assert not window.transform_overlay.isVisible()
        before = window._selected_clip()
        window._apply_monitor_transform(
            "clip-1", 50.0, 0.0, 1.5, 1.0, 0.0,
        )
        assert window._selected_clip() == before
    finally:
        window.close()



def test_monitor_drag_survives_inspector_refresh(qapp):
    window, overlay = build_transform_overlay(qapp)
    try:
        center = overlay._center_point().toPoint()
        QTest.mousePress(overlay, Qt.MouseButton.LeftButton, pos=center)
        clip = window._selected_clip()
        assert clip is not None
        overlay.set_state(
            clip.clip_id,
            clip.transform_at(0.0),
            window.timeline_document.width,
            window.timeline_document.height,
            media_width=1920,
            media_height=1080,
            enabled=True,
        )
        target = center + QPoint(24, 12)
        QTest.mouseMove(overlay, target, 20)
        QTest.mouseRelease(overlay, Qt.MouseButton.LeftButton, pos=target)

        updated = window._selected_clip()
        assert updated is not None
        assert updated.position_x > 0
        assert updated.position_y > 0
    finally:
        overlay.close()
        window.close()



def build_live_monitor_window(qapp):
    window = RilumaEditorWindow()
    asset = TimelineAsset(
        "asset-live", "/media/live-frame.png", "image", 5.0,
        width=1920, height=1080,
    )
    window._editor.add_asset(asset)
    clip = window._editor.insert_clip(
        "video-1", asset.asset_id, 0.0, 0.0, 5.0,
        clip_id="live-clip",
    )
    window._selected_clip_id = clip.clip_id
    pixmap = QPixmap(1920, 1080)
    pixmap.fill(Qt.GlobalColor.white)
    window._set_monitor_source(
        "image", 1920, 1080,
        asset_id=asset.asset_id,
        pixmap=pixmap,
    )
    window._refresh_timeline()
    window.show()
    qapp.processEvents()
    return window


def test_monitor_transform_updates_graphics_item_without_rendering(qapp, monkeypatch):
    window = build_live_monitor_window(qapp)
    try:
        calls = []
        monkeypatch.setattr(
            window,
            "_prepare_timeline_preview",
            lambda: calls.append("render"),
        )
        before = window._selected_clip()
        assert before is not None

        window._preview_monitor_transform(
            "live-clip", 90.0, -35.0, 1.5, 0.75, 24.0,
        )

        after = window._selected_clip()
        assert after == before
        assert window.image_item.isVisible()
        assert window.image_item.pos().x() == pytest.approx(
            window.timeline_document.width / 2.0 + 90.0,
        )
        assert window.image_item.pos().y() == pytest.approx(
            window.timeline_document.height / 2.0 - 35.0,
        )
        assert window.image_item.rotation() == pytest.approx(24.0)
        assert window.image_item.transform().m11() == pytest.approx(1.5)
        assert window.image_item.transform().m22() == pytest.approx(0.75)
        assert calls == []
    finally:
        window.close()


def test_monitor_drag_updates_preview_before_committing_document(qapp):
    window = build_live_monitor_window(qapp)
    try:
        before = window._selected_clip()
        assert before is not None
        center = window.transform_overlay._center_point().toPoint()
        QTest.mousePress(
            window.transform_overlay,
            Qt.MouseButton.LeftButton,
            pos=center,
        )
        target = center + QPoint(36, 18)
        QTest.mouseMove(window.transform_overlay, target, 20)

        live_position = window.image_item.pos()
        unchanged = window._selected_clip()
        assert unchanged == before
        assert live_position.x() > window.timeline_document.width / 2.0
        assert live_position.y() > window.timeline_document.height / 2.0

        QTest.mouseRelease(
            window.transform_overlay,
            Qt.MouseButton.LeftButton,
            pos=target,
        )
        committed = window._selected_clip()
        assert committed is not None
        assert committed.position_x > 0
        assert committed.position_y > 0
        assert window._editor.can_undo
    finally:
        window.close()


def test_live_monitor_evaluates_keyframes_at_the_current_playhead(qapp):
    window = build_live_monitor_window(qapp)
    try:
        window._editor.set_clip_keyframe(
            "live-clip", 0.0, position_x=0.0, scale_x=1.0,
        )
        window._editor.set_clip_keyframe(
            "live-clip", 4.0, position_x=120.0, scale_x=2.0,
        )
        window._playhead_seconds = 2.0

        selected = window._selected_clip()
        assert selected is not None
        assert selected.transform_at(2.0).position_x == pytest.approx(60.0)
        assert window._monitor_source_type == "image"
        assert window._monitor_asset_id == selected.asset_id
        assert window.preview_stack.currentWidget() is window.video_widget
        assert window._active_monitor_item() is window.image_item
        assert not window.transform_overlay.is_dragging

        window._refresh_transform_inspector()

        assert window.position_x_spin.value() == pytest.approx(60.0)
        assert window.image_item.pos().x() == pytest.approx(
            window.timeline_document.width / 2.0 + 60.0,
        )
        assert window.image_item.transform().m11() == pytest.approx(1.5)
    finally:
        window.close()


def test_composite_monitor_hides_individual_clip_handles(qapp):
    window = build_live_monitor_window(qapp)
    try:
        window._preview_mode = True
        window._monitor_asset_id = ""
        window._refresh_transform_inspector()

        assert not window.transform_overlay.isVisible()
        assert window.image_item.isVisible()
    finally:
        window.close()

def test_audio_inspector_edits_clip_track_volume_fades_and_automation(qapp):
    window = build_window_with_selected_clip()
    try:
        assert window.audio_volume_spin.isEnabled()
        assert window.audio_track_volume_spin.isEnabled()
        assert window.audio_fade_in_spin.isEnabled()
        assert window.audio_fade_out_spin.isEnabled()

        window.audio_volume_spin.setValue(55.0)
        window.audio_fade_in_spin.setValue(0.5)
        window.audio_fade_out_spin.setValue(1.0)
        window._apply_clip_audio()

        clip = window._selected_clip()
        track, _ = window._find_clip("clip-1")
        assert clip is not None and track is not None
        assert clip.volume == pytest.approx(0.55)
        assert clip.fade_in_seconds == pytest.approx(0.5)
        assert clip.fade_out_seconds == pytest.approx(1.0)

        window.audio_track_volume_spin.setValue(65.0)
        window._apply_track_audio_volume()
        track, _ = window._find_clip("clip-1")
        assert track.volume == pytest.approx(0.65)

        window.audio_volume_spin.setValue(80.0)
        window._add_current_audio_keyframe()
        window._playhead_seconds = 4.0
        window._refresh_transform_inspector()
        window.audio_volume_spin.setValue(20.0)
        window._add_current_audio_keyframe()

        clip = window._selected_clip()
        assert clip is not None
        assert len(clip.audio_keyframes) == 2
        assert clip.audio_volume_at(2.0) == pytest.approx(0.5)
        assert window.audio_keyframe_count_label.text().startswith("2 punto")
        assert window._editor.can_undo
    finally:
        window.close()

def test_audio_inspector_exposes_processing_and_music_ducking(qapp, tmp_path):
    window = build_window_with_selected_clip()
    try:
        assert window.audio_normalize_check.isEnabled()
        assert window.audio_noise_reduction_spin.isEnabled()
        assert window.audio_separate_voice_button.isEnabled()

        model = tmp_path / "voice.rnnn"
        model.write_bytes(b"model")
        window.audio_normalize_check.setChecked(True)
        window.audio_target_lufs_spin.setValue(-14.5)
        window.audio_noise_reduction_spin.setValue(45.0)
        window.voice_denoise_model_edit.setText(str(model))
        window._apply_clip_audio()

        clip = window._selected_clip()
        assert clip is not None
        assert clip.audio_normalize is True
        assert clip.audio_target_lufs == pytest.approx(-14.5)
        assert clip.audio_noise_reduction == pytest.approx(0.45)
        assert clip.voice_denoise_model_path == str(model)

        music_index = window.audio_role_combo.findData("music")
        window.audio_role_combo.setCurrentIndex(music_index)
        assert window.audio_ducking_check.isEnabled()
        window.audio_ducking_check.setChecked(True)
        window.audio_ducking_threshold_spin.setValue(0.04)
        window.audio_ducking_ratio_spin.setValue(6.0)
        window.audio_ducking_attack_spin.setValue(35.0)
        window.audio_ducking_release_spin.setValue(650.0)
        window.audio_ducking_attenuation_spin.setValue(15.0)
        window._apply_track_audio_routing()

        track, _clip = window._find_clip("clip-1")
        assert track is not None
        assert track.audio_role == "music"
        assert track.ducking_enabled is True
        assert track.ducking_threshold == pytest.approx(0.04)
        assert track.ducking_ratio == pytest.approx(6.0)
        assert track.ducking_attack_ms == 35
        assert track.ducking_release_ms == 650
        assert track.ducking_attenuation_db == pytest.approx(15.0)
        assert window._editor.can_undo
    finally:
        window.close()
