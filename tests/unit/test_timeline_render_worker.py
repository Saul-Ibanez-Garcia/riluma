from __future__ import annotations

import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtWidgets import QApplication

from media_runtime import GenerationCancelled
from riluma_backend.domain.timeline_models import TimelineDocument
from riluma_desktop import render_worker


@pytest.fixture(scope="module")
def qapp():
    application = QApplication.instance() or QApplication([])
    yield application


def test_worker_reports_progress_and_completed_path(qapp, monkeypatch, tmp_path: Path):
    output = tmp_path / "render.mp4"
    progress_events: list[tuple[int, str]] = []
    completed: list[str] = []

    def fake_render(document, path, **kwargs):
        assert isinstance(document, TimelineDocument)
        kwargs["progress_callback"](42, "Renderizando…")
        kwargs["log"]("Composición preparada.")
        return Path(path)

    monkeypatch.setattr(render_worker, "render_timeline_document", fake_render)
    worker = render_worker.TimelineRenderWorker(TimelineDocument.empty("Demo"), output)
    worker.progress.connect(lambda value, message: progress_events.append((value, message)))
    worker.completed.connect(completed.append)

    worker.run()

    assert completed == [str(output)]
    assert (42, "Renderizando…") in progress_events
    assert (-1, "Composición preparada.") in progress_events


def test_worker_reports_cancellation_without_claiming_success(qapp, monkeypatch, tmp_path: Path):
    cancelled: list[bool] = []
    completed: list[str] = []

    def fake_render(_document, _path, **kwargs):
        raise GenerationCancelled("Cancelado")

    monkeypatch.setattr(render_worker, "render_timeline_document", fake_render)
    worker = render_worker.TimelineRenderWorker(
        TimelineDocument.empty("Demo"), tmp_path / "cancelled.mp4",
    )
    worker.cancelled.connect(lambda: cancelled.append(True))
    worker.completed.connect(completed.append)

    worker.run()

    assert cancelled == [True]
    assert completed == []


def test_worker_reports_render_failures(qapp, monkeypatch, tmp_path: Path):
    errors: list[str] = []

    def fake_render(_document, _path, **_kwargs):
        raise RuntimeError("FFmpeg no pudo exportar")

    monkeypatch.setattr(render_worker, "render_timeline_document", fake_render)
    worker = render_worker.TimelineRenderWorker(
        TimelineDocument.empty("Demo"), tmp_path / "failed.mp4",
    )
    worker.failed.connect(errors.append)

    worker.run()

    assert errors == ["RuntimeError: FFmpeg no pudo exportar"]
