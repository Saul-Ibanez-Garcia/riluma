#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Interfaz de escritorio de Riluma basada en Qt Widgets.

Instalación: python -m pip install '.[desktop]'
Ejecución: riluma-desktop o python -m riluma_desktop
"""
from __future__ import annotations

import logging
import shutil
import sys
import tempfile
import threading
from pathlib import Path
from typing import Any

from PySide6.QtCore import QObject, QThread, QTimer, Qt, QUrl, Signal
from PySide6.QtGui import QAction, QDesktopServices, QIcon, QKeySequence, QPixmap, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QCheckBox, QComboBox, QDialog, QDialogButtonBox,
    QFileDialog, QFormLayout, QDoubleSpinBox, QHBoxLayout, QLabel,
    QLineEdit, QMainWindow, QMenu, QMessageBox, QPlainTextEdit, QProgressBar,
    QPushButton, QTabWidget, QTableWidget, QTableWidgetItem,
    QVBoxLayout, QWidget, QInputDialog,
)

from generation_service import GenerationValidationError, ReelGenerationService
from logging_setup import configure_logging, install_exception_hooks
from media_runtime import find_ffmpeg
from subtitle_editing import sample_text as subtitle_sample_text
from subtitle_preview import render_subtitle_preview
from subtitle_rendering import SUBTITLE_STYLE_PRESETS
from reel_constants import AUDIO_EXTS, IMAGE_EXTS, VIDEO_EXTS, APP_NAME, APP_VERSION
from .media_helpers import ImagePreparationCancelled, prepare_image_clip
from .coverage_review import CoverageReviewDialog


PROFILE_PRESETS: dict[str, tuple[int, int, int]] = {
    "Video vertical 9:16 · 1080 × 1920 · 30 FPS": (1080, 1920, 30),
    "Vertical ligero · 720 × 1280 · 30 FPS": (720, 1280, 30),
    "Cuadrado · 1080 × 1080 · 30 FPS": (1080, 1080, 30),
    "Horizontal · 1920 × 1080 · 30 FPS": (1920, 1080, 30),
}

def application_icon() -> QIcon:
    """Carga el icono incluido junto a la interfaz o dentro del bundle PyInstaller."""
    candidates: list[Path] = []
    bundle_root = getattr(sys, "_MEIPASS", None)
    if bundle_root:
        candidates.append(Path(bundle_root) / "riluma_desktop" / "assets" / "riluma_icon.png")
    candidates.append(Path(__file__).resolve().parent / "assets" / "riluma_icon.png")
    for candidate in candidates:
        if candidate.is_file():
            icon = QIcon(str(candidate))
            if not icon.isNull():
                return icon
    return QIcon()


APP_STYLESHEET = """
/* Paleta Riluma inspirada en la referencia: blanco/lavanda, violeta y turquesa.
   Se modifican exclusivamente colores; geometría, distribución y controles UX se conservan. */
QWidget {
    background: #FAFAFE;
    color: #292740;
    font-family: 'Inter', 'Segoe UI', sans-serif;
    font-size: 14px;
}
QMainWindow, QDialog { background: #F8F7FC; }
QLabel { background: transparent; color: #292740; }
QLabel#brand { font-size: 30px; font-weight: 750; color: #373352; }
QLabel#brandIcon { background: transparent; padding: 0; border: 0; }
QLabel#subtitle { color: #747188; font-size: 14px; }
QLabel#sectionTitle { font-size: 17px; font-weight: 700; color: #383550; }
QLabel#muted { color: #747188; }

QPushButton {
    background: #FFFFFF;
    color: #514E69;
    border: 1px solid #E6E3F1;
    border-radius: 3px;
    padding: 9px 14px;
    font-weight: 600;
}
QPushButton:hover {
    background: #F5F3FF;
    border-color: #D8D3F1;
    color: #5E56A8;
}
QPushButton:pressed { background: #EEEBFF; border-color: #CFC9EF; }
QPushButton:disabled {
    color: #B5B2C2;
    background: #F5F4F9;
    border-color: #EDEBF3;
}
QPushButton#addFilesButton {
    background: #F7FCFB;
    border: 1px solid #B8E8E3;
    color: #427D79;
}
QPushButton#addFilesButton:hover { background: #EAF9F7; border-color: #91DCD5; }
QPushButton#advancedButton {
    background: #F6F4FF;
    border: 1px solid #DDD8F4;
    color: #625BA7;
}
QPushButton#advancedButton:hover { background: #EEEBFF; border-color: #CFC8F0; }
QPushButton#generateButton {
    background: #7168D1;
    border: 1px solid #7168D1;
    color: #FFFFFF;
    font-size: 16px;
    font-weight: 700;
    padding: 13px;
}
QPushButton#generateButton:hover { background: #6258BF; border-color: #6258BF; }
QPushButton#generateButton:pressed { background: #544BAF; border-color: #544BAF; }
QPushButton#cancelButton {
    background: #FFF2F4;
    border: 1px solid #F4D8E0;
    color: #B35C73;
}
QPushButton#cancelButton:hover { background: #FFE9EE; border-color: #EDC4D0; }

