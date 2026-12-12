from __future__ import annotations

import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from riluma_desktop import editor_window
from riluma_desktop.editor_window import RilumaEditorWindow, TimelineCanvas
from riluma_backend.domain.timeline_visual_presets import CLIP_VISUAL_PRESETS
from riluma_backend.domain.timeline_models import (
    SpeedKeyframe, TimelineAsset, TimelineClip, TimelineDocument,
    TimelineTrack, TimelineEffect, TransformKeyframe,
)


@pytest.fixture(scope="module")
def qapp():
    application = QApplication.instance() or QApplication([])
    yield application


def test_editor_window_exposes_media_viewer_and_timeline(qapp):
    window = RilumaEditorWindow()

    assert window.timeline_document.name == "Proyecto sin título"
    assert {track.kind for track in window.timeline_document.tracks} == {"video", "audio"}
    assert window.media_list.count() == 0
    assert window.import_button.isEnabled()
    assert window.export_button.isEnabled()
    assert window.timeline.minimumHeight() >= 140

    window.close()


def test_media_can_be_inserted_and_split_on_the_editor_timeline(qapp, tmp_path: Path, monkeypatch):
    source = tmp_path / "shot.mp4"
    source.write_bytes(b"fake media")
    monkeypatch.setattr(editor_window, "probe_media", lambda _path, _stream: (12.0, {"video"}))
    window = RilumaEditorWindow()

    assert window._register_asset(source) is True
    asset = window.timeline_document.assets[0]
    window._selected_asset_id = asset.asset_id
    window._insert_selected_asset()

    assert len(window.timeline_document.tracks[0].clips) == 1
    first_clip = window.timeline_document.tracks[0].clips[0]
    assert first_clip.source_end == 12.0

    window._playhead_seconds = 5.0
    window._split_selected_clip()

    clips = window.timeline_document.tracks[0].clips
    assert len(clips) == 2
    assert clips[0].timeline_end == clips[1].timeline_start
    assert clips[0].source_end == clips[1].source_start
    assert window._editor.can_undo

    window.close()


def test_timeline_canvas_sizes_itself_for_the_project_duration(qapp):
    asset = TimelineAsset("asset", "/tmp/shot.mp4", "video", 80.0)
    clip = TimelineClip("clip", "asset", "video-1", 10.0, 0.0, 80.0)
    document = TimelineDocument.empty("Demo")
    from dataclasses import replace

    document = replace(
        document,
        assets=(asset,),
        tracks=(
            replace(document.tracks[0], clips=(clip,)),
            document.tracks[1],
        ),
    )
    canvas = TimelineCanvas()
    canvas.set_state(document, "clip", 12.0, 30.0)

    assert canvas.minimumWidth() >= canvas.LABEL_WIDTH + int((document.duration + 12) * 30)
    assert canvas.minimumHeight() >= canvas.RULER_HEIGHT + 2 * canvas.TRACK_HEIGHT
    assert canvas.pixels_per_second == 30.0

    canvas.close()


def test_audio_filter_only_lists_audio_assets(qapp, tmp_path: Path, monkeypatch):
    video_path = tmp_path / "shot.mp4"
    audio_path = tmp_path / "music.wav"
    video_path.write_bytes(b"video")
    audio_path.write_bytes(b"audio")
    monkeypatch.setattr(editor_window, "probe_media", lambda _path, stream: (20.0, {stream}))
    window = RilumaEditorWindow()
    window._register_asset(video_path)
    window._register_asset(audio_path)

    window._set_media_filter("audio")

    assert window.media_list.count() == 1
    assert "music.wav" in window.media_list.item(0).text()

    window.close()



def test_still_image_clip_plays_for_its_timeline_duration(qapp, tmp_path: Path):
    from PIL import Image

    source = tmp_path / "still.png"
    Image.new("RGB", (48, 32), (30, 120, 150)).save(source)
    window = RilumaEditorWindow()
    assert window._register_asset(source) is True
    window._selected_asset_id = window.timeline_document.assets[0].asset_id
    window._insert_selected_asset()

    window._toggle_playback()

    assert window._image_playback_timer.isActive()
    clip = window._selected_clip()
    assert clip is not None
    assert window.preview_stack.currentWidget() is window.image_preview

    window._playhead_seconds = clip.timeline_end - 0.01
    window._advance_image_frame()

    assert not window._image_playback_timer.isActive()
    assert window._playing_clip_id == ""
    assert window.play_button.text() == "▶"

    window.close()



def test_export_button_runs_multipista_renderer_in_background(
    qapp, tmp_path: Path, monkeypatch,
):
    source = tmp_path / "source.mp4"
    source.write_bytes(b"fake video")
    output = tmp_path / "finished.mp4"
    monkeypatch.setattr(editor_window, "probe_media", lambda _path, _stream: (4.0, {"video"}))
    monkeypatch.setattr(
        editor_window.QFileDialog,
        "getSaveFileName",
        lambda *_args, **_kwargs: (str(output), "Vídeo MP4 (*.mp4)"),
    )
    monkeypatch.setattr(editor_window.QMessageBox, "information", lambda *_args, **_kwargs: None)

    render_calls = []

    def fake_render(document, destination, **kwargs):
        render_calls.append((document, Path(destination)))
        kwargs["progress_callback"](75, "Renderizando prueba…")
        return Path(destination)

    monkeypatch.setattr(
        "riluma_desktop.render_worker.render_timeline_document",
        fake_render,
    )

    monkeypatch.setattr(
        RilumaEditorWindow, "_request_asset_preview",
        lambda *_args, **_kwargs: None,
    )
    window = RilumaEditorWindow()
    assert window._register_asset(source)
    asset = window.timeline_document.assets[0]
    window._editor.insert_clip(
        "video-1", asset.asset_id, 0.0, 0.0, 4.0,
    )
    window._refresh_timeline()

    window._export_timeline()
    worker = window._render_worker
    assert worker is not None
    assert worker.wait(5000)
    qapp.processEvents()

    assert len(render_calls) == 1
    assert render_calls[0][0] == window.timeline_document
    assert render_calls[0][1] == output
    assert window._render_worker is None
    assert window.export_button.isEnabled()

    window.close()

