from __future__ import annotations

import os
import tempfile
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QPoint, QUrl, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel

from project_recovery import ProjectRecoveryService

from riluma_backend.domain.timeline_models import (
    TimelineAsset,
    TimelineClip,
    TimelineDocument,
    TimelineTrack,
)
from riluma_desktop import editor_window, preview_worker
from riluma_desktop.editor_window import RilumaEditorWindow, TimelineCanvas


@pytest.fixture(scope="module")
def qapp():
    application = QApplication.instance() or QApplication([])
    yield application


class FakePlayer:
    def __init__(self):
        self.source = QUrl()
        self.position = 0
        self.stopped = False

    def stop(self):
        self.stopped = True

    def pause(self):
        self.stopped = True

    def play(self):
        self.stopped = False

    def setSource(self, source):
        self.source = source

    def setPosition(self, position):
        self.position = position


def add_video_clip(window: RilumaEditorWindow, tmp_path: Path) -> None:
    source = tmp_path / "preview-source.mp4"
    source.write_bytes(b"video")
    asset = TimelineAsset("video", str(source), "video", 10.0)
    window._editor.add_asset(asset)
    window._editor.insert_clip("video-1", "video", 0.0, 0.0, 10.0)
    window._refresh_timeline()


def test_preview_action_builds_then_loads_a_composite_monitor(
    qapp, monkeypatch, tmp_path: Path,
):
    window = RilumaEditorWindow()
    window.player = FakePlayer()
    window.video_widget = QLabel()
    window.preview_stack.addWidget(window.video_widget)
    add_video_clip(window, tmp_path)

    def fake_preview(document, destination, **kwargs):
        kwargs["progress_callback"](80, "Composición lista…")
        return Path(destination)

    monkeypatch.setattr(
        preview_worker, "render_timeline_preview", fake_preview,
    )

    window._prepare_timeline_preview()
    worker = window._preview_worker
    assert worker is not None
    assert worker.wait(5000)
    qapp.processEvents()

    assert window._preview_mode is True
    assert window._preview_document == window.timeline_document
    assert window._preview_path.endswith("montaje-preview.mp4")
    assert window.player.source == QUrl.fromLocalFile(window._preview_path)
    assert window.preview_button.text() == "Actualizar previsualización"

    window.close()


def test_composite_preview_seeks_and_updates_the_timeline_playhead(qapp, tmp_path: Path):
    window = RilumaEditorWindow()
    window.player = FakePlayer()
    add_video_clip(window, tmp_path)
    window._preview_mode = True

    window._on_player_position(6500)

    assert window._playhead_seconds == 6.5
    assert "00:00:06" in window.time_label.text()

    window._seek_timeline(2.25)

    assert window.player.position == 2250
    assert window._playhead_seconds == 2.25

    window.close()


def test_editing_invalidates_cached_composite_preview(qapp, tmp_path: Path):
    window = RilumaEditorWindow()
    window.player = FakePlayer()
    cache = tempfile.TemporaryDirectory(prefix="riluma-preview-test-")
    cache_path = Path(cache.name)
    window._preview_temp_dir = cache
    window._preview_path = str(cache_path / "montaje-preview.mp4")
    window._preview_mode = True

    window._invalidate_timeline_preview()

    assert window._preview_mode is False
    assert window._preview_path == ""
    assert window.player.stopped is True
    assert not cache_path.exists()

    window.close()


def test_live_monitor_composes_multiple_tracks_and_updates_inspector_edits(
    qapp, tmp_path: Path,
):
    from PySide6.QtGui import QImage
    from PySide6.QtWidgets import QGraphicsPixmapItem

    window = RilumaEditorWindow()
    first_path = tmp_path / "first-layer.png"
    second_path = tmp_path / "second-layer.png"
    first_image = QImage(120, 60, QImage.Format.Format_ARGB32)
    second_image = QImage(80, 80, QImage.Format.Format_ARGB32)
    first_image.fill(0xFFFF0000)
    second_image.fill(0xFF00FF00)
    assert first_image.save(str(first_path))
    assert second_image.save(str(second_path))

    try:
        assert window._live_compositor is not None
        window._editor.add_asset(
            TimelineAsset("first", str(first_path), "image", 5.0, 120, 60)
        )
        window._editor.add_asset(
            TimelineAsset("second", str(second_path), "image", 5.0, 80, 80)
        )
        first_clip = window._editor.insert_clip(
            "video-1", "first", 0.0, 0.0, 4.0, clip_id="first-clip",
        )
        overlay_track = window._editor.add_track("Superposición 1", "overlay")
        window._editor.insert_clip(
            overlay_track.track_id, "second", 0.0, 0.0, 4.0,
            clip_id="second-clip",
        )
        window._selected_clip_id = first_clip.clip_id
        window._playhead_seconds = 1.0
        window._refresh_timeline()

        window.preview_button.click()

        assert window._live_compositor_mode is True
        assert window.preview_stack.currentWidget() is window.video_widget
        visible_layers = [
            item for item in window.monitor_scene.items()
            if isinstance(item, QGraphicsPixmapItem) and item.isVisible()
        ]
        assert len(visible_layers) == 2
        assert window._live_compositor.is_clip_active("first-clip")

        window.position_x_spin.setValue(95.0)
        window.opacity_spin.setValue(55.0)
        window._apply_clip_transform()

        updated = window._live_compositor._layers["first-clip"].item
        assert updated is not None
        assert updated.pos().x() == pytest.approx(
            window.timeline_document.width / 2.0 + 95.0,
        )
        assert updated.opacity() == pytest.approx(0.55)

        window._seek_timeline(4.5)
        assert not window._live_compositor.is_clip_active("first-clip")
        assert not window._live_compositor._layers["first-clip"].item.isVisible()
    finally:
        window.close()



