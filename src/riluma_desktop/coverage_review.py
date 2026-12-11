#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Diálogo de comparación y aprobación de alternativas de cobertura cinematográfica."""
from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any, Mapping

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QComboBox, QDialog, QFrame, QHBoxLayout, QLabel, QPushButton,
    QScrollArea, QVBoxLayout, QWidget,
)


class CoverageThumbnailWorker(QThread):
    """Extrae un fotograma de comparación sin bloquear el hilo de interfaz."""

    completed = Signal(str, bytes, str)

    def __init__(
        self,
        cache_key: str,
        ffmpeg: str,
        source_path: str,
        start: float,
        take: float,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.cache_key = cache_key
        self.ffmpeg = ffmpeg
        self.source_path = source_path
        self.start = max(0.0, float(start))
        self.take = max(0.0, float(take))

    def run(self) -> None:
        path = Path(self.source_path).expanduser()
        if not path.is_file():
            self.completed.emit(self.cache_key, b"", "El archivo de video ya no está disponible.")
            return
        timestamp = self.start + min(max(0.0, self.take * 0.5), max(0.0, self.take - 0.04))
        command = [
            self.ffmpeg, "-hide_banner", "-nostdin", "-loglevel", "error",
            "-ss", f"{timestamp:.3f}", "-i", str(path),
            "-frames:v", "1",
            "-vf", "scale=540:304:force_original_aspect_ratio=decrease,"
                   "pad=540:304:(ow-iw)/2:(oh-ih)/2",
            "-f", "image2pipe", "-vcodec", "png", "pipe:1",
        ]
        try:
            result = subprocess.run(
                command, capture_output=True, timeout=18.0, check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            self.completed.emit(self.cache_key, b"", str(exc))
            return
        if result.returncode != 0 or not result.stdout:
            detail = result.stderr.decode("utf-8", errors="replace")[-240:]
            self.completed.emit(self.cache_key, b"", detail or "No se pudo extraer el fotograma.")
            return
        self.completed.emit(self.cache_key, result.stdout, "")


class CoverageReviewDialog(QDialog):
    """Compara el plano activo con alternativas y devuelve solo aprobaciones explícitas."""

    def __init__(
        self,
        payload: Mapping[str, Any],
        ffmpeg: str,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Revisión cinematográfica · Cobertura")
        self.resize(1040, 760)
        self.setMinimumSize(860, 620)
        self.ffmpeg = ffmpeg
        self._thumbnail_cache: dict[str, bytes] = {}
        self._pending_thumbnails: set[str] = set()
        self._workers: set[CoverageThumbnailWorker] = set()
        self._scene_cards: dict[int, dict[str, Any]] = {}
        self.selected_proposal_ids: list[str] = []
        proposals = [
            dict(item) for item in payload.get("proposals", [])
            if isinstance(item, Mapping)
            and item.get("proposal_id")
            and item.get("candidate_path")
        ]
        proposals.sort(
            key=lambda item: (
                int(item.get("scene_index", 0)),
                -float(item.get("rank_score", 0.0) or 0.0),
            )
        )

        root = QVBoxLayout(self)
        heading = QLabel("Compara antes de incorporar")
        heading.setObjectName("sectionTitle")
        root.addWidget(heading)
        description = QLabel(
            "El plano original se conserva por defecto. Selecciona una alternativa para "
            "compararla; nada cambia hasta pulsar «Aplicar selección»."
        )
        description.setWordWrap(True)
        description.setObjectName("muted")
        root.addWidget(description)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        content = QWidget()
        self._cards_layout = QVBoxLayout(content)
        self._cards_layout.setContentsMargins(4, 4, 10, 4)
        self._cards_layout.setSpacing(14)
        scroll.setWidget(content)
        root.addWidget(scroll, 1)

        for scene_index in sorted({int(item.get("scene_index", -1)) for item in proposals}):
            scene_proposals = [
                item for item in proposals if int(item.get("scene_index", -1)) == scene_index
            ]
            if scene_index < 0 or not scene_proposals:
                continue
            self._add_scene_card(scene_index, scene_proposals)

        if not self._scene_cards:
            empty = QLabel("No hay alternativas disponibles para revisar.")
            empty.setObjectName("muted")
            self._cards_layout.addWidget(empty)
        self._cards_layout.addStretch(1)

        footer = QHBoxLayout()
        self.status_label = QLabel("Mantener los planos actuales no modifica la secuencia.")
        self.status_label.setObjectName("muted")
        self.status_label.setWordWrap(True)
        footer.addWidget(self.status_label, 1)
        self.keep_button = QPushButton("Continuar sin cambios")
        self.keep_button.clicked.connect(self.reject)
        footer.addWidget(self.keep_button)
        self.apply_button = QPushButton("Aplicar selección")
        self.apply_button.setObjectName("generateButton")
        self.apply_button.setEnabled(False)
        self.apply_button.clicked.connect(self._accept_selected)
        footer.addWidget(self.apply_button)
        root.addLayout(footer)

    def _add_scene_card(self, scene_index: int, proposals: list[dict[str, Any]]) -> None:
        from PySide6.QtWidgets import QGroupBox, QGridLayout

        selected = proposals[0]
        role = str(selected.get("story_role", "unknown")).replace("_", " ")
        group = QGroupBox(f"Escena {scene_index + 1} · {role}")
        layout = QVBoxLayout(group)
        current_scale = str(selected.get("current_scale", "unknown"))
        combo = QComboBox()
        combo.addItem(f"Conservar plano actual · {current_scale}", "")
        for proposal in proposals:
            combo.addItem(
                f"Probar {proposal.get('proposed_scale', 'alternativa')} · "
                f"coincidencia {float(proposal.get('semantic_match_score', 0.0)):.2f}",
                str(proposal["proposal_id"]),
            )
        layout.addWidget(QLabel("Decisión para esta escena"))
        layout.addWidget(combo)

        grid = QGridLayout()
        original_title = QLabel(f"PLANO ACTUAL · {current_scale.upper()}")
        original_title.setObjectName("muted")
        alternative_title = QLabel("ALTERNATIVA · SIN SELECCIONAR")
        alternative_title.setObjectName("muted")
        original_preview = self._preview_label("Plano seleccionado")
        alternative_preview = self._preview_label("Selecciona una alternativa")
        grid.addWidget(original_title, 0, 0)
        grid.addWidget(alternative_title, 0, 1)
        grid.addWidget(original_preview, 1, 0)
        grid.addWidget(alternative_preview, 1, 1)
        layout.addLayout(grid)
        details = QLabel(selected.get("explanation", ""))
        details.setWordWrap(True)
        details.setObjectName("muted")
        layout.addWidget(details)
        self._cards_layout.addWidget(group)

        original_key = self._thumbnail_key(
            selected.get("selected_path", ""),
            selected.get("selected_start", 0.0),
            selected.get("selected_take", 0.0),
        )
        card = {
            "combo": combo,
            "proposals": proposals,
            "original_preview": original_preview,
            "alternative_preview": alternative_preview,
            "original_title": original_title,
            "alternative_title": alternative_title,
            "details": details,
            "selected": selected,
            "original_key": original_key,
        }
        self._scene_cards[scene_index] = card
        combo.currentIndexChanged.connect(
            lambda _index, index=scene_index: self._selection_changed(index)
        )
        self._request_thumbnail(
            original_key,
            str(selected.get("selected_path", "")),
            float(selected.get("selected_start", 0.0)),
            float(selected.get("selected_take", 0.0)),
            original_preview,
        )

    @staticmethod
    def _preview_label(placeholder: str) -> QLabel:
        label = QLabel(placeholder)
        label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        label.setWordWrap(True)
        label.setFixedSize(440, 248)
        label.setStyleSheet(
            "QLabel { background: #292740; color: #FFFFFF; "
            "border: 1px solid #DCD6EF; border-radius: 8px; padding: 5px; }"
        )
        return label

    @staticmethod
    def _thumbnail_key(path: Any, start: Any, take: Any) -> str:
        return f"{Path(str(path)).expanduser().resolve(strict=False)}::{float(start):.3f}::{float(take):.3f}"

    def _request_thumbnail(
        self, cache_key: str, path: str, start: float, take: float, target: QLabel,
    ) -> None:
        cached = self._thumbnail_cache.get(cache_key)
        if cached:
            self._display_thumbnail(target, cached)
            return
        target.setPixmap(QPixmap())
        target.setText("Preparando comparación…")
        if cache_key in self._pending_thumbnails:
            return
        self._pending_thumbnails.add(cache_key)
        worker = CoverageThumbnailWorker(
            cache_key, self.ffmpeg, path, start, take, self,
        )
        worker.completed.connect(self._thumbnail_ready)
        worker.finished.connect(lambda item=worker: self._worker_finished(item))
        self._workers.add(worker)
        worker.start()

    def _thumbnail_ready(self, cache_key: str, image_data: bytes, error: str) -> None:
        self._pending_thumbnails.discard(cache_key)
        if image_data:
            self._thumbnail_cache[cache_key] = image_data
        for card in self._scene_cards.values():
            for key_name, label_name in (
                ("original_key", "original_preview"),
                ("selected_key", "alternative_preview"),
            ):
                if card.get(key_name) != cache_key:
                    continue
                label = card[label_name]
                if image_data:
                    self._display_thumbnail(label, image_data)
                else:
                    label.setPixmap(QPixmap())
                    label.setText("Vista previa no disponible")
                    label.setToolTip(error)

    def _worker_finished(self, worker: CoverageThumbnailWorker) -> None:
        self._workers.discard(worker)
        worker.deleteLater()

    @staticmethod
    def _display_thumbnail(label: QLabel, image_data: bytes) -> None:
        pixmap = QPixmap()
        if not pixmap.loadFromData(image_data):
            label.setText("No se pudo cargar la vista previa")
            return
        label.setText("")
        label.setPixmap(pixmap.scaled(
            label.size(), Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        ))

    def _selection_changed(self, scene_index: int) -> None:
        card = self._scene_cards[scene_index]
        combo = card["combo"]
        selected_id = str(combo.currentData() or "")
        if not selected_id:
            card["selected_key"] = None
            card["alternative_preview"].setPixmap(QPixmap())
            card["alternative_preview"].setText("Selecciona una alternativa")
            card["alternative_title"].setText("ALTERNATIVA · SIN SELECCIONAR")
            card["details"].setText("Se conservará el plano actual.")
        else:
            proposal = next(
                item for item in card["proposals"]
                if str(item["proposal_id"]) == selected_id
            )
            key = self._thumbnail_key(
                proposal["candidate_path"], proposal["candidate_start"], proposal["candidate_take"],
            )
            card["selected_key"] = key
            card["alternative_title"].setText(
                f"ALTERNATIVA · {str(proposal.get('proposed_scale', 'unknown')).upper()}"
            )
            card["details"].setText(
                f"{proposal.get('explanation', '')}\n"
                f"Calidad visual: {float(proposal.get('visual_quality', 0.0)):.2f} · "
                f"Similitud visual: {float(proposal.get('appearance_similarity', 0.0)):.2f} · "
                f"Puntuación: {float(proposal.get('rank_score', 0.0)):.2f}"
            )
            self._request_thumbnail(
                key,
                str(proposal["candidate_path"]),
                float(proposal["candidate_start"]),
                float(proposal["candidate_take"]),
                card["alternative_preview"],
            )
        self._refresh_apply_state()

    def _refresh_apply_state(self) -> None:
        selected = self._selected_ids()
        self.apply_button.setEnabled(bool(selected))
        self.status_label.setText(
            f"{len(selected)} alternativa(s) seleccionada(s). "
            "El resto de planos permanecerá sin cambios."
            if selected else
            "Mantener los planos actuales no modifica la secuencia."
        )

    def _selected_ids(self) -> list[str]:
        selected = []
        for card in self._scene_cards.values():
            proposal_id = str(card["combo"].currentData() or "")
            if proposal_id:
                selected.append(proposal_id)
        return selected

    def _accept_selected(self) -> None:
        self.selected_proposal_ids = self._selected_ids()
        if self.selected_proposal_ids:
            self.accept()

    def done(self, result: int) -> None:
        running = [worker for worker in self._workers if worker.isRunning()]
        for worker in running:
            worker.wait(20_000)
        super().done(result)