def test_capcut_workspace_opens_only_implemented_tool_panels(qapp):
    window = RilumaEditorWindow()

    assert window.tool_buttons_by_name["Multimedia"].isEnabled()
    assert window.tool_buttons_by_name["Audio"].isEnabled()
    assert window.tool_buttons_by_name["Texto"].isEnabled()
    assert window.tool_buttons_by_name["Subtítulos"].isEnabled()
    assert window.tool_buttons_by_name["Transiciones"].isEnabled()
    assert window.tool_buttons_by_name["Efectos"].isEnabled()
    assert not window.tool_buttons_by_name["Filtros"].isEnabled()

    window._select_tool("Audio")
    assert window.tool_workspace.currentIndex() == window._tool_pages["Multimedia"]
    assert window.asset_heading_label.text() == "Audio"
    assert window._active_filter == "audio"

    window._select_tool("Texto")
    assert window.tool_workspace.currentIndex() == window._tool_pages["Texto"]
    assert window.tool_buttons_by_name["Texto"].isChecked()

    window._select_tool("Subtítulos")
    assert window.tool_workspace.currentIndex() == window._tool_pages["Subtítulos"]

    window._select_tool("Transiciones")
    assert window.tool_workspace.currentIndex() == window._tool_pages["Transiciones"]

    window._select_tool("Efectos")
    assert window.tool_workspace.currentIndex() == window._tool_pages["Efectos"]
    assert window.inspector_tabs.currentIndex() == 3

    assert "background: #1d1f23" in window.styleSheet()
    assert window.inspector_tabs.count() == 4
    assert [window.inspector_tabs.tabText(i) for i in range(4)] == [
        "Vídeo", "Audio", "Texto", "Efectos",
    ]

    window.close()


def test_inspector_changes_context_for_audio_and_text_clips(
    qapp, tmp_path: Path, monkeypatch,
):
    audio_path = tmp_path / "narration.wav"
    audio_path.write_bytes(b"fake audio")
    monkeypatch.setattr(
        editor_window, "probe_media", lambda _path, _stream: (8.0, {"audio"}),
    )

    window = RilumaEditorWindow()
    monkeypatch.setattr(window, "_show_asset_preview", lambda _asset: None)
    monkeypatch.setattr(window, "_start_live_timeline_monitor", lambda: None)

    assert window._register_asset(audio_path)
    audio_asset = window.timeline_document.assets[0]
    audio_clip = window._editor.insert_clip(
        "audio-1", audio_asset.asset_id, 0.0, 0.0, 8.0,
    )
    window._select_clip(audio_clip.clip_id)

    assert window.inspector_tabs.currentIndex() == 1
    assert window.audio_volume_spin.isEnabled()

    text_asset = TimelineAsset(
        "title-asset", "", "text", text_content="Título de prueba",
    )
    window._editor.add_asset(text_asset)
    text_track = window._editor.add_track("Títulos", "overlay")
    text_clip = window._editor.insert_clip(
        text_track.track_id, text_asset.asset_id, 0.0, 0.0, 3.0,
    )
    window._select_clip(text_clip.clip_id)

    assert window.inspector_tabs.currentIndex() == 2
    assert window.inspector_edit_text_button.isEnabled()
    assert window.text_tool_edit_button.isEnabled()
    assert not window.subtitle_tool_edit_button.isEnabled()

    subtitle_asset = TimelineAsset(
        "subtitle-asset", "", "text", text_content="Subtítulo de prueba",
    )
    window._editor.add_asset(subtitle_asset)
    subtitle_track = window._editor.add_track("Subtítulos", "subtitle")
    subtitle_clip = window._editor.insert_clip(
        subtitle_track.track_id, subtitle_asset.asset_id, 0.0, 0.0, 3.0,
    )
    window._select_clip(subtitle_clip.clip_id)

    assert window.inspector_tabs.currentIndex() == 2
    assert window.subtitle_tool_edit_button.isEnabled()

    window.close()

def test_text_workspace_button_creates_a_timeline_title(
    qapp, monkeypatch,
):
    window = RilumaEditorWindow()
    text_values = {
        "text_content": "Título creado desde el panel",
        "font_family": "DejaVu Sans",
        "font_size": 68,
        "font_color": "#FFFFFF",
        "outline_color": "#000000",
        "outline_width": 3.0,
        "background_color": "",
        "alignment": "center",
    }
    monkeypatch.setattr(
        window, "_request_text_values",
        lambda *_args, **_kwargs: text_values,
    )
    monkeypatch.setattr(
        editor_window.QInputDialog, "getDouble",
        lambda *_args, **_kwargs: (3.0, True),
    )
    monkeypatch.setattr(window, "_start_live_timeline_monitor", lambda: None)
    monkeypatch.setattr(window, "_show_asset_preview", lambda _asset: None)

    window._select_tool("Texto")
    window.text_tool_add_title_button.click()

    overlay_tracks = [
        track for track in window.timeline_document.tracks
        if track.kind == "overlay"
    ]
    assert len(overlay_tracks) == 1
    assert len(overlay_tracks[0].clips) == 1
    clip = overlay_tracks[0].clips[0]
    asset = next(
        asset for asset in window.timeline_document.assets
        if asset.asset_id == clip.asset_id
    )
    assert asset.text_content == "Título creado desde el panel"
    assert clip.label.startswith("Título:")
    assert window._selected_clip_id == clip.clip_id

    window.close()