def _make_snapping_canvas(qapp, *, playhead: float = 0.0):
    clip = TimelineClip(
        "clip-a", "video", "video-1",
        2.0, 0.0, 2.0,
    )
    anchor = TimelineClip(
        "clip-b", "video", "video-1",
        5.0, 2.0, 3.0,
    )
    asset = TimelineAsset("video", "/tmp/video.mp4", "video", 10.0)
    track = TimelineTrack(
        "video-1", "Vídeo 1", "video", 0,
        clips=(clip, anchor),
    )
    document = TimelineDocument(
        "Ajuste magnético",
        assets=(asset,),
        tracks=(track,),
    )
    canvas = TimelineCanvas()
    canvas.set_state(
        document,
        playhead_seconds=playhead,
        pixels_per_second=20.0,
    )
    canvas.resize(900, 160)
    canvas.show()
    qapp.processEvents()
    canvas.repaint()
    return canvas


def test_timeline_magnetic_snap_aligns_moving_clip_edge_to_neighbor(qapp):
    canvas = _make_snapping_canvas(qapp)
    moves = []
    canvas.clip_move_requested.connect(
        lambda clip_id, start, track_id: moves.append((clip_id, start, track_id))
    )

    try:
        origin = QPoint(canvas.LABEL_WIDTH + 3 * 20, canvas.RULER_HEIGHT + 28)
        target = QPoint(origin.x() + 18, origin.y())
        QTest.mousePress(canvas, Qt.MouseButton.LeftButton, pos=origin)
        QTest.mouseMove(canvas, target)
        qapp.processEvents()

        assert canvas._snap_guide_seconds == pytest.approx(5.0)
        assert canvas._drag_delta_seconds == pytest.approx(1.0)

        QTest.mouseRelease(canvas, Qt.MouseButton.LeftButton, pos=target)
        assert moves == [("clip-a", 3.0, "video-1")]
    finally:
        canvas.close()


def test_timeline_magnetic_snap_can_align_to_playhead(qapp):
    canvas = _make_snapping_canvas(qapp, playhead=5.0)
    moves = []
    canvas.clip_move_requested.connect(
        lambda clip_id, start, track_id: moves.append((clip_id, start, track_id))
    )
    try:
        origin = QPoint(canvas.LABEL_WIDTH + 3 * 20, canvas.RULER_HEIGHT + 28)
        target = QPoint(origin.x() + 18, origin.y())
        QTest.mousePress(canvas, Qt.MouseButton.LeftButton, pos=origin)
        QTest.mouseMove(canvas, target)
        QTest.mouseRelease(canvas, Qt.MouseButton.LeftButton, pos=target)

        assert moves == [("clip-a", 3.0, "video-1")]
    finally:
        canvas.close()


def test_timeline_magnetic_snap_is_optional(qapp):
    canvas = _make_snapping_canvas(qapp)
    canvas.set_snap_enabled(False)
    moves = []
    canvas.clip_move_requested.connect(
        lambda clip_id, start, track_id: moves.append((clip_id, start, track_id))
    )
    try:
        origin = QPoint(canvas.LABEL_WIDTH + 3 * 20, canvas.RULER_HEIGHT + 28)
        target = QPoint(origin.x() + 18, origin.y())
        QTest.mousePress(canvas, Qt.MouseButton.LeftButton, pos=origin)
        QTest.mouseMove(canvas, target)
        QTest.mouseRelease(canvas, Qt.MouseButton.LeftButton, pos=target)

        assert moves == [("clip-a", pytest.approx(2.9), "video-1")]
    finally:
        canvas.close()