QTableWidget {
    background: #FFFFFF;
    alternate-background-color: #FBFAFF;
    color: #33314C;
    border: 1px solid #E7E4F0;
    gridline-color: #F0EEF6;
    selection-background-color: #EAE7FF;
    selection-color: #3F3A70;
}
QTableWidget::item { padding: 5px; }
QTableWidget::item:hover { background: #F6F4FF; }
QHeaderView::section {
    background: #F3F1FB;
    color: #5C5878;
    font-weight: 700;
    padding: 7px;
    border: 1px solid #E8E5F1;
}
QTableCornerButton::section { background: #F3F1FB; border: 1px solid #E8E5F1; }

QLineEdit, QSpinBox, QDoubleSpinBox, QPlainTextEdit {
    color: #33314C;
    border: 1px solid #E4E1EF;
    border-radius: 8px;
    padding: 7px 10px;
    background: #FFFFFF;
    selection-background-color: #E6E2FF;
    selection-color: #37325F;
}
QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QPlainTextEdit:focus {
    border: 1px solid #9B93E6;
    background: #FFFFFF;
}

/* Selectores desplegables: superficie blanca, borde lavanda y rail de flecha suave. */
QComboBox {
    color: #373450;
    background: #FFFFFF;
    border: 1px solid #DED9EF;
    border-radius: 8px;
    padding: 7px 38px 7px 11px;
    min-height: 22px;
    selection-background-color: #EAE7FF;
    selection-color: #3F3A70;
}
QComboBox:hover {
    background: #FEFDFF;
    border-color: #C8C1EA;
}
QComboBox:focus, QComboBox:on {
    background: #FFFFFF;
    border: 1px solid #8F86DD;
}
QComboBox:disabled {
    color: #AAA7B8;
    background: #F5F4F9;
    border-color: #E8E5EF;
}
QComboBox::drop-down {
    subcontrol-origin: padding;
    subcontrol-position: top right;
    width: 32px;
    background: #F6F4FF;
    border-left: 1px solid #EEEAF7;
    border-top-right-radius: 7px;
    border-bottom-right-radius: 7px;
}
QComboBox::drop-down:hover, QComboBox::drop-down:on {
    background: #EAE7FF;
    border-left-color: #DDD7F2;
}
QComboBox::down-arrow {
    width: 9px;
    height: 9px;
}
QComboBox QAbstractItemView {
    background: #FFFFFF;
    color: #373450;
    border: 1px solid #DCD6EF;
    border-radius: 9px;
    padding: 5px;
    outline: 0;
    selection-background-color: #EAE7FF;
    selection-color: #514A94;
}
QComboBox QAbstractItemView::item {
    min-height: 27px;
    padding: 7px 10px;
    border-radius: 5px;
    color: #514E69;
    background: transparent;
}
QComboBox QAbstractItemView::item:hover {
    background: #F3F0FF;
    color: #514A94;
}
QComboBox QAbstractItemView::item:selected {
    background: #EAE7FF;
    color: #514A94;
    font-weight: 600;
}

/* Los controles numéricos comparten el mismo lenguaje visual del selector. */
QSpinBox::up-button, QDoubleSpinBox::up-button {
    subcontrol-origin: border;
    subcontrol-position: top right;
    width: 23px;
    background: #F6F4FF;
    border-left: 1px solid #EEEAF7;
    border-top-right-radius: 7px;
}
QSpinBox::down-button, QDoubleSpinBox::down-button {
    subcontrol-origin: border;
    subcontrol-position: bottom right;
    width: 23px;
    background: #F6F4FF;
    border-left: 1px solid #EEEAF7;
    border-bottom-right-radius: 7px;
}
QSpinBox::up-button:hover, QSpinBox::down-button:hover,
QDoubleSpinBox::up-button:hover, QDoubleSpinBox::down-button:hover {
    background: #EAE7FF;
}
QCheckBox { background: transparent; color: #514E69; spacing: 8px; }
QCheckBox::indicator {
    width: 15px; height: 15px;
    background: #FFFFFF;
    border: 1px solid #D9D5E8;
    border-radius: 3px;
}
QCheckBox::indicator:checked { background: #786FDE; border-color: #786FDE; }

QTabWidget::pane { border: 1px solid #E5E1F0; background: #FFFFFF; }
QTabBar::tab {
    background: #F3F1FB;
    color: #706D86;
    padding: 9px 16px;
    border: 1px solid #E5E1F0;
}
QTabBar::tab:selected {
    background: #FFFFFF;
    color: #5D56A8;
    border-bottom-color: #FFFFFF;
}
QTabBar::tab:hover:!selected { background: #ECE9FB; color: #5F58A7; }

QProgressBar {
    background: #EFEDF7;
    color: #5F5A83;
    border: 0;
    height: 12px;
    text-align: center;
}
QProgressBar::chunk { background: #48C9C2; }
QFrame#statusRule { background: #D9D5F0; max-height: 5px; min-height: 5px; border: 0; }
QScrollBar:vertical, QScrollBar:horizontal { background: #F6F5FA; border: 0; }
QScrollBar:vertical { width: 10px; margin: 0; }
QScrollBar:horizontal { height: 10px; margin: 0; }
QScrollBar::handle:vertical, QScrollBar::handle:horizontal {
    background: #D6D1EA; border-radius: 4px; min-height: 24px; min-width: 24px;
}
QScrollBar::handle:vertical:hover, QScrollBar::handle:horizontal:hover { background: #AAA2DE; }
QScrollBar::add-line, QScrollBar::sub-line { border: 0; background: transparent; }
QToolTip { background: #373352; color: #FFFFFF; border: 0; padding: 5px 7px; }
QMenu {
    background: #FFFFFF;
    color: #383550;
    border: 1px solid #E1DCEF;
    border-radius: 9px;
    padding: 5px;
}
QMenu::item {
    padding: 8px 24px 8px 12px;
    border-radius: 5px;
    margin: 2px 3px;
}
QMenu::item:selected { background: #EAE7FF; color: #4D468D; }
QMenu::separator { height: 1px; background: #EEEAF5; margin: 5px 8px; }
"""


class UiSignals(QObject):
    log = Signal(str)
    progress = Signal(int, str)
    finished = Signal(str, str)
    subtitle_renamed = Signal(str, str)
    coverage_review_requested = Signal(object)


class SubtitlePreviewWorker(QThread):
    """Renderiza una muestra exacta de subtítulos sin bloquear el diálogo."""

    preview_ready = Signal(int, str, str)

    def __init__(self, request_id: int, output_path: Path, style: str, font_scale: float,
                 position: str, sample: str, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.request_id = request_id
        self.output_path = output_path
        self.style = style
        self.font_scale = font_scale
        self.position = position
        self.sample = sample

    def run(self) -> None:
        try:
            rendered = render_subtitle_preview(
                self.output_path,
                style=self.style,
                font_scale=self.font_scale,
                position=self.position,
                width=360,
                height=640,
                fps=24,
                sample_text=self.sample,
                timeout=12,
            )
        except Exception as exc:
            self.preview_ready.emit(self.request_id, "", str(exc))
            return
        self.preview_ready.emit(self.request_id, str(rendered), "")


class AdvancedSettingsDialog(QDialog):
    """Configuración avanzada independiente de la lógica de renderizado."""

    def __init__(self, settings: dict[str, Any], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Configuración avanzada de Riluma")
        self.resize(760, 720)
        self.settings = dict(settings)
        root = QVBoxLayout(self)
        self.tabs = QTabWidget()
        root.addWidget(self.tabs)

        export_tab = QWidget()
        export_form = QFormLayout(export_tab)
        self.profile = QComboBox()
        for label, dimensions in PROFILE_PRESETS.items():
            self.profile.addItem(label, dimensions)
        self._set_combo_data(self.profile, self.settings.get("profile_dimensions", PROFILE_PRESETS[next(iter(PROFILE_PRESETS))]))
        export_form.addRow("Formato de salida", self.profile)

        self.quality = self._combo(["Alta", "Equilibrada", "Ligera"], self.settings.get("encoding_quality", "Equilibrada"))
        export_form.addRow("Calidad de codificación", self.quality)
        self.montage_order = self._combo([
            "AutoDirector (edición inteligente)",
            "Automático (calidad y variedad)",
            "Orden de la lista",
            "Semántico (CLIP local)",
        ], self.settings.get("montage_order", "AutoDirector (edición inteligente)"))
        export_form.addRow("Orden del montaje", self.montage_order)
        self.shot_duration = QDoubleSpinBox()
        self.shot_duration.setRange(2.0, 8.0)
        self.shot_duration.setSingleStep(0.5)
        self.shot_duration.setSuffix(" s")
        self.shot_duration.setValue(float(self.settings.get("shot_duration", 4.0)))
        export_form.addRow("Duración media por toma", self.shot_duration)
        self.framing = self._combo(["Rellenar y recortar", "Fondo desenfocado"], self.settings.get("framing", "Rellenar y recortar"))
        export_form.addRow("Encuadre", self.framing)
        self.preview = QCheckBox("Crear una exportación de prueba más rápida")
        self.preview.setChecked(bool(self.settings.get("preview", False)))
        export_form.addRow("Vista previa", self.preview)
        self.semantic_model = self._path_row(str(self.settings.get("semantic_model_path", "")), directory=True)
        export_form.addRow("Carpeta del modelo CLIP", self.semantic_model[0])
        self.output = self._path_row(str(self.settings.get("output", Path.home() / "Videos" / "Riluma" / "Video_corto.mp4")), save_file=True)
        export_form.addRow("Guardar video en", self.output[0])
        self.closing_video = self._path_row(str(self.settings.get("closing_video", "")), file_filter="Videos (*.mp4 *.mov *.mkv *.webm *.avi *.m4v)")
        export_form.addRow("Video de cierre (opcional)", self.closing_video[0])
        self.tabs.addTab(export_tab, "Exportación")

        audio_tab = QWidget()
        audio_form = QFormLayout(audio_tab)
        self.subtitles = QCheckBox("Incluir subtítulos")
        self.subtitles.setChecked(bool(self.settings.get("subtitles", True)))
        audio_form.addRow("Subtítulos", self.subtitles)
        self.subtitle_mode = self._combo([
            "Automáticos (Whisper)", "Archivo SRT", "Texto manual"
        ], self.settings.get("subtitle_mode", "Automáticos (Whisper)"))
        audio_form.addRow("Origen de subtítulos", self.subtitle_mode)
        self.srt = self._path_row(str(self.settings.get("subtitle_srt_path", "")), file_filter="Subtítulos (*.srt)")
        audio_form.addRow("Archivo SRT", self.srt[0])
        self.manual_text = QPlainTextEdit(str(self.settings.get("manual_subtitle_text", "")))
        self.manual_text.setPlaceholderText("Escribe el texto que aparecerá como subtítulos…")
        self.manual_text.setMaximumHeight(110)
        audio_form.addRow("Texto manual", self.manual_text)
        self.whisper_model = self._combo(["small", "medium", "large-v3-turbo", "large-v3"], self.settings.get("whisper_model", "medium"))
        audio_form.addRow("Modelo Whisper", self.whisper_model)
        self.whisper_language = self._combo(["es", "auto", "en", "pt", "fr", "de", "it"], self.settings.get("whisper_language", "es"))
        audio_form.addRow("Idioma", self.whisper_language)
        self.whisper_accuracy = self._combo(["balanced", "high"], self.settings.get("whisper_accuracy", "balanced"))
        audio_form.addRow("Precisión de transcripción", self.whisper_accuracy)
        # El catálogo se obtiene del mismo registro que utiliza el renderizador:
        # así ningún preset queda oculto ni puede desincronizarse la interfaz.
        self.subtitle_style = self._combo(list(SUBTITLE_STYLE_PRESETS.keys()), self.settings.get("subtitle_style", "Karaoke"))
        for style_name in self.subtitle_style_names():
            self.subtitle_style.setItemData(
                self.subtitle_style.findText(style_name),
                self._subtitle_style_tooltip(style_name),
                Qt.ItemDataRole.ToolTipRole,
            )

        style_row = QWidget()
        style_layout = QHBoxLayout(style_row)
        style_layout.setContentsMargins(0, 0, 0, 0)
        style_layout.setSpacing(12)
        style_layout.addWidget(self.subtitle_style, 1, Qt.AlignmentFlag.AlignVCenter)

        preview_column = QVBoxLayout()
        preview_column.setContentsMargins(0, 0, 0, 0)
        preview_column.setSpacing(4)
        self.subtitle_preview_label = QLabel("Preparando vista previa…")
        self.subtitle_preview_label.setObjectName("subtitleStylePreview")
        self.subtitle_preview_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.subtitle_preview_label.setFixedSize(96, 170)
        self.subtitle_preview_label.setWordWrap(True)
        self.subtitle_preview_label.setAccessibleName("Vista previa del estilo de subtítulos")
        self.subtitle_preview_label.setToolTip(
            "Muestra del estilo seleccionado sobre un fondo neutro. La exportación utiliza el mismo preset."
        )
        self.subtitle_preview_label.setStyleSheet(
            "QLabel#subtitleStylePreview { background: #273247; color: #FFFFFF; "
            "border: 1px solid #DCD6EF; border-radius: 9px; padding: 4px; }"
        )
        preview_caption = QLabel("Vista previa")
        preview_caption.setObjectName("muted")
        preview_caption.setAlignment(Qt.AlignmentFlag.AlignCenter)
        preview_column.addWidget(self.subtitle_preview_label, 0, Qt.AlignmentFlag.AlignHCenter)
        preview_column.addWidget(preview_caption)
        style_layout.addLayout(preview_column)
        audio_form.addRow("Estilo", style_row)
        self.subtitle_position = self._combo(["Abajo", "Centro", "Arriba"], self.settings.get("subtitle_position", "Abajo"))
        audio_form.addRow("Posición", self.subtitle_position)
        self.subtitle_scale = QDoubleSpinBox()
        self.subtitle_scale.setRange(0.5, 2.0)
        self.subtitle_scale.setSingleStep(0.1)
        self.subtitle_scale.setValue(float(self.settings.get("subtitle_font_scale", 1.0)))
        audio_form.addRow("Tamaño de subtítulos", self.subtitle_scale)
        self.music_volume = QDoubleSpinBox()
        self.music_volume.setRange(0.0, 1.0)
        self.music_volume.setSingleStep(0.05)
        self.music_volume.setDecimals(2)
        self.music_volume.setValue(float(self.settings.get("music_volume", 0.12)))
        audio_form.addRow("Volumen de música", self.music_volume)
        self.tabs.addTab(audio_tab, "Subtítulos y audio")

        watermark_tab = QWidget()
        watermark_form = QFormLayout(watermark_tab)
        self.watermark_enabled = QCheckBox("Incluir marca de agua")
        self.watermark_enabled.setChecked(bool(self.settings.get("watermark_enabled", False)))
        watermark_form.addRow("Marca de agua", self.watermark_enabled)
        self.watermark_mode = self._combo(["Texto", "Imagen"], self.settings.get("watermark_mode", "Texto"))
        watermark_form.addRow("Tipo", self.watermark_mode)
        self.watermark_text = QLineEdit(str(self.settings.get("watermark_text", "")))
        watermark_form.addRow("Texto", self.watermark_text)
        self.watermark_image = self._path_row(str(self.settings.get("watermark_image", "")), file_filter="Imágenes (*.png *.jpg *.jpeg *.webp *.bmp)")
        watermark_form.addRow("Imagen", self.watermark_image[0])
        self.watermark_position = self._combo(["Abajo derecha", "Abajo izquierda", "Arriba derecha", "Arriba izquierda"], self.settings.get("watermark_position", "Abajo derecha"))
        watermark_form.addRow("Posición", self.watermark_position)
        self.watermark_opacity = QDoubleSpinBox()
        self.watermark_opacity.setRange(0.1, 1.0)
        self.watermark_opacity.setSingleStep(0.05)
        self.watermark_opacity.setValue(float(self.settings.get("watermark_opacity", 0.85)))
        watermark_form.addRow("Opacidad", self.watermark_opacity)
        self.watermark_size = QDoubleSpinBox()
        self.watermark_size.setRange(5.0, 60.0)
        self.watermark_size.setSuffix(" %")
        self.watermark_size.setValue(float(self.settings.get("watermark_size", 25.0)))
        watermark_form.addRow("Tamaño", self.watermark_size)
        self.tabs.addTab(watermark_tab, "Marca de agua")

        self._subtitle_preview_directory = tempfile.TemporaryDirectory(prefix="riluma-subtitle-styles-")
        self._subtitle_preview_request_id = 0
        self._subtitle_preview_worker: SubtitlePreviewWorker | None = None
        self._subtitle_preview_pending = False
        self._subtitle_preview_timer = QTimer(self)
        self._subtitle_preview_timer.setSingleShot(True)
        self._subtitle_preview_timer.setInterval(250)
        self._subtitle_preview_timer.timeout.connect(self._render_subtitle_style_preview)

        self.subtitles.toggled.connect(self._sync_subtitle_controls)
        self.subtitle_mode.currentTextChanged.connect(self._sync_subtitle_controls)
        self.subtitle_style.currentTextChanged.connect(self._schedule_subtitle_style_preview)
        self.subtitle_position.currentTextChanged.connect(self._schedule_subtitle_style_preview)
        self.subtitle_scale.valueChanged.connect(self._schedule_subtitle_style_preview)
        self.manual_text.textChanged.connect(self._schedule_subtitle_style_preview)
        self.srt[1].textChanged.connect(self._schedule_subtitle_style_preview)
        self.montage_order.currentTextChanged.connect(self._sync_semantic_controls)
        self.watermark_enabled.toggled.connect(self._sync_watermark_controls)
        self.watermark_mode.currentTextChanged.connect(self._sync_watermark_controls)
        self._sync_subtitle_controls()
        self._sync_semantic_controls()
        self._sync_watermark_controls()

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel | QDialogButtonBox.StandardButton.Save)
        save_button = buttons.button(QDialogButtonBox.StandardButton.Save)
        cancel_button = buttons.button(QDialogButtonBox.StandardButton.Cancel)
        if save_button is not None:
            save_button.setText("Guardar")
            save_button.setAccessibleName("Guardar configuración")
            save_button.setObjectName("saveSettingsButton")
        if cancel_button is not None:
            cancel_button.setText("Cancelar")
            cancel_button.setAccessibleName("Cancelar cambios")
            cancel_button.setObjectName("cancelSettingsButton")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)

    @staticmethod
    def _combo(values: list[str], current: str) -> QComboBox:
        combo = QComboBox()
        combo.addItems(values)
        index = combo.findText(str(current))
        if index >= 0:
            combo.setCurrentIndex(index)
        return combo

    @staticmethod
    def _set_combo_data(combo: QComboBox, data: tuple[int, int, int]) -> None:
        for index in range(combo.count()):
            if combo.itemData(index) == tuple(data):
                combo.setCurrentIndex(index)
                return

    def _path_row(self, initial: str, *, directory: bool = False, save_file: bool = False, file_filter: str = "Todos los archivos (*)") -> tuple[QWidget, QLineEdit]:
        container = QWidget()
        row = QHBoxLayout(container)
        row.setContentsMargins(0, 0, 0, 0)
        edit = QLineEdit(initial)
        button = QPushButton("Examinar…")
        button.clicked.connect(lambda: self._browse_path(edit, directory, save_file, file_filter))
        row.addWidget(edit, 1)
        row.addWidget(button)
        return container, edit

    def _browse_path(self, edit: QLineEdit, directory: bool, save_file: bool, file_filter: str) -> None:
        if directory:
            value = QFileDialog.getExistingDirectory(self, "Seleccionar carpeta", edit.text() or str(Path.home()))
        elif save_file:
            value, _ = QFileDialog.getSaveFileName(self, "Guardar video", edit.text(), "Video MP4 (*.mp4)")
        else:
            value, _ = QFileDialog.getOpenFileName(self, "Seleccionar archivo", edit.text() or str(Path.home()), file_filter)
        if value:
            edit.setText(value)

    @staticmethod
    def subtitle_style_names() -> tuple[str, ...]:
        return tuple(SUBTITLE_STYLE_PRESETS.keys())

    @staticmethod
    def _subtitle_style_tooltip(style: str) -> str:
        descriptions = {
            "Karaoke": "Resalta cada palabra al ritmo de la voz.",
            "NeoVerde": "Karaoke con resaltado verde brillante.",
            "Clásico": "Subtítulo tradicional blanco con contorno.",
            "Minimalista": "Texto limpio, ligero y discreto.",
            "Caja sólida": "Texto blanco sobre una caja de alto contraste.",
            "Neón": "Colores luminosos con contorno marcado.",
            "Impacto": "Tipografía grande y contundente.",
            "Pastel": "Colores suaves y apariencia amable.",
            "Viral Pop": "Palabras en mayúsculas con ritmo dinámico.",
            "Palabra clave": "Resalta automáticamente términos importantes.",
            "Punchline": "Frases cortas, grandes y enfáticas.",
            "Reacción": "Karaoke dinámico con resaltado amarillo.",
        }
        return descriptions.get(style, "Estilo de subtítulos de Riluma.")

    def _sync_subtitle_controls(self) -> None:
        active = self.subtitles.isChecked()
        mode = self.subtitle_mode.currentText()
        self.subtitle_mode.setEnabled(active)
        self.srt[0].setEnabled(active and mode == "Archivo SRT")
        self.manual_text.setEnabled(active and mode == "Texto manual")
        whisper_active = active and mode == "Automáticos (Whisper)"
        for widget in (self.whisper_model, self.whisper_language, self.whisper_accuracy):
            widget.setEnabled(whisper_active)
        for widget in (self.subtitle_style, self.subtitle_position, self.subtitle_scale):
            widget.setEnabled(active)
        if active:
            self._schedule_subtitle_style_preview()
        else:
            self._subtitle_preview_timer.stop()
            self._subtitle_preview_request_id += 1
            self._subtitle_preview_pending = False
            self.subtitle_preview_label.setPixmap(QPixmap())
            self.subtitle_preview_label.setText("Subtítulos desactivados")

    def _schedule_subtitle_style_preview(self, *_args: Any) -> None:
        if not self.subtitles.isChecked():
            return
        self._subtitle_preview_request_id += 1
        self._subtitle_preview_timer.start()
        self.subtitle_preview_label.setText("Actualizando vista previa…")

    def _render_subtitle_style_preview(self) -> None:
        if not self.subtitles.isChecked():
            return
        if self._subtitle_preview_worker is not None:
            self._subtitle_preview_pending = True
            return

        style = self.subtitle_style.currentText()
        sample = subtitle_sample_text(
            self.subtitle_mode.currentText(),
            self.manual_text.toPlainText(),
            self.srt[1].text(),
            style,
        )
        request_id = self._subtitle_preview_request_id
        output = Path(self._subtitle_preview_directory.name) / f"style-preview-{request_id}.png"
        worker = SubtitlePreviewWorker(
            request_id,
            output,
            style,
            self.subtitle_scale.value(),
            self.subtitle_position.currentText(),
            sample,
            self,
        )
        worker.preview_ready.connect(self._on_subtitle_style_preview_ready)
        worker.finished.connect(self._on_subtitle_preview_worker_finished)
        self._subtitle_preview_worker = worker
        self.subtitle_preview_label.setText("Generando muestra…")
        worker.start()

    def _on_subtitle_style_preview_ready(self, request_id: int, image_path: str, error: str) -> None:
        if request_id != self._subtitle_preview_request_id:
            return
        if error or not image_path:
            self.subtitle_preview_label.setPixmap(QPixmap())
            self.subtitle_preview_label.setText("Vista previa no disponible\nComprueba FFmpeg")
            self.subtitle_preview_label.setToolTip(str(error or "No se pudo crear la muestra."))
            return
        pixmap = QPixmap(image_path)
        if pixmap.isNull():
            self.subtitle_preview_label.setText("No se pudo cargar la muestra")
            return
        self.subtitle_preview_label.setText("")
        self.subtitle_preview_label.setPixmap(
            pixmap.scaled(
                self.subtitle_preview_label.size(),
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
        )

    def _on_subtitle_preview_worker_finished(self) -> None:
        worker = self._subtitle_preview_worker
        self._subtitle_preview_worker = None
        if worker is not None:
            worker.deleteLater()
        should_render_pending = self._subtitle_preview_pending and self.subtitles.isChecked()
        self._subtitle_preview_pending = False
        if should_render_pending:
            self._render_subtitle_style_preview()

    def done(self, result: int) -> None:
        self._subtitle_preview_timer.stop()
        worker = self._subtitle_preview_worker
        if worker is not None and worker.isRunning():
            # La muestra se genera en un único fotograma y FFmpeg tiene timeout acotado.
            # Esperar aquí evita destruir un QThread todavía activo al cerrar el diálogo.
            worker.wait()
        try:
            self._subtitle_preview_directory.cleanup()
        except OSError:
            pass
        super().done(result)

    def _sync_semantic_controls(self) -> None:
        self.semantic_model[0].setEnabled(
            self.montage_order.currentText() in (
                "AutoDirector (edición inteligente)", "Semántico (CLIP local)"
            )
        )

    def _sync_watermark_controls(self) -> None:
        enabled = self.watermark_enabled.isChecked()
        image_mode = self.watermark_mode.currentText() == "Imagen"
        self.watermark_mode.setEnabled(enabled)
        self.watermark_text.setEnabled(enabled and not image_mode)
        self.watermark_image[0].setEnabled(enabled and image_mode)
        self.watermark_position.setEnabled(enabled)
        self.watermark_opacity.setEnabled(enabled)
        self.watermark_size.setEnabled(enabled)

    def values(self) -> dict[str, Any]:
        return {
            "profile_dimensions": self.profile.currentData(),
            "encoding_quality": self.quality.currentText(),
            "montage_order": self.montage_order.currentText(),
            "shot_duration": self.shot_duration.value(),
            "framing": self.framing.currentText(),
            "preview": self.preview.isChecked(),
            "semantic_model_path": self.semantic_model[1].text().strip(),
            "output": self.output[1].text().strip(),
            "closing_video": self.closing_video[1].text().strip(),
            "subtitles": self.subtitles.isChecked(),
            "subtitle_mode": self.subtitle_mode.currentText(),
            "subtitle_srt_path": self.srt[1].text().strip(),
            "manual_subtitle_text": self.manual_text.toPlainText(),
            "whisper_model": self.whisper_model.currentText(),
            "whisper_language": self.whisper_language.currentText(),
            "whisper_accuracy": self.whisper_accuracy.currentText(),
            "subtitle_style": self.subtitle_style.currentText(),
            "subtitle_position": self.subtitle_position.currentText(),
            "subtitle_font_scale": self.subtitle_scale.value(),
            "music_volume": self.music_volume.value(),
            "watermark_enabled": self.watermark_enabled.isChecked(),
            "watermark_mode": self.watermark_mode.currentText(),
            "watermark_text": self.watermark_text.text().strip(),
            "watermark_image": self.watermark_image[1].text().strip(),
            "watermark_position": self.watermark_position.currentText(),
            "watermark_opacity": self.watermark_opacity.value(),
            "watermark_size": self.watermark_size.value(),
        }


class RilumaWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle(f"Riluma {APP_VERSION}")
        self._application_icon = application_icon()
        if not self._application_icon.isNull():
            self.setWindowIcon(self._application_icon)
        self.resize(1240, 820)
        self.setMinimumSize(900, 650)
        self.logger, self.log_path = configure_logging()
        self.service = ReelGenerationService()
        self.signals = UiSignals()
        self.signals.log.connect(self._append_log)
        self.signals.progress.connect(self._set_progress)
        self.signals.finished.connect(self._finish_generation)
        self.signals.subtitle_renamed.connect(self._subtitle_renamed)
        self.signals.coverage_review_requested.connect(self._open_coverage_review)
        self.cancel_event = threading.Event()
        self.busy = False
        self._temporary_images: tempfile.TemporaryDirectory[str] | None = None
        self._render_thread: threading.Thread | None = None
        self._advanced_values: dict[str, Any] = {
            "profile_dimensions": PROFILE_PRESETS["Video vertical 9:16 · 1080 × 1920 · 30 FPS"],
            "encoding_quality": "Equilibrada",
            "montage_order": "AutoDirector (edición inteligente)",
            "shot_duration": 4.0,
            "framing": "Rellenar y recortar",
            "preview": False,
            "output": str(Path.home() / "Videos" / "Riluma" / "Video_corto.mp4"),
            "subtitle_mode": "Automáticos (Whisper)",
            "subtitles": True,
            "whisper_model": "medium",
            "whisper_language": "es",
            "whisper_accuracy": "balanced",
            "subtitle_style": "Karaoke",
            "subtitle_position": "Abajo",
            "subtitle_font_scale": 1.0,
            "music_volume": 0.12,
            "watermark_mode": "Texto",
            "watermark_position": "Abajo derecha",
            "watermark_opacity": 0.85,
            "watermark_size": 25.0,
        }
        self._build_ui()
        self._set_status(f"Listo para añadir archivos · Salida: {Path(self._advanced_values['output']).parent}")
        install_exception_hooks(self.logger)

    def _build_ui(self) -> None:
        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(26, 24, 26, 20)
        root.setSpacing(13)

        # Identidad de marca: icono a la izquierda del nombre, sin alterar
        # los márgenes ni el orden del resto de controles de la ventana.
        brand_row = QHBoxLayout()
        brand_row.setContentsMargins(0, 0, 0, 0)
        brand_row.setSpacing(10)
        brand_icon = QLabel()
        brand_icon.setObjectName("brandIcon")
        brand_icon.setFixedSize(40, 40)
        brand_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        brand_icon.setAccessibleName("Icono de Riluma")
        brand_icon.setToolTip(APP_NAME)
        if not self._application_icon.isNull():
            brand_icon.setPixmap(self._application_icon.pixmap(40, 40))
        brand_row.addWidget(brand_icon, 0, Qt.AlignmentFlag.AlignVCenter)

        brand = QLabel(APP_NAME)
        brand.setObjectName("brand")
        brand_row.addWidget(brand, 0, Qt.AlignmentFlag.AlignVCenter)
        brand_row.addStretch(1)
        root.addLayout(brand_row)

        subtitle = QLabel("Generador inteligente de videos cortos para Instagram, Facebook y YouTube.")
        subtitle.setObjectName("subtitle")
        subtitle.setWordWrap(True)
        root.addWidget(subtitle)
        root.addSpacing(12)

        section_row = QHBoxLayout()
        title = QLabel("Tus archivos")
        title.setObjectName("sectionTitle")
        section_row.addWidget(title)
        section_row.addStretch(1)
        self.add_button = QPushButton("＋  Añadir archivos")
        self.add_button.setObjectName("addFilesButton")
        self.add_button.clicked.connect(self.add_files)
        section_row.addWidget(self.add_button)
        root.addLayout(section_row)

        self.table = QTableWidget(0, 2)
        self.table.setHorizontalHeaderLabels(["TIPO", "ARCHIVO"])
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.setColumnWidth(0, 150)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table.setAlternatingRowColors(True)
        self.table.setSortingEnabled(False)
        self.table.setDragEnabled(True)
        self.table.setAcceptDrops(True)
        self.table.setDropIndicatorShown(True)
        self.table.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        self.table.setDefaultDropAction(Qt.DropAction.MoveAction)
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._show_context_menu)
        self.table.setMinimumHeight(300)
        root.addWidget(self.table, 1)
        self.table.itemSelectionChanged.connect(self._update_selection_status)
        self.delete_shortcut = QShortcut(QKeySequence("Delete"), self.table)
        self.delete_shortcut.activated.connect(self.remove_selected)
        self.move_up_shortcut = QShortcut(QKeySequence("Ctrl+Up"), self.table)
        self.move_up_shortcut.activated.connect(lambda: self.move_selected(-1))
        self.move_down_shortcut = QShortcut(QKeySequence("Ctrl+Down"), self.table)
        self.move_down_shortcut.activated.connect(lambda: self.move_selected(1))

        help_text = QLabel(
            "Combina vídeos e imágenes para crear el video corto. Añade primero la narración y, por separado, música opcional.\n"
            "Selecciona un archivo y pulsa Supr para quitarlo. Usa Ctrl + ↑ / ↓ para cambiar el orden."
        )
        help_text.setObjectName("muted")
        help_text.setWordWrap(True)
        root.addWidget(help_text)

        self.advanced_button = QPushButton("Configuración avanzada…")
        self.advanced_button.setObjectName("advancedButton")
        self.advanced_button.clicked.connect(self.open_advanced)
        root.addWidget(self.advanced_button)

        action_row = QHBoxLayout()
        self.generate_button = QPushButton("Generar video")
        self.generate_button.setObjectName("generateButton")
        self.generate_button.clicked.connect(self.generate_reel)
        action_row.addWidget(self.generate_button, 1)
        self.cancel_button = QPushButton("Cancelar")
        self.cancel_button.setObjectName("cancelButton")
        self.cancel_button.clicked.connect(self.cancel_generation)
        self.cancel_button.hide()
        action_row.addWidget(self.cancel_button)
        root.addLayout(action_row)

        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.progress.setTextVisible(False)
        root.addWidget(self.progress)
        self.status = QLabel()
        self.status.setObjectName("muted")
        self.status.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        root.addWidget(self.status)

        self._create_actions()

    def _create_actions(self) -> None:
        add_action = QAction("Añadir archivos…", self)
        add_action.setShortcut(QKeySequence.StandardKey.Open)
        add_action.triggered.connect(self.add_files)
        self.addAction(add_action)

    def _set_status(self, text: str) -> None:
        self.status.setText(text)

    def _append_log(self, text: str) -> None:
        self._set_status(text)

    def _set_progress(self, percent: int, message: str) -> None:
        self.progress.setValue(max(0, min(100, int(percent))))
        if message:
            self._set_status(message)

    def _classify_audio(self, path: Path) -> str | None:
        options = ["Narración", "Música"]
        choice, accepted = QInputDialog.getItem(
            self, "Tipo de audio", f"¿Cómo deseas utilizar {path.name}?", options, 0, False
        )
        return choice if accepted else None

    def add_files(self) -> None:
        if self.busy:
            return
        paths, _ = QFileDialog.getOpenFileNames(
            self, "Añadir medios a Riluma", str(Path.home()),
            "Medios compatibles (*.mp4 *.mov *.mkv *.webm *.avi *.m4v *.mpeg *.mpg *.png *.jpg *.jpeg *.webp *.bmp *.mp3 *.wav *.m4a *.aac *.ogg *.flac *.opus);;Todos los archivos (*)",
        )
        for raw in paths:
            path = Path(raw).expanduser()
            extension = path.suffix.lower()
            if extension in VIDEO_EXTS:
                self._append_file("Vídeo", path)
            elif extension in IMAGE_EXTS:
                self._append_file("Imagen", path)
            elif extension in AUDIO_EXTS:
                kind = self._classify_audio(path)
                if not kind:
                    continue
                target = "Narración" if kind == "Narración" else "Música"
                if target in self._current_types():
                    answer = QMessageBox.question(
                        self, "Reemplazar audio", f"Ya hay un archivo de {kind.lower()}. ¿Deseas reemplazarlo?",
                        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                        QMessageBox.StandardButton.No,
                    )
                    if answer != QMessageBox.StandardButton.Yes:
                        continue
                    self._remove_type(target)
                self._append_file(target, path)
            else:
                QMessageBox.warning(self, "Formato no compatible", f"No se reconoce este tipo de archivo:\n{path.name}")
        self._update_selection_status()

    def _current_types(self) -> set[str]:
        return {self.table.item(row, 0).text() for row in range(self.table.rowCount()) if self.table.item(row, 0)}

    def _append_file(self, kind: str, path: Path) -> None:
        resolved = path.resolve(strict=False)
        for row in range(self.table.rowCount()):
            existing = self.table.item(row, 1)
            if existing and str(existing.data(Qt.ItemDataRole.UserRole)) == str(resolved):
                return
        row = self.table.rowCount()
        self.table.insertRow(row)
        type_item = QTableWidgetItem(kind)
        type_item.setFlags(type_item.flags() & ~Qt.ItemFlag.ItemIsEditable)
        name_item = QTableWidgetItem(path.name)
        name_item.setData(Qt.ItemDataRole.UserRole, str(resolved))
        name_item.setToolTip(str(resolved))
        name_item.setFlags(name_item.flags() & ~Qt.ItemFlag.ItemIsEditable)
        self.table.setItem(row, 0, type_item)
        self.table.setItem(row, 1, name_item)
        self.table.setRowHeight(row, 36)

    def _remove_type(self, kind: str) -> None:
        for row in reversed(range(self.table.rowCount())):
            if self.table.item(row, 0) and self.table.item(row, 0).text() == kind:
                self.table.removeRow(row)

    def remove_selected(self) -> None:
        if self.busy:
            return
        rows = sorted({index.row() for index in self.table.selectionModel().selectedRows()}, reverse=True)
        for row in rows:
            self.table.removeRow(row)
        self._update_selection_status()

    def move_selected(self, delta: int) -> None:
        if self.busy:
            return
        rows = sorted({index.row() for index in self.table.selectionModel().selectedRows()})
        if len(rows) != 1:
            return
        source = rows[0]
        target = max(0, min(self.table.rowCount() - 1, source + delta))
        if target == source:
            return
        values = []
        for column in range(2):
            item = self.table.takeItem(source, column)
            values.append(item)
        self.table.removeRow(source)
        self.table.insertRow(target)
        for column, item in enumerate(values):
            self.table.setItem(target, column, item)
        self.table.selectRow(target)

    def _show_context_menu(self, position) -> None:
        menu = QMenu(self)
        remove_action = menu.addAction("Quitar selección")
        menu.addSeparator()
        up_action = menu.addAction("Mover arriba  ·  Ctrl + ↑")
        down_action = menu.addAction("Mover abajo  ·  Ctrl + ↓")
        selected = menu.exec(self.table.viewport().mapToGlobal(position))
        if selected == remove_action:
            self.remove_selected()
        elif selected == up_action:
            self.move_selected(-1)
        elif selected == down_action:
            self.move_selected(1)

    def _update_selection_status(self) -> None:
        if self.busy:
            return
        counts = {kind: sum(1 for row in range(self.table.rowCount()) if self.table.item(row, 0) and self.table.item(row, 0).text() == kind)
                  for kind in ("Vídeo", "Imagen", "Narración", "Música")}
        pieces = [f"{counts['Vídeo']} vídeos", f"{counts['Imagen']} imágenes"]
        if counts["Narración"]:
            pieces.append("narración lista")
        if counts["Música"]:
            pieces.append("música opcional añadida")
        self._set_status(" · ".join(pieces) + f" · Salida: {Path(self._advanced_values['output']).parent}")

    def open_advanced(self) -> None:
        if self.busy:
            return
        dialog = AdvancedSettingsDialog(self._advanced_values, self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self._advanced_values.update(dialog.values())
            output_folder = Path(self._advanced_values["output"]).expanduser().parent
            self._set_status(f"Configuración actualizada · Salida: {output_folder}")

    def _files_by_type(self) -> dict[str, list[Path]]:
        result: dict[str, list[Path]] = {"Vídeo": [], "Imagen": [], "Narración": [], "Música": []}
        for row in range(self.table.rowCount()):
            type_item, file_item = self.table.item(row, 0), self.table.item(row, 1)
            if not type_item or not file_item:
                continue
            kind = type_item.text()
            path = Path(str(file_item.data(Qt.ItemDataRole.UserRole)))
            if kind in result:
                result[kind].append(path)
        return result

    def generate_reel(self) -> None:
        if self.busy:
            return
        assets = self._files_by_type()
        # Mantén el orden relativo de vídeos e imágenes tal como aparece en la tabla.
        clips = []
        for row in range(self.table.rowCount()):
            type_item, file_item = self.table.item(row, 0), self.table.item(row, 1)
            if type_item and file_item and type_item.text() in ("Vídeo", "Imagen"):
                clips.append(Path(str(file_item.data(Qt.ItemDataRole.UserRole))))
        narration = assets["Narración"][0] if assets["Narración"] else None
        music = assets["Música"][0] if assets["Música"] else None
        if not clips:
            QMessageBox.warning(self, "Faltan archivos", "Añade al menos un vídeo o una imagen para crear el video.")
            return
        if not narration:
            QMessageBox.warning(self, "Falta la narración", "Añade un archivo de audio y clasifícalo como Narración.")
            return

        values = dict(self._advanced_values)
        output_text = str(values.get("output", "")).strip()
        if not output_text:
            QMessageBox.warning(self, "Falta el destino", "Selecciona dónde guardar el video en Configuración avanzada.")
            return
        output = Path(output_text).expanduser()
        if output.suffix.lower() != ".mp4":
            QMessageBox.warning(self, "Destino inválido", "El archivo de salida debe tener la extensión .mp4.")
            return
        if output.exists():
            answer = QMessageBox.question(
                self, "Reemplazar archivo", f"Ya existe este archivo:\n{output}\n\n¿Deseas reemplazarlo?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                return

        values["use_music"] = bool(music)
        values["_riluma_coverage_review_callback"] = self._request_coverage_review
        self.cancel_event = threading.Event()
        self.busy = True
        self._set_busy_ui(True)
        self.progress.setValue(0)
        self._set_status("Preparando archivos y validando el proyecto…")
        self._preparation_thread = threading.Thread(
            target=self._prepare_and_render,
            args=(values, clips, narration, music, output),
            name="RilumaDesktopPrepare",
            daemon=True,
        )
        self._preparation_thread.start()

    def _prepare_and_render(
        self,
        values: dict[str, Any],
        clips: list[Path],
        narration: Path,
        music: Path | None,
        output: Path,
    ) -> None:
        try:
            image_sources = [path for path in clips if path.suffix.lower() in IMAGE_EXTS]
            prepared_images: dict[str, Path] = {}
            if image_sources:
                ffmpeg = find_ffmpeg()
                if not ffmpeg:
                    raise GenerationValidationError("No se encontró FFmpeg. Instálalo y asegúrate de que esté disponible en PATH.")
                self._temporary_images = tempfile.TemporaryDirectory(prefix="riluma_imagenes_")
                temp_dir = Path(self._temporary_images.name)
                for index, image_path in enumerate(image_sources, start=1):
                    if self.cancel_event.is_set():
                        raise ImagePreparationCancelled("Preparación cancelada.")
                    self.signals.progress.emit(
                        int((index - 1) / max(1, len(image_sources)) * 6),
                        f"Preparando imagen {index} de {len(image_sources)}…",
                    )
                    prepared_images[str(image_path.resolve(strict=False))] = prepare_image_clip(
                        image_path, temp_dir, ffmpeg=ffmpeg, index=index,
                        duration=8.0, fps=30, cancel_event=self.cancel_event,
                        on_log=self.signals.log.emit,
                    )

            effective_clips = [
                prepared_images.get(str(path.resolve(strict=False)), path) for path in clips
            ]
            if self.cancel_event.is_set():
                raise ImagePreparationCancelled("Preparación cancelada.")
            job = self.service.prepare_job(
                audio=narration,
                clips=effective_clips,
                music=music,
                closing_video=values.get("closing_video") or None,
                output=output,
                watermark_image=values.get("watermark_image") or None,
                options=values,
                profile_dimensions=tuple(values.get("profile_dimensions", (1080, 1920, 30))),
                encoding_quality=str(values.get("encoding_quality", "Equilibrada")),
                preview=bool(values.get("preview", False)),
                subtitle_srt_path=str(values.get("subtitle_srt_path", "")),
                clip_trims={},
                montage_order=str(values.get("montage_order", "AutoDirector (edición inteligente)")),
                semantic_model_path=str(values.get("semantic_model_path", "")),
                overwrite_confirmed=True,
            )
            if self.cancel_event.is_set():
                raise ImagePreparationCancelled("Preparación cancelada.")
            self.signals.progress.emit(7, "Renderizando el video…")
            self._render_thread = self.service.start(
                job,
                self.cancel_event,
                self.signals.log.emit,
                self.signals.progress.emit,
                self.signals.finished.emit,
                self.signals.subtitle_renamed.emit,
                self.logger,
            )
        except ImagePreparationCancelled as exc:
            self.signals.finished.emit("cancelled", str(exc))
        except Exception as exc:
            self.signals.finished.emit("error", str(exc))

    def _request_coverage_review(self, payload: dict[str, Any]) -> list[str]:
        """Solicita revisión en Qt y espera sin bloquear el hilo de interfaz."""
        request: dict[str, Any] = {
            "payload": payload,
            "completed": threading.Event(),
            "selected_proposal_ids": [],
        }
        self.signals.coverage_review_requested.emit(request)
        while not request["completed"].wait(0.2):
            if self.cancel_event.is_set():
                return []
        return list(request["selected_proposal_ids"])

    def _open_coverage_review(self, request: dict[str, Any]) -> None:
        """Abre el diálogo en el hilo Qt y devuelve solo decisiones explícitas."""
        try:
            if self.cancel_event.is_set():
                return
            ffmpeg = find_ffmpeg()
            if not ffmpeg:
                self._set_status("No se pudieron previsualizar alternativas; se conservará el montaje original.")
                return
            self._set_status("Revisa los planos alternativos antes de continuar con el render…")
            dialog = CoverageReviewDialog(request["payload"], ffmpeg, self)
            if dialog.exec() == QDialog.DialogCode.Accepted:
                request["selected_proposal_ids"] = list(dialog.selected_proposal_ids)
                self._set_status(
                    f"{len(request['selected_proposal_ids'])} alternativa(s) aprobada(s); "
                    "continuando con el render."
                )
            else:
                self._set_status("Revisión cerrada sin cambios; se conserva el montaje original.")
        except Exception as exc:
            self.logger.exception("Falló la revisión de cobertura cinematográfica")
            self._set_status(f"No se pudo abrir la revisión de cobertura: {exc}")
        finally:
            request["completed"].set()

    def cancel_generation(self) -> None:
        if not self.busy:
            return
        self.cancel_event.set()
        self.cancel_button.setEnabled(False)
        self._set_status("Solicitando cancelación segura…")

    def _set_busy_ui(self, busy: bool) -> None:
        self.add_button.setEnabled(not busy)
        self.advanced_button.setEnabled(not busy)
        self.generate_button.setEnabled(not busy)
        self.table.setEnabled(not busy)
        self.cancel_button.setVisible(busy)
        self.cancel_button.setEnabled(busy)

    def _finish_generation(self, status: str, message: str) -> None:
        if self._temporary_images is not None:
            self._temporary_images.cleanup()
            self._temporary_images = None
        self.busy = False
        self._set_busy_ui(False)
        self.cancel_button.setEnabled(True)
        if status == "success":
            self.progress.setValue(100)
            self._set_status("Video creado correctamente · " + str(Path(self._advanced_values["output"]).expanduser()))
            answer = QMessageBox.question(
                self, "Video terminado", message + "\n\n¿Deseas abrir la carpeta de salida?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.Yes,
            )
            if answer == QMessageBox.StandardButton.Yes:
                folder = Path(self._advanced_values["output"]).expanduser().parent
                QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))
        elif status == "cancelled":
            self._set_status("Generación cancelada.")
            QMessageBox.information(self, "Generación cancelada", message)
        else:
            self._set_status("No se pudo generar el video. Revisa el mensaje de error.")
            QMessageBox.critical(self, "Error al generar el video", message)

    def _subtitle_renamed(self, old: str, new: str) -> None:
        current = str(self._advanced_values.get("subtitle_srt_path", ""))
        if current and Path(current).resolve(strict=False) == Path(old).resolve(strict=False):
            self._advanced_values["subtitle_srt_path"] = new

    def closeEvent(self, event) -> None:  # noqa: N802 - Qt API
        if self.busy:
            answer = QMessageBox.question(
                self, "Generación en curso", "Hay un video en proceso. ¿Deseas cancelar y salir?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                event.ignore()
                return
            self.cancel_event.set()
            event.ignore()
            self._set_status("Esperando a que termine la cancelación segura antes de cerrar…")
            return
        event.accept()


def main() -> int:
    app = QApplication.instance() or QApplication([])
    app.setApplicationName(APP_NAME)
    app.setApplicationVersion(APP_VERSION)
    icon = application_icon()
    if not icon.isNull():
        app.setWindowIcon(icon)
    if hasattr(app, "setDesktopFileName"):
        app.setDesktopFileName("riluma")
    app.setStyle("Fusion")
    app.setStyleSheet(APP_STYLESHEET)
    from .editor_window import RilumaEditorWindow

    window = RilumaEditorWindow()
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