def test_timeline_canvas_supports_control_and_shift_multi_selection(qapp):
    from dataclasses import replace

    document = TimelineDocument.empty("Selección múltiple")
    asset = TimelineAsset(
        "text-asset", "", "text", text_content="Texto de prueba",
    )
    document = replace(document, assets=(asset,))
    overlay = TimelineTrack("overlay-1", "Títulos", "overlay", 2)
    document = replace(document, tracks=(*document.tracks, overlay))
    clips = (
        TimelineClip("clip-a", "text-asset", "overlay-1", 0.0, 0.0, 2.0),
        TimelineClip("clip-b", "text-asset", "overlay-1", 4.0, 0.0, 2.0),
        TimelineClip("clip-c", "text-asset", "overlay-1", 8.0, 0.0, 2.0),
    )
    document = replace(
        document,
        tracks=tuple(
            replace(track, clips=clips) if track.track_id == "overlay-1" else track
            for track in document.tracks
        ),
    )

    canvas = TimelineCanvas()
    canvas.set_state(document, pixels_per_second=30.0)
    canvas.show()
    qapp.processEvents()
    canvas.repaint()
    selected = []
    canvas.clip_selection_changed.connect(lambda ids: selected.append(set(ids)))

    y = canvas.RULER_HEIGHT + 2 * canvas.TRACK_HEIGHT + canvas.TRACK_HEIGHT // 2
    x_a = int(canvas.LABEL_WIDTH + 1.0 * canvas.pixels_per_second)
    x_b = int(canvas.LABEL_WIDTH + 5.0 * canvas.pixels_per_second)
    x_c = int(canvas.LABEL_WIDTH + 9.0 * canvas.pixels_per_second)

    QTest.mouseClick(canvas, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(x_a, y))
    QTest.mouseClick(canvas, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.ControlModifier, QPoint(x_b, y))
    assert selected[-1] == {"clip-a", "clip-b"}

    QTest.mouseClick(canvas, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(x_a, y))
    QTest.mouseClick(canvas, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.ShiftModifier, QPoint(x_c, y))
    assert selected[-1] == {"clip-a", "clip-b", "clip-c"}

    canvas.close()


def test_editor_copy_paste_duplicate_and_group_commands(
    qapp, tmp_path: Path, monkeypatch,
):
    monkeypatch.setattr(
        editor_window.TimelineCanvas, "_request_asset_preview",
        lambda *_args: None,
    )
    source = tmp_path / "source.mp4"
    source.write_bytes(b"fake video")
    window = RilumaEditorWindow()
    asset = TimelineAsset(
        "asset-edit", str(source), "video", 60.0,
    )
    window._editor.add_asset(asset)
    first = window._editor.insert_clip(
        "video-1", asset.asset_id, 1.0, 0.0, 3.0, clip_id="clip-first",
    )
    second = window._editor.insert_clip(
        "video-1", asset.asset_id, 8.0, 3.0, 5.0, clip_id="clip-second",
    )
    window._select_clips([first.clip_id, second.clip_id])

    window._copy_selected_clips()
    assert len(window._clipboard_clips) == 2

    window._playhead_seconds = 20.0
    window._paste_selected_clips()
    pasted = sorted(
        (clip for track in window.timeline_document.tracks for clip in track.clips
         if clip.clip_id in window._selected_clip_ids),
        key=lambda clip: clip.timeline_start,
    )
    assert len(pasted) == 2
    assert pasted[0].timeline_start == pytest.approx(20.0)
    assert pasted[1].timeline_start == pytest.approx(27.0)

    window._duplicate_selected_clips()
    assert len(window._selected_clip_ids) == 2
    assert len(window.timeline_document.tracks[0].clips) == 6

    window._group_selected_clips()
    group_ids = {
        clip.group_id for track in window.timeline_document.tracks
        for clip in track.clips if clip.clip_id in window._selected_clip_ids
    }
    assert len(group_ids) == 1 and "" not in group_ids

    window._ungroup_selected_clips()
    assert all(
        not clip.group_id for track in window.timeline_document.tracks
        for clip in track.clips if clip.clip_id in window._selected_clip_ids
    )
    assert window.edit_actions["copy"].isEnabled()
    assert window.edit_actions["paste"].isEnabled()

    window.close()


def test_editor_ripple_delete_command_closes_gap_and_undo_restores_it(
    qapp, tmp_path: Path, monkeypatch,
):
    monkeypatch.setattr(
        editor_window.TimelineCanvas, "_request_asset_preview",
        lambda *_args: None,
    )
    source = tmp_path / "source.mp4"
    source.write_bytes(b"fake video")
    window = RilumaEditorWindow()
    asset = TimelineAsset(
        "asset-ripple", str(source), "video", 60.0,
    )
    window._editor.add_asset(asset)
    first = window._editor.insert_clip(
        "video-1", asset.asset_id, 0.0, 0.0, 4.0, clip_id="ripple-first",
    )
    later = window._editor.insert_clip(
        "video-1", asset.asset_id, 9.0, 4.0, 7.0, clip_id="ripple-later",
    )
    window._select_clips([first.clip_id])
    window._ripple_delete_selected_clips()

    assert window._find_clip("ripple-first")[1] is None
    assert window._find_clip("ripple-later")[1].timeline_start == pytest.approx(5.0)

    window._undo()
    assert window._find_clip("ripple-first")[1] is not None
    assert window._find_clip("ripple-later")[1].timeline_start == pytest.approx(9.0)

    window.close()