def test_timeline_magnetic_snap_applies_to_right_trim(qapp):
    canvas = _make_snapping_canvas(qapp)
    trims = []
    canvas.clip_trim_requested.connect(
        lambda clip_id, source_start, source_end:
        trims.append((clip_id, source_start, source_end))
    )
    try:
        right_edge = canvas.LABEL_WIDTH + 4 * 20
        origin = QPoint(right_edge - 2, canvas.RULER_HEIGHT + 28)
        target = QPoint(origin.x() + 16, origin.y())
        QTest.mousePress(canvas, Qt.MouseButton.LeftButton, pos=origin)
        QTest.mouseMove(canvas, target)
        qapp.processEvents()

        assert canvas._drag_mode == "trim_right"
        assert canvas._snap_guide_seconds == pytest.approx(5.0)
        assert canvas._drag_delta_seconds == pytest.approx(1.0)

        QTest.mouseRelease(canvas, Qt.MouseButton.LeftButton, pos=target)
        assert trims == [("clip-a", 0.0, 3.0)]
    finally:
        canvas.close()



def test_timeline_magnetic_snap_applies_to_left_trim(qapp):
    canvas = _make_snapping_canvas(qapp, playhead=2.5)
    trims = []
    canvas.clip_trim_requested.connect(
        lambda clip_id, source_start, source_end:
        trims.append((clip_id, source_start, source_end))
    )
    try:
        left_edge = canvas.LABEL_WIDTH + 2 * 20
        origin = QPoint(left_edge + 2, canvas.RULER_HEIGHT + 28)
        target = QPoint(origin.x() + 9, origin.y())
        QTest.mousePress(canvas, Qt.MouseButton.LeftButton, pos=origin)
        QTest.mouseMove(canvas, target)
        qapp.processEvents()

        assert canvas._drag_mode == "trim_left"
        assert canvas._snap_guide_seconds == pytest.approx(2.5)
        assert canvas._drag_delta_seconds == pytest.approx(0.5)

        QTest.mouseRelease(canvas, Qt.MouseButton.LeftButton, pos=target)
        assert trims == [("clip-a", 0.5, 2.0)]
    finally:
        canvas.close()


def test_timeline_marker_click_selects_marker_and_moves_playhead(qapp):
    from riluma_backend.domain.timeline_models import TimelineMarker

    asset = TimelineAsset("video", "/tmp/marker-video.mp4", "video", 12.0)
    clip = TimelineClip("clip", "video", "video-1", 0.0, 0.0, 12.0)
    track = TimelineTrack("video-1", "Vídeo 1", "video", 0, (clip,))
    marker = TimelineMarker("scene-1", 4.0, "Cambio de escena")
    document = TimelineDocument(
        "Marcadores",
        assets=(asset,),
        tracks=(track,),
        markers=(marker,),
    )
    canvas = TimelineCanvas()
    canvas.set_state(document, playhead_seconds=0.0, pixels_per_second=20.0)
    canvas.resize(900, 160)
    canvas.show()
    qapp.processEvents()
    canvas.repaint()
    selected = []
    positions = []
    canvas.marker_selected.connect(selected.append)
    canvas.playhead_changed.connect(positions.append)
    try:
        marker_point = QPoint(
            canvas.LABEL_WIDTH + int(marker.time_seconds * canvas.pixels_per_second),
            8,
        )
        QTest.mouseClick(canvas, Qt.MouseButton.LeftButton, pos=marker_point)
        assert selected == ["scene-1"]
        assert positions == [pytest.approx(4.0)]
    finally:
        canvas.close()


def test_editor_window_adds_and_deletes_marker_at_playhead(qapp, tmp_path: Path):
    window = RilumaEditorWindow(recovery_directory=tmp_path / "recovery")
    try:
        window._playhead_seconds = 0.0
        window._add_timeline_marker()

        assert len(window.timeline_document.markers) == 1
        marker = window.timeline_document.markers[0]
        assert marker.time_seconds == pytest.approx(0.0)
        assert marker.label == "Marcador 1"
        assert window._selected_marker_id == marker.marker_id
        assert window.delete_marker_button.isEnabled()

        window._delete_selected_marker()
        assert window.timeline_document.markers == ()
        assert window._selected_marker_id == ""
        assert not window.delete_marker_button.isEnabled()
    finally:
        window.close()


