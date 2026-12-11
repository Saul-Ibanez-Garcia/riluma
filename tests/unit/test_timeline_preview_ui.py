from __future__ import annotations

import os
import tempfile
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QUrl
from PySide6.QtWidgets import QApplication, QLabel

from riluma_backend.domain.timeline_models import (
    TimelineAsset,
    TimelineClip,
    TimelineDocument,
)
from riluma_desktop import editor_window, preview_worker
from riluma_desktop.editor_window import RilumaEditorWindow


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