def test_insert_overwrite_and_global_ripple_commands_are_exposed(qapp, tmp_path: Path, monkeypatch):
    source = tmp_path / "timeline-source.mp4"
    source.write_bytes(b"fake media")
    monkeypatch.setattr(editor_window, "probe_media", lambda _path, _stream: (10.0, {"video"}))
    monkeypatch.setattr(
        RilumaEditorWindow, "_request_asset_preview",
        lambda *_args, **_kwargs: None,
    )
    window = RilumaEditorWindow()
    assert window._register_asset(source)
    asset = window.timeline_document.assets[0]
    window._selected_asset_id = asset.asset_id
    window._playhead_seconds = 0.0
    window._insert_selected_asset()
    first = window._selected_clip()
    assert first is not None

    window._playhead_seconds = 2.0
    window._insert_selected_asset()
    assert window._selected_clip() is not None
    assert window._selected_clip().timeline_start == pytest.approx(2.0)
    assert window.edit_actions["insert"].isEnabled()
    assert window.edit_actions["overwrite"].isEnabled()
    assert window.edit_actions["ripple_delete_global"].isEnabled()
    window._copy_selected_clips()
    assert window.edit_actions["paste_insert"].isEnabled()
    assert window.edit_actions["paste_overwrite"].isEnabled()

    window._overwrite_selected_asset()
    assert window._selected_clip() is not None
    window._ripple_delete_all_tracks_selected_clips()
    assert not window._selected_clip_ids
    window.close()



def test_timeline_canvas_marquee_selects_clips_across_multiple_tracks(qapp, monkeypatch):
    from dataclasses import replace

    monkeypatch.setattr(
        TimelineCanvas, "_request_asset_preview",
        lambda *_args, **_kwargs: None,
    )
    video_asset = TimelineAsset("video", "/tmp/video.mp4", "video", 12.0)
    audio_asset = TimelineAsset("audio", "/tmp/audio.wav", "audio", 12.0)
    document = TimelineDocument.empty("Selección por marco")
    document = replace(document, assets=(video_asset, audio_asset))
    video_clip = TimelineClip(
        "video-clip", "video", "video-1", 2.0, 0.0, 3.0,
    )
    audio_clip = TimelineClip(
        "audio-clip", "audio", "audio-1", 4.0, 0.0, 2.0,
    )
    document = replace(
        document,
        tracks=(
            replace(document.tracks[0], clips=(video_clip,)),
            replace(document.tracks[1], clips=(audio_clip,)),
        ),
    )

    canvas = TimelineCanvas()
    canvas.set_state(document, pixels_per_second=30.0)
    canvas.show()
    qapp.processEvents()
    canvas.repaint()
    selected = []
    canvas.clip_selection_changed.connect(lambda ids: selected.append(set(ids)))

    start = QPoint(
        canvas.LABEL_WIDTH + int(1.0 * canvas.pixels_per_second),
        canvas.RULER_HEIGHT + 2,
    )
    end = QPoint(
        canvas.LABEL_WIDTH + int(7.0 * canvas.pixels_per_second),
        canvas.RULER_HEIGHT + 2 * canvas.TRACK_HEIGHT - 2,
    )
    QTest.mousePress(canvas, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, start)
    QTest.mouseMove(canvas, end, 20)
    QTest.mouseRelease(canvas, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, end)

    assert selected[-1] == {"video-clip", "audio-clip"}
    canvas.close()


def test_timeline_canvas_emits_vertical_move_for_selected_group(qapp, monkeypatch):
    from dataclasses import replace

    monkeypatch.setattr(
        TimelineCanvas, "_request_asset_preview",
        lambda *_args, **_kwargs: None,
    )
    video_asset = TimelineAsset("video", "/tmp/video.mp4", "video", 12.0)
    audio_asset = TimelineAsset("audio", "/tmp/audio.wav", "audio", 12.0)
    document = TimelineDocument.empty("Movimiento de grupo")
    video_2 = TimelineTrack("video-2", "Vídeo 2", "video", 2)
    audio_2 = TimelineTrack("audio-2", "Audio 2", "audio", 3)
    group_id = "paired-group"
    video_clip = TimelineClip(
        "video-clip", "video", "video-1", 2.0, 0.0, 4.0,
        group_id=group_id,
    )
    audio_clip = TimelineClip(
        "audio-clip", "audio", "audio-1", 3.0, 0.0, 4.0,
        group_id=group_id,
    )
    document = replace(
        document,
        assets=(video_asset, audio_asset),
        tracks=(
            replace(document.tracks[0], clips=(video_clip,)),
            replace(document.tracks[1], clips=(audio_clip,)),
            video_2,
            audio_2,
        ),
    )

    canvas = TimelineCanvas()
    canvas.set_snap_enabled(False)
    canvas.set_state(document, pixels_per_second=30.0)
    canvas.show()
    qapp.processEvents()
    canvas.repaint()
    moves = []
    canvas.clips_move_between_tracks_requested.connect(
        lambda ids, delta, anchor, target: moves.append(
            (set(ids), delta, anchor, target)
        )
    )

    start = QPoint(
        canvas.LABEL_WIDTH + int(4.0 * canvas.pixels_per_second),
        canvas.RULER_HEIGHT + canvas.TRACK_HEIGHT // 2,
    )
    end = QPoint(
        start.x(),
        canvas.RULER_HEIGHT + 2 * canvas.TRACK_HEIGHT + canvas.TRACK_HEIGHT // 2,
    )
    QTest.mousePress(canvas, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, start)
    QTest.mouseMove(canvas, end, 20)
    QTest.mouseRelease(canvas, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, end)

    assert moves
    assert moves[-1][0] == {"video-clip", "audio-clip"}
    assert moves[-1][1] == pytest.approx(0.0)
    assert moves[-1][2] == "video-clip"
    assert moves[-1][3] == "video-2"
    canvas.close()