def test_editor_autosaves_and_restores_unsaved_marker_and_ui_state(
    qapp, monkeypatch, tmp_path: Path,
):
    from PySide6.QtWidgets import QMessageBox

    recovery_directory = tmp_path / "recovery"
    first = RilumaEditorWindow(recovery_directory=recovery_directory)
    try:
        marker = first._editor.add_marker(0.0, "Intro recuperable")
        first._selected_marker_id = marker.marker_id
        first._playhead_seconds = 0.0
        first.zoom_slider.setValue(47)
        first._autosave_project(force=True)
        autosave = recovery_directory / "session_autosave.json"
        assert autosave.is_file()
        assert ProjectRecoveryService.inspect_recovery(
            autosave,
            recovery_directory / "clean_exit.marker",
        ).available
    finally:
        first.close()

    monkeypatch.setattr(
        QMessageBox,
        "question",
        lambda *_args, **_kwargs: QMessageBox.StandardButton.Yes,
    )
    restored = RilumaEditorWindow(recovery_directory=recovery_directory)
    try:
        assert [marker.label for marker in restored.timeline_document.markers] == [
            "Intro recuperable",
        ]
        assert restored._selected_marker_id == marker.marker_id
        assert restored.zoom_slider.value() == 47
        assert restored._saved_session_signature == ""
        assert not (recovery_directory / "clean_exit.marker").exists()
    finally:
        restored.close()



def test_editor_creates_and_edits_title_clip_from_timeline_controls(
    qapp, monkeypatch, tmp_path: Path,
):
    window = RilumaEditorWindow(recovery_directory=tmp_path / "recovery")
    try:
        requested = {
            "text_content": "Título inicial",
            "font_family": "DejaVu Sans",
            "font_size": 68,
            "font_color": "#FFFFFF",
            "outline_color": "#000000",
            "outline_width": 3.0,
            "background_color": "",
            "alignment": "center",
        }
        monkeypatch.setattr(window, "_request_text_values", lambda *_a, **_k: dict(requested))
        monkeypatch.setattr(
            editor_window.QInputDialog,
            "getDouble",
            lambda *_a, **_k: (3.5, True),
        )

        window._add_text_clip("overlay")

        track, clip = window._find_clip(window._selected_clip_id)
        asset = next(item for item in window.timeline_document.assets if item.asset_id == clip.asset_id)
        assert track.kind == "overlay"
        video_track = next(item for item in window.timeline_document.tracks if item.kind == "video")
        assert track.order < video_track.order
        assert asset.media_type == "text"
        assert asset.text_content == "Título inicial"
        assert clip.duration == pytest.approx(3.5)
        assert clip.position_y == pytest.approx(-window.timeline_document.height * 0.16)
        assert window.edit_text_button.isEnabled()

        requested.update({
            "text_content": "Título editado",
            "font_size": 84,
            "font_color": "#FFCC00",
        })
        window._edit_selected_text_clip()

        updated = next(item for item in window.timeline_document.assets if item.asset_id == asset.asset_id)
        assert updated.text_content == "Título editado"
        assert updated.font_size == 84
        assert updated.font_color == "#FFCC00"
        assert window._editor.can_undo
    finally:
        window.close()



def test_editor_creates_edits_and_removes_crossfade_from_timeline_toolbar(
    qapp, monkeypatch, tmp_path: Path,
):
    window = RilumaEditorWindow(recovery_directory=tmp_path / "recovery")
    window.show()
    qapp.processEvents()
    try:
        source = tmp_path / "transition-source.mp4"
        source.write_bytes(b"video")
        asset = TimelineAsset("transition-video", str(source), "video", 10.0)
        window._editor.add_asset(asset)
        window._editor.insert_clip(
            "video-1", asset.asset_id, 0.0, 0.0, 3.0, clip_id="clip-a",
        )
        window._editor.insert_clip(
            "video-1", asset.asset_id, 3.0, 3.0, 6.0, clip_id="clip-b",
        )
        window._selected_clip_id = "clip-a"
        window._refresh_timeline()
        monkeypatch.setattr(
            editor_window.QInputDialog, "getDouble",
            lambda *_args, **_kwargs: (0.5, True),
        )

        window._add_transition_after_selected_clip()

        transition = window.timeline_document.transitions[0]
        incoming = window._find_clip("clip-b")[1]
        assert incoming.timeline_start == pytest.approx(2.5)
        assert transition.duration_seconds == pytest.approx(0.5)
        assert window.edit_transition_button.isEnabled()
        assert window.remove_transition_button.isEnabled()

        window._selected_transition_id = ""
        window.timeline.set_selected_transition("")
        window.timeline.update()
        qapp.processEvents()
        transition_rect = window.timeline._transition_rects[transition.transition_id]
        QTest.mouseClick(
            window.timeline,
            Qt.MouseButton.LeftButton,
            pos=transition_rect.center().toPoint(),
        )
        assert window._selected_transition_id == transition.transition_id

        monkeypatch.setattr(
            editor_window.QInputDialog, "getDouble",
            lambda *_args, **_kwargs: (1.0, True),
        )
        window._edit_selected_transition()
        assert window._find_clip("clip-b")[1].timeline_start == pytest.approx(2.0)

        window._remove_selected_transition()
        assert window.timeline_document.transitions == ()
        assert window._find_clip("clip-b")[1].timeline_start == pytest.approx(3.0)
        assert not window.remove_transition_button.isEnabled()
    finally:
        window.close()
