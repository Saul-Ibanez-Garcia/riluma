from __future__ import annotations

from pathlib import Path


def test_desktop_routes_coverage_review_requests_through_qt_signal_bridge() -> None:
    root = Path(__file__).resolve().parents[2]
    main_source = (root / "src" / "riluma_desktop" / "main.py").read_text(encoding="utf-8")
    dialog_source = (root / "src" / "riluma_desktop" / "coverage_review.py").read_text(encoding="utf-8")

    assert "coverage_review_requested = Signal(object)" in main_source
    assert "self.signals.coverage_review_requested.connect(self._open_coverage_review)" in main_source
    assert 'values["_riluma_coverage_review_callback"] = self._request_coverage_review' in main_source
    assert "self.signals.coverage_review_requested.emit(request)" in main_source
    assert 'request["completed"].wait(0.2)' in main_source
    assert 'request["completed"].set()' in main_source
    assert "class CoverageReviewDialog(QDialog)" in dialog_source


def test_coverage_review_dialog_compares_original_and_alternative_side_by_side() -> None:
    root = Path(__file__).resolve().parents[2]
    source = (root / "src" / "riluma_desktop" / "coverage_review.py").read_text(encoding="utf-8")

    assert '"PLANO ACTUAL' in source
    assert '"ALTERNATIVA' in source
    assert "original_preview" in source
    assert "alternative_preview" in source
    assert "Continuar sin cambios" in source
    assert "Aplicar selección" in source


def test_coverage_review_keeps_original_selected_until_user_chooses_an_alternative() -> None:
    root = Path(__file__).resolve().parents[2]
    source = (root / "src" / "riluma_desktop" / "coverage_review.py").read_text(encoding="utf-8")

    assert 'combo.addItem(f"Conservar plano actual' in source
    assert 'combo.addItem(' in source
    assert 'self.apply_button.setEnabled(False)' in source
    assert "self.selected_proposal_ids = self._selected_ids()" in source
    assert "self.accept()" in source


def test_review_callback_is_removed_before_export_settings_are_persisted() -> None:
    root = Path(__file__).resolve().parents[2]
    source = (root / "src" / "render_pipeline_montage.py").read_text(encoding="utf-8")

    assert 'settings.pop("_riluma_coverage_review_callback", None)' in source
    assert "safe_proposal_fields" in source
    assert '"_application"' not in source[source.index("safe_proposal_fields"):source.index('settings["_riluma_cinematic_coverage"]')]


def test_review_dialog_extracts_thumbnails_off_the_gui_thread() -> None:
    root = Path(__file__).resolve().parents[2]
    source = (root / "src" / "riluma_desktop" / "coverage_review.py").read_text(encoding="utf-8")

    assert "class CoverageThumbnailWorker(QThread)" in source
    assert "subprocess.run(" in source
    assert "timeout=18.0" in source
    assert "worker.start()" in source