def test_timeline_canvas_drag_moves_transform_keyframe_directly(qapp, monkeypatch):
    from dataclasses import replace

    monkeypatch.setattr(
        TimelineCanvas, "_request_asset_preview",
        lambda *_args, **_kwargs: None,
    )
    asset = TimelineAsset("video", "/tmp/keyframe.mp4", "video", 12.0)
    clip = TimelineClip(
        "keyed-clip", "video", "video-1", 0.0, 0.0, 8.0,
        keyframes=(
            TransformKeyframe(1.0, position_x=10.0),
            TransformKeyframe(3.0, position_x=50.0),
        ),
    )
    document = TimelineDocument.empty("Keyframes directos")
    document = replace(
        document,
        assets=(asset,),
        tracks=(replace(document.tracks[0], clips=(clip,)), document.tracks[1]),
    )

    canvas = TimelineCanvas()
    canvas.set_snap_enabled(False)
    canvas.set_state(document, pixels_per_second=30.0)
    canvas.show()
    qapp.processEvents()
    canvas.repaint()
    moves = []
    seeks = []
    canvas.clip_keyframe_move_requested.connect(
        lambda clip_id, old, new: moves.append((clip_id, old, new))
    )
    canvas.playhead_changed.connect(seeks.append)

    rectangle = canvas._clip_rects[clip.clip_id][0]
    point = QPoint(
        int(canvas.LABEL_WIDTH + clip.timeline_start * canvas.pixels_per_second
            + clip.keyframes[0].time_seconds * canvas.pixels_per_second),
        int(rectangle.top() + 13),
    )
    destination = QPoint(point.x() + int(canvas.pixels_per_second), point.y())
    QTest.mousePress(canvas, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, point)
    QTest.mouseMove(canvas, destination, 20)
    QTest.mouseRelease(canvas, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, destination)

    assert moves == [("keyed-clip", 1.0, 2.0)]
    assert seeks[-1] == pytest.approx(1.0)
    canvas.close()


def test_timeline_canvas_drag_moves_speed_curve_point_and_slip_roll_gestures(qapp, monkeypatch):
    from dataclasses import replace

    monkeypatch.setattr(
        TimelineCanvas, "_request_asset_preview",
        lambda *_args, **_kwargs: None,
    )
    asset = TimelineAsset("video", "/tmp/speed.mp4", "video", 20.0)
    speed_clip = TimelineClip(
        "speed-clip", "video", "video-1", 0.0, 0.0, 8.0,
        speed_keyframes=(
            SpeedKeyframe(0.0, 1.0),
            SpeedKeyframe(4.0, 2.0),
            SpeedKeyframe(8.0, 1.5),
        ),
    )
    document = TimelineDocument.empty("Speed y trim")
    document = replace(
        document,
        assets=(asset,),
        tracks=(replace(document.tracks[0], clips=(speed_clip,)), document.tracks[1]),
    )
    canvas = TimelineCanvas()
    canvas.set_snap_enabled(False)
    canvas.set_state(document, pixels_per_second=30.0)
    canvas.show()
    qapp.processEvents()
    canvas.repaint()

    speed_moves = []
    canvas.clip_speed_keyframe_move_requested.connect(
        lambda clip_id, old, new, rate: speed_moves.append((clip_id, old, new, rate))
    )
    rectangle = canvas._clip_rects[speed_clip.clip_id][0]
    original_handle = canvas._speed_keyframe_point(
        speed_clip, rectangle, 4.0, 2.0,
    )
    speed_start = QPoint(int(original_handle.x()), int(original_handle.y()))
    speed_end = QPoint(
        speed_start.x() + int(canvas.pixels_per_second),
        speed_start.y(),
    )
    QTest.mousePress(canvas, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, speed_start)
    QTest.mouseMove(canvas, speed_end, 20)
    QTest.mouseRelease(canvas, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, speed_end)

    assert speed_moves
    assert speed_moves[-1][0] == "speed-clip"
    assert speed_moves[-1][1] == pytest.approx(4.0)
    assert speed_moves[-1][2] != pytest.approx(4.0)
    assert speed_moves[-1][3] == pytest.approx(2.0, abs=0.05)

    # Slip: Alt + drag in the body changes only the source offset.
    plain_clip = TimelineClip(
        "slip-clip", "video", "video-1", 12.0, 1.0, 5.0,
    )
    slip_document = replace(
        document,
        tracks=(replace(document.tracks[0], clips=(plain_clip,)), document.tracks[1]),
    )
    canvas.set_state(slip_document, pixels_per_second=30.0)
    canvas.repaint()
    slip_events = []
    canvas.clip_slip_requested.connect(
        lambda clip_id, delta: slip_events.append((clip_id, delta))
    )
    slip_rect = canvas._clip_rects[plain_clip.clip_id][0]
    slip_start = QPoint(int(slip_rect.center().x()), int(slip_rect.center().y()))
    slip_end = QPoint(slip_start.x() + int(canvas.pixels_per_second), slip_start.y())
    QTest.mousePress(
        canvas, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.AltModifier, slip_start,
    )
    QTest.mouseMove(canvas, slip_end, 20)
    QTest.mouseRelease(canvas, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, slip_end)
    assert len(slip_events) == 1
    assert slip_events[0][0] == "slip-clip"
    assert slip_events[0][1] == pytest.approx(1.0)

    # Roll: Alt + drag the shared edit point between two contiguous clips.
    left = TimelineClip("roll-left", "video", "video-1", 0.0, 2.0, 6.0)
    right = TimelineClip("roll-right", "video", "video-1", 4.0, 6.0, 10.0)
    roll_document = replace(
        document,
        tracks=(replace(document.tracks[0], clips=(left, right)), document.tracks[1]),
    )
    canvas.set_state(roll_document, pixels_per_second=30.0)
    canvas.repaint()
    roll_events = []
    canvas.clip_roll_requested.connect(
        lambda left_id, right_id, delta: roll_events.append((left_id, right_id, delta))
    )
    left_rect = canvas._clip_rects[left.clip_id][0]
    roll_start = QPoint(int(left_rect.right() - 3), int(left_rect.center().y()))
    roll_end = QPoint(roll_start.x() + int(canvas.pixels_per_second), roll_start.y())
    QTest.mousePress(
        canvas, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.AltModifier, roll_start,
    )
    QTest.mouseMove(canvas, roll_end, 20)
    QTest.mouseRelease(canvas, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, roll_end)
    assert roll_events
    assert roll_events[-1][0:2] == ("roll-left", "roll-right")
    assert roll_events[-1][2] == pytest.approx(1.0)
    canvas.close()



def test_color_grading_controls_apply_to_video_and_request_rendered_preview(
    qapp, tmp_path: Path, monkeypatch,
):
    source = tmp_path / "graded-shot.mp4"
    source.write_bytes(b"fake video")
    monkeypatch.setattr(
        editor_window, "probe_media",
        lambda _path, _stream: (8.0, {"video", "audio"}),
    )
    window = RilumaEditorWindow()
    monkeypatch.setattr(window, "_show_asset_preview", lambda _asset: None)
    preview_requests = []
    monkeypatch.setattr(
        window, "_prepare_timeline_preview",
        lambda: preview_requests.append(True),
    )
    monkeypatch.setattr(window, "_start_live_timeline_monitor", lambda: None)

    assert window._register_asset(source)
    asset = window.timeline_document.assets[0]
    clip = window._editor.insert_clip(
        "video-1", asset.asset_id, 0.0, 0.0, 8.0,
    )
    window._select_clip(clip.clip_id)

    assert window.inspector_tabs.currentIndex() == 0
    assert window.color_exposure_spin.isEnabled()
    assert window.color_contrast_spin.isEnabled()
    window.color_exposure_spin.setValue(1.2)
    window.color_contrast_spin.setValue(1.25)
    window.color_saturation_spin.setValue(1.1)
    window._apply_clip_color_grading()

    updated = window._selected_clip()
    assert updated.exposure_ev == pytest.approx(1.2)
    assert updated.contrast == pytest.approx(1.25)
    assert updated.saturation == pytest.approx(1.1)
    assert updated.has_color_grading
    assert preview_requests == [True]
    assert window.color_temperature_spin.isEnabled()
    assert window.color_before_check.isEnabled()
    window.color_before_check.setChecked(True)
    assert window._color_before_preview
    comparison_document = window._document_for_preview()
    assert not comparison_document.tracks[0].clips[0].has_color_grading
    assert updated.has_color_grading
    assert preview_requests == [True, True]

    window.color_before_check.setChecked(False)
    assert not window._color_before_preview
    assert preview_requests == [True, True, True]

    window.reset_color_button.click()
    reset_clip = window._selected_clip()
    assert not reset_clip.has_color_grading
    assert reset_clip.contrast == pytest.approx(1.0)
    assert reset_clip.saturation == pytest.approx(1.0)
    assert window.color_exposure_spin.value() == pytest.approx(0.0)

    window.close()



def test_effects_panel_adds_configures_reorders_duplicates_and_removes_effects(
    qapp, tmp_path: Path, monkeypatch,
):
    source = tmp_path / "effects-shot.mp4"
    source.write_bytes(b"fake video")
    monkeypatch.setattr(
        editor_window, "probe_media",
        lambda _path, _stream: (8.0, {"video", "audio"}),
    )
    window = RilumaEditorWindow()
    monkeypatch.setattr(window, "_show_asset_preview", lambda _asset: None)
    preview_requests = []
    monkeypatch.setattr(
        window, "_prepare_timeline_preview",
        lambda: preview_requests.append(True),
    )
    monkeypatch.setattr(window, "_start_live_timeline_monitor", lambda: None)

    assert window._register_asset(source)
    asset = window.timeline_document.assets[0]
    clip = window._editor.insert_clip(
        "video-1", asset.asset_id, 0.0, 0.0, 8.0,
    )
    window._select_clip(clip.clip_id)
    window._select_tool("Efectos")

    assert window.inspector_tabs.currentIndex() == 3
    assert window.effect_library_list.count() == 13
    assert window.effect_library_add_button.isEnabled()

    window.effect_library_list.setCurrentRow(0)
    window.effect_library_add_button.click()
    current = window._selected_clip()
    assert len(current.effects) == 1
    blur = current.effects[0]
    assert blur.kind == "gaussian_blur"
    assert window.effect_stack_list.count() == 1
    assert "sigma" in window.effect_parameter_spins
    assert preview_requests == [True]

    window.effect_parameter_spins["sigma"].setValue(2.5)
    window._apply_selected_effect_parameter("sigma")
    updated = window._selected_clip().effects[0]
    assert updated.parameter_values["sigma"] == pytest.approx(2.5)
    assert preview_requests == [True, True]

    window.effect_enabled_check.setChecked(False)
    assert not window._selected_clip().effects[0].enabled
    assert preview_requests == [True, True]
    assert not editor_window._document_requires_rendered_preview(window.timeline_document)

    window._duplicate_selected_clip_effect()
    assert len(window._selected_clip().effects) == 2
    duplicated_id = window._effect_selected_id
    assert duplicated_id != blur.effect_id
    assert not window._selected_clip().effects[-1].enabled

    window._move_selected_clip_effect(-1)
    assert window._selected_clip().effects[0].effect_id == duplicated_id

    window._remove_selected_clip_effect()
    assert len(window._selected_clip().effects) == 1
    assert window._selected_clip().effects[0].effect_id == blur.effect_id

    assert window._editor.undo()
    assert len(window._selected_clip().effects) == 2
    assert window._editor.redo()
    assert len(window._selected_clip().effects) == 1

    window.close()


def test_effects_panel_disables_mutations_for_locked_tracks_and_audio_clips(
    qapp, tmp_path: Path, monkeypatch,
):
    from dataclasses import replace

    audio_path = tmp_path / "audio-only.wav"
    audio_path.write_bytes(b"fake audio")
    monkeypatch.setattr(
        editor_window, "probe_media",
        lambda _path, _stream: (8.0, {"audio"}),
    )
    window = RilumaEditorWindow()
    monkeypatch.setattr(window, "_show_asset_preview", lambda _asset: None)

    assert window._register_asset(audio_path)
    audio_asset = window.timeline_document.assets[0]
    audio_clip = window._editor.insert_clip(
        "audio-1", audio_asset.asset_id, 0.0, 0.0, 8.0,
    )
    window._select_clip(audio_clip.clip_id)
    window._select_tool("Efectos")
    assert not window.effect_library_add_button.isEnabled()
    assert window.effect_stack_list.count() == 0

    video_path = tmp_path / "locked-video.mp4"
    video_path.write_bytes(b"fake video")
    video_asset = TimelineAsset("locked-video", str(video_path), "video", 8.0)
    window._editor.add_asset(video_asset)
    visual_clip = window._editor.insert_clip(
        "video-1", video_asset.asset_id, 0.0, 0.0, 8.0,
    )
    window._editor._commit(replace(
        window.timeline_document,
        tracks=tuple(
            replace(track, locked=True) if track.track_id == "video-1" else track
            for track in window.timeline_document.tracks
        ),
    ))
    window._select_clip(visual_clip.clip_id)
    assert not window.effect_library_add_button.isEnabled()
    assert not window.effect_enabled_check.isEnabled()

    window.close()



def test_effects_inspector_tracks_selected_clip_not_the_clip_playing_in_monitor(
    qapp, tmp_path: Path, monkeypatch,
):
    first_path = tmp_path / "selected-shot.mp4"
    second_path = tmp_path / "playing-shot.mp4"
    first_path.write_bytes(b"first video")
    second_path.write_bytes(b"second video")
    monkeypatch.setattr(
        editor_window, "probe_media",
        lambda _path, _stream: (8.0, {"video"}),
    )
    window = RilumaEditorWindow()
    monkeypatch.setattr(window, "_show_asset_preview", lambda _asset: None)
    monkeypatch.setattr(window, "_start_live_timeline_monitor", lambda: None)

    assert window._register_asset(first_path)
    first_asset = next(a for a in window.timeline_document.assets if a.path.endswith("selected-shot.mp4"))
    first_clip = window._editor.insert_clip(
        "video-1", first_asset.asset_id, 0.0, 0.0, 4.0,
    )
    assert window._register_asset(second_path)
    second_asset = next(a for a in window.timeline_document.assets if a.path.endswith("playing-shot.mp4"))
    second_clip = window._editor.insert_clip(
        "video-1", second_asset.asset_id, 4.0, 0.0, 4.0,
    )
    effect = window._editor.add_clip_effect(
        first_clip.clip_id, "gaussian_blur", {"sigma": 3.0},
    )
    window._select_clip(first_clip.clip_id)

    # Mientras se reproduce el segundo clip, el inspector de efectos debe seguir
    # apuntando al clip seleccionado, no a la fuente que está sonando.
    window._playing_clip_id = second_clip.clip_id
    window._monitor_asset_id = second_asset.asset_id
    window._refresh_transform_inspector()

    assert window._selected_clip().clip_id == first_clip.clip_id
    assert window.effect_stack_list.count() == 1
    assert window.effect_stack_list.item(0).data(Qt.ItemDataRole.UserRole) == effect.effect_id

    window.close()



def test_visual_preset_replaces_current_finish_and_refreshes_rendered_preview(
    qapp, tmp_path: Path, monkeypatch,
):
    source = tmp_path / "preset-shot.mp4"
    source.write_bytes(b"fake video")
    monkeypatch.setattr(
        editor_window, "probe_media",
        lambda _path, _stream: (8.0, {"video"}),
    )
    window = RilumaEditorWindow()
    monkeypatch.setattr(window, "_show_asset_preview", lambda _asset: None)
    preview_requests = []
    monkeypatch.setattr(
        window, "_prepare_timeline_preview",
        lambda: preview_requests.append(True),
    )
    monkeypatch.setattr(window, "_start_live_timeline_monitor", lambda: None)

    assert window._register_asset(source)
    asset = window.timeline_document.assets[0]
    clip = window._editor.insert_clip(
        "video-1", asset.asset_id, 0.0, 0.0, 8.0,
    )
    window._editor.set_clip_color_grading(
        clip.clip_id, exposure_ev=0.7, saturation=0.6,
    )
    window._editor.add_clip_effect(clip.clip_id, "invert")
    window._select_clip(clip.clip_id)
    window._select_tool("Efectos")

    assert window.effect_preset_list.count() == len(CLIP_VISUAL_PRESETS)
    assert window.effect_preset_apply_button.isEnabled()
    preset_row = next(
        index for index in range(window.effect_preset_list.count())
        if window.effect_preset_list.item(index).data(Qt.ItemDataRole.UserRole) == "monochrome"
    )
    window.effect_preset_list.setCurrentRow(preset_row)
    window.effect_preset_apply_button.click()

    updated = window._selected_clip()
    assert updated.saturation == pytest.approx(0.0)
    assert [effect.kind for effect in updated.effects] == ["vignette", "film_grain"]
    assert preview_requests == [True]

    assert window._editor.undo()
    restored = window._selected_clip()
    assert restored.saturation == pytest.approx(0.6)
    assert [effect.kind for effect in restored.effects] == ["invert"]

    window.close()



def test_effects_panel_exposes_glow_and_masks_with_editable_parameters(
    qapp, tmp_path: Path, monkeypatch,
):
    source = tmp_path / "composite-effects.mp4"
    source.write_bytes(b"fake video")
    monkeypatch.setattr(editor_window, "probe_media", lambda _path, _stream: (6.0, {"video"}))
    window = RilumaEditorWindow()
    monkeypatch.setattr(window, "_show_asset_preview", lambda _asset: None)
    monkeypatch.setattr(window, "_start_live_timeline_monitor", lambda: None)
    preview_requests = []
    monkeypatch.setattr(window, "_prepare_timeline_preview", lambda: preview_requests.append(True))
    assert window._register_asset(source)
    asset = window.timeline_document.assets[0]
    clip = window._editor.insert_clip("video-1", asset.asset_id, 0.0, 0.0, 6.0)
    window._select_clip(clip.clip_id)
    window._select_tool("Efectos")

    for kind, required_parameters in (
        ("glow", {"amount", "radius", "threshold"}),
        ("ellipse_mask", {"center_x", "center_y", "width", "height", "feather", "invert"}),
        ("rectangle_mask", {"center_x", "center_y", "width", "height", "feather", "invert"}),
    ):
        row = next(
            index for index in range(window.effect_library_list.count())
            if window.effect_library_list.item(index).data(Qt.ItemDataRole.UserRole) == kind
        )
        window.effect_library_list.setCurrentRow(row)
        window._add_selected_clip_effect()
        assert required_parameters <= set(window.effect_parameter_spins)

    assert [effect.kind for effect in window._selected_clip().effects] == [
        "glow", "ellipse_mask", "rectangle_mask",
    ]
    assert preview_requests == [True, True, True]
    assert editor_window._document_requires_rendered_preview(window.timeline_document)
    window.close()


def test_effect_inspector_supports_glow_blend_and_animated_mask_keyframes(
    qapp, tmp_path: Path, monkeypatch,
):
    source = tmp_path / "animated-mask-shot.mp4"
    source.write_bytes(b"fake video")
    monkeypatch.setattr(editor_window, "probe_media", lambda _path, _stream: (8.0, {"video"}))
    window = RilumaEditorWindow()
    monkeypatch.setattr(window, "_show_asset_preview", lambda _asset: None)
    monkeypatch.setattr(window, "_start_live_timeline_monitor", lambda: None)
    monkeypatch.setattr(window, "_prepare_timeline_preview", lambda: None)
    assert window._register_asset(source)
    asset = window.timeline_document.assets[0]
    clip = window._editor.insert_clip("video-1", asset.asset_id, 0.0, 0.0, 8.0)
    window._select_clip(clip.clip_id)
    window._select_tool("Efectos")

    glow_row = next(
        index for index in range(window.effect_library_list.count())
        if window.effect_library_list.item(index).data(Qt.ItemDataRole.UserRole) == "glow"
    )
    window.effect_library_list.setCurrentRow(glow_row)
    window._add_selected_clip_effect()
    assert window.effect_blend_mode_combo is not None
    window.effect_blend_mode_combo.setCurrentIndex(
        window.effect_blend_mode_combo.findData("softlight")
    )
    glow = window._selected_clip().effects[0]
    assert glow.blend_mode == "softlight"

    mask_row = next(
        index for index in range(window.effect_library_list.count())
        if window.effect_library_list.item(index).data(Qt.ItemDataRole.UserRole) == "ellipse_mask"
    )
    window.effect_library_list.setCurrentRow(mask_row)
    window._add_selected_clip_effect()
    assert window.effect_keyframe_add_button is not None
    window._playhead_seconds = 2.0
    window._refresh_transform_inspector()
    window.effect_parameter_spins["center_x"].setValue(0.25)
    window.effect_keyframe_add_button.click()
    mask = next(effect for effect in window._selected_clip().effects if effect.kind == "ellipse_mask")
    assert len(mask.keyframes) == 1
    assert mask.keyframes[0].time_seconds == pytest.approx(2.0)
    assert mask.keyframes[0].parameter_values["center_x"] == pytest.approx(0.25)

    window._playhead_seconds = 4.0
    window._refresh_transform_inspector()
    window.effect_parameter_spins["center_x"].setValue(0.75)
    window.effect_keyframe_add_button.click()
    mask = next(effect for effect in window._selected_clip().effects if effect.kind == "ellipse_mask")
    assert len(mask.keyframes) == 2
    assert mask.parameter_at("center_x", 3.0) == pytest.approx(0.5)

    window.close()
