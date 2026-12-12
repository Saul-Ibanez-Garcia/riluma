#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Espacio de edición multipista de Riluma inspirado en editores de vídeo de escritorio."""
from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
import tempfile
from uuid import uuid4

from PySide6.QtCore import (
    QEvent, QPoint, QPointF, QRectF, QSizeF, QStandardPaths,
    QThreadPool, Qt, QTimer, QUrl, Signal,
)
from PySide6.QtGui import (
    QAction, QBrush, QColor, QFont, QKeySequence, QPainter, QPainterPath, QPen,
    QPixmap, QPolygonF, QTransform,
)
from PySide6.QtWidgets import (
    QFrame, QFileDialog, QGraphicsPixmapItem, QGraphicsScene, QGraphicsView,
    QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QMainWindow,
    QMessageBox, QPushButton, QScrollArea, QDoubleSpinBox, QFormLayout,
    QProgressDialog, QSlider, QSplitter, QStackedWidget, QToolButton,
    QVBoxLayout, QWidget, QComboBox, QInputDialog, QMenu, QDialog,
    QDialogButtonBox, QFontComboBox, QLineEdit, QPlainTextEdit, QSpinBox,
    QCheckBox, QTabWidget,
)

try:
    from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
    from PySide6.QtMultimediaWidgets import QGraphicsVideoItem
except ImportError:  # La instalación mínima todavía puede abrir el editor.
    QAudioOutput = None
    QMediaPlayer = None
    QGraphicsVideoItem = None

from media_runtime import probe_media
from project_service import ProjectService
from project_recovery import ProjectRecoveryService
from reel_constants import APP_NAME, AUDIO_EXTS, IMAGE_EXTS, VIDEO_EXTS
from riluma_backend.application.timeline_editor import TimelineEditError, TimelineEditor
from riluma_backend.application.timeline_preview import build_ungraded_document
from riluma_backend.domain.timeline_visual_presets import CLIP_VISUAL_PRESETS
from riluma_backend.domain.timeline_models import (
    EFFECT_PARAMETER_SPECS, EFFECT_BLEND_MODES, SpeedKeyframe,
    TimelineAsset, TimelineClip, TimelineDocument, TimelineEffect,
    TimelineMarker, TimelineTrack, TransformKeyframe,
)
from .preview_worker import TimelinePreviewWorker
from .audio_separation_worker import AudioSeparationWorker
from .timeline_media_previews import (
    TimelineAssetPreviewTask,
    asset_preview_fingerprint,
    asset_preview_paths,
)

try:
    from .live_timeline_monitor import LiveTimelineCompositor
except ImportError:  # Qt Multimedia puede no estar disponible en instalaciones mínimas.
    LiveTimelineCompositor = None
from .render_worker import TimelineRenderWorker


EFFECT_DISPLAY_NAMES = {
    "gaussian_blur": "Desenfoque gaussiano",
    "sharpen": "Nitidez",
    "vignette": "Viñeta",
    "grayscale": "Blanco y negro",
    "sepia": "Sepia",
    "film_grain": "Grano cinematográfico",
    "hue": "Cambio de tono",
    "invert": "Invertir colores",
    "horizontal_flip": "Volteo horizontal",
    "vertical_flip": "Volteo vertical",
    "glow": "Glow · Resplandor",
    "ellipse_mask": "Máscara elíptica",
    "rectangle_mask": "Máscara rectangular",
}
EFFECT_PARAMETER_LABELS = {
    "sigma": "Intensidad del desenfoque",
    "amount": "Intensidad",
    "degrees": "Ángulo del tono",
    "radius": "Radio del resplandor",
    "threshold": "Umbral de altas luces",
    "center_x": "Centro horizontal",
    "center_y": "Centro vertical",
    "width": "Anchura de máscara",
    "height": "Altura de máscara",
    "feather": "Suavizado del borde",
    "invert": "Invertir máscara (0/1)",
}

EFFECT_BLEND_MODE_LABELS = {
    "screen": "Trama (Screen)",
    "lighten": "Aclarar",
    "addition": "Añadir",
    "softlight": "Luz suave",
    "overlay": "Superponer",
    "multiply": "Multiplicar",
}


def _document_requires_rendered_preview(document: TimelineDocument) -> bool:
    """Los ajustes FFmpeg necesitan el mismo compositor en monitor y exportación."""
    return any(
        clip.has_color_grading or any(effect.enabled for effect in clip.effects)
        for track in document.tracks
        if not track.hidden
        for clip in track.clips
        if clip.enabled
    )


EDITOR_STYLESHEET = """
QMainWindow, QWidget {
    background: #1d1f23;
    color: #e7e9ed;
    font-family: "Inter", "Segoe UI", sans-serif;
    font-size: 13px;
}
QFrame#topBar, QFrame#assetPanel, QFrame#timelinePanel,
QFrame#toolPanel, QFrame#inspectorPanel {
    background: #25282e;
    border: 0;
}
QFrame#topBar { background: #202328; border-bottom: 1px solid #343840; }
QFrame#assetPanel { border-right: 1px solid #343840; }
QFrame#timelinePanel { border-top: 1px solid #343840; }
QFrame#toolPanel { border-right: 1px solid #343840; }
QLabel#brand { font-size: 20px; font-weight: 800; color: #f4f5f7; letter-spacing: 1px; }
QLabel#projectName { font-size: 13px; font-weight: 650; color: #e1e4e9; }
QLabel#sectionTitle { font-size: 15px; font-weight: 700; color: #f1f2f4; }
QLabel#muted { color: #9ca3ad; }
QLabel#viewer { background: #111317; color: #c6cdd2; border: 1px solid #343840; }
QPushButton {
    background: #343840; border: 1px solid #454b55; border-radius: 7px;
    padding: 7px 11px; color: #e7e9ed; font-weight: 600;
}
QPushButton:hover { background: #414650; border-color: #697381; }
QPushButton:pressed { background: #30343b; }
QPushButton:disabled { color: #737b86; background: #292c32; border-color: #373c45; }
QPushButton#primaryButton {
    background: #8b5cf6; color: #ffffff; border: 1px solid #8b5cf6;
    padding-left: 18px; padding-right: 18px;
}
QPushButton#primaryButton:hover { background: #9b72f8; }
QPushButton#accentButton {
    background: #343044; color: #d9caff; border: 1px solid #57467c;
}
QPushButton#accentButton:hover { background: #403755; border-color: #8066b5; }
QToolButton {
    background: transparent; border: 0; border-radius: 8px;
    padding: 8px 4px; color: #aeb4be; font-weight: 600;
}
QToolButton:hover { background: #343840; color: #f1f2f4; }
QToolButton:checked { background: #403755; color: #d9caff; }
QListWidget {
    background: #1d2025; border: 1px solid #3b414b; border-radius: 8px;
    outline: 0; padding: 4px; color: #e7e9ed;
}
QListWidget::item { padding: 10px 8px; border-radius: 6px; }
QListWidget::item:selected { background: #403755; color: #f5f0ff; }
QListWidget::item:hover:!selected { background: #2e3239; }
QTabWidget::pane { border: 1px solid #3a404a; border-radius: 6px; top: -1px; }
QTabBar::tab {
    background: #292c32; color: #aeb4be; border: 1px solid #3a404a;
    padding: 8px 12px; margin-right: 3px; border-top-left-radius: 6px;
    border-top-right-radius: 6px;
}
QTabBar::tab:selected { background: #403755; color: #eee7ff; border-color: #66518e; }
QDoubleSpinBox, QSpinBox, QLineEdit, QPlainTextEdit, QComboBox {
    background: #30343b; color: #eceef2; border: 1px solid #454b55;
    border-radius: 5px; padding: 5px;
}
QCheckBox { color: #d8dbe1; spacing: 7px; }
QSlider::groove:horizontal { height: 4px; background: #454b55; border-radius: 2px; }
QSlider::handle:horizontal {
    width: 12px; margin: -5px 0; border-radius: 6px;
    background: #a78bfa; border: 1px solid #d8caff;
}
QScrollArea { border: 0; background: transparent; }
QStatusBar { background: #202328; border-top: 1px solid #343840; color: #9ca3ad; }
QMenuBar { background: #202328; color: #e7e9ed; }
QMenuBar::item:selected, QMenu::item:selected { background: #403755; }
QMenu { background: #292c32; color: #e7e9ed; border: 1px solid #454b55; }
"""


class TimelineCanvas(QWidget):
    """Vista de pistas, clips, regla temporal y cabezal de reproducción."""

    clip_selected = Signal(str)
    clip_selection_changed = Signal(list)
    playhead_changed = Signal(float)
    clip_move_requested = Signal(str, float, str)
    clips_move_requested = Signal(list, float)
    clips_move_between_tracks_requested = Signal(list, float, str, str)
    clip_trim_requested = Signal(str, float, float)
    clip_keyframe_move_requested = Signal(str, float, float)
    clip_speed_keyframe_move_requested = Signal(str, float, float, float)
    clip_slip_requested = Signal(str, float)
    clip_roll_requested = Signal(str, str, float)
    marker_selected = Signal(str)
    marker_rename_requested = Signal(str, str)
    marker_delete_requested = Signal(str)
    transition_selected = Signal(str)

    RULER_HEIGHT = 34
    TRACK_HEIGHT = 58
    LABEL_WIDTH = 118

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._document = TimelineDocument.empty()
        self._selected_clip_id = ""
        self._selected_clip_ids: set[str] = set()
        self._selection_anchor_id = ""
        self._playhead_seconds = 0.0
        self._pixels_per_second = 30.0
        self._clip_rects: dict[str, tuple[QRectF, TimelineClip]] = {}
        self._drag_clip: TimelineClip | None = None
        self._drag_mode = ""
        self._drag_origin = QPoint()
        self._drag_delta_seconds = 0.0
        self._drag_target_track_id = ""
        self._drag_keyframe_time: float | None = None
        self._drag_keyframe_target_time: float | None = None
        self._drag_speed_keyframe_offset: float | None = None
        self._drag_speed_keyframe_target_offset: float | None = None
        self._drag_speed_keyframe_target_rate = 1.0
        self._drag_speed_keyframe_original_rate = 1.0
        self._roll_left_clip_id = ""
        self._roll_right_clip_id = ""
        self._marquee_active = False
        self._marquee_origin = QPoint()
        self._marquee_current = QPoint()
        self._marquee_base_selection: set[str] = set()
        self._marquee_control = False
        self._marquee_additive = False
        self._snap_enabled = True
        self._snap_tolerance_pixels = 9.0
        self._snap_guide_seconds: float | None = None
        self._selected_marker_id = ""
        self._selected_transition_id = ""
        self._transition_rects: dict[str, QRectF] = {}
        self._assets_by_id: dict[str, TimelineAsset] = {}
        self._asset_preview_fingerprints: dict[str, str] = {}
        self._asset_preview_pixmaps: dict[str, tuple[str, QPixmap, QPixmap]] = {}
        self._asset_preview_tasks: dict[tuple[str, str], TimelineAssetPreviewTask] = {}
        cache_root = QStandardPaths.writableLocation(
            QStandardPaths.StandardLocation.CacheLocation
        )
        self._preview_cache_directory = (
            Path(cache_root)
            if cache_root
            else Path.home() / ".cache" / "riluma"
        )
        self.setMouseTracking(True)
        self.setToolTip(
            "Arrastra los rombos para mover keyframes. "
            "Alt + arrastrar el cuerpo: Slip. "
            "Alt + arrastrar un borde compartido: Roll."
        )
        self.setMinimumHeight(self.RULER_HEIGHT + 2 * self.TRACK_HEIGHT)

    @property
    def pixels_per_second(self) -> float:
        return self._pixels_per_second

    def set_selected_marker(self, marker_id: str) -> None:
        self._selected_marker_id = str(marker_id or "")
        self.update()

    def set_selected_transition(self, transition_id: str) -> None:
        self._selected_transition_id = str(transition_id or "")
        self.update()

    def set_snap_enabled(self, enabled: bool) -> None:
        """Activa o desactiva el ajuste magnético de clips y recortes."""
        self._snap_enabled = bool(enabled)
        if not self._snap_enabled:
            self._snap_guide_seconds = None
        self.update()

    def _snap_candidates(self, clip_id: str) -> tuple[float, ...]:
        """Puntos de referencia: cero, cabezal y extremos de otros clips."""
        candidates = {0.0, self._playhead_seconds}
        for track in self._document.tracks:
            if track.hidden:
                continue
            for clip in track.clips:
                if clip.clip_id in self._selected_clip_ids or not clip.enabled:
                    continue
                candidates.add(clip.timeline_start)
                candidates.add(clip.timeline_end)
        return tuple(sorted(value for value in candidates if value >= 0.0))

    def _snap_delta(
        self,
        clip: TimelineClip,
        delta: float,
        mode: str,
    ) -> tuple[float, float | None]:
        if not self._snap_enabled:
            return delta, None

        if mode == "move":
            anchors = (clip.timeline_start, clip.timeline_end)
        elif mode == "trim_left":
            anchors = (clip.timeline_start,)
        else:
            anchors = (clip.timeline_end,)

        candidates = self._snap_candidates(clip.clip_id)
        best_correction = 0.0
        best_target = None
        best_distance = self._snap_tolerance_pixels + 1.0
        for anchor in anchors:
            proposed = anchor + delta
            for target in candidates:
                correction = target - proposed
                distance = abs(correction) * self._pixels_per_second
                if distance <= self._snap_tolerance_pixels and distance < best_distance:
                    best_correction = correction
                    best_target = target
                    best_distance = distance
        return delta + best_correction, best_target

    def _update_drag_preview(self, point: QPoint) -> None:
        clip = self._drag_clip
        if clip is None:
            self._snap_guide_seconds = None
            return

        raw_delta = (point.x() - self._drag_origin.x()) / self._pixels_per_second
        if self._drag_mode == "keyframe":
            origin = self._drag_keyframe_time or 0.0
            target = min(clip.duration, max(0.0, origin + raw_delta))
            frame_rate = max(1.0, self._document.frame_rate)
            self._drag_keyframe_target_time = round(target * frame_rate) / frame_rate
            self._drag_delta_seconds = self._drag_keyframe_target_time - origin
            self._snap_guide_seconds = None
            self.update()
            return
        if self._drag_mode == "speed_keyframe":
            origin = self._drag_speed_keyframe_offset or 0.0
            origin_time = clip.timeline_time_at_source_offset(origin)
            frame_rate = max(1.0, self._document.frame_rate)
            target_time = min(
                clip.duration, max(0.0, origin_time + raw_delta),
            )
            target_time = round(target_time * frame_rate) / frame_rate
            target_time = min(clip.duration, target_time)
            self._drag_speed_keyframe_target_offset = (
                clip.source_offset_at_timeline_time(target_time)
            )
            graph_top, graph_bottom = self._speed_graph_bounds(
                self._clip_rects.get(clip.clip_id, (QRectF(), clip))[0]
            )
            graph_height = max(1.0, graph_bottom - graph_top)
            vertical_delta = point.y() - self._drag_origin.y()
            rate_delta = -vertical_delta * 15.9 / graph_height
            self._drag_speed_keyframe_target_rate = min(
                16.0,
                max(
                    0.1,
                    self._drag_speed_keyframe_original_rate + rate_delta,
                ),
            )
            self._drag_delta_seconds = target_time - origin_time
            self._snap_guide_seconds = None
            self.update()
            return
        if self._drag_mode in {"slip", "roll"}:
            frame_rate = max(1.0, self._document.frame_rate)
            self._drag_delta_seconds = round(
                raw_delta * frame_rate,
            ) / frame_rate
            self._snap_guide_seconds = None
            self._drag_target_track_id = clip.track_id
            self.update()
            return
        if self._drag_mode == "move":
            raw_delta = max(-clip.timeline_start, raw_delta)
        elif self._drag_mode == "trim_left":
            minimum = max(
                -clip.timeline_start,
                -clip.source_start / clip.playback_rate_at_source_offset(0.0),
            )
            raw_delta = min(clip.duration - 0.05, max(minimum, raw_delta))
        elif self._drag_mode == "trim_right":
            minimum = -clip.duration + 0.05
            maximum = float("inf")
            asset = next(
                (item for item in self._document.assets if item.asset_id == clip.asset_id),
                None,
            )
            if asset is not None and asset.duration_seconds is not None:
                maximum = (
                    asset.duration_seconds - clip.source_end
                ) / clip.speed_rate_at_elapsed(clip.duration)
            raw_delta = min(maximum, max(minimum, raw_delta))

        snapped_delta, guide = self._snap_delta(clip, raw_delta, self._drag_mode)
        if self._drag_mode == "move":
            snapped_delta = max(-clip.timeline_start, snapped_delta)
        elif self._drag_mode == "trim_left":
            minimum = max(
                -clip.timeline_start,
                -clip.source_start / clip.playback_rate_at_source_offset(0.0),
            )
            snapped_delta = min(clip.duration - 0.05, max(minimum, snapped_delta))
        elif self._drag_mode == "trim_right":
            minimum = -clip.duration + 0.05
            maximum = float("inf")
            asset = next(
                (item for item in self._document.assets if item.asset_id == clip.asset_id),
                None,
            )
            if asset is not None and asset.duration_seconds is not None:
                maximum = (
                    asset.duration_seconds - clip.source_end
                ) / clip.speed_rate_at_elapsed(clip.duration)
            snapped_delta = min(maximum, max(minimum, snapped_delta))

        if guide is not None:
            if self._drag_mode == "move":
                anchors = (clip.timeline_start, clip.timeline_end)
            elif self._drag_mode == "trim_left":
                anchors = (clip.timeline_start,)
            else:
                anchors = (clip.timeline_end,)
            if not any(
                math.isclose(anchor + snapped_delta, guide, abs_tol=1e-6)
                for anchor in anchors
            ):
                guide = None

        self._drag_delta_seconds = snapped_delta
        self._snap_guide_seconds = (
            guide if guide is not None and self._snap_enabled else None
        )
        target_track = self._track_at(point.y())
        self._drag_target_track_id = (
            target_track.track_id if target_track is not None else clip.track_id
        )
        self.update()

    def _request_asset_preview(self, asset: TimelineAsset) -> None:
        if asset.media_type not in {"video", "audio", "image"}:
            return
        fingerprint = asset_preview_fingerprint(asset)
        if self._asset_preview_fingerprints.get(asset.asset_id) == fingerprint:
            return

        self._asset_preview_fingerprints[asset.asset_id] = fingerprint
        self._asset_preview_pixmaps.pop(asset.asset_id, None)
        cached = asset_preview_paths(asset, self._preview_cache_directory)
        thumbnail = QPixmap(cached.thumbnail_path) if (
            cached.thumbnail_path
            and Path(cached.thumbnail_path).is_file()
        ) else QPixmap()
        waveform = QPixmap(cached.waveform_path) if (
            cached.waveform_path
            and Path(cached.waveform_path).is_file()
        ) else QPixmap()
        if not thumbnail.isNull() or not waveform.isNull():
            self._asset_preview_pixmaps[asset.asset_id] = (
                fingerprint, thumbnail, waveform,
            )

        task_key = (asset.asset_id, fingerprint)
        if task_key in self._asset_preview_tasks:
            return
        task = TimelineAssetPreviewTask(asset, self._preview_cache_directory)
        task.signals.completed.connect(self._on_asset_preview_completed)
        self._asset_preview_tasks[task_key] = task
        QThreadPool.globalInstance().start(task)

    def _on_asset_preview_completed(
        self,
        asset_id: str,
        fingerprint: str,
        thumbnail_path: str,
        waveform_path: str,
        error: str,
    ) -> None:
        self._asset_preview_tasks.pop((asset_id, fingerprint), None)
        if self._asset_preview_fingerprints.get(asset_id) != fingerprint:
            return
        thumbnail = QPixmap(thumbnail_path) if thumbnail_path else QPixmap()
        waveform = QPixmap(waveform_path) if waveform_path else QPixmap()
        self._asset_preview_pixmaps[asset_id] = (
            fingerprint, thumbnail, waveform,
        )
        self.update()
        if error:
            # Una vista previa fallida nunca debe impedir editar ni exportar.
            self.setToolTip(f"No se pudo preparar la vista previa de {asset_id}: {error}")

    def set_state(
        self,
        document: TimelineDocument,
        selected_clip_id: str = "",
        playhead_seconds: float = 0.0,
        pixels_per_second: float | None = None,
        selected_clip_ids: set[str] | tuple[str, ...] | list[str] | None = None,
    ) -> None:
        self._document = document
        self._selected_clip_id = str(selected_clip_id or "")
        known_clip_ids = {
            clip.clip_id for track in document.tracks for clip in track.clips
        }
        if selected_clip_ids is None:
            self._selected_clip_ids = (
                {self._selected_clip_id} if self._selected_clip_id in known_clip_ids else set()
            )
        else:
            self._selected_clip_ids = set(selected_clip_ids) & known_clip_ids
        if self._selected_clip_id not in self._selected_clip_ids:
            self._selected_clip_id = next(iter(self._selected_clip_ids), "")
        referenced_asset_ids = {
            clip.asset_id
            for track in document.tracks
            for clip in track.clips
        }
        next_assets = {
            asset.asset_id: asset
            for asset in document.assets
            if asset.asset_id in referenced_asset_ids
        }
        for removed_id in set(self._assets_by_id) - set(next_assets):
            self._asset_preview_fingerprints.pop(removed_id, None)
            self._asset_preview_pixmaps.pop(removed_id, None)
        for asset_id, asset in next_assets.items():
            if self._assets_by_id.get(asset_id) != asset:
                self._request_asset_preview(asset)
        self._assets_by_id = next_assets
        self._playhead_seconds = max(0.0, float(playhead_seconds))
        if pixels_per_second is not None:
            self._pixels_per_second = max(8.0, min(150.0, float(pixels_per_second)))
        track_count = max(2, len(document.tracks))
        duration = max(45.0, document.duration + 12.0)
        width = self.LABEL_WIDTH + int(duration * self._pixels_per_second)
        canvas_width = min(160000, max(900, width))
        canvas_height = self.RULER_HEIGHT + track_count * self.TRACK_HEIGHT + 8
        self.setMinimumSize(canvas_width, canvas_height)
        self.resize(canvas_width, canvas_height)
        self.updateGeometry()
        self.update()

    def _track_at(self, y: int) -> TimelineTrack | None:
        row = (y - self.RULER_HEIGHT) // self.TRACK_HEIGHT
        tracks = sorted(self._document.tracks, key=lambda item: item.order)
        return tracks[row] if 0 <= row < len(tracks) else None

    def _clip_at(self, point: QPoint) -> tuple[TimelineClip, QRectF] | None:
        for rectangle, clip in reversed(tuple(self._clip_rects.values())):
            if rectangle.contains(point):
                return clip, rectangle
        return None

    def _speed_graph_bounds(self, rectangle: QRectF) -> tuple[float, float]:
        return rectangle.top() + 26.0, rectangle.bottom() - 5.0

    def _speed_keyframe_point(
        self,
        clip: TimelineClip,
        rectangle: QRectF,
        source_offset: float,
        playback_rate: float,
    ) -> QPointF:
        graph_top, graph_bottom = self._speed_graph_bounds(rectangle)
        local_time = clip.timeline_time_at_source_offset(source_offset)
        x = (
            self.LABEL_WIDTH
            + (clip.timeline_start + local_time) * self._pixels_per_second
        )
        normalized = (playback_rate - 0.1) / 15.9
        y = graph_bottom - min(1.0, max(0.0, normalized)) * (graph_bottom - graph_top)
        return QPointF(x, y)

    def _keyframe_at(
        self, point: QPoint,
    ) -> tuple[TimelineClip, TransformKeyframe] | None:
        for rectangle, clip in reversed(tuple(self._clip_rects.values())):
            for frame in clip.keyframes:
                x = (
                    self.LABEL_WIDTH
                    + (clip.timeline_start + frame.time_seconds)
                    * self._pixels_per_second
                )
                y = rectangle.top() + 13.0
                if math.hypot(point.x() - x, point.y() - y) <= 8.0:
                    return clip, frame
        return None

    def _speed_keyframe_at(
        self, point: QPoint,
    ) -> tuple[TimelineClip, SpeedKeyframe] | None:
        for rectangle, clip in reversed(tuple(self._clip_rects.values())):
            for frame in clip.speed_keyframes:
                handle = self._speed_keyframe_point(
                    clip, rectangle, frame.time_seconds, frame.playback_rate,
                )
                if math.hypot(
                    point.x() - handle.x(), point.y() - handle.y(),
                ) <= 8.0:
                    return clip, frame
        return None

    def _adjacent_clip(
        self, clip: TimelineClip, *, previous: bool,
    ) -> TimelineClip | None:
        track = next(
            (item for item in self._document.tracks if item.track_id == clip.track_id),
            None,
        )
        if track is None:
            return None
        ordered = sorted(
            track.clips, key=lambda item: (item.timeline_start, item.clip_id),
        )
        index = next(
            (i for i, item in enumerate(ordered) if item.clip_id == clip.clip_id),
            -1,
        )
        target_index = index - 1 if previous else index + 1
        if not 0 <= target_index < len(ordered):
            return None
        adjacent = ordered[target_index]
        if previous:
            contiguous = math.isclose(
                adjacent.timeline_end, clip.timeline_start, abs_tol=1e-4,
            )
        else:
            contiguous = math.isclose(
                clip.timeline_end, adjacent.timeline_start, abs_tol=1e-4,
            )
        return adjacent if contiguous else None


    def paintEvent(self, _event) -> None:  # noqa: N802 - Qt API
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.fillRect(self.rect(), QColor("#1b1e23"))
        painter.fillRect(QRectF(0, 0, self.width(), self.RULER_HEIGHT), QColor("#25282e"))
        painter.fillRect(QRectF(0, self.RULER_HEIGHT, self.LABEL_WIDTH, self.height()), QColor("#22252a"))
        self._clip_rects.clear()
        self._transition_rects.clear()

        tick_step = 5 if self._pixels_per_second <= 42 else 2
        visible_seconds = max(45.0, (self.width() - self.LABEL_WIDTH) / self._pixels_per_second)
        painter.setPen(QPen(QColor("#343840"), 1))
        for second in range(0, int(visible_seconds) + tick_step, tick_step):
            x = self.LABEL_WIDTH + second * self._pixels_per_second
            painter.drawLine(int(x), self.RULER_HEIGHT, int(x), self.height())
            painter.setPen(QColor("#9ca3ad"))
            painter.drawText(int(x + 4), 22, f"{second // 60:02d}:{second % 60:02d}")
            painter.setPen(QPen(QColor("#343840"), 1))

        tracks = sorted(self._document.tracks, key=lambda item: item.order)
        for row, track in enumerate(tracks):
            top = self.RULER_HEIGHT + row * self.TRACK_HEIGHT
            painter.fillRect(
                QRectF(self.LABEL_WIDTH, top, self.width() - self.LABEL_WIDTH, self.TRACK_HEIGHT),
                QColor("#262a30" if row % 2 == 0 else "#23262c"),
            )
            painter.setPen(QPen(QColor("#343840"), 1))
            painter.drawLine(0, top + self.TRACK_HEIGHT, self.width(), top + self.TRACK_HEIGHT)
            painter.setPen(QColor("#e1e4e9"))
            painter.drawText(12, top + 24, track.name)
            state = "Bloqueada" if track.locked else ("Silenciada" if track.muted else track.kind.upper())
            painter.setPen(QColor("#8f98a4"))
            painter.drawText(12, top + 43, state)

            for clip in track.clips:
                left = self.LABEL_WIDTH + clip.timeline_start * self._pixels_per_second
                width = max(5.0, clip.duration * self._pixels_per_second)
                rectangle = QRectF(left, top + 7, width, self.TRACK_HEIGHT - 14)
                self._clip_rects[clip.clip_id] = (rectangle, clip)
                asset = self._assets_by_id.get(clip.asset_id)
                kind = asset.media_type if asset else track.kind
                fill = (
                    QColor("#c4b5fd") if kind == "text"
                    else QColor("#82c5e8") if kind in ("video", "image")
                    else QColor("#7ed9cc")
                )
                if clip.clip_id in self._selected_clip_ids:
                    primary = clip.clip_id == self._selected_clip_id
                    painter.setPen(QPen(QColor("#a78bfa" if primary else "#8063c7"), 2 if primary else 1.5))
                    painter.setBrush(fill.lighter(118 if primary else 108))
                else:
                    painter.setPen(QPen(fill.darker(112), 1))
                    painter.setBrush(fill)
                painter.drawRoundedRect(rectangle, 6, 6)

                preview = self._asset_preview_pixmaps.get(clip.asset_id)
                thumbnail = QPixmap()
                waveform = QPixmap()
                if preview is not None and asset is not None:
                    preview_fingerprint, thumbnail, waveform = preview
                    if preview_fingerprint != self._asset_preview_fingerprints.get(clip.asset_id):
                        thumbnail = QPixmap()
                        waveform = QPixmap()

                inner = rectangle.adjusted(2, 2, -2, -2)
                if asset is not None and not thumbnail.isNull():
                    source_rect = QRectF(thumbnail.rect())
                    if asset.media_type == "video" and asset.duration_seconds:
                        duration = max(0.001, float(asset.duration_seconds))
                        source_left = min(1.0, max(0.0, clip.source_start / duration))
                        source_right = min(1.0, max(source_left, clip.source_end / duration))
                        source_rect = QRectF(
                            source_left * thumbnail.width(),
                            0,
                            max(1.0, (source_right - source_left) * thumbnail.width()),
                            thumbnail.height(),
                        )
                    clip_path = QPainterPath()
                    clip_path.addRoundedRect(inner, 4, 4)
                    painter.save()
                    painter.setClipPath(clip_path)
                    painter.setOpacity(0.72)
                    painter.drawPixmap(inner, thumbnail, source_rect)
                    painter.restore()

                if asset is not None and not waveform.isNull():
                    source_rect = QRectF(waveform.rect())
                    if asset.duration_seconds:
                        duration = max(0.001, float(asset.duration_seconds))
                        source_left = min(1.0, max(0.0, clip.source_start / duration))
                        source_right = min(1.0, max(source_left, clip.source_end / duration))
                        source_rect = QRectF(
                            source_left * waveform.width(),
                            0,
                            max(1.0, (source_right - source_left) * waveform.width()),
                            waveform.height(),
                        )
                    if asset.media_type == "audio":
                        waveform_target = inner.adjusted(3, 6, -3, -6)
                    else:
                        waveform_target = QRectF(
                            inner.left() + 3,
                            inner.bottom() - 14,
                            max(1.0, inner.width() - 6),
                            11,
                        )
                    clip_path = QPainterPath()
                    clip_path.addRoundedRect(inner, 4, 4)
                    painter.save()
                    painter.setClipPath(clip_path)
                    painter.setOpacity(0.88)
                    painter.drawPixmap(waveform_target, waveform, source_rect)
                    painter.restore()

                label = (
                    clip.label
                    or (" ".join(asset.text_content.split())[:28] if asset and asset.media_type == "text" else Path(asset.path).name if asset else "Clip")
                )
                painter.setPen(QColor("#ffffff" if not thumbnail.isNull() else "#f2f4f8"))
                painter.drawText(
                    rectangle.adjusted(8, 0, -5, 0),
                    Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                    label,
                )
                if clip.keyframes:
                    painter.setPen(QPen(QColor("#9a5a00"), 1))
                    painter.setBrush(QColor("#ffcb58"))
                    for keyframe in clip.keyframes:
                        key_time = keyframe.time_seconds
                        if (
                            self._drag_mode == "keyframe"
                            and self._drag_clip is not None
                            and self._drag_clip.clip_id == clip.clip_id
                            and self._drag_keyframe_time is not None
                            and abs(keyframe.time_seconds - self._drag_keyframe_time) <= 1e-6
                            and self._drag_keyframe_target_time is not None
                        ):
                            key_time = self._drag_keyframe_target_time
                        marker_x = left + key_time * self._pixels_per_second
                        marker_y = rectangle.top() + 13
                        painter.drawPolygon(QPolygonF([
                            QPointF(marker_x, marker_y - 5),
                            QPointF(marker_x + 5, marker_y),
                            QPointF(marker_x, marker_y + 5),
                            QPointF(marker_x - 5, marker_y),
                        ]))

                if clip.speed_keyframes:
                    graph_points: list[QPointF] = []
                    first_rate = clip.speed_rate_at_elapsed(0.0)
                    graph_points.append(self._speed_keyframe_point(
                        clip, rectangle, 0.0, first_rate,
                    ))
                    for speed_frame in clip.speed_keyframes:
                        source_offset = speed_frame.time_seconds
                        rate = speed_frame.playback_rate
                        if (
                            self._drag_mode == "speed_keyframe"
                            and self._drag_clip is not None
                            and self._drag_clip.clip_id == clip.clip_id
                            and self._drag_speed_keyframe_offset is not None
                            and abs(
                                speed_frame.time_seconds
                                - self._drag_speed_keyframe_offset
                            ) <= 1e-6
                            and self._drag_speed_keyframe_target_offset is not None
                        ):
                            source_offset = self._drag_speed_keyframe_target_offset
                            rate = self._drag_speed_keyframe_target_rate
                        graph_points.append(self._speed_keyframe_point(
                            clip, rectangle, source_offset, rate,
                        ))
                    graph_points.append(self._speed_keyframe_point(
                        clip, rectangle,
                        clip.source_end - clip.source_start,
                        clip.speed_rate_at_elapsed(clip.duration),
                    ))
                    painter.setPen(QPen(QColor("#f59e0b"), 1.5))
                    painter.setBrush(QColor("#fbbf24"))
                    if len(graph_points) >= 2:
                        painter.drawPolyline(QPolygonF(graph_points))
                    for point in graph_points[1:-1]:
                        painter.drawEllipse(point, 3.5, 3.5)

        tracks_by_id = {track.track_id: (row, track) for row, track in enumerate(tracks)}
        clips_by_id = {clip.clip_id: clip for track in tracks for clip in track.clips}
        for transition in self._document.transitions:
            outgoing = clips_by_id.get(transition.from_clip_id)
            incoming = clips_by_id.get(transition.to_clip_id)
            if outgoing is None or incoming is None:
                continue
            row_info = tracks_by_id.get(outgoing.track_id)
            if row_info is None:
                continue
            row, _track = row_info
            top = self.RULER_HEIGHT + row * self.TRACK_HEIGHT + 7
            left = self.LABEL_WIDTH + incoming.timeline_start * self._pixels_per_second
            right = self.LABEL_WIDTH + outgoing.timeline_end * self._pixels_per_second
            transition_rect = QRectF(left, top, max(6.0, right - left), self.TRACK_HEIGHT - 14)
            self._transition_rects[transition.transition_id] = transition_rect
            selected = transition.transition_id == self._selected_transition_id
            painter.save()
            painter.setBrush(QColor(11, 158, 170, 135 if selected else 95))
            painter.setPen(QPen(QColor("#075e66" if selected else "#0b9eaa"), 2 if selected else 1))
            painter.drawRoundedRect(transition_rect, 5, 5)
            painter.setPen(QPen(QColor("#ffffff"), 2))
            painter.drawLine(
                int(transition_rect.left() + 4), int(transition_rect.bottom() - 4),
                int(transition_rect.right() - 4), int(transition_rect.top() + 4),
            )
            painter.setPen(QColor("#ffffff"))
            painter.drawText(transition_rect, Qt.AlignmentFlag.AlignCenter, "DISOLUCIÓN")
            painter.restore()

        for marker in self._document.markers:
            marker_x = self.LABEL_WIDTH + marker.time_seconds * self._pixels_per_second
            selected = marker.marker_id == self._selected_marker_id
            marker_color = QColor("#d97706" if selected else "#b7791f")
            painter.setPen(QPen(marker_color, 2 if selected else 1))
            painter.setBrush(marker_color)
            painter.drawPolygon(QPolygonF([
                QPointF(marker_x - 5, 4),
                QPointF(marker_x + 5, 4),
                QPointF(marker_x, 14),
            ]))
            painter.drawLine(
                int(marker_x), 14, int(marker_x), self.RULER_HEIGHT - 2,
            )
            painter.setPen(QColor("#f2c078" if selected else "#d6ad72"))
            painter.drawText(
                int(marker_x + 7), 29,
                marker.label[:16],
            )

        if self._drag_clip is not None:
            track_rows = {
                track.track_id: row
                for row, track in enumerate(tracks)
            }
            delta_pixels = self._drag_delta_seconds * self._pixels_per_second
            if self._drag_mode == "move" and len(self._selected_clip_ids) > 1:
                source_row = track_rows.get(self._drag_clip.track_id, 0)
                target_row = track_rows.get(
                    self._drag_target_track_id, source_row,
                )
                row_delta = target_row - source_row
                preview_clips = [
                    (clip_id, self._clip_rects[clip_id][0],
                     self._clip_rects[clip_id][1])
                    for clip_id in self._selected_clip_ids
                    if clip_id in self._clip_rects
                ]
                painter.setBrush(QColor(20, 174, 188, 35))
                painter.setPen(QPen(QColor("#0b9eaa"), 2, Qt.PenStyle.DashLine))
                for _clip_id, rectangle, preview_clip in preview_clips:
                    row = track_rows.get(preview_clip.track_id, 0) + row_delta
                    if not 0 <= row < len(tracks):
                        continue
                    top = self.RULER_HEIGHT + row * self.TRACK_HEIGHT + 7
                    preview = QRectF(rectangle)
                    preview.translate(delta_pixels, top - preview.top())
                    painter.drawRoundedRect(preview, 6, 6)
            else:
                original = self._clip_rects.get(self._drag_clip.clip_id)
                if original is not None:
                    rectangle, _clip = original
                    row = track_rows.get(
                        self._drag_target_track_id,
                        track_rows.get(self._drag_clip.track_id, 0),
                    )
                    top = self.RULER_HEIGHT + row * self.TRACK_HEIGHT + 7
                    preview = QRectF(rectangle)
                    if self._drag_mode == "move":
                        preview.translate(delta_pixels, top - preview.top())
                    elif self._drag_mode == "trim_left":
                        original_width = preview.width()
                        preview.setLeft(preview.left() + delta_pixels)
                        preview.setTop(top)
                        preview.setWidth(max(5.0, original_width - delta_pixels))
                    elif self._drag_mode == "trim_right":
                        preview.setTop(top)
                        preview.setWidth(max(5.0, preview.width() + delta_pixels))
                    painter.setBrush(QColor(20, 174, 188, 35))
                    painter.setPen(QPen(QColor("#0b9eaa"), 2, Qt.PenStyle.DashLine))
                    painter.drawRoundedRect(preview, 6, 6)

        if self._marquee_active:
            marquee = QRectF(
                QPointF(self._marquee_origin),
                QPointF(self._marquee_current),
            ).normalized()
            painter.setBrush(QColor(99, 102, 241, 48))
            painter.setPen(QPen(QColor("#a5b4fc"), 1, Qt.PenStyle.DashLine))
            painter.drawRect(marquee)

        if self._drag_clip is not None and self._drag_mode in {"slip", "roll"}:
            original = self._clip_rects.get(self._drag_clip.clip_id)
            if original is not None:
                rectangle, _clip = original
                painter.setBrush(QColor(245, 158, 11, 28))
                painter.setPen(QPen(QColor("#f59e0b"), 2, Qt.PenStyle.DashLine))
                painter.drawRoundedRect(rectangle.adjusted(1, 1, -1, -1), 6, 6)
                if self._drag_mode == "roll":
                    boundary_x = (
                        self.LABEL_WIDTH
                        + (
                            self._drag_clip.timeline_end + self._drag_delta_seconds
                            if self._roll_left_clip_id == self._drag_clip.clip_id
                            else self._drag_clip.timeline_start + self._drag_delta_seconds
                        ) * self._pixels_per_second
                    )
                    painter.drawLine(
                        int(boundary_x), int(rectangle.top()),
                        int(boundary_x), int(rectangle.bottom()),
                    )

        if self._snap_guide_seconds is not None:
            guide_x = (
                self.LABEL_WIDTH
                + self._snap_guide_seconds * self._pixels_per_second
            )
            painter.setPen(QPen(QColor("#d97706"), 1, Qt.PenStyle.DashLine))
            painter.drawLine(int(guide_x), self.RULER_HEIGHT, int(guide_x), self.height())

        playhead_x = self.LABEL_WIDTH + self._playhead_seconds * self._pixels_per_second
        painter.setPen(QPen(QColor("#f4f5f7"), 2))
        painter.drawLine(int(playhead_x), 0, int(playhead_x), self.height())
        painter.setBrush(QColor("#f4f5f7"))
        painter.setPen(QPen(QColor("#f4f5f7"), 2))
        painter.drawRoundedRect(QRectF(playhead_x - 5, 2, 10, 17), 4, 4)
        painter.end()

    def mousePressEvent(self, event) -> None:  # noqa: N802 - Qt API
        if event.button() != Qt.MouseButton.LeftButton:
            return
        point = event.position().toPoint()
        if point.y() <= self.RULER_HEIGHT and point.x() >= self.LABEL_WIDTH:
            marker = min(
                self._document.markers,
                key=lambda item: abs(
                    self.LABEL_WIDTH
                    + item.time_seconds * self._pixels_per_second
                    - point.x()
                ),
                default=None,
            )
            if marker is not None and abs(
                self.LABEL_WIDTH
                + marker.time_seconds * self._pixels_per_second
                - point.x()
            ) <= 9.0:
                self.marker_selected.emit(marker.marker_id)
                seconds = marker.time_seconds
            else:
                self.marker_selected.emit("")
                seconds = max(
                    0.0,
                    (point.x() - self.LABEL_WIDTH) / self._pixels_per_second,
                )
            self.playhead_changed.emit(seconds)
            event.accept()
            return
        selected_transition = next(
            (
                transition_id
                for transition_id, rectangle in reversed(tuple(self._transition_rects.items()))
                if rectangle.contains(point)
            ),
            "",
        )
        if selected_transition:
            self.transition_selected.emit(selected_transition)
            transition = next(
                (item for item in self._document.transitions if item.transition_id == selected_transition),
                None,
            )
            if transition is not None:
                outgoing = next(
                    (
                        clip for track in self._document.tracks for clip in track.clips
                        if clip.clip_id == transition.from_clip_id
                    ),
                    None,
                )
                if outgoing is not None:
                    self.playhead_changed.emit(
                        outgoing.timeline_end - transition.duration_seconds / 2.0
                    )
            event.accept()
            return
        speed_keyframe_hit = self._speed_keyframe_at(point)
        if speed_keyframe_hit is not None:
            clip, speed_frame = speed_keyframe_hit
            self._selected_clip_ids = {clip.clip_id}
            self._selected_clip_id = clip.clip_id
            self.clip_selected.emit(clip.clip_id)
            self.clip_selection_changed.emit([clip.clip_id])
            self.playhead_changed.emit(
                clip.timeline_start
                + clip.timeline_time_at_source_offset(speed_frame.time_seconds)
            )
            self._drag_clip = clip
            self._drag_origin = point
            self._drag_mode = "speed_keyframe"
            self._drag_speed_keyframe_offset = speed_frame.time_seconds
            self._drag_speed_keyframe_target_offset = speed_frame.time_seconds
            self._drag_speed_keyframe_target_rate = speed_frame.playback_rate
            self._drag_speed_keyframe_original_rate = speed_frame.playback_rate
            self._drag_delta_seconds = 0.0
            self._snap_guide_seconds = None
            self.setFocus(Qt.FocusReason.MouseFocusReason)
            self.update()
            event.accept()
            return
        keyframe_hit = self._keyframe_at(point)
        if keyframe_hit is not None:
            clip, keyframe = keyframe_hit
            self._selected_clip_ids = {clip.clip_id}
            self._selected_clip_id = clip.clip_id
            self.clip_selected.emit(clip.clip_id)
            self.clip_selection_changed.emit([clip.clip_id])
            self.playhead_changed.emit(
                clip.timeline_start + keyframe.time_seconds
            )
            self._drag_clip = clip
            self._drag_origin = point
            self._drag_mode = "keyframe"
            self._drag_keyframe_time = keyframe.time_seconds
            self._drag_keyframe_target_time = keyframe.time_seconds
            self._drag_delta_seconds = 0.0
            self._snap_guide_seconds = None
            self.setFocus(Qt.FocusReason.MouseFocusReason)
            self.update()
            event.accept()
            return
        found = self._clip_at(point)
        if found is None:
            if point.y() > self.RULER_HEIGHT and point.x() >= self.LABEL_WIDTH:
                modifiers = event.modifiers()
                self._marquee_active = True
                self._marquee_origin = point
                self._marquee_current = point
                self._marquee_base_selection = set(self._selected_clip_ids)
                self._marquee_control = bool(
                    modifiers & Qt.KeyboardModifier.ControlModifier
                )
                self._marquee_additive = bool(
                    modifiers & Qt.KeyboardModifier.ShiftModifier
                )
                self.setCursor(Qt.CursorShape.CrossCursor)
                self.update()
                event.accept()
                return
            self._selected_clip_ids.clear()
            self._selected_clip_id = ""
            self._selection_anchor_id = ""
            self.clip_selection_changed.emit([])
            self.update()
            return
        clip, rectangle = found
        modifiers = event.modifiers()
        control = bool(modifiers & Qt.KeyboardModifier.ControlModifier)
        shift = bool(modifiers & Qt.KeyboardModifier.ShiftModifier)

        group_ids = {
            item.group_id
            for track in self._document.tracks
            for item in track.clips
            if item.clip_id == clip.clip_id and item.group_id
        }
        clip_family = {
            item.clip_id
            for track in self._document.tracks
            for item in track.clips
            if item.clip_id == clip.clip_id
            or (group_ids and item.group_id in group_ids)
        }
        if control:
            if clip_family <= self._selected_clip_ids:
                self._selected_clip_ids.difference_update(clip_family)
                if self._selected_clip_id in clip_family:
                    self._selected_clip_id = next(iter(self._selected_clip_ids), "")
            else:
                self._selected_clip_ids.update(clip_family)
                self._selected_clip_id = clip.clip_id
                self.clip_selected.emit(clip.clip_id)
            self._selection_anchor_id = clip.clip_id
            self.clip_selection_changed.emit(sorted(self._selected_clip_ids))
            self.update()
            event.accept()
            return
        if shift and self._selection_anchor_id:
            anchor = next(
                (
                    item for track in self._document.tracks for item in track.clips
                    if item.clip_id == self._selection_anchor_id
                ),
                None,
            )
            if anchor is not None and anchor.track_id == clip.track_id:
                ordered = sorted(
                    (item for item in self._document.tracks
                     if item.track_id == clip.track_id),
                    key=lambda item: item.order,
                )
                track = next(item for item in ordered if item.track_id == clip.track_id)
                timeline_clips = sorted(
                    track.clips, key=lambda item: (item.timeline_start, item.clip_id)
                )
                positions = {
                    item.clip_id: index for index, item in enumerate(timeline_clips)
                }
                low = min(positions[anchor.clip_id], positions[clip.clip_id])
                high = max(positions[anchor.clip_id], positions[clip.clip_id])
                self._selected_clip_ids = {
                    item.clip_id for item in timeline_clips[low:high + 1]
                }
                selected_groups = {
                    item.group_id for item in timeline_clips[low:high + 1] if item.group_id
                }
                if selected_groups:
                    self._selected_clip_ids.update(
                        item.clip_id
                        for track_item in self._document.tracks
                        for item in track_item.clips
                        if item.group_id in selected_groups
                    )
            else:
                self._selected_clip_ids.update(clip_family)
        else:
            if clip.clip_id not in self._selected_clip_ids:
                self._selected_clip_ids = set(clip_family)
            elif not self._selected_clip_ids:
                self._selected_clip_ids = set(clip_family)
            self._selection_anchor_id = clip.clip_id
        self._selected_clip_id = clip.clip_id
        self.clip_selected.emit(clip.clip_id)
        self.clip_selection_changed.emit(sorted(self._selected_clip_ids))

        self._drag_clip = clip
        self._drag_origin = point
        edge_size = min(9.0, rectangle.width() / 4.0)
        offset = point.x() - rectangle.left()
        left_edge = offset <= edge_size
        right_edge = rectangle.right() - point.x() <= edge_size
        if modifiers & Qt.KeyboardModifier.AltModifier:
            adjacent = (
                self._adjacent_clip(clip, previous=True) if left_edge
                else self._adjacent_clip(clip, previous=False) if right_edge
                else None
            )
            if adjacent is not None:
                if left_edge:
                    self._roll_left_clip_id = adjacent.clip_id
                    self._roll_right_clip_id = clip.clip_id
                else:
                    self._roll_left_clip_id = clip.clip_id
                    self._roll_right_clip_id = adjacent.clip_id
                self._drag_mode = "roll"
            else:
                self._roll_left_clip_id = ""
                self._roll_right_clip_id = ""
                self._drag_mode = (
                    "trim_left" if left_edge
                    else "trim_right" if right_edge
                    else "slip"
                )
        else:
            self._roll_left_clip_id = ""
            self._roll_right_clip_id = ""
            self._drag_mode = (
                "trim_left" if left_edge
                else "trim_right" if right_edge
                else "move"
            )
        self._drag_delta_seconds = 0.0
        self._drag_target_track_id = clip.track_id
        self._snap_guide_seconds = None
        self.setFocus(Qt.FocusReason.MouseFocusReason)
        self.update()
        event.accept()

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802 - Qt API
        if event.button() != Qt.MouseButton.LeftButton:
            return
        if self._marquee_active:
            self._marquee_current = event.position().toPoint()
            rectangle = QRectF(
                QPointF(self._marquee_origin),
                QPointF(self._marquee_current),
            ).normalized().adjusted(-2.0, -2.0, 2.0, 2.0)
            intersected = {
                clip_id
                for clip_id, (clip_rectangle, _clip) in self._clip_rects.items()
                if rectangle.intersects(clip_rectangle)
            }
            group_ids = {
                clip.group_id
                for track in self._document.tracks
                for clip in track.clips
                if clip.clip_id in intersected and clip.group_id
            }
            if group_ids:
                intersected.update(
                    clip.clip_id
                    for track in self._document.tracks
                    for clip in track.clips
                    if clip.group_id in group_ids
                )
            if self._marquee_control:
                selected_ids = self._marquee_base_selection.symmetric_difference(intersected)
            elif self._marquee_additive:
                selected_ids = self._marquee_base_selection | intersected
            else:
                selected_ids = intersected
            ordered_selection = [
                clip.clip_id
                for track in sorted(self._document.tracks, key=lambda item: item.order)
                for clip in sorted(track.clips, key=lambda item: (item.timeline_start, item.clip_id))
                if clip.clip_id in selected_ids
            ]
            self._selected_clip_ids = set(ordered_selection)
            if self._selected_clip_id not in self._selected_clip_ids:
                self._selected_clip_id = ordered_selection[0] if ordered_selection else ""
            self._selection_anchor_id = self._selected_clip_id
            self._marquee_active = False
            self._marquee_base_selection.clear()
            self.setCursor(Qt.CursorShape.ArrowCursor)
            if self._selected_clip_id:
                self.clip_selected.emit(self._selected_clip_id)
            self.clip_selection_changed.emit(ordered_selection)
            self.update()
            event.accept()
            return
        if self._drag_clip is None:
            return
        clip = self._drag_clip
        self._update_drag_preview(event.position().toPoint())
        delta = self._drag_delta_seconds
        target_track = self._track_at(int(event.position().y()))
        mode = self._drag_mode
        keyframe_old = self._drag_keyframe_time
        keyframe_new = self._drag_keyframe_target_time
        speed_keyframe_old = self._drag_speed_keyframe_offset
        speed_keyframe_new = self._drag_speed_keyframe_target_offset
        speed_keyframe_rate = self._drag_speed_keyframe_target_rate
        speed_keyframe_original_rate = self._drag_speed_keyframe_original_rate
        roll_left = self._roll_left_clip_id
        roll_right = self._roll_right_clip_id
        preview_track_id = self._drag_target_track_id
        released_target_track_id = (
            target_track.track_id if target_track
            else preview_track_id or clip.track_id
        )
        self._drag_clip = None
        self._drag_mode = ""
        self._snap_guide_seconds = None
        self._drag_delta_seconds = 0.0
        self._drag_target_track_id = ""
        self._drag_keyframe_time = None
        self._drag_keyframe_target_time = None
        self._drag_speed_keyframe_offset = None
        self._drag_speed_keyframe_target_offset = None
        self._roll_left_clip_id = ""
        self._roll_right_clip_id = ""
        if mode == "keyframe":
            if (
                keyframe_old is not None and keyframe_new is not None
                and abs(keyframe_new - keyframe_old) > 1e-6
            ):
                self.clip_keyframe_move_requested.emit(
                    clip.clip_id, keyframe_old, keyframe_new,
                )
            self.update()
            event.accept()
            return
        if mode == "speed_keyframe":
            if (
                speed_keyframe_old is not None
                and speed_keyframe_new is not None
                and (
                    abs(speed_keyframe_new - speed_keyframe_old) > 1e-6
                    or abs(
                        speed_keyframe_rate - speed_keyframe_original_rate
                    ) > 1e-4
                )
            ):
                self.clip_speed_keyframe_move_requested.emit(
                    clip.clip_id,
                    speed_keyframe_old,
                    speed_keyframe_new,
                    speed_keyframe_rate,
                )
            self.update()
            event.accept()
            return
        if mode == "slip":
            reference_time = clip.duration / 2.0
            target_time = reference_time + delta
            reference_source = clip.source_offset_at_timeline_time(reference_time)
            if target_time < 0.0:
                target_source = target_time * clip.playback_rate_at_source_offset(0.0)
            elif target_time > clip.duration:
                source_duration = clip.source_end - clip.source_start
                target_source = (
                    source_duration
                    + (target_time - clip.duration)
                    * clip.playback_rate_at_source_offset(source_duration)
                )
            else:
                target_source = clip.source_offset_at_timeline_time(target_time)
            delta_source = target_source - reference_source
            if abs(delta_source) > 1e-6:
                self.clip_slip_requested.emit(clip.clip_id, delta_source)
            self.update()
            event.accept()
            return
        if mode == "roll":
            if abs(delta) > 1e-6 and roll_left and roll_right:
                self.clip_roll_requested.emit(roll_left, roll_right, delta)
            self.update()
            event.accept()
            return
        if (
            abs(delta) < 0.025
            and mode == "move"
            and released_target_track_id == clip.track_id
        ):
            self.update()
            event.accept()
            return
        if mode == "move":
            if len(self._selected_clip_ids) > 1:
                track_id = released_target_track_id
                if track_id != clip.track_id:
                    self.clips_move_between_tracks_requested.emit(
                        sorted(self._selected_clip_ids),
                        delta,
                        clip.clip_id,
                        track_id,
                    )
                else:
                    self.clips_move_requested.emit(sorted(self._selected_clip_ids), delta)
            else:
                start = max(0.0, clip.timeline_start + delta)
                self.clip_move_requested.emit(
                    clip.clip_id, start, released_target_track_id,
                )
        elif mode == "trim_left":
            source_start = (
                clip.source_position_at_elapsed(delta)
                if delta >= 0.0
                else clip.source_start + delta * clip.playback_rate
            )
            source_start = max(0.0, min(clip.source_end - 0.05, source_start))
            self.clip_trim_requested.emit(clip.clip_id, source_start, clip.source_end)
        elif mode == "trim_right":
            source_end = (
                clip.source_position_at_elapsed(clip.duration + delta)
                if delta <= 0.0
                else clip.source_end + delta * clip.speed_rate_at_elapsed(clip.duration)
            )
            source_end = max(clip.source_start + 0.05, source_end)
            self.clip_trim_requested.emit(clip.clip_id, clip.source_start, source_end)
        self.update()
        event.accept()

    def contextMenuEvent(self, event) -> None:  # noqa: N802 - Qt API
        point = event.pos()
        if point.y() > self.RULER_HEIGHT or point.x() < self.LABEL_WIDTH:
            return
        marker = min(
            self._document.markers,
            key=lambda item: abs(
                self.LABEL_WIDTH
                + item.time_seconds * self._pixels_per_second
                - point.x()
            ),
            default=None,
        )
        if marker is None:
            return
        marker_x = self.LABEL_WIDTH + marker.time_seconds * self._pixels_per_second
        if abs(marker_x - point.x()) > 9.0:
            return

        menu = QMenu(self)
        rename_action = menu.addAction("Renombrar marcador…")
        delete_action = menu.addAction("Eliminar marcador")
        chosen = menu.exec(event.globalPos())
        if chosen == rename_action:
            label, accepted = QInputDialog.getText(
                self,
                "Renombrar marcador",
                "Nombre del marcador:",
                text=marker.label,
            )
            if accepted:
                self.marker_rename_requested.emit(marker.marker_id, label)
        elif chosen == delete_action:
            self.marker_delete_requested.emit(marker.marker_id)
        event.accept()

    def mouseMoveEvent(self, event) -> None:  # noqa: N802 - Qt API
        if self._marquee_active:
            self._marquee_current = event.position().toPoint()
            self.update()
            event.accept()
            return
        if self._drag_clip is not None:
            self._update_drag_preview(event.position().toPoint())
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            event.accept()
            return
        found = self._clip_at(event.position().toPoint())
        if found is None:
            self.setCursor(Qt.CursorShape.ArrowCursor)
            return
        clip, rectangle = found
        offset = event.position().x() - rectangle.left()
        edge_size = min(9.0, rectangle.width() / 4.0)
        if offset <= edge_size or rectangle.right() - event.position().x() <= edge_size:
            self.setCursor(Qt.CursorShape.SizeHorCursor)
        else:
            self.setCursor(Qt.CursorShape.OpenHandCursor)


class FittedGraphicsView(QGraphicsView):
    """Vista gráfica que mantiene el lienzo del proyecto dentro del monitor."""

    def __init__(self, scene: QGraphicsScene, parent: QWidget | None = None) -> None:
        super().__init__(scene, parent)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setViewportMargins(30, 30, 30, 30)
        self.setRenderHint(QPainter.RenderHint.Antialiasing)
        self.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        self.setBackgroundBrush(QBrush(QColor("#15191c")))
        self.setCacheMode(QGraphicsView.CacheModeFlag.CacheBackground)

    def fit_scene(self) -> None:
        scene_rect = self.scene().sceneRect()
        if scene_rect.width() > 0 and scene_rect.height() > 0:
            self.fitInView(scene_rect, Qt.AspectRatioMode.KeepAspectRatio)

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt API
        super().resizeEvent(event)
        self.fit_scene()


class TransformHandlesOverlay(QWidget):
    """Controles de movimiento, escala y rotación superpuestos al monitor."""

    transform_preview_changed = Signal(str, float, float, float, float, float)
    transform_committed = Signal(str, float, float, float, float, float)

    HANDLE_RADIUS = 9.0
    ROTATION_OFFSET = 18.0
    CANVAS_MARGIN = 30.0

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._clip_id = ""
        self._canvas_width = 1920.0
        self._canvas_height = 1080.0
        self._values = self._default_values()
        self._drag_mode = ""
        self._drag_origin = QPointF()
        self._drag_start = self._default_values()
        self._rotation_start_angle = 0.0
        self.setMouseTracking(True)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setCursor(Qt.CursorShape.ArrowCursor)
        self.setToolTip(
            "Arrastra dentro del marco para mover. Usa las esquinas para escalar "
            "y el control superior para rotar."
        )
        self.hide()

    @property
    def is_dragging(self) -> bool:
        return bool(self._drag_mode)

    @staticmethod
    def _default_values() -> dict[str, float]:
        return {
            "position_x": 0.0,
            "position_y": 0.0,
            "scale_x": 1.0,
            "scale_y": 1.0,
            "rotation_degrees": 0.0,
        }

    def set_state(
        self,
        clip_id: str,
        transform,
        canvas_width: float,
        canvas_height: float,
        media_width: float | None = None,
        media_height: float | None = None,
        *,
        enabled: bool,
    ) -> None:
        selected_id = str(clip_id or "")
        self._canvas_width = max(1.0, float(canvas_width))
        self._canvas_height = max(1.0, float(canvas_height))
        self._media_width = max(1.0, float(media_width or canvas_width))
        self._media_height = max(1.0, float(media_height or canvas_height))
        if self._drag_mode and selected_id == self._clip_id:
            self.update()
            return
        self._clip_id = selected_id
        if transform is not None:
            self._values = {
                name: float(getattr(transform, name))
                for name in self._default_values()
            }
        self._drag_mode = ""
        active = bool(enabled and self._clip_id and transform is not None)
        self.setAttribute(
            Qt.WidgetAttribute.WA_TransparentForMouseEvents,
            not active,
        )
        self.setVisible(active)
        self.update()

    def _canvas_rect(self) -> QRectF:
        available = self.rect().adjusted(
            self.CANVAS_MARGIN, self.CANVAS_MARGIN,
            -self.CANVAS_MARGIN, -self.CANVAS_MARGIN,
        )
        if available.width() <= 1 or available.height() <= 1:
            return QRectF()
        canvas_ratio = self._canvas_width / self._canvas_height
        available_ratio = available.width() / available.height()
        if available_ratio > canvas_ratio:
            width = available.height() * canvas_ratio
            return QRectF(
                available.center().x() - width / 2.0,
                available.top(), width, available.height(),
            )
        height = available.width() / canvas_ratio
        return QRectF(
            available.left(),
            available.center().y() - height / 2.0,
            available.width(), height,
        )

    def _content_rect(self) -> QRectF:
        canvas = self._canvas_rect()
        if canvas.width() <= 1 or canvas.height() <= 1:
            return QRectF()
        media_ratio = self._media_width / self._media_height
        canvas_ratio = canvas.width() / canvas.height()
        if canvas_ratio > media_ratio:
            width = canvas.height() * media_ratio
            return QRectF(
                canvas.center().x() - width / 2.0,
                canvas.top(), width, canvas.height(),
            )
        height = canvas.width() / media_ratio
        return QRectF(
            canvas.left(),
            canvas.center().y() - height / 2.0,
            canvas.width(), height,
        )

    def _center_point(self) -> QPointF:
        canvas = self._canvas_rect()
        return QPointF(
            canvas.center().x()
            + self._values["position_x"] * canvas.width() / self._canvas_width,
            canvas.center().y()
            + self._values["position_y"] * canvas.height() / self._canvas_height,
        )

    def _corners(self) -> list[QPointF]:
        content = self._content_rect()
        center = self._center_point()
        half_width = content.width() * self._values["scale_x"] / 2.0
        half_height = content.height() * self._values["scale_y"] / 2.0
        angle = math.radians(self._values["rotation_degrees"])
        cosine, sine = math.cos(angle), math.sin(angle)
        corners = []
        for local_x, local_y in (
            (-half_width, -half_height),
            (half_width, -half_height),
            (half_width, half_height),
            (-half_width, half_height),
        ):
            corners.append(QPointF(
                center.x() + local_x * cosine - local_y * sine,
                center.y() + local_x * sine + local_y * cosine,
            ))
        return corners

    def _rotation_handle(self, corners: list[QPointF] | None = None) -> QPointF:
        corners = corners or self._corners()
        center = self._center_point()
        top_mid = QPointF(
            (corners[0].x() + corners[1].x()) / 2.0,
            (corners[0].y() + corners[1].y()) / 2.0,
        )
        direction = QPointF(
            top_mid.x() - center.x(),
            top_mid.y() - center.y(),
        )
        length = math.hypot(direction.x(), direction.y()) or 1.0
        return QPointF(
            top_mid.x() + direction.x() / length * self.ROTATION_OFFSET,
            top_mid.y() + direction.y() / length * self.ROTATION_OFFSET,
        )

    def _hit_test(self, point: QPointF) -> str:
        corners = self._corners()
        rotation_handle = self._rotation_handle(corners)
        if math.hypot(
            point.x() - rotation_handle.x(),
            point.y() - rotation_handle.y(),
        ) <= self.HANDLE_RADIUS + 5:
            return "rotate"
        for index, corner in enumerate(corners):
            if math.hypot(
                point.x() - corner.x(),
                point.y() - corner.y(),
            ) <= self.HANDLE_RADIUS + 5:
                return f"scale_{index}"
        if QPolygonF(corners).containsPoint(
            point, Qt.FillRule.OddEvenFill,
        ):
            return "move"
        return ""

    def mousePressEvent(self, event) -> None:  # noqa: N802 - Qt API
        if event.button() != Qt.MouseButton.LeftButton or not self._clip_id:
            event.ignore()
            return
        point = event.position()
        mode = self._hit_test(point)
        if not mode:
            event.ignore()
            return
        self._drag_mode = mode
        self._drag_origin = QPointF(point)
        self._drag_start = dict(self._values)
        if mode == "rotate":
            center = self._center_point()
            self._rotation_start_angle = math.atan2(
                point.y() - center.y(), point.x() - center.x(),
            )
            self.setCursor(Qt.CursorShape.CrossCursor)
        elif mode == "move":
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
        else:
            self.setCursor(Qt.CursorShape.SizeFDiagCursor)
        event.accept()

    def mouseMoveEvent(self, event) -> None:  # noqa: N802 - Qt API
        point = event.position()
        if not self._drag_mode:
            mode = self._hit_test(point) if self._clip_id else ""
            cursor = {
                "move": Qt.CursorShape.OpenHandCursor,
                "rotate": Qt.CursorShape.CrossCursor,
                "scale_0": Qt.CursorShape.SizeFDiagCursor,
                "scale_1": Qt.CursorShape.SizeBDiagCursor,
                "scale_2": Qt.CursorShape.SizeFDiagCursor,
                "scale_3": Qt.CursorShape.SizeBDiagCursor,
            }.get(mode, Qt.CursorShape.ArrowCursor)
            self.setCursor(cursor)
            event.ignore()
            return

        delta_x = point.x() - self._drag_origin.x()
        delta_y = point.y() - self._drag_origin.y()
        canvas = self._canvas_rect()
        content = self._content_rect()
        if not canvas.width() or not canvas.height() or not content.width() or not content.height():
            return
        if self._drag_mode == "move":
            self._values["position_x"] = (
                self._drag_start["position_x"]
                + delta_x * self._canvas_width / canvas.width()
            )
            self._values["position_y"] = (
                self._drag_start["position_y"]
                + delta_y * self._canvas_height / canvas.height()
            )
        elif self._drag_mode == "rotate":
            center = self._center_point()
            current_angle = math.atan2(
                point.y() - center.y(), point.x() - center.x(),
            )
            rotation_delta = math.degrees(
                current_angle - self._rotation_start_angle,
            )
            self._values["rotation_degrees"] = (
                self._drag_start["rotation_degrees"] + rotation_delta
            )
        else:
            center = self._center_point()
            angle = math.radians(self._drag_start["rotation_degrees"])
            cosine, sine = math.cos(angle), math.sin(angle)
            offset_x = point.x() - center.x()
            offset_y = point.y() - center.y()
            local_x = offset_x * cosine + offset_y * sine
            local_y = -offset_x * sine + offset_y * cosine
            self._values["scale_x"] = min(
                10.0, max(0.01, abs(local_x) / (content.width() / 2.0)),
            )
            self._values["scale_y"] = min(
                10.0, max(0.01, abs(local_y) / (content.height() / 2.0)),
            )
        self.update()
        self.transform_preview_changed.emit(
            self._clip_id,
            self._values["position_x"], self._values["position_y"],
            self._values["scale_x"], self._values["scale_y"],
            self._values["rotation_degrees"],
        )
        event.accept()

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802 - Qt API
        if event.button() != Qt.MouseButton.LeftButton or not self._drag_mode:
            event.ignore()
            return
        clip_id = self._clip_id
        values = dict(self._values)
        changed = any(
            not math.isclose(
                values[name], self._drag_start[name],
                rel_tol=1e-9, abs_tol=1e-6,
            )
            for name in self._default_values()
        )
        self._drag_mode = ""
        self.setCursor(Qt.CursorShape.ArrowCursor)
        self.update()
        if changed:
            self.transform_committed.emit(
                clip_id,
                values["position_x"], values["position_y"],
                values["scale_x"], values["scale_y"],
                values["rotation_degrees"],
            )
        event.accept()

    def paintEvent(self, _event) -> None:  # noqa: N802 - Qt API
        if not self._clip_id:
            return
        corners = self._corners()
        rotation_handle = self._rotation_handle(corners)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(QColor("#16c2cc"), 2, Qt.PenStyle.SolidLine))
        painter.drawPolygon(QPolygonF(corners))
        painter.drawLine(
            QPointF(
                (corners[0].x() + corners[1].x()) / 2.0,
                (corners[0].y() + corners[1].y()) / 2.0,
            ),
            rotation_handle,
        )
        for corner in corners:
            rectangle = QRectF(
                corner.x() - self.HANDLE_RADIUS / 2.0,
                corner.y() - self.HANDLE_RADIUS / 2.0,
                self.HANDLE_RADIUS, self.HANDLE_RADIUS,
            )
            painter.setBrush(QColor("#ffffff"))
            painter.setPen(QPen(QColor("#079ca8"), 2))
            painter.drawRoundedRect(rectangle, 2, 2)
        painter.setBrush(QColor("#ffffff"))
        painter.setPen(QPen(QColor("#079ca8"), 2))
        painter.drawEllipse(rotation_handle, 6, 6)
        painter.setBrush(QColor("#16c2cc"))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawEllipse(self._center_point(), 3, 3)
        painter.end()


class RilumaEditorWindow(QMainWindow):
    """Interfaz principal del editor: medios, monitor y línea de tiempo."""

    def __init__(self, recovery_directory: str | Path | None = None) -> None:
        super().__init__()
        self.setWindowTitle(f"{APP_NAME} · Editor")
        self.resize(1540, 940)
        self.setMinimumSize(1320, 720)
        self.setStyleSheet(EDITOR_STYLESHEET)
        self._editor = TimelineEditor(TimelineDocument.empty("Proyecto sin título"))
        self._project_service = ProjectService(Path.home() / "Riluma")
        self._project_path: Path | None = None
        self._selected_asset_id = ""
        self._selected_clip_id = ""
        self._selected_clip_ids: set[str] = set()
        self._effect_selected_id = ""
        self._clipboard_clips: tuple[TimelineClip, ...] = ()
        self._playing_clip_id = ""
        self._active_media_path = ""
        self._monitor_asset_id = ""
        self._monitor_source_type = ""
        self._monitor_source_width = 1920.0
        self._monitor_source_height = 1080.0
        self._playhead_seconds = 0.0
        self._active_filter = "all"
        self._generator_window = None
        self._render_worker: TimelineRenderWorker | None = None
        self._export_progress: QProgressDialog | None = None
        self._preview_worker: TimelinePreviewWorker | None = None
        self._audio_separation_tasks: set[AudioSeparationWorker] = set()
        self._preview_progress: QProgressDialog | None = None
        self._preview_temp_dir: tempfile.TemporaryDirectory | None = None
        self._preview_path = ""
        self._preview_document: TimelineDocument | None = None
        self._preview_mode = False
        self._color_before_preview = False
        self._preview_refresh_pending = False
        self._live_compositor_mode = False
        self._live_compositor = None
        self._closing_after_render = False
        self._closing_after_preview = False
        self._selected_marker_id = ""
        self._selected_transition_id = ""
        recovery_root = (
            Path(recovery_directory).expanduser()
            if recovery_directory is not None
            else Path(
                QStandardPaths.writableLocation(
                    QStandardPaths.StandardLocation.AppDataLocation
                )
                or (Path.home() / ".local" / "share" / "Riluma")
            ) / "editor"
        )
        self._recovery_directory = recovery_root.resolve(strict=False)
        self._autosave_path = self._recovery_directory / "session_autosave.json"
        self._clean_marker_path = self._recovery_directory / "clean_exit.marker"
        self._recovery_service = ProjectRecoveryService()
        self._last_autosave_signature = ""
        self._saved_session_signature = ""
        if recovery_directory is None:
            ProjectRecoveryService.migrate_legacy_state(self._recovery_directory)
        ProjectRecoveryService.cleanup_stale_temporary_files(self._recovery_directory)
        self._image_playback_timer = QTimer(self)
        self._image_playback_timer.setInterval(33)
        self._image_playback_timer.timeout.connect(self._advance_image_frame)
        self._build_ui()
        self._refresh_timeline()
        self._saved_session_signature = self._session_signature()
        self._autosave_timer = QTimer(self)
        self._autosave_timer.setInterval(20_000)
        self._autosave_timer.timeout.connect(self._autosave_project)
        self._offer_session_recovery()
        self._autosave_timer.start()
        self.statusBar().showMessage("Listo · importa vídeos, imágenes o audio para comenzar")

    @property
    def timeline_document(self) -> TimelineDocument:
        return self._editor.document

    def _session_signature(self) -> str:
        """Incluye montaje y posición visual actual de la sesión de edición."""
        payload = ProjectService.build_payload(
            self._project_state(),
            base_dir=None,
            relative_paths=False,
            autosave=False,
        )
        serialized = json.dumps(
            payload,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        )
        return hashlib.sha256(serialized.encode("utf-8")).hexdigest()

    def _project_state(self) -> dict:
        document = self._editor.document
        return {
            "project_name": document.name,
            "project_dir": (
                str(self._project_path.parent)
                if self._project_path is not None else ""
            ),
            "paths": {
                "clips": [
                    asset.path
                    for asset in document.assets
                    if asset.media_type in ("video", "image")
                ],
            },
            "options": {},
            "generation": {},
            "clip_trims": {},
            "timeline": document,
            "editor_state": {
                "playhead_seconds": self._playhead_seconds,
                "selected_clip_id": self._selected_clip_id,
                "selected_asset_id": self._selected_asset_id,
                "selected_marker_id": self._selected_marker_id,
                "selected_transition_id": self._selected_transition_id,
                "zoom": int(self.zoom_slider.value()),
                "horizontal_scroll": int(
                    self.timeline_scroll.horizontalScrollBar().value()
                ),
                "vertical_scroll": int(
                    self.timeline_scroll.verticalScrollBar().value()
                ),
            },
        }

    def _autosave_project(self, force: bool = False) -> None:
        """Guarda un checkpoint completo sin bloquear la interfaz."""
        document = self._editor.document
        has_content = bool(
            document.assets
            or document.markers
            or any(track.clips for track in document.tracks)
        )
        if not has_content and self._project_path is None:
            return

        try:
            state = self._project_state()
            base_dir = (
                self._project_path.parent
                if self._project_path is not None else None
            )
            payload = ProjectService.build_payload(
                state,
                base_dir=base_dir,
                relative_paths=False,
                autosave=True,
            )
            serialized = json.dumps(
                payload,
                ensure_ascii=False,
                sort_keys=True,
                separators=(",", ":"),
            )
            signature = hashlib.sha256(serialized.encode("utf-8")).hexdigest()
            if not force and signature == self._last_autosave_signature:
                return
            ProjectRecoveryService.write_autosave(self._autosave_path, payload)
            self._last_autosave_signature = signature
        except (OSError, TypeError, ValueError, RuntimeError) as exc:
            self.statusBar().showMessage(
                f"No se pudo crear el punto de recuperación: {exc}",
                7000,
            )

    def _apply_editor_state(self, raw_state: object) -> None:
        """Restaura selección, cabezal, zoom y scroll desde el estado persistido."""
        state = raw_state if isinstance(raw_state, dict) else {}
        selected_clip_id = str(state.get("selected_clip_id", "") or "")
        self._selected_clip_id = (
            selected_clip_id
            if self._find_clip(selected_clip_id)[1] is not None
            else ""
        )
        selected_asset_id = str(state.get("selected_asset_id", "") or "")
        self._selected_asset_id = (
            selected_asset_id
            if any(asset.asset_id == selected_asset_id for asset in self._editor.document.assets)
            else ""
        )
        selected_marker_id = str(state.get("selected_marker_id", "") or "")
        self._selected_marker_id = (
            selected_marker_id
            if any(
                marker.marker_id == selected_marker_id
                for marker in self._editor.document.markers
            )
            else ""
        )
        selected_transition_id = str(state.get("selected_transition_id", "") or "")
        self._selected_transition_id = (
            selected_transition_id
            if any(
                transition.transition_id == selected_transition_id
                for transition in self._editor.document.transitions
            )
            else ""
        )
        try:
            requested_playhead = max(0.0, float(state.get("playhead_seconds", 0.0)))
        except (TypeError, ValueError, OverflowError):
            requested_playhead = 0.0
        self._playhead_seconds = min(
            self._editor.document.duration,
            requested_playhead,
        )
        try:
            zoom = int(state.get("zoom", self.zoom_slider.value()))
        except (TypeError, ValueError, OverflowError):
            zoom = self.zoom_slider.value()
        self.zoom_slider.setValue(max(10, min(120, zoom)))
        try:
            horizontal = max(0, int(state.get("horizontal_scroll", 0) or 0))
            vertical = max(0, int(state.get("vertical_scroll", 0) or 0))
        except (TypeError, ValueError, OverflowError):
            horizontal = 0
            vertical = 0
        QTimer.singleShot(
            0,
            lambda: (
                self.timeline_scroll.horizontalScrollBar().setValue(horizontal),
                self.timeline_scroll.verticalScrollBar().setValue(vertical),
            ),
        )

    def _offer_session_recovery(self) -> None:
        assessment = ProjectRecoveryService.inspect_recovery(
            self._autosave_path,
            self._clean_marker_path,
        )
        if not assessment.available:
            return

        answer = QMessageBox.question(
            self,
            "Recuperar sesión anterior",
            "Se encontró una sesión de edición con cambios que no aparecen "
            "en el último proyecto guardado. ¿Quieres restaurarla?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.Yes,
        )
        if answer != QMessageBox.StandardButton.Yes:
            try:
                ProjectRecoveryService.mark_clean_exit(self._clean_marker_path)
            except (OSError, RuntimeError):
                pass
            return

        try:
            loaded = self._project_service.load_document(
                self._autosave_path,
                valid_option_keys=set(),
            )
            document = TimelineDocument.from_payload(loaded.timeline)
            self._editor = TimelineEditor(document)
        except (OSError, TypeError, ValueError, RuntimeError) as exc:
            QMessageBox.warning(
                self,
                "No se pudo recuperar la sesión",
                f"El punto de recuperación no se pudo abrir: {exc}",
            )
            return

        self._project_path = None
        self._apply_editor_state(loaded.data.get("editor_state", {}))
        self._saved_session_signature = ""
        self._last_autosave_signature = ""
        try:
            self._clean_marker_path.unlink(missing_ok=True)
        except OSError:
            pass
        self._refresh_timeline()
        self.statusBar().showMessage(
            "Sesión recuperada. Guarda el proyecto para conservar los cambios.",
            7000,
        )

    def _build_ui(self) -> None:
        central = QWidget()
        root = QVBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        self.setCentralWidget(central)

        top = QFrame()
        top.setObjectName("topBar")
        top.setFixedHeight(58)
        top_layout = QHBoxLayout(top)
        top_layout.setContentsMargins(18, 7, 18, 7)
        brand = QLabel("RILUMA")
        brand.setObjectName("brand")
        top_layout.addWidget(brand)
        self.project_label = QLabel("Proyecto sin título")
        self.project_label.setObjectName("projectName")
        top_layout.addSpacing(22)
        top_layout.addWidget(self.project_label)
        top_layout.addStretch(1)

        self.open_button = QPushButton("Abrir")
        self.open_button.clicked.connect(self._open_project)
        top_layout.addWidget(self.open_button)
        self.save_button = QPushButton("Guardar")
        self.save_button.clicked.connect(self._save_project)
        top_layout.addWidget(self.save_button)

        self.undo_button = QPushButton("↶  Deshacer")
        self.undo_button.clicked.connect(self._undo)
        top_layout.addWidget(self.undo_button)
        self.redo_button = QPushButton("↷  Rehacer")
        self.redo_button.clicked.connect(self._redo)
        top_layout.addWidget(self.redo_button)
        self.ai_button = QPushButton("✦  Generador IA")
        self.ai_button.setObjectName("accentButton")
        self.ai_button.clicked.connect(self._open_ai_generator)
        top_layout.addWidget(self.ai_button)
        self.export_button = QPushButton("Exportar")
        self.export_button.setObjectName("primaryButton")
        self.export_button.clicked.connect(self._export_timeline)
        top_layout.addWidget(self.export_button)
        root.addWidget(top)

        body = QHBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)
        root.addLayout(body, 1)
        body.addWidget(self._build_tool_rail())
        self.tool_workspace = self._build_tool_workspace()
        body.addWidget(self.tool_workspace)

        workspace = QSplitter(Qt.Orientation.Vertical)
        workspace.setChildrenCollapsible(False)
        workspace.addWidget(self._build_viewer_panel())
        workspace.addWidget(self._build_timeline_panel())
        workspace.setStretchFactor(0, 4)
        workspace.setStretchFactor(1, 2)
        workspace.setSizes([580, 310])
        body.addWidget(workspace, 1)
        body.addWidget(self._build_inspector_panel())

        self.setCentralWidget(central)
        self._create_menus()
        self._create_shortcuts()

    def _build_inspector_panel(self) -> QWidget:
        panel = QFrame()
        panel.setObjectName("inspectorPanel")
        panel.setFixedWidth(318)
        panel.setStyleSheet(
            "QFrame#inspectorPanel { background:#25282e; "
            "border-left:1px solid #343840; }"
        )
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(12)

        heading = QLabel("Propiedades")
        heading.setObjectName("sectionTitle")
        layout.addWidget(heading)
        self.transform_clip_label = QLabel(
            "Selecciona un clip de vídeo o imagen"
        )
        self.transform_clip_label.setObjectName("muted")
        self.transform_clip_label.setWordWrap(True)
        layout.addWidget(self.transform_clip_label)

        speed_heading = QLabel("Velocidad")
        speed_heading.setStyleSheet("font-weight:700; color:#f1f2f4;")
        layout.addWidget(speed_heading)
        speed_form = QFormLayout()
        speed_form.setContentsMargins(0, 0, 0, 0)
        speed_form.setHorizontalSpacing(8)
        speed_form.setVerticalSpacing(6)
        self.speed_rate_spin = self._make_transform_spin(
            0.1, 16.0, 1.0, 0.1, "x",
        )
        self.speed_interpolation_combo = QComboBox()
        self.speed_interpolation_combo.addItem("Lineal", "linear")
        self.speed_interpolation_combo.addItem("Acelerar", "ease_in")
        self.speed_interpolation_combo.addItem("Desacelerar", "ease_out")
        self.speed_interpolation_combo.addItem("Suave", "ease_in_out")
        self.speed_interpolation_combo.currentIndexChanged.connect(
            self._set_current_speed_keyframe_interpolation
        )
        speed_form.addRow("Velocidad del punto", self.speed_rate_spin)
        speed_form.addRow("Curva al siguiente", self.speed_interpolation_combo)
        layout.addLayout(speed_form)
        speed_actions = QHBoxLayout()
        self.apply_global_speed_button = QPushButton("Aplicar global")
        self.apply_global_speed_button.clicked.connect(
            self._apply_global_clip_speed
        )
        speed_actions.addWidget(self.apply_global_speed_button)
        self.add_speed_keyframe_button = QPushButton("◇ Añadir punto")
        self.add_speed_keyframe_button.setObjectName("accentButton")
        self.add_speed_keyframe_button.clicked.connect(
            self._add_current_speed_keyframe
        )
        self.remove_speed_keyframe_button = QPushButton("Quitar")
        self.remove_speed_keyframe_button.clicked.connect(
            self._remove_current_speed_keyframe
        )
        speed_actions.addWidget(self.add_speed_keyframe_button, 1)
        speed_actions.addWidget(self.remove_speed_keyframe_button)
        layout.addLayout(speed_actions)
        self.speed_keyframe_count_label = QLabel("Velocidad constante")
        self.speed_keyframe_count_label.setObjectName("muted")
        layout.addWidget(self.speed_keyframe_count_label)

        self.inspector_tabs = QTabWidget()
        self.inspector_tabs.setDocumentMode(True)
        video_page = QWidget()
        audio_page = QWidget()
        text_page = QWidget()
        effects_page = QWidget()
        video_layout = QVBoxLayout(video_page)
        audio_layout = QVBoxLayout(audio_page)
        text_layout = QVBoxLayout(text_page)
        effects_layout = QVBoxLayout(effects_page)
        for page_layout in (video_layout, audio_layout, text_layout, effects_layout):
            page_layout.setContentsMargins(10, 12, 10, 10)
            page_layout.setSpacing(10)
        self.inspector_tabs.addTab(video_page, "Vídeo")
        self.inspector_tabs.addTab(audio_page, "Audio")
        self.inspector_tabs.addTab(text_page, "Texto")
        self.inspector_tabs.addTab(effects_page, "Efectos")
        layout.addWidget(self.inspector_tabs, 1)

        transform_heading = QLabel("Transformar")
        transform_heading.setStyleSheet("font-weight:700; color:#f1f2f4;")
        video_layout.addWidget(transform_heading)

        form = QFormLayout()
        form.setContentsMargins(0, 0, 0, 0)
        form.setHorizontalSpacing(8)
        form.setVerticalSpacing(10)

        self.position_x_spin = self._make_transform_spin(
            -20000.0, 20000.0, 0.0, 1.0, " px",
        )
        self.position_y_spin = self._make_transform_spin(
            -20000.0, 20000.0, 0.0, 1.0, " px",
        )
        self.scale_x_spin = self._make_transform_spin(
            1.0, 1000.0, 100.0, 1.0, " %",
        )
        self.scale_y_spin = self._make_transform_spin(
            1.0, 1000.0, 100.0, 1.0, " %",
        )
        self.rotation_spin = self._make_transform_spin(
            -3600.0, 3600.0, 0.0, 1.0, "°",
        )
        self.opacity_spin = self._make_transform_spin(
            0.0, 100.0, 100.0, 1.0, " %",
        )

        form.addRow("Posición X", self.position_x_spin)
        form.addRow("Posición Y", self.position_y_spin)
        form.addRow("Escala X", self.scale_x_spin)
        form.addRow("Escala Y", self.scale_y_spin)
        form.addRow("Rotación", self.rotation_spin)
        form.addRow("Opacidad", self.opacity_spin)
        video_layout.addLayout(form)

        keyframe_row = QHBoxLayout()
        self.keyframe_button = QPushButton("◇ Añadir fotograma")
        self.keyframe_button.setObjectName("accentButton")
        self.keyframe_button.clicked.connect(self._add_current_keyframe)
        keyframe_row.addWidget(self.keyframe_button, 1)
        self.remove_keyframe_button = QPushButton("Quitar")
        self.remove_keyframe_button.clicked.connect(self._remove_current_keyframe)
        keyframe_row.addWidget(self.remove_keyframe_button)
        video_layout.addLayout(keyframe_row)
        self.keyframe_interpolation_combo = QComboBox()
        self.keyframe_interpolation_combo.addItem("Lineal", "linear")
        self.keyframe_interpolation_combo.addItem("Acelerar", "ease_in")
        self.keyframe_interpolation_combo.addItem("Desacelerar", "ease_out")
        self.keyframe_interpolation_combo.addItem("Suave", "ease_in_out")
        self.keyframe_interpolation_combo.currentIndexChanged.connect(
            self._set_current_keyframe_interpolation
        )
        form.addRow("Curva al siguiente", self.keyframe_interpolation_combo)
        self.keyframe_count_label = QLabel("Sin animación")
        self.keyframe_count_label.setObjectName("muted")
        video_layout.addWidget(self.keyframe_count_label)

        self.reset_transform_button = QPushButton("Restablecer transformación")
        self.reset_transform_button.clicked.connect(
            self._reset_selected_clip_transform
        )
        video_layout.addWidget(self.reset_transform_button)

        color_heading = QLabel("Corrección de color")
        color_heading.setStyleSheet("font-weight:700; color:#f1f2f4;")
        video_layout.addWidget(color_heading)
        color_form = QFormLayout()
        color_form.setContentsMargins(0, 0, 0, 0)
        color_form.setHorizontalSpacing(8)
        color_form.setVerticalSpacing(7)
        self.color_exposure_spin = self._make_transform_spin(
            -3.0, 3.0, 0.0, 0.1, " EV",
        )
        self.color_contrast_spin = self._make_transform_spin(
            0.0, 2.0, 1.0, 0.05, "",
        )
        self.color_saturation_spin = self._make_transform_spin(
            0.0, 2.0, 1.0, 0.05, "",
        )
        self.color_temperature_spin = self._make_transform_spin(
            -100.0, 100.0, 0.0, 1.0, "",
        )
        self.color_tint_spin = self._make_transform_spin(
            -100.0, 100.0, 0.0, 1.0, "",
        )
        self.color_highlights_spin = self._make_transform_spin(
            -100.0, 100.0, 0.0, 1.0, "",
        )
        self.color_shadows_spin = self._make_transform_spin(
            -100.0, 100.0, 0.0, 1.0, "",
        )
        for spin in (
            self.color_exposure_spin, self.color_contrast_spin,
            self.color_saturation_spin, self.color_temperature_spin,
            self.color_tint_spin, self.color_highlights_spin,
            self.color_shadows_spin,
        ):
            spin.setDecimals(2)
        color_form.addRow("Exposición", self.color_exposure_spin)
        color_form.addRow("Contraste", self.color_contrast_spin)
        color_form.addRow("Saturación", self.color_saturation_spin)
        color_form.addRow("Temperatura", self.color_temperature_spin)
        color_form.addRow("Matiz", self.color_tint_spin)
        color_form.addRow("Luces", self.color_highlights_spin)
        color_form.addRow("Sombras", self.color_shadows_spin)
        video_layout.addLayout(color_form)

        color_note = QLabel(
            "Ajustes no destructivos por clip. El monitor usa una previsualización "
            "renderizada para mostrar el color con precisión."
        )
        color_note.setObjectName("muted")
        color_note.setWordWrap(True)
        video_layout.addWidget(color_note)
        self.color_before_check = QCheckBox("Ver original sin corrección de color")
        self.color_before_check.setToolTip(
            "Compara la secuencia sin los ajustes de color. No modifica el proyecto."
        )
        self.color_before_check.toggled.connect(self._toggle_color_before_after)
        video_layout.addWidget(self.color_before_check)
        self.reset_color_button = QPushButton("Restablecer color")
        self.reset_color_button.clicked.connect(self._reset_clip_color_grading)
        self.reset_color_button.setEnabled(False)
        video_layout.addWidget(self.reset_color_button)

        effects_heading = QLabel("Pila del clip")
        effects_heading.setStyleSheet("font-weight:700; color:#f1f2f4;")
        effects_layout.addWidget(effects_heading)
        self.effects_clip_label = QLabel(
            "Selecciona un clip de vídeo o imagen"
        )
        self.effects_clip_label.setObjectName("muted")
        self.effects_clip_label.setWordWrap(True)
        effects_layout.addWidget(self.effects_clip_label)

        self.effect_stack_list = QListWidget()
        self.effect_stack_list.setObjectName("effectStackList")
        self.effect_stack_list.setMaximumHeight(145)
        self.effect_stack_list.currentRowChanged.connect(
            self._refresh_selected_effect_controls
        )
        effects_layout.addWidget(self.effect_stack_list)

        effect_enable_row = QHBoxLayout()
        self.effect_enabled_check = QCheckBox("Efecto activado")
        self.effect_enabled_check.toggled.connect(
            self._set_selected_clip_effect_enabled
        )
        effect_enable_row.addWidget(self.effect_enabled_check)
        effect_enable_row.addStretch(1)
        effects_layout.addLayout(effect_enable_row)

        self.effect_parameter_widget = QWidget()
        self.effect_parameter_form = QFormLayout(self.effect_parameter_widget)
        self.effect_parameter_form.setContentsMargins(0, 0, 0, 0)
        self.effect_parameter_form.setHorizontalSpacing(8)
        self.effect_parameter_form.setVerticalSpacing(8)
        effects_layout.addWidget(self.effect_parameter_widget)
        self.effect_parameter_spins: dict[str, QDoubleSpinBox] = {}

        effect_order_row = QHBoxLayout()
        self.effect_move_up_button = QPushButton("↑")
        self.effect_move_up_button.setToolTip("Mover efecto hacia arriba")
        self.effect_move_up_button.clicked.connect(
            lambda: self._move_selected_clip_effect(-1)
        )
        self.effect_move_down_button = QPushButton("↓")
        self.effect_move_down_button.setToolTip("Mover efecto hacia abajo")
        self.effect_move_down_button.clicked.connect(
            lambda: self._move_selected_clip_effect(1)
        )
        self.effect_duplicate_button = QPushButton("Duplicar")
        self.effect_duplicate_button.clicked.connect(
            self._duplicate_selected_clip_effect
        )
        self.effect_remove_button = QPushButton("Eliminar")
        self.effect_remove_button.clicked.connect(
            self._remove_selected_clip_effect
        )
        effect_order_row.addWidget(self.effect_move_up_button)
        effect_order_row.addWidget(self.effect_move_down_button)
        effect_order_row.addWidget(self.effect_duplicate_button)
        effect_order_row.addWidget(self.effect_remove_button)
        effects_layout.addLayout(effect_order_row)

        self.effect_stack_status = QLabel(
            "Los efectos se aplican en el orden de la pila."
        )
        self.effect_stack_status.setObjectName("muted")
        self.effect_stack_status.setWordWrap(True)
        effects_layout.addWidget(self.effect_stack_status)
        effects_layout.addStretch(1)

        audio_heading = QLabel("Audio")
        audio_heading.setStyleSheet("font-weight:700; color:#f1f2f4;")
        audio_layout.addWidget(audio_heading)
        self.audio_clip_label = QLabel("Selecciona un clip con sonido")
        self.audio_clip_label.setObjectName("muted")
        self.audio_clip_label.setWordWrap(True)
        audio_layout.addWidget(self.audio_clip_label)
        audio_form = QFormLayout()
        audio_form.setContentsMargins(0, 0, 0, 0)
        audio_form.setHorizontalSpacing(8)
        audio_form.setVerticalSpacing(7)
        self.audio_volume_spin = self._make_transform_spin(
            0.0, 100.0, 100.0, 1.0, " %",
        )
        self.audio_track_volume_spin = self._make_transform_spin(
            0.0, 100.0, 100.0, 1.0, " %",
        )
        self.audio_fade_in_spin = self._make_transform_spin(
            0.0, 60.0, 0.0, 0.1, " s",
        )
        self.audio_fade_out_spin = self._make_transform_spin(
            0.0, 60.0, 0.0, 0.1, " s",
        )
        audio_form.addRow("Volumen del clip", self.audio_volume_spin)
        audio_form.addRow("Volumen de pista", self.audio_track_volume_spin)
        audio_form.addRow("Fundido de entrada", self.audio_fade_in_spin)
        audio_form.addRow("Fundido de salida", self.audio_fade_out_spin)
        self.audio_role_combo = QComboBox()
        self.audio_role_combo.addItem("General", "standard")
        self.audio_role_combo.addItem("Voz / narración", "voice")
        self.audio_role_combo.addItem("Música", "music")
        self.audio_role_combo.addItem("Efectos", "effects")
        audio_form.addRow("Función de pista", self.audio_role_combo)
        self.audio_ducking_check = QCheckBox("Atenuar música cuando habla la voz")
        audio_form.addRow("", self.audio_ducking_check)
        self.audio_ducking_threshold_spin = self._make_transform_spin(
            0.001, 0.2, 0.025, 0.005, "",
        )
        self.audio_ducking_ratio_spin = self._make_transform_spin(
            1.0, 20.0, 5.0, 0.5, ":1",
        )
        self.audio_ducking_attack_spin = self._make_transform_spin(
            1.0, 1000.0, 24.0, 5.0, " ms",
        )
        self.audio_ducking_release_spin = self._make_transform_spin(
            10.0, 5000.0, 440.0, 25.0, " ms",
        )
        self.audio_ducking_attenuation_spin = self._make_transform_spin(
            0.0, 30.0, 12.0, 1.0, " dB",
        )
        audio_form.addRow("Umbral de voz", self.audio_ducking_threshold_spin)
        audio_form.addRow("Ratio de ducking", self.audio_ducking_ratio_spin)
        audio_form.addRow("Ataque", self.audio_ducking_attack_spin)
        audio_form.addRow("Liberación", self.audio_ducking_release_spin)
        audio_form.addRow("Reducción máxima", self.audio_ducking_attenuation_spin)
        self.audio_normalize_check = QCheckBox("Normalizar volumen del clip")
        audio_form.addRow("", self.audio_normalize_check)
        self.audio_target_lufs_spin = self._make_transform_spin(
            -24.0, -9.0, -16.0, 0.5, " LUFS",
        )
        self.audio_noise_reduction_spin = self._make_transform_spin(
            0.0, 100.0, 0.0, 5.0, " %",
        )
        audio_form.addRow("Objetivo de volumen", self.audio_target_lufs_spin)
        audio_form.addRow("Reducción de ruido", self.audio_noise_reduction_spin)
        self.voice_denoise_model_edit = QLineEdit()
        self.voice_denoise_model_edit.setReadOnly(True)
        self.voice_denoise_model_edit.setPlaceholderText("Modelo RNNoise opcional (.rnnn)")
        self.voice_denoise_model_button = QPushButton("Elegir modelo…")
        voice_model_row = QHBoxLayout()
        voice_model_row.addWidget(self.voice_denoise_model_edit, 1)
        voice_model_row.addWidget(self.voice_denoise_model_button)
        audio_form.addRow("Mejora neuronal de voz", voice_model_row)
        audio_layout.addLayout(audio_form)

        self.audio_separate_voice_button = QPushButton("Separar voz con IA (Demucs)")
        self.audio_separate_voice_button.setObjectName("accentButton")
        self.audio_separate_voice_button.setToolTip(
            "Separa la voz localmente. La primera ejecución puede descargar el modelo Demucs."
        )
        self.audio_separate_voice_button.clicked.connect(
            self._separate_selected_clip_vocals
        )
        audio_layout.addWidget(self.audio_separate_voice_button)

        audio_keyframe_row = QHBoxLayout()
        self.audio_keyframe_button = QPushButton("◇ Añadir punto de volumen")
        self.audio_keyframe_button.setObjectName("accentButton")
        self.audio_keyframe_button.clicked.connect(self._add_current_audio_keyframe)
        audio_keyframe_row.addWidget(self.audio_keyframe_button, 1)
        self.remove_audio_keyframe_button = QPushButton("Quitar")
        self.remove_audio_keyframe_button.clicked.connect(
            self._remove_current_audio_keyframe
        )
        audio_keyframe_row.addWidget(self.remove_audio_keyframe_button)
        audio_layout.addLayout(audio_keyframe_row)
        self.audio_keyframe_interpolation_combo = QComboBox()
        self.audio_keyframe_interpolation_combo.addItem("Lineal", "linear")
        self.audio_keyframe_interpolation_combo.addItem("Acelerar", "ease_in")
        self.audio_keyframe_interpolation_combo.addItem("Desacelerar", "ease_out")
        self.audio_keyframe_interpolation_combo.addItem("Suave", "ease_in_out")
        self.audio_keyframe_interpolation_combo.currentIndexChanged.connect(
            self._set_current_audio_keyframe_interpolation
        )
        audio_form.addRow("Curva de volumen", self.audio_keyframe_interpolation_combo)
        self.audio_keyframe_count_label = QLabel("Sin automatización")
        self.audio_keyframe_count_label.setObjectName("muted")
        audio_layout.addWidget(self.audio_keyframe_count_label)

        self.audio_volume_spin.editingFinished.connect(self._apply_clip_audio)
        self.audio_fade_in_spin.editingFinished.connect(self._apply_clip_audio)
        self.audio_fade_out_spin.editingFinished.connect(self._apply_clip_audio)
        self.audio_track_volume_spin.editingFinished.connect(
            self._apply_track_audio_volume
        )
        self.audio_role_combo.currentIndexChanged.connect(
            lambda _index: self._apply_track_audio_routing()
        )
        self.audio_ducking_check.toggled.connect(
            lambda _checked: self._apply_track_audio_routing()
        )
        self.audio_ducking_threshold_spin.editingFinished.connect(
            self._apply_track_audio_routing
        )
        self.audio_ducking_ratio_spin.editingFinished.connect(
            self._apply_track_audio_routing
        )
        self.audio_ducking_attack_spin.editingFinished.connect(
            self._apply_track_audio_routing
        )
        self.audio_ducking_release_spin.editingFinished.connect(
            self._apply_track_audio_routing
        )
        self.audio_ducking_attenuation_spin.editingFinished.connect(
            self._apply_track_audio_routing
        )
        self.audio_normalize_check.toggled.connect(
            lambda _checked: self._apply_clip_audio()
        )
        self.audio_target_lufs_spin.editingFinished.connect(self._apply_clip_audio)
        self.audio_noise_reduction_spin.editingFinished.connect(self._apply_clip_audio)
        self.voice_denoise_model_button.clicked.connect(self._browse_voice_denoise_model)

        help_text = QLabel(
            "Arrastra el marco del monitor para mover, escalar o rotar. "
            "Los ajustes son no destructivos y se conservan en el proyecto. "
            "El ducking se refleja en vivo; normalización y filtros de ruido se "
            "procesan en la exportación."
        )
        help_text.setObjectName("muted")
        help_text.setWordWrap(True)
        audio_layout.addWidget(help_text)
        video_layout.addStretch(1)
        audio_layout.addStretch(1)

        text_heading = QLabel("Edición de texto")
        text_heading.setObjectName("sectionTitle")
        text_layout.addWidget(text_heading)
        text_description = QLabel(
            "Edita el contenido y el estilo del título o subtítulo seleccionado. "
            "Los cambios se guardan en el proyecto y se pueden deshacer."
        )
        text_description.setObjectName("muted")
        text_description.setWordWrap(True)
        text_layout.addWidget(text_description)
        self.inspector_edit_text_button = QPushButton("Editar texto seleccionado")
        self.inspector_edit_text_button.setObjectName("accentButton")
        self.inspector_edit_text_button.clicked.connect(self._edit_selected_text_clip)
        text_layout.addWidget(self.inspector_edit_text_button)
        self.inspector_add_title_button = QPushButton("＋ Crear título")
        self.inspector_add_title_button.clicked.connect(
            lambda: self._add_text_clip("overlay")
        )
        text_layout.addWidget(self.inspector_add_title_button)
        self.inspector_add_subtitle_button = QPushButton("＋ Crear subtítulo")
        self.inspector_add_subtitle_button.clicked.connect(
            lambda: self._add_text_clip("subtitle")
        )
        text_layout.addWidget(self.inspector_add_subtitle_button)
        text_layout.addStretch(1)

        self._transform_spins = (
            self.position_x_spin,
            self.position_y_spin,
            self.scale_x_spin,
            self.scale_y_spin,
            self.rotation_spin,
            self.opacity_spin,
        )
        for spin in self._transform_spins:
            spin.editingFinished.connect(self._apply_clip_transform)
            spin.setEnabled(False)
        self._color_grading_spins = (
            self.color_exposure_spin,
            self.color_contrast_spin,
            self.color_saturation_spin,
            self.color_temperature_spin,
            self.color_tint_spin,
            self.color_highlights_spin,
            self.color_shadows_spin,
        )
        for spin in self._color_grading_spins:
            spin.editingFinished.connect(self._apply_clip_color_grading)
            spin.setEnabled(False)
        self.keyframe_button.setEnabled(False)
        self.remove_keyframe_button.setEnabled(False)
        self.keyframe_interpolation_combo.setEnabled(False)
        self.reset_transform_button.setEnabled(False)
        for control in (
            self.audio_volume_spin,
            self.audio_track_volume_spin,
            self.audio_fade_in_spin,
            self.audio_fade_out_spin,
            self.audio_keyframe_interpolation_combo,
            self.audio_keyframe_button,
            self.remove_audio_keyframe_button,
            self.audio_role_combo,
            self.audio_ducking_check,
            self.audio_ducking_threshold_spin,
            self.audio_ducking_ratio_spin,
            self.audio_ducking_attack_spin,
            self.audio_ducking_release_spin,
            self.audio_ducking_attenuation_spin,
            self.audio_normalize_check,
            self.audio_target_lufs_spin,
            self.audio_noise_reduction_spin,
            self.voice_denoise_model_edit,
            self.voice_denoise_model_button,
            self.audio_separate_voice_button,
        ):
            control.setEnabled(False)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setFixedWidth(336)
        scroll.setWidget(panel)
        return scroll

    @staticmethod
    def _make_transform_spin(
        minimum: float,
        maximum: float,
        value: float,
        step: float,
        suffix: str,
    ) -> QDoubleSpinBox:
        spin = QDoubleSpinBox()
        spin.setRange(minimum, maximum)
        spin.setDecimals(1)
        spin.setSingleStep(step)
        spin.setValue(value)
        spin.setSuffix(suffix)
        spin.setKeyboardTracking(False)
        spin.setAccelerated(True)
        return spin

    def _build_tool_rail(self) -> QWidget:
        rail = QFrame()
        rail.setFixedWidth(76)
        rail.setStyleSheet("QFrame { background:#25282e; border-right:1px solid #343840; }")
        layout = QVBoxLayout(rail)
        layout.setContentsMargins(7, 10, 7, 10)
        layout.setSpacing(5)
        tools = [
            ("▦", "Multimedia", True),
            ("♫", "Audio", True),
            ("T", "Texto", True),
            ("CC", "Subtítulos", True),
            ("✧", "Efectos", True),
            ("⋈", "Transiciones", True),
            ("◈", "Filtros", False),
        ]
        self.tool_buttons: list[QToolButton] = []
        self.tool_buttons_by_name: dict[str, QToolButton] = {}
        for index, (symbol, label, enabled) in enumerate(tools):
            button = QToolButton()
            button.setText(f"{symbol}\n{label}")
            button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
            button.setCheckable(True)
            button.setChecked(index == 0)
            button.setEnabled(enabled)
            button.setToolTip(label if enabled else f"{label}: motor de procesamiento pendiente")
            if enabled:
                button.clicked.connect(lambda _checked=False, name=label: self._select_tool(name))
            layout.addWidget(button)
            self.tool_buttons.append(button)
            self.tool_buttons_by_name[label] = button
        layout.addStretch(1)
        return rail

    def _build_asset_panel(self) -> QWidget:
        panel = QFrame()
        panel.setObjectName("assetPanel")
        panel.setFixedWidth(294)
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(15, 14, 15, 14)
        layout.setSpacing(10)

        self.asset_heading_label = QLabel("Multimedia")
        self.asset_heading_label.setObjectName("sectionTitle")
        layout.addWidget(self.asset_heading_label)
        self.import_button = QPushButton("＋  Importar medios")
        self.import_button.setObjectName("accentButton")
        self.import_button.clicked.connect(self._import_media_dialog)
        layout.addWidget(self.import_button)

        filter_row = QHBoxLayout()
        self.all_media_button = QPushButton("Todo")
        self.all_media_button.clicked.connect(lambda: self._set_media_filter("all"))
        self.video_media_button = QPushButton("Vídeo")
        self.video_media_button.clicked.connect(lambda: self._set_media_filter("video"))
        self.audio_media_button = QPushButton("Audio")
        self.audio_media_button.clicked.connect(lambda: self._set_media_filter("audio"))
        for button in (self.all_media_button, self.video_media_button, self.audio_media_button):
            filter_row.addWidget(button)
        layout.addLayout(filter_row)

        self.media_list = QListWidget()
        self.media_list.setAlternatingRowColors(False)
        self.media_list.itemClicked.connect(self._asset_selected)
        self.media_list.itemDoubleClicked.connect(lambda _item: self._insert_selected_asset())
        layout.addWidget(self.media_list, 1)

        self.insert_button = QPushButton("Añadir a la línea de tiempo")
        self.insert_button.setEnabled(False)
        self.insert_button.clicked.connect(self._insert_selected_asset)
        layout.addWidget(self.insert_button)
        helper = QLabel("Doble clic para añadir el medio al final de su pista.")
        helper.setObjectName("muted")
        helper.setWordWrap(True)
        layout.addWidget(helper)
        return panel

    def _build_tool_workspace(self) -> QStackedWidget:
        """Panel contextual para las herramientas del rail izquierdo."""
        stack = QStackedWidget()
        stack.setFixedWidth(294)
        stack.setObjectName("toolWorkspace")
        self._tool_pages: dict[str, int] = {}
        self._tool_pages["Multimedia"] = stack.addWidget(self._build_asset_panel())
        self._tool_pages["Audio"] = self._tool_pages["Multimedia"]
        self._tool_pages["Texto"] = stack.addWidget(self._build_text_tool_panel())
        self._tool_pages["Subtítulos"] = stack.addWidget(self._build_subtitle_tool_panel())
        self._tool_pages["Transiciones"] = stack.addWidget(self._build_transition_tool_panel())
        self._tool_pages["Efectos"] = stack.addWidget(self._build_effects_tool_panel())
        stack.setCurrentIndex(self._tool_pages["Multimedia"])
        return stack

    @staticmethod
    def _new_tool_panel(title: str, description: str) -> tuple[QFrame, QVBoxLayout]:
        panel = QFrame()
        panel.setObjectName("toolPanel")
        panel.setFixedWidth(294)
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(15, 14, 15, 14)
        layout.setSpacing(11)
        heading = QLabel(title)
        heading.setObjectName("sectionTitle")
        layout.addWidget(heading)
        helper = QLabel(description)
        helper.setObjectName("muted")
        helper.setWordWrap(True)
        layout.addWidget(helper)
        return panel, layout

    def _build_text_tool_panel(self) -> QWidget:
        panel, layout = self._new_tool_panel(
            "Texto",
            "Crea capas de texto editables y ajústalas desde el monitor y el inspector.",
        )
        self.text_tool_add_title_button = QPushButton("＋  Añadir título")
        self.text_tool_add_title_button.setObjectName("accentButton")
        self.text_tool_add_title_button.clicked.connect(
            lambda: self._add_text_clip("overlay")
        )
        layout.addWidget(self.text_tool_add_title_button)
        self.text_tool_add_subtitle_button = QPushButton("＋  Añadir subtítulo")
        self.text_tool_add_subtitle_button.clicked.connect(
            lambda: self._add_text_clip("subtitle")
        )
        layout.addWidget(self.text_tool_add_subtitle_button)
        self.text_tool_edit_button = QPushButton("Editar texto seleccionado")
        self.text_tool_edit_button.setEnabled(False)
        self.text_tool_edit_button.clicked.connect(self._edit_selected_text_clip)
        layout.addWidget(self.text_tool_edit_button)
        divider = QFrame()
        divider.setFrameShape(QFrame.Shape.HLine)
        divider.setStyleSheet("color:#3a404a;")
        layout.addWidget(divider)
        note = QLabel(
            "Los títulos y subtítulos se guardan como clips independientes. "
            "Puedes cambiar tipografía, tamaño, color, contorno y fondo."
        )
        note.setObjectName("muted")
        note.setWordWrap(True)
        layout.addWidget(note)
        layout.addStretch(1)
        return panel

    def _build_subtitle_tool_panel(self) -> QWidget:
        panel, layout = self._new_tool_panel(
            "Subtítulos",
            "Crea subtítulos editables en la línea de tiempo y modifica su apariencia.",
        )
        add_subtitle = QPushButton("＋  Crear subtítulo")
        add_subtitle.setObjectName("accentButton")
        add_subtitle.clicked.connect(lambda: self._add_text_clip("subtitle"))
        layout.addWidget(add_subtitle)
        self.subtitle_tool_edit_button = QPushButton("Editar subtítulo seleccionado")
        self.subtitle_tool_edit_button.setEnabled(False)
        self.subtitle_tool_edit_button.clicked.connect(self._edit_selected_text_clip)
        layout.addWidget(self.subtitle_tool_edit_button)
        info = QLabel(
            "La generación automática por reconocimiento de voz todavía no está "
            "integrada en este panel."
        )
        info.setObjectName("muted")
        info.setWordWrap(True)
        layout.addWidget(info)
        layout.addStretch(1)
        return panel

    def _build_effects_tool_panel(self) -> QWidget:
        panel, layout = self._new_tool_panel(
            "Efectos",
            "Añade efectos visuales al clip seleccionado. Cada efecto se guarda en el "
            "proyecto y se puede modificar o deshacer desde el inspector.",
        )
        library_heading = QLabel("Efectos individuales")
        library_heading.setObjectName("sectionHeading")
        layout.addWidget(library_heading)
        self.effect_library_list = QListWidget()
        self.effect_library_list.setObjectName("effectLibraryList")
        self.effect_library_list.setMaximumHeight(180)
        for kind, label in EFFECT_DISPLAY_NAMES.items():
            item = QListWidgetItem(label)
            item.setData(Qt.ItemDataRole.UserRole, kind)
            self.effect_library_list.addItem(item)
        self.effect_library_list.setCurrentRow(0)
        self.effect_library_list.itemDoubleClicked.connect(
            lambda _item: self._add_selected_clip_effect()
        )
        layout.addWidget(self.effect_library_list, 1)

        self.effect_library_add_button = QPushButton("＋  Añadir al clip")
        self.effect_library_add_button.setObjectName("accentButton")
        self.effect_library_add_button.clicked.connect(
            self._add_selected_clip_effect
        )
        self.effect_library_add_button.setEnabled(False)
        layout.addWidget(self.effect_library_add_button)

        self.effect_library_status = QLabel(
            "Selecciona un clip de vídeo o imagen en la línea de tiempo."
        )
        self.effect_library_status.setObjectName("muted")
        self.effect_library_status.setWordWrap(True)
        layout.addWidget(self.effect_library_status)

        preset_heading = QLabel("Presets visuales")
        preset_heading.setObjectName("sectionHeading")
        layout.addWidget(preset_heading)
        self.effect_preset_list = QListWidget()
        self.effect_preset_list.setObjectName("effectPresetList")
        self.effect_preset_list.setMaximumHeight(165)
        for preset in CLIP_VISUAL_PRESETS:
            item = QListWidgetItem(preset.name)
            item.setData(Qt.ItemDataRole.UserRole, preset.preset_id)
            item.setToolTip(preset.description)
            self.effect_preset_list.addItem(item)
        self.effect_preset_list.setCurrentRow(0)
        layout.addWidget(self.effect_preset_list)

        self.effect_preset_apply_button = QPushButton("Aplicar preset · reemplazar acabado")
        self.effect_preset_apply_button.setObjectName("accentButton")
        self.effect_preset_apply_button.setToolTip(
            "Reemplaza la corrección de color y la pila actual como una sola operación. "
            "Deshacer restaura el acabado anterior."
        )
        self.effect_preset_apply_button.clicked.connect(
            self._apply_selected_clip_visual_preset
        )
        self.effect_preset_apply_button.setEnabled(False)
        layout.addWidget(self.effect_preset_apply_button)

        self.effect_preset_status = QLabel(
            "Selecciona un clip de vídeo o imagen para aplicar un preset."
        )
        self.effect_preset_status.setObjectName("muted")
        self.effect_preset_status.setWordWrap(True)
        layout.addWidget(self.effect_preset_status)

        note = QLabel(
            "La pila y sus parámetros se administran en la pestaña Efectos "
            "del inspector. Los cambios se procesan en la previsualización "
            "para conservar la coincidencia con la exportación."
        )
        note.setObjectName("muted")
        note.setWordWrap(True)
        layout.addWidget(note)
        return panel

    def _build_transition_tool_panel(self) -> QWidget:
        panel, layout = self._new_tool_panel(
            "Transiciones",
            "Aplica una transición entre dos clips visuales contiguos de la misma pista.",
        )
        self.transition_tool_add_button = QPushButton("＋  Disolución cruzada")
        self.transition_tool_add_button.setObjectName("accentButton")
        self.transition_tool_add_button.clicked.connect(
            self._add_transition_after_selected_clip
        )
        layout.addWidget(self.transition_tool_add_button)
        self.transition_tool_edit_button = QPushButton("Cambiar duración")
        self.transition_tool_edit_button.setEnabled(False)
        self.transition_tool_edit_button.clicked.connect(self._edit_selected_transition)
        layout.addWidget(self.transition_tool_edit_button)
        self.transition_tool_remove_button = QPushButton("Quitar transición")
        self.transition_tool_remove_button.setEnabled(False)
        self.transition_tool_remove_button.clicked.connect(self._remove_selected_transition)
        layout.addWidget(self.transition_tool_remove_button)
        info = QLabel(
            "Disponible: disolución cruzada. Las cortinillas, barridos y máscaras "
            "se habilitarán cuando su motor de composición esté implementado."
        )
        info.setObjectName("muted")
        info.setWordWrap(True)
        layout.addWidget(info)
        layout.addStretch(1)
        return panel

    def _build_viewer_panel(self) -> QWidget:
        panel = QWidget()
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(14, 12, 14, 8)
        layout.setSpacing(8)

        viewer_host = QFrame()
        viewer_host.setStyleSheet("QFrame { background:#111317; border:1px solid #343840; border-radius:8px; }")
        viewer_layout = QVBoxLayout(viewer_host)
        viewer_layout.setContentsMargins(16, 16, 16, 16)
        self.preview_stack = QStackedWidget()
        self.preview_stack.setMinimumSize(420, 240)
        self.preview_placeholder = QLabel("Añade un vídeo o selecciona un clip para previsualizarlo")
        self.preview_placeholder.setObjectName("viewer")
        self.preview_placeholder.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview_placeholder.setWordWrap(True)
        self.preview_stack.addWidget(self.preview_placeholder)
        self.monitor_scene = QGraphicsScene(self)
        self.monitor_scene.setBackgroundBrush(QBrush(QColor("#15191c")))
        self.image_item = QGraphicsPixmapItem()
        self.image_item.setZValue(1)
        self.image_item.setVisible(False)
        self.monitor_scene.addItem(self.image_item)
        self.video_item = None
        if QGraphicsVideoItem is not None:
            self.video_item = QGraphicsVideoItem()
            self.video_item.setZValue(0)
            self.video_item.setVisible(False)
            self.monitor_scene.addItem(self.video_item)
            self.video_item.nativeSizeChanged.connect(
                self._on_monitor_native_size_changed
            )

        self.video_widget = FittedGraphicsView(self.monitor_scene)
        self.video_widget.setStyleSheet(
            "QGraphicsView { background:#15191c; border:0; }"
        )
        self.image_preview = self.video_widget
        self.preview_stack.addWidget(self.video_widget)
        self._update_monitor_scene_rect()
        self.player = None
        self.audio_output = None
        if QMediaPlayer is not None and QAudioOutput is not None and self.video_item is not None:
            try:
                self.player = QMediaPlayer(self)
                self.audio_output = QAudioOutput(self)
                self.player.setAudioOutput(self.audio_output)
                self.player.setVideoOutput(self.video_item)
                self.player.positionChanged.connect(self._on_player_position)
                self.player.mediaStatusChanged.connect(self._on_media_status)
                self.player.errorOccurred.connect(self._on_player_error)
            except Exception as exc:
                self.player = None
                self.audio_output = None
                self.preview_placeholder.setText(
                    f"No se pudo inicializar la reproducción multimedia: {exc}"
                )
        elif self.video_item is None:
            self.preview_placeholder.setText(
                "La reproducción requiere instalar PySide6-Addons.\n"
                "Las imágenes y la línea de tiempo siguen disponibles."
            )
        viewer_layout.addWidget(self.preview_stack, 1)
        viewer_layout.addWidget(self.preview_stack, 1)
        self._live_compositor = None
        if LiveTimelineCompositor is not None and self.video_item is not None:
            try:
                self._live_compositor = LiveTimelineCompositor(self.monitor_scene, self)
                self._live_compositor.position_changed.connect(
                    self._on_live_monitor_position
                )
                self._live_compositor.playback_finished.connect(
                    self._on_live_monitor_finished
                )
                self._live_compositor.media_error.connect(
                    lambda message: self.statusBar().showMessage(message, 6000)
                )
            except Exception as exc:
                self._live_compositor = None
                self.preview_placeholder.setText(
                    f"No se pudo inicializar el monitor multipista: {exc}"
                )
        self.transform_overlay = TransformHandlesOverlay(self.preview_stack)
        self.transform_overlay.setGeometry(self.preview_stack.rect())
        self.transform_overlay.transform_preview_changed.connect(
            self._preview_monitor_transform
        )
        self.transform_overlay.transform_committed.connect(
            self._apply_monitor_transform
        )
        self.preview_stack.installEventFilter(self)
        self.preview_stack.currentChanged.connect(
            self._raise_transform_overlay
        )
        self.transform_overlay.raise_()
        layout.addWidget(viewer_host, 1)

        controls = QHBoxLayout()
        self.preview_button = QPushButton("Monitor multipista en vivo")
        self.preview_button.setObjectName("accentButton")
        self.preview_button.clicked.connect(self._start_live_timeline_monitor)
        controls.addWidget(self.preview_button)
        self.play_button = QPushButton("▶")
        self.play_button.setFixedWidth(48)
        self.play_button.clicked.connect(self._toggle_playback)
        controls.addStretch(1)
        controls.addWidget(self.play_button)
        self.time_label = QLabel("00:00:00  /  00:00:00")
        self.time_label.setObjectName("projectName")
        controls.addWidget(self.time_label)
        controls.addStretch(1)
        self.preview_note = QLabel("Monitor de clip")
        self.preview_note.setObjectName("muted")
        controls.addWidget(self.preview_note)
        layout.addLayout(controls)
        return panel

    def _build_timeline_panel(self) -> QWidget:
        panel = QFrame()
        panel.setObjectName("timelinePanel")
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(12, 9, 12, 10)
        layout.setSpacing(7)

        toolbar = QHBoxLayout()
        title = QLabel("Línea de tiempo")
        title.setObjectName("sectionTitle")
        toolbar.addWidget(title)
        toolbar.addSpacing(12)
        self.snap_button = QToolButton()
        self.snap_button.setText("Imán")
        self.snap_button.setCheckable(True)
        self.snap_button.setChecked(True)
        self.snap_button.setToolTip(
            "Ajustar bordes de clips al inicio, final y cabezal de reproducción"
        )
        toolbar.addWidget(self.snap_button)
        self.add_marker_button = QPushButton("＋ Marcador")
        self.add_marker_button.setToolTip("Añadir un marcador en la posición del cabezal")
        self.add_marker_button.clicked.connect(self._add_timeline_marker)
        toolbar.addWidget(self.add_marker_button)
        self.delete_marker_button = QPushButton("Quitar marcador")
        self.delete_marker_button.setEnabled(False)
        self.delete_marker_button.clicked.connect(self._delete_selected_marker)
        toolbar.addWidget(self.delete_marker_button)
        self.add_title_button = QPushButton("+ Título")
        self.add_title_button.clicked.connect(lambda: self._add_text_clip("overlay"))
        toolbar.addWidget(self.add_title_button)
        self.add_subtitle_button = QPushButton("+ Subtítulo")
        self.add_subtitle_button.clicked.connect(lambda: self._add_text_clip("subtitle"))
        toolbar.addWidget(self.add_subtitle_button)
        self.edit_text_button = QPushButton("Editar texto")
        self.edit_text_button.setEnabled(False)
        self.edit_text_button.clicked.connect(self._edit_selected_text_clip)
        toolbar.addWidget(self.edit_text_button)
        self.add_transition_button = QPushButton("＋ Disolución")
        self.add_transition_button.setToolTip("Crear una transición entre el clip seleccionado y el siguiente")
        self.add_transition_button.clicked.connect(self._add_transition_after_selected_clip)
        toolbar.addWidget(self.add_transition_button)
        self.edit_transition_button = QPushButton("Duración")
        self.edit_transition_button.setEnabled(False)
        self.edit_transition_button.clicked.connect(self._edit_selected_transition)
        toolbar.addWidget(self.edit_transition_button)
        self.remove_transition_button = QPushButton("Quitar transición")
        self.remove_transition_button.setEnabled(False)
        self.remove_transition_button.clicked.connect(self._remove_selected_transition)
        toolbar.addWidget(self.remove_transition_button)
        self.split_button = QPushButton("✂  Dividir")
        self.split_button.clicked.connect(self._split_selected_clip)
        toolbar.addWidget(self.split_button)
        self.remove_button = QPushButton("Eliminar")
        self.remove_button.clicked.connect(self._remove_selected_clip)
        toolbar.addWidget(self.remove_button)
        self.add_video_track_button = QPushButton("+ Vídeo")
        self.add_video_track_button.clicked.connect(lambda: self._add_track("video"))
        toolbar.addWidget(self.add_video_track_button)
        self.add_audio_track_button = QPushButton("+ Audio")
        self.add_audio_track_button.clicked.connect(lambda: self._add_track("audio"))
        toolbar.addWidget(self.add_audio_track_button)
        toolbar.addStretch(1)
        toolbar.addWidget(QLabel("Zoom"))
        self.zoom_slider = QSlider(Qt.Orientation.Horizontal)
        self.zoom_slider.setRange(10, 120)
        self.zoom_slider.setValue(30)
        self.zoom_slider.setFixedWidth(125)
        self.zoom_slider.valueChanged.connect(self._zoom_changed)
        toolbar.addWidget(self.zoom_slider)
        layout.addLayout(toolbar)

        self.timeline = TimelineCanvas()
        self.timeline.set_snap_enabled(self.snap_button.isChecked())
        self.snap_button.toggled.connect(self.timeline.set_snap_enabled)
        self.timeline.clip_selection_changed.connect(self._select_clips)
        self.timeline.clip_selected.connect(self._select_clip)
        self.timeline.playhead_changed.connect(self._seek_timeline)
        self.timeline.clip_move_requested.connect(self._move_clip)
        self.timeline.clips_move_requested.connect(self._move_clips)
        self.timeline.clips_move_between_tracks_requested.connect(
            self._move_clips_between_tracks
        )
        self.timeline.clip_trim_requested.connect(self._trim_clip)
        self.timeline.clip_keyframe_move_requested.connect(
            self._move_clip_keyframe
        )
        self.timeline.clip_speed_keyframe_move_requested.connect(
            self._move_clip_speed_keyframe
        )
        self.timeline.clip_slip_requested.connect(self._slip_clip)
        self.timeline.clip_roll_requested.connect(self._roll_edit)
        self.timeline.marker_selected.connect(self._select_timeline_marker)
        self.timeline.marker_rename_requested.connect(self._rename_timeline_marker)
        self.timeline.marker_delete_requested.connect(self._delete_timeline_marker)
        self.timeline.transition_selected.connect(self._select_timeline_transition)
        self.timeline_scroll = QScrollArea()
        self.timeline_scroll.setWidgetResizable(False)
        self.timeline_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.timeline_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.timeline_scroll.setWidget(self.timeline)
        layout.addWidget(self.timeline_scroll, 1)
        return panel

    def _create_menus(self) -> None:
        file_menu = self.menuBar().addMenu("Archivo")
        for label, callback in (
            ("Nuevo proyecto", self._new_project),
            ("Abrir proyecto…", self._open_project),
            ("Guardar proyecto", self._save_project),
            ("Importar medios…", self._import_media_dialog),
        ):
            action = QAction(label, self)
            action.triggered.connect(callback)
            file_menu.addAction(action)

        edit_menu = self.menuBar().addMenu("Editar")
        edit_specs = (
            ("Copiar clips", "copy", self._copy_selected_clips, "Ctrl+C"),
            ("Pegar clips", "paste", self._paste_selected_clips, "Ctrl+V"),
            ("Pegar con inserción", "paste_insert", self._paste_clips_with_insert, "Ctrl+Shift+V"),
            ("Pegar sobrescribiendo", "paste_overwrite", self._paste_clips_overwrite, "Ctrl+Alt+V"),
            ("Insertar medio · ripple", "insert", self._insert_selected_asset, "Ctrl+Shift+I"),
            ("Sobrescribir medio", "overwrite", self._overwrite_selected_asset, "Ctrl+Shift+O"),
            ("Duplicar selección", "duplicate", self._duplicate_selected_clips, "Ctrl+D"),
            ("Agrupar clips", "group", self._group_selected_clips, "Ctrl+G"),
            ("Desagrupar clips", "ungroup", self._ungroup_selected_clips, "Ctrl+Shift+G"),
            ("Ripple Delete · cerrar hueco", "ripple_delete", self._ripple_delete_selected_clips, "Shift+Delete"),
            ("Ripple Delete global", "ripple_delete_global", self._ripple_delete_all_tracks_selected_clips, "Ctrl+Shift+Delete"),
            ("Eliminar selección", "delete", self._delete_selected_clips, "Delete"),
        )
        self.edit_actions: dict[str, QAction] = {}
        for label, key, callback, shortcut in edit_specs:
            action = QAction(label, self)
            action.setShortcut(QKeySequence(shortcut))
            action.triggered.connect(callback)
            edit_menu.addAction(action)
            self.edit_actions[key] = action

    def _create_shortcuts(self) -> None:
        actions = (
            ("Ctrl+N", self._new_project),
            ("Ctrl+I", self._import_media_dialog),
            ("Ctrl+O", self._open_project),
            ("Ctrl+S", self._save_project),
            ("Ctrl+Z", self._undo),
            ("Ctrl+Shift+Z", self._redo),
            ("S", self._split_selected_clip),
            ("Space", self._toggle_playback),
        )
        for sequence, callback in actions:
            action = QAction(self)
            action.setShortcut(QKeySequence(sequence))
            action.triggered.connect(callback)
            self.addAction(action)

    def _select_tool(self, name: str) -> None:
        button = self.tool_buttons_by_name.get(name)
        if button is None or not button.isEnabled():
            return
        for label, tool_button in self.tool_buttons_by_name.items():
            tool_button.setChecked(label == name)
        if name in {"Multimedia", "Audio"}:
            self.tool_workspace.setCurrentIndex(self._tool_pages["Multimedia"])
            self.asset_heading_label.setText(name)
            self._set_media_filter("audio" if name == "Audio" else "all")
        elif name in self._tool_pages:
            self.tool_workspace.setCurrentIndex(self._tool_pages[name])
        if name == "Efectos" and hasattr(self, "inspector_tabs"):
            self.inspector_tabs.setCurrentIndex(3)

    def _set_media_filter(self, selected_filter: str) -> None:
        self._active_filter = selected_filter
        self._refresh_asset_list()

    def _import_media_dialog(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(
            self, "Importar medios", str(Path.home()),
            "Medios compatibles (*.mp4 *.mov *.mkv *.webm *.avi *.m4v *.mpeg *.mpg "
            "*.png *.jpg *.jpeg *.webp *.bmp *.mp3 *.wav *.m4a *.aac *.ogg *.flac *.opus);;"
            "Todos los archivos (*)",
        )
        added = 0
        failures: list[str] = []
        for raw_path in paths:
            try:
                added += int(self._register_asset(Path(raw_path)))
            except (OSError, RuntimeError, ValueError) as exc:
                failures.append(f"{Path(raw_path).name}: {exc}")
        self._refresh_asset_list()
        self._refresh_timeline()
        if failures:
            QMessageBox.warning(self, "Algunos medios no se importaron", "\n".join(failures[:8]))
        self.statusBar().showMessage(f"{added} medio(s) importado(s)", 5000)

    def _register_asset(self, path: Path) -> bool:
        source = path.expanduser().resolve(strict=True)
        if not source.is_file():
            raise FileNotFoundError(f"No existe el archivo: {source}")
        if any(Path(asset.path).resolve(strict=False) == source for asset in self._editor.document.assets):
            return False
        extension = source.suffix.lower()
        if extension in IMAGE_EXTS:
            media_type = "image"
            duration = 5.0
            width = height = 0
        elif extension in VIDEO_EXTS:
            media_type = "video"
            duration, _streams = probe_media(source, "video")
            width = height = 0
        elif extension in AUDIO_EXTS:
            media_type = "audio"
            duration, _streams = probe_media(source, "audio")
            width = height = 0
        else:
            raise ValueError("Formato de medio no compatible.")
        asset = TimelineAsset(
            asset_id=str(uuid4()), path=str(source), media_type=media_type,
            duration_seconds=float(duration), width=width, height=height,
        )
        self._editor.add_asset(asset)
        return True

    def _refresh_asset_list(self) -> None:
        selected_id = self._selected_asset_id
        self.media_list.blockSignals(True)
        self.media_list.clear()
        for asset in self._editor.document.assets:
            if self._active_filter == "audio" and asset.media_type != "audio":
                continue
            if self._active_filter == "video" and asset.media_type not in ("video", "image"):
                continue
            icon = {"video": "▣", "image": "▧", "audio": "♫", "text": "T"}.get(asset.media_type, "•")
            duration = asset.duration_seconds or 0.0
            display_name = (
                " ".join(asset.text_content.split())[:34] or "Texto"
                if asset.media_type == "text" else Path(asset.path).name
            )
            item = QListWidgetItem(f"{icon}  {display_name}\n      {duration:.1f} s")
            item.setData(Qt.ItemDataRole.UserRole, asset.asset_id)
            item.setToolTip(asset.text_content if asset.media_type == "text" else asset.path)
            self.media_list.addItem(item)
            if asset.asset_id == selected_id:
                self.media_list.setCurrentItem(item)
        self.media_list.blockSignals(False)
        self.insert_button.setEnabled(bool(self._selected_asset_id))

    def _asset_selected(self, item: QListWidgetItem) -> None:
        asset_id = str(item.data(Qt.ItemDataRole.UserRole) or "")
        self._selected_asset_id = asset_id
        asset = next((item for item in self._editor.document.assets if item.asset_id == asset_id), None)
        self.insert_button.setEnabled(asset is not None)
        if asset is not None:
            self._show_asset_preview(asset)
            self._refresh_transform_inspector()

    def _update_monitor_scene_rect(self) -> None:
        document = self._editor.document
        scene_rect = QRectF(0.0, 0.0, document.width, document.height)
        self.monitor_scene.setSceneRect(scene_rect)
        if isinstance(self.video_widget, FittedGraphicsView):
            self.video_widget.fit_scene()

    def _set_monitor_source(
        self,
        media_type: str,
        width: float,
        height: float,
        *,
        asset_id: str = "",
        pixmap: QPixmap | None = None,
    ) -> None:
        self._monitor_source_type = str(media_type or "").lower()
        self._monitor_asset_id = str(asset_id or "")
        self._monitor_source_width = max(1.0, float(width or self._editor.document.width))
        self._monitor_source_height = max(1.0, float(height or self._editor.document.height))
        if self._monitor_source_type == "image":
            if pixmap is None or pixmap.isNull():
                self.image_item.setVisible(False)
                return
            self._monitor_source_width = float(pixmap.width())
            self._monitor_source_height = float(pixmap.height())
            self.image_item.setPixmap(pixmap)
            self.image_item.setOffset(QPointF(
                -self._monitor_source_width / 2.0,
                -self._monitor_source_height / 2.0,
            ))
            self.image_item.setTransformOriginPoint(QPointF(0.0, 0.0))
            self.image_item.setVisible(True)
            if self.video_item is not None:
                self.video_item.setVisible(False)
        elif self._monitor_source_type == "video" and self.video_item is not None:
            self.video_item.setSize(QSizeF(
                self._monitor_source_width, self._monitor_source_height,
            ))
            self.video_item.setOffset(QPointF(
                -self._monitor_source_width / 2.0,
                -self._monitor_source_height / 2.0,
            ))
            self.video_item.setTransformOriginPoint(QPointF(0.0, 0.0))
            self.video_item.setVisible(True)
            self.image_item.setVisible(False)
        else:
            self.image_item.setVisible(False)
            if self.video_item is not None:
                self.video_item.setVisible(False)

        self._update_monitor_scene_rect()
        self._reset_monitor_visual_transform()
        if self._monitor_source_type == "image":
            self.preview_stack.setCurrentWidget(self.image_preview)
        elif self._monitor_source_type == "video" and self.video_widget is not None:
            self.preview_stack.setCurrentWidget(self.video_widget)

    def _on_monitor_native_size_changed(self, size: QSizeF) -> None:
        if (
            self._preview_mode
            or self._monitor_source_type != "video"
            or size.width() <= 0
            or size.height() <= 0
        ):
            return
        self._monitor_source_width = float(size.width())
        self._monitor_source_height = float(size.height())
        if self.video_item is not None:
            self.video_item.setSize(size)
            self.video_item.setOffset(QPointF(
                -self._monitor_source_width / 2.0,
                -self._monitor_source_height / 2.0,
            ))
        self._refresh_transform_inspector()

    def _active_monitor_item(self):
        if self._monitor_source_type == "image":
            return self.image_item
        if self._monitor_source_type == "video":
            return self.video_item
        return None

    def _apply_monitor_visual_values(
        self,
        *,
        position_x: float = 0.0,
        position_y: float = 0.0,
        scale_x: float = 1.0,
        scale_y: float = 1.0,
        rotation_degrees: float = 0.0,
        opacity: float = 1.0,
    ) -> None:
        item = self._active_monitor_item()
        if item is None:
            return
        document = self._editor.document
        media_width = max(1.0, self._monitor_source_width)
        media_height = max(1.0, self._monitor_source_height)
        fit_scale = min(
            document.width / media_width,
            document.height / media_height,
        )
        transform = QTransform()
        transform.scale(
            fit_scale * max(0.01, float(scale_x)),
            fit_scale * max(0.01, float(scale_y)),
        )
        item.setTransformOriginPoint(QPointF(0.0, 0.0))
        item.setTransform(transform)
        item.setRotation(float(rotation_degrees))
        item.setPos(QPointF(
            document.width / 2.0 + float(position_x),
            document.height / 2.0 + float(position_y),
        ))
        item.setOpacity(max(0.0, min(1.0, float(opacity))))

    def _reset_monitor_visual_transform(self) -> None:
        self._apply_monitor_visual_values()

    def _preview_monitor_transform(
        self,
        clip_id: str,
        position_x: float,
        position_y: float,
        scale_x: float,
        scale_y: float,
        rotation_degrees: float,
    ) -> None:
        if (
            self._preview_mode
            or not isinstance(self.video_widget, FittedGraphicsView)
            or self.preview_stack.currentWidget() is not self.video_widget
        ):
            return
        clip = self._find_clip(clip_id)[1]
        if clip is None:
            return
        current = clip.transform_at(self._clip_local_time(clip))
        if self._live_compositor_mode and self._live_compositor is not None:
            self._live_compositor.preview_transform(
                clip_id,
                position_x, position_y, scale_x, scale_y,
                rotation_degrees, current.opacity,
            )
            return
        if clip_id != self._monitor_asset_clip_id():
            return
        self._apply_monitor_visual_values(
            position_x=position_x,
            position_y=position_y,
            scale_x=scale_x,
            scale_y=scale_y,
            rotation_degrees=rotation_degrees,
            opacity=current.opacity,
        )

    def _monitor_asset_clip_id(self) -> str:
        if self._playing_clip_id and not self._preview_mode:
            return self._playing_clip_id
        return self._selected_clip_id

    def _show_asset_preview(self, asset: TimelineAsset) -> None:
        if self._live_compositor_mode:
            self._stop_live_timeline_monitor()
        self._preview_mode = False
        if hasattr(self, "preview_button"):
            self.preview_button.setText("Monitor multipista en vivo")
        if asset.media_type == "text":
            if self.player is not None:
                self.player.stop()
            self._active_media_path = ""
            self.preview_placeholder.setText(asset.text_content or "Clip de texto")
            self.preview_stack.setCurrentWidget(self.preview_placeholder)
        elif asset.media_type == "image":
            if self.player is not None:
                self.player.stop()
            self._active_media_path = ""
            pixmap = QPixmap(asset.path)
            if pixmap.isNull():
                self.preview_placeholder.setText("No se pudo cargar la imagen.")
                self.preview_stack.setCurrentWidget(self.preview_placeholder)
            else:
                self._set_monitor_source(
                    "image", pixmap.width(), pixmap.height(),
                    asset_id=asset.asset_id, pixmap=pixmap,
                )
                self.preview_stack.setCurrentWidget(self.image_preview)
        elif asset.media_type == "video" and self.player is not None:
            if self._active_media_path != asset.path:
                self.player.stop()
                self.player.setSource(QUrl.fromLocalFile(asset.path))
                self._active_media_path = asset.path
            self._set_monitor_source(
                "video",
                asset.width or self._editor.document.width,
                asset.height or self._editor.document.height,
                asset_id=asset.asset_id,
            )
            self.player.setPosition(0)
            self.preview_stack.setCurrentWidget(self.video_widget)
        else:
            self.preview_placeholder.setText(Path(asset.path).name)
            self.preview_stack.setCurrentWidget(self.preview_placeholder)
        self.preview_note.setText(
            "Texto editable" if asset.media_type == "text" else Path(asset.path).name
        )

    def _selected_asset_clip(self) -> TimelineClip | None:
        asset = next(
            (item for item in self._editor.document.assets if item.asset_id == self._selected_asset_id),
            None,
        )
        if asset is None:
            self.statusBar().showMessage("Selecciona primero un medio de la biblioteca.", 3000)
            return None
        kind = (
            "audio" if asset.media_type == "audio"
            else "subtitle" if asset.media_type == "text"
            else "video"
        )
        tracks = sorted(
            (track for track in self._editor.document.tracks if track.kind == kind),
            key=lambda item: item.order,
        )
        track = tracks[0] if tracks else self._add_track(kind)
        duration = float(asset.duration_seconds or 5.0)
        return TimelineClip(
            clip_id="incoming-library-asset",
            asset_id=asset.asset_id,
            track_id=track.track_id,
            timeline_start=0.0,
            source_start=0.0,
            source_end=duration,
            label=(
                f"Texto: {' '.join(asset.text_content.split())[:24]}"
                if asset.media_type == "text" else Path(asset.path).name
            ),
        )

    def _insert_selected_asset(self) -> None:
        clip = self._selected_asset_clip()
        if clip is None:
            return
        asset = next(
            item for item in self._editor.document.assets
            if item.asset_id == clip.asset_id
        )
        start = max(0.0, self._playhead_seconds)
        try:
            inserted = self._editor.insert_clips_ripple((clip,), start)
        except (ValueError, TimelineEditError) as exc:
            QMessageBox.warning(self, "No se pudo insertar el medio", str(exc))
            return
        self._selected_clip_ids = {item.clip_id for item in inserted}
        self._selected_clip_id = inserted[0].clip_id
        self._invalidate_timeline_preview()
        self._playhead_seconds = start
        self._show_asset_preview(asset)
        self._refresh_timeline()
        self.statusBar().showMessage(
            f"Insertado en {self._format_time(start)}; las pistas posteriores se desplazaron.",
            4000,
        )

    def _overwrite_selected_asset(self) -> None:
        clip = self._selected_asset_clip()
        if clip is None:
            return
        start = max(0.0, self._playhead_seconds)
        try:
            inserted = self._editor.overwrite_clips((clip,), start)
        except (ValueError, TimelineEditError) as exc:
            self.statusBar().showMessage(str(exc), 5000)
            return
        self._selected_clip_ids = {item.clip_id for item in inserted}
        self._selected_clip_id = inserted[0].clip_id
        self._invalidate_timeline_preview()
        self._playhead_seconds = start
        self._refresh_timeline()
        self.statusBar().showMessage(
            f"Medio sobrescrito en {self._format_time(start)} sin desplazar el resto.",
            4000,
        )

    def _ripple_delete_all_tracks_selected_clips(self) -> None:
        clip_ids = self._selected_clip_ids_for_edit()
        if not clip_ids:
            self.statusBar().showMessage("Selecciona clips para Ripple Delete global.", 3500)
            return
        try:
            removed = self._editor.ripple_delete_all_tracks(clip_ids)
        except (ValueError, TimelineEditError) as exc:
            self.statusBar().showMessage(str(exc), 5000)
            return
        self._selected_clip_ids.clear()
        self._selected_clip_id = ""
        self._playhead_seconds = min(
            self._playhead_seconds, self._editor.document.duration,
        )
        self._invalidate_timeline_preview()
        self._refresh_timeline()
        self.statusBar().showMessage(
            f"Ripple Delete global aplicado; {len(removed)} clip(s) retirados por completo.",
            4500,
        )

    def _add_track(self, kind: str) -> TimelineTrack:
        count = sum(track.kind == kind for track in self._editor.document.tracks) + 1
        label = {
            "video": "Vídeo", "audio": "Audio",
            "overlay": "Superposición", "subtitle": "Subtítulos",
        }.get(kind, "Pista")
        track_order = None
        if kind in {"overlay", "subtitle"}:
            track_order = min(
                (item.order for item in self._editor.document.tracks),
                default=0,
            ) - 1
        track = self._editor.add_track(
            f"{label} {count}", kind, order=track_order,
        )
        self._refresh_timeline()
        return track

    def _request_text_values(
        self,
        dialog_title: str,
        *,
        text_content: str = "",
        font_family: str = "DejaVu Sans",
        font_size: int = 64,
        font_color: str = "#FFFFFF",
        outline_color: str = "#000000",
        outline_width: float = 3.0,
        background_color: str = "",
        alignment: str = "center",
    ) -> dict | None:
        dialog = QDialog(self)
        dialog.setWindowTitle(dialog_title)
        dialog.setMinimumWidth(380)
        layout = QVBoxLayout(dialog)
        form = QFormLayout()
        text_edit = QPlainTextEdit()
        text_edit.setPlainText(text_content)
        text_edit.setMinimumHeight(88)
        form.addRow("Contenido", text_edit)

        font_combo = QFontComboBox()
        font_combo.setCurrentFont(QFont(font_family))
        form.addRow("Tipografía", font_combo)

        size_spin = QSpinBox()
        size_spin.setRange(8, 256)
        size_spin.setValue(int(font_size))
        form.addRow("Tamaño", size_spin)

        color_edit = QLineEdit(font_color)
        color_edit.setPlaceholderText("#RRGGBB")
        form.addRow("Color", color_edit)

        outline_edit = QLineEdit(outline_color)
        outline_edit.setPlaceholderText("#RRGGBB")
        form.addRow("Color del contorno", outline_edit)

        outline_spin = QSpinBox()
        outline_spin.setRange(0, 20)
        outline_spin.setValue(max(0, min(20, round(float(outline_width)))))
        form.addRow("Grosor del contorno", outline_spin)

        background_edit = QLineEdit(background_color)
        background_edit.setPlaceholderText("Vacío = transparente; usa #RRGGBB")
        form.addRow("Fondo", background_edit)

        alignment_combo = QComboBox()
        alignment_combo.addItem("Izquierda", "left")
        alignment_combo.addItem("Centrada", "center")
        alignment_combo.addItem("Derecha", "right")
        alignment_index = alignment_combo.findData(alignment)
        alignment_combo.setCurrentIndex(max(0, alignment_index))
        form.addRow("Alineación", alignment_combo)

        layout.addLayout(form)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return None
        return {
            "text_content": text_edit.toPlainText(),
            "font_family": font_combo.currentFont().family(),
            "font_size": size_spin.value(),
            "font_color": color_edit.text().strip(),
            "outline_color": outline_edit.text().strip(),
            "outline_width": float(outline_spin.value()),
            "background_color": background_edit.text().strip(),
            "alignment": str(alignment_combo.currentData()),
        }

    def _add_text_clip(self, track_kind: str) -> None:
        is_subtitle = track_kind == "subtitle"
        label = "subtítulo" if is_subtitle else "título"
        values = self._request_text_values(
            f"Nuevo {label}",
            font_size=44 if is_subtitle else 68,
            background_color="#000000" if is_subtitle else "",
        )
        if values is None or not values["text_content"].strip():
            return
        duration, accepted = QInputDialog.getDouble(
            self, f"Duración del {label}", "Duración en segundos:",
            4.0, 0.1, 600.0, 1,
        )
        if not accepted:
            return
        asset = TimelineAsset(
            asset_id=str(uuid4()),
            path="",
            media_type="text",
            duration_seconds=duration,
            **values,
        )
        try:
            self._editor.add_asset(asset)
            tracks = sorted(
                (track for track in self._editor.document.tracks if track.kind == track_kind),
                key=lambda item: item.order,
            )
            track = tracks[0] if tracks else self._add_track(track_kind)
            clip = self._editor.insert_clip(
                track.track_id, asset.asset_id, self._playhead_seconds,
                0.0, duration,
                label=f"{'Subtítulo' if is_subtitle else 'Título'}: {' '.join(values['text_content'].split())[:28]}",
                position_y=(self._editor.document.height * 0.34 if is_subtitle else -self._editor.document.height * 0.16),
            )
        except (TypeError, ValueError, TimelineEditError) as exc:
            self.statusBar().showMessage(f"No se pudo añadir el texto: {exc}", 5000)
            return
        self._invalidate_timeline_preview()
        self._selected_clip_id = clip.clip_id
        self._selected_asset_id = asset.asset_id
        self._playhead_seconds = clip.timeline_start
        if self._live_compositor is not None:
            self._start_live_timeline_monitor()
        else:
            self._show_asset_preview(asset)
        self._refresh_timeline()
        self.statusBar().showMessage(
            f"{'Subtítulo' if is_subtitle else 'Título'} añadido a la línea de tiempo.",
            3500,
        )

    def _edit_selected_text_clip(self) -> None:
        clip = self._selected_clip()
        if clip is None:
            return
        asset = next(
            (item for item in self._editor.document.assets if item.asset_id == clip.asset_id),
            None,
        )
        if asset is None or asset.media_type != "text":
            return
        values = self._request_text_values(
            "Editar texto",
            text_content=asset.text_content,
            font_family=asset.font_family,
            font_size=asset.font_size,
            font_color=asset.font_color,
            outline_color=asset.outline_color,
            outline_width=asset.outline_width,
            background_color=asset.background_color,
            alignment=asset.alignment,
        )
        if values is None or not values["text_content"].strip():
            return
        try:
            updated_asset = self._editor.update_text_asset(asset.asset_id, **values)
        except (TypeError, ValueError, TimelineEditError) as exc:
            self.statusBar().showMessage(f"No se pudo actualizar el texto: {exc}", 5000)
            return
        self._invalidate_timeline_preview()
        if not self._live_compositor_mode:
            self._show_asset_preview(updated_asset)
        self._refresh_timeline()
        self.statusBar().showMessage("Texto actualizado.", 3000)

    def _find_clip(self, clip_id: str) -> tuple[TimelineTrack, TimelineClip] | tuple[None, None]:
        for track in self._editor.document.tracks:
            for clip in track.clips:
                if clip.clip_id == clip_id:
                    return track, clip
        return None, None

    def _select_clips(self, clip_ids: list[str]) -> None:
        known = {
            clip.clip_id
            for track in self._editor.document.tracks
            for clip in track.clips
        }
        self._selected_clip_ids = set(clip_ids) & known
        if self._selected_clip_id not in self._selected_clip_ids:
            self._selected_clip_id = next(iter(self._selected_clip_ids), "")
        self._refresh_timeline()

    def _select_clip(self, clip_id: str) -> None:
        track, clip = self._find_clip(clip_id)
        if clip is None:
            return
        self._selected_clip_ids = {clip_id}
        if clip.group_id:
            self._selected_clip_ids.update(
                item.clip_id
                for candidate_track in self._editor.document.tracks
                for item in candidate_track.clips
                if item.group_id == clip.group_id
            )
        self._image_playback_timer.stop()
        if self.player is not None:
            self.player.pause()
        self._playing_clip_id = ""
        self.play_button.setText("▶")
        self._selected_clip_id = clip_id
        self._selected_transition_id = ""
        self._playhead_seconds = clip.timeline_start
        asset = next((item for item in self._editor.document.assets if item.asset_id == clip.asset_id), None)
        if asset is not None:
            self._selected_asset_id = asset.asset_id
            if hasattr(self, "inspector_tabs"):
                inspector_index = (
                    2 if asset.media_type == "text"
                    else 1 if track is not None and (
                        track.kind == "audio" or asset.media_type == "audio"
                    )
                    else 3 if (
                        self.inspector_tabs.currentIndex() == 3
                        and asset.media_type in ("video", "image")
                    )
                    else 0
                )
                self.inspector_tabs.setCurrentIndex(inspector_index)
            if asset.media_type == "text":
                self._start_live_timeline_monitor()
                if self._live_compositor is not None:
                    self._live_compositor.seek(self._playhead_seconds)
            else:
                self._show_asset_preview(asset)
                if self.player is not None and asset.media_type == "video":
                    self.player.setPosition(int(clip.source_start * 1000))
            self.preview_note.setText(
                "Texto editable" if asset.media_type == "text" else Path(asset.path).name
            )
        self._refresh_timeline()

    def _refresh_transform_inspector(self) -> None:
        if not hasattr(self, "transform_clip_label"):
            return

        active_clip_id = self._selected_clip_id
        if self._playing_clip_id and not self._preview_mode and self._monitor_asset_id:
            playing_track, playing_clip = self._find_clip(self._playing_clip_id)
            if (
                playing_track is not None
                and playing_clip is not None
                and playing_clip.asset_id == self._monitor_asset_id
            ):
                active_clip_id = self._playing_clip_id
        track, clip = self._find_clip(active_clip_id)
        asset = None
        if clip is not None:
            asset = next(
                (item for item in self._editor.document.assets if item.asset_id == clip.asset_id),
                None,
            )
        has_visual_clip = (
            clip is not None
            and track is not None
            and track.kind in ("video", "overlay", "subtitle")
            and asset is not None
            and asset.media_type in ("video", "image", "text")
        )
        can_transform = has_visual_clip and not track.locked
        source_is_visible = (
            has_visual_clip
            and not self._preview_mode
            and (
                (
                    self._live_compositor_mode
                    and self._live_compositor is not None
                    and self._live_compositor.is_clip_active(clip.clip_id)
                )
                or self._monitor_asset_id == asset.asset_id
            )
        )
        graphics_monitor_visible = (
            isinstance(self.video_widget, FittedGraphicsView)
            and self.preview_stack.currentWidget() is self.video_widget
        )

        self.transform_clip_label.setText(
            (
                " ".join(asset.text_content.split())[:32] or "Texto"
                if asset.media_type == "text" else Path(asset.path).name
            ) if has_visual_clip
            else "Selecciona un clip visual o de texto"
        )
        self._refresh_audio_inspector(track, clip, asset)
        self._refresh_effects_inspector(track, clip, asset)
        transition_clip_ids = {
            clip_id
            for transition in self._editor.document.transitions
            for clip_id in (transition.from_clip_id, transition.to_clip_id)
        }
        speed_editable = bool(
            clip is not None
            and track is not None
            and asset is not None
            and asset.media_type in ("video", "audio")
            and not track.locked
            and clip.clip_id not in transition_clip_ids
        )
        speed_frame = None
        if speed_editable:
            local_speed_time = self._clip_local_time(clip)
            source_offset = clip.source_offset_at_timeline_time(local_speed_time)
            current_speed = clip.playback_rate_at_source_offset(source_offset)
            speed_tolerance = (
                0.5 / self._editor.document.frame_rate
            ) * current_speed
            speed_frame = next(
                (
                    frame for frame in clip.speed_keyframes
                    if abs(frame.time_seconds - source_offset) <= speed_tolerance + 1e-6
                ),
                None,
            )
            self.speed_rate_spin.blockSignals(True)
            self.speed_rate_spin.setValue(
                speed_frame.playback_rate if speed_frame else current_speed
            )
            self.speed_rate_spin.blockSignals(False)
            self.speed_interpolation_combo.blockSignals(True)
            interpolation_index = self.speed_interpolation_combo.findData(
                speed_frame.interpolation if speed_frame else "linear"
            )
            self.speed_interpolation_combo.setCurrentIndex(max(0, interpolation_index))
            self.speed_interpolation_combo.blockSignals(False)
            self.apply_global_speed_button.setEnabled(True)
            self.add_speed_keyframe_button.setEnabled(True)
            self.add_speed_keyframe_button.setText(
                "◇ Actualizar punto" if speed_frame else "◇ Añadir punto"
            )
            self.remove_speed_keyframe_button.setEnabled(speed_frame is not None)
            self.speed_interpolation_combo.setEnabled(speed_frame is not None)
            self.speed_rate_spin.setEnabled(True)
            self.speed_keyframe_count_label.setText(
                f"{len(clip.speed_keyframes)} puntos · {current_speed:.2f}x"
            )
        else:
            self.speed_rate_spin.setEnabled(False)
            self.speed_interpolation_combo.setEnabled(False)
            self.apply_global_speed_button.setEnabled(False)
            self.add_speed_keyframe_button.setEnabled(False)
            self.remove_speed_keyframe_button.setEnabled(False)
            self.speed_keyframe_count_label.setText("Selecciona vídeo o audio")
        if clip is not None:
            local_time = self._clip_local_time(clip)
            self.keyframe_count_label.setText(
                f"{len(clip.keyframes)} fotograma(s) clave · "
                f"{self._format_time(local_time)}"
            )
        else:
            self.keyframe_count_label.setText("Sin animación")
        for spin in self._transform_spins:
            spin.setEnabled(can_transform)
        self.reset_transform_button.setEnabled(can_transform)
        can_color_grade = bool(
            has_visual_clip
            and asset.media_type in ("video", "image")
            and not track.locked
        )
        color_values = (
            clip.exposure_ev if clip else 0.0,
            clip.contrast if clip else 1.0,
            clip.saturation if clip else 1.0,
            clip.temperature if clip else 0.0,
            clip.tint if clip else 0.0,
            clip.highlights if clip else 0.0,
            clip.shadows if clip else 0.0,
        )
        for spin, value in zip(self._color_grading_spins, color_values):
            spin.blockSignals(True)
            spin.setValue(value)
            spin.blockSignals(False)
            spin.setEnabled(can_color_grade)
        self.reset_color_button.setEnabled(can_color_grade)
        has_color_grading = any(
            item.has_color_grading
            for candidate in self._editor.document.tracks
            if not candidate.hidden
            for item in candidate.clips
            if item.enabled
        )
        self.color_before_check.blockSignals(True)
        if not has_color_grading:
            self._color_before_preview = False
        self.color_before_check.setChecked(self._color_before_preview)
        self.color_before_check.setEnabled(bool(
            has_visual_clip
            and asset.media_type in ("video", "image")
            and has_color_grading
        ))
        self.color_before_check.blockSignals(False)
        self.keyframe_button.setEnabled(can_transform)
        self.remove_keyframe_button.setEnabled(can_transform)

        if not has_visual_clip:
            self.transform_overlay.set_state(
                "", None,
                self._editor.document.width,
                self._editor.document.height,
                enabled=False,
            )
            self.keyframe_interpolation_combo.setEnabled(False)
            if clip is None:
                self.keyframe_count_label.setText("Sin animación")
            if not self._preview_mode and self._monitor_source_type:
                self._reset_monitor_visual_transform()
            return

        local_time = self._clip_local_time(clip)
        transform = clip.transform_at(local_time)
        if source_is_visible and not self.transform_overlay.is_dragging:
            if self._live_compositor_mode and self._live_compositor is not None:
                self._live_compositor.preview_transform(
                    clip.clip_id,
                    transform.position_x,
                    transform.position_y,
                    transform.scale_x,
                    transform.scale_y,
                    transform.rotation_degrees,
                    transform.opacity,
                )
            else:
                self._apply_monitor_visual_values(
                    position_x=transform.position_x,
                    position_y=transform.position_y,
                    scale_x=transform.scale_x,
                    scale_y=transform.scale_y,
                    rotation_degrees=transform.rotation_degrees,
                    opacity=transform.opacity,
                )
        monitor_width = asset.width or self._monitor_source_width
        monitor_height = asset.height or self._monitor_source_height
        if self._live_compositor_mode and self._live_compositor is not None:
            layer_size = self._live_compositor.clip_size(clip.clip_id)
            if layer_size is not None:
                monitor_width, monitor_height = layer_size
        self.transform_overlay.set_state(
            clip.clip_id,
            transform,
            self._editor.document.width,
            self._editor.document.height,
            monitor_width,
            monitor_height,
            enabled=bool(
                can_transform and source_is_visible and graphics_monitor_visible
            ),
        )

        values = (
            transform.position_x,
            transform.position_y,
            transform.scale_x * 100.0,
            transform.scale_y * 100.0,
            transform.rotation_degrees,
            transform.opacity * 100.0,
        )
        for spin, value in zip(self._transform_spins, values):
            spin.blockSignals(True)
            spin.setValue(value)
            spin.blockSignals(False)

        tolerance = 0.5 / self._editor.document.frame_rate
        current_keyframe = next(
            (
                frame for frame in clip.keyframes
                if abs(frame.time_seconds - local_time) <= tolerance
            ),
            None,
        )
        keyframe_exists = current_keyframe is not None
        self.keyframe_button.setText(
            "◇ Actualizar fotograma" if keyframe_exists else "◇ Añadir fotograma"
        )
        self.remove_keyframe_button.setEnabled(can_transform and keyframe_exists)
        self.keyframe_interpolation_combo.blockSignals(True)
        interpolation_index = self.keyframe_interpolation_combo.findData(
            current_keyframe.interpolation if current_keyframe else "linear"
        )
        self.keyframe_interpolation_combo.setCurrentIndex(
            max(0, interpolation_index)
        )
        self.keyframe_interpolation_combo.setEnabled(
            can_transform and keyframe_exists
        )
        self.keyframe_interpolation_combo.blockSignals(False)

    def _refresh_effects_inspector(
        self,
        track: TimelineTrack | None,
        clip: TimelineClip | None,
        asset: TimelineAsset | None,
    ) -> None:
        if not hasattr(self, "effect_stack_list"):
            return
        selected_clip = self._selected_clip()
        if selected_clip is None:
            track, clip, asset = None, None, None
        else:
            track, clip = self._find_clip(selected_clip.clip_id)
            asset = next(
                (item for item in self._editor.document.assets if item.asset_id == selected_clip.asset_id),
                None,
            )
        can_view = bool(
            clip is not None
            and track is not None
            and asset is not None
            and track.kind in ("video", "overlay")
            and asset.media_type in ("video", "image")
        )
        can_edit = bool(can_view and not track.locked)
        self.effects_clip_label.setText(
            Path(asset.path).name if can_view else
            "Selecciona un clip de vídeo o imagen"
        )
        if hasattr(self, "effect_library_add_button"):
            self.effect_library_add_button.setEnabled(can_edit)
            self.effect_library_status.setText(
                f"{len(clip.effects)} efecto(s) en el clip seleccionado."
                if can_view else
                "Selecciona un clip compatible para añadir efectos."
            )
        if hasattr(self, "effect_preset_apply_button"):
            self.effect_preset_apply_button.setEnabled(
                can_edit and self.effect_preset_list.currentItem() is not None
            )
            self.effect_preset_status.setText(
                "Al aplicar, reemplaza la corrección y la pila actuales. "
                "El monitor mostrará el resultado; Deshacer restaura el acabado anterior."
                if can_edit else
                "Selecciona un clip de vídeo o imagen en una pista desbloqueada."
            )
        self.effect_stack_list.blockSignals(True)
        self.effect_stack_list.clear()
        selected_row = -1
        if can_view:
            for index, effect in enumerate(clip.effects):
                label = EFFECT_DISPLAY_NAMES.get(effect.kind, effect.kind)
                if not effect.enabled:
                    label += " · Desactivado"
                item = QListWidgetItem(label)
                item.setData(Qt.ItemDataRole.UserRole, effect.effect_id)
                self.effect_stack_list.addItem(item)
                if effect.effect_id == self._effect_selected_id:
                    selected_row = index
        if selected_row < 0 and self.effect_stack_list.count():
            selected_row = 0
        if selected_row >= 0:
            self.effect_stack_list.setCurrentRow(selected_row)
            item = self.effect_stack_list.item(selected_row)
            self._effect_selected_id = str(item.data(Qt.ItemDataRole.UserRole))
        else:
            self._effect_selected_id = ""
        self.effect_stack_list.setEnabled(can_view)
        self.effect_stack_list.blockSignals(False)
        self._refresh_selected_effect_controls()

    def _refresh_selected_effect_controls(self, _row: int = -1) -> None:
        if not hasattr(self, "effect_stack_list"):
            return
        item = self.effect_stack_list.currentItem()
        effect_id = str(item.data(Qt.ItemDataRole.UserRole)) if item else ""
        self._effect_selected_id = effect_id
        clip = self._selected_clip()
        track, found_clip = self._find_clip(clip.clip_id) if clip else (None, None)
        effect = next(
            (value for value in found_clip.effects if value.effect_id == effect_id),
            None,
        ) if found_clip is not None and effect_id else None
        can_edit = bool(effect is not None and track is not None and not track.locked)
        self.effect_enabled_check.blockSignals(True)
        self.effect_enabled_check.setChecked(bool(effect and effect.enabled))
        self.effect_enabled_check.setEnabled(can_edit)
        self.effect_enabled_check.blockSignals(False)

        while self.effect_parameter_form.rowCount():
            self.effect_parameter_form.removeRow(0)
        self.effect_parameter_spins = {}
        if effect is None:
            self.effect_parameter_form.addRow(
                QLabel("Añade o selecciona un efecto para editar sus parámetros.")
            )
        else:
            specifications = EFFECT_PARAMETER_SPECS[effect.kind]
            if not specifications:
                self.effect_parameter_form.addRow(
                    QLabel("Este efecto no tiene parámetros ajustables.")
                )
            for name, (minimum, maximum, default) in specifications.items():
                effect_time = self._clip_local_time(found_clip) if found_clip is not None else 0.0
                effect_values = effect.parameters_at(effect_time)
                value = effect_values.get(name, default)
                step = max((maximum - minimum) / 100.0, 0.01)
                spin = self._make_transform_spin(minimum, maximum, value, step, "")
                spin.setDecimals(2)
                spin.setEnabled(can_edit)
                spin.editingFinished.connect(
                    lambda parameter=name: self._apply_selected_effect_parameter(parameter)
                )
                self.effect_parameter_form.addRow(
                    EFFECT_PARAMETER_LABELS.get(name, name.replace("_", " ").title()),
                    spin,
                )
                self.effect_parameter_spins[name] = spin

        self.effect_blend_mode_combo = None
        self.effect_keyframe_add_button = None
        self.effect_keyframe_remove_button = None
        self.effect_keyframe_interpolation_combo = None
        if effect is not None and effect.kind == "glow":
            blend_combo = QComboBox()
            for mode in sorted(EFFECT_BLEND_MODES):
                blend_combo.addItem(EFFECT_BLEND_MODE_LABELS[mode], mode)
            blend_index = blend_combo.findData(effect.blend_mode)
            blend_combo.setCurrentIndex(max(0, blend_index))
            blend_combo.setEnabled(can_edit)
            blend_combo.currentIndexChanged.connect(self._set_selected_effect_blend_mode)
            self.effect_parameter_form.addRow("Modo de mezcla", blend_combo)
            self.effect_blend_mode_combo = blend_combo
        elif effect is not None and effect.kind in {"ellipse_mask", "rectangle_mask"}:
            effect_time = self._clip_local_time(found_clip) if found_clip is not None else 0.0
            frame_tolerance = 0.5 / self._editor.document.frame_rate
            current_frame = next(
                (
                    frame for frame in effect.keyframes
                    if abs(frame.time_seconds - effect_time) <= frame_tolerance
                ),
                None,
            )
            active_curve_frame = next(
                (
                    frame for frame in reversed(effect.keyframes)
                    if frame.time_seconds <= effect_time + frame_tolerance
                ),
                None,
            )
            frame_actions = QWidget()
            frame_layout = QHBoxLayout(frame_actions)
            frame_layout.setContentsMargins(0, 0, 0, 0)
            frame_layout.setSpacing(6)
            add_frame = QPushButton("◇ Añadir / actualizar")
            add_frame.setEnabled(can_edit)
            add_frame.clicked.connect(self._add_selected_effect_keyframe)
            remove_frame = QPushButton("Eliminar actual")
            remove_frame.setEnabled(can_edit and current_frame is not None)
            remove_frame.clicked.connect(self._remove_selected_effect_keyframe)
            frame_layout.addWidget(add_frame)
            frame_layout.addWidget(remove_frame)
            self.effect_parameter_form.addRow("Animación", frame_actions)

            interpolation_combo = QComboBox()
            for label, value in (
                ("Lineal", "linear"),
                ("Acelerar", "ease_in"),
                ("Desacelerar", "ease_out"),
                ("Suave", "ease_in_out"),
            ):
                interpolation_combo.addItem(label, value)
            interpolation_combo.setCurrentIndex(max(
                0,
                interpolation_combo.findData(
                    active_curve_frame.interpolation if active_curve_frame else "linear"
                ),
            ))
            interpolation_combo.setEnabled(can_edit)
            self.effect_parameter_form.addRow("Curva hacia el siguiente", interpolation_combo)
            self.effect_parameter_form.addRow(
                "Fotogramas de máscara",
                QLabel(str(len(effect.keyframes))),
            )
            self.effect_keyframe_add_button = add_frame
            self.effect_keyframe_remove_button = remove_frame
            self.effect_keyframe_interpolation_combo = interpolation_combo

        row = self.effect_stack_list.currentRow()
        count = self.effect_stack_list.count()
        self.effect_move_up_button.setEnabled(can_edit and row > 0)
        self.effect_move_down_button.setEnabled(can_edit and 0 <= row < count - 1)
        self.effect_duplicate_button.setEnabled(can_edit)
        self.effect_remove_button.setEnabled(can_edit)
        self.effect_stack_status.setText(
            f"{count} efecto(s) · orden de arriba hacia abajo"
            if count else
            "La pila está vacía. Añade efectos desde la biblioteca de la izquierda."
        )

    def _selected_effect_for_edit(self) -> tuple[TimelineTrack, TimelineClip, TimelineEffect] | None:
        clip = self._selected_clip()
        if clip is None:
            return None
        track, found_clip = self._find_clip(clip.clip_id)
        if track is None or found_clip is None:
            return None
        effect = next(
            (item for item in found_clip.effects if item.effect_id == self._effect_selected_id),
            None,
        )
        if effect is None:
            return None
        return track, found_clip, effect

    def _add_selected_clip_effect(self) -> None:
        clip = self._selected_clip()
        item = self.effect_library_list.currentItem()
        if clip is None or item is None:
            return
        kind = str(item.data(Qt.ItemDataRole.UserRole) or "")
        try:
            effect = self._editor.add_clip_effect(clip.clip_id, kind)
        except (TypeError, ValueError, TimelineEditError) as exc:
            self.statusBar().showMessage(f"No se pudo añadir el efecto: {exc}", 5000)
            return
        self._effect_selected_id = effect.effect_id
        self._after_clip_effect_edit()
        self.statusBar().showMessage(
            f"Efecto añadido: {EFFECT_DISPLAY_NAMES.get(kind, kind)}.", 3500,
        )

    def _apply_selected_clip_visual_preset(self) -> None:
        clip = self._selected_clip()
        item = self.effect_preset_list.currentItem()
        if clip is None or item is None:
            return
        preset_id = str(item.data(Qt.ItemDataRole.UserRole) or "")
        try:
            updated_clip = self._editor.apply_clip_visual_preset(
                clip.clip_id, preset_id,
            )
        except (TypeError, ValueError, TimelineEditError) as exc:
            self.statusBar().showMessage(
                f"No se pudo aplicar el preset visual: {exc}", 5000,
            )
            return
        self._effect_selected_id = (
            updated_clip.effects[0].effect_id if updated_clip.effects else ""
        )
        self._after_clip_effect_edit()
        preset_name = next(
            (preset.name for preset in CLIP_VISUAL_PRESETS if preset.preset_id == preset_id),
            preset_id,
        )
        self.statusBar().showMessage(
            f"Preset «{preset_name}» aplicado. Usa Deshacer para comparar o restaurar.",
            5000,
        )

    def _apply_selected_effect_parameter(self, parameter: str) -> None:
        selected = self._selected_effect_for_edit()
        spin = self.effect_parameter_spins.get(parameter)
        if selected is None or spin is None:
            return
        _track, clip, effect = selected
        try:
            if effect.keyframes:
                local_time = self._clip_local_time(clip)
                values = effect.parameters_at(local_time)
                values[parameter] = spin.value()
                interpolation = (
                    self.effect_keyframe_interpolation_combo.currentData()
                    if self.effect_keyframe_interpolation_combo is not None
                    else "linear"
                )
                self._editor.set_clip_effect_keyframe(
                    clip.clip_id, effect.effect_id, local_time, values, interpolation,
                )
            else:
                self._editor.update_clip_effect(
                    clip.clip_id, effect.effect_id, parameters={parameter: spin.value()},
                )
        except (TypeError, ValueError, TimelineEditError) as exc:
            self.statusBar().showMessage(f"No se pudo actualizar el efecto: {exc}", 5000)
            self._refresh_transform_inspector()
            return
        self._after_clip_effect_edit()

    def _set_selected_effect_blend_mode(self, _index: int = -1) -> None:
        selected = self._selected_effect_for_edit()
        if selected is None or self.effect_blend_mode_combo is None:
            return
        _track, clip, effect = selected
        mode = str(self.effect_blend_mode_combo.currentData() or "screen")
        try:
            self._editor.update_clip_effect(
                clip.clip_id, effect.effect_id, blend_mode=mode,
            )
        except (TypeError, ValueError, TimelineEditError) as exc:
            self.statusBar().showMessage(f"No se pudo cambiar el modo de mezcla: {exc}", 5000)
            self._refresh_transform_inspector()
            return
        self._after_clip_effect_edit()

    def _add_selected_effect_keyframe(self) -> None:
        selected = self._selected_effect_for_edit()
        if selected is None:
            return
        _track, clip, effect = selected
        if effect.kind not in {"ellipse_mask", "rectangle_mask"}:
            return
        local_time = self._clip_local_time(clip)
        values = {
            name: spin.value()
            for name, spin in self.effect_parameter_spins.items()
        }
        interpolation = (
            self.effect_keyframe_interpolation_combo.currentData()
            if self.effect_keyframe_interpolation_combo is not None
            else "linear"
        )
        try:
            self._editor.set_clip_effect_keyframe(
                clip.clip_id, effect.effect_id, local_time, values, interpolation,
            )
        except (TypeError, ValueError, TimelineEditError) as exc:
            self.statusBar().showMessage(f"No se pudo crear el fotograma de máscara: {exc}", 5000)
            self._refresh_transform_inspector()
            return
        self._after_clip_effect_edit()
        self.statusBar().showMessage(
            f"Fotograma de máscara guardado en {local_time:.2f} s.", 3500,
        )

    def _remove_selected_effect_keyframe(self) -> None:
        selected = self._selected_effect_for_edit()
        if selected is None:
            return
        _track, clip, effect = selected
        local_time = self._clip_local_time(clip)
        tolerance = 0.5 / self._editor.document.frame_rate
        try:
            self._editor.remove_clip_effect_keyframe(
                clip.clip_id, effect.effect_id, local_time,
                tolerance_seconds=tolerance,
            )
        except (TypeError, ValueError, TimelineEditError) as exc:
            self.statusBar().showMessage(f"No se pudo eliminar el fotograma de máscara: {exc}", 4500)
            self._refresh_transform_inspector()
            return
        self._after_clip_effect_edit()
        self.statusBar().showMessage("Fotograma de máscara eliminado.", 3000)

    def _set_selected_clip_effect_enabled(self, enabled: bool) -> None:
        selected = self._selected_effect_for_edit()
        if selected is None:
            return
        _track, clip, effect = selected
        try:
            self._editor.update_clip_effect(
                clip.clip_id, effect.effect_id, enabled=bool(enabled),
            )
        except (TypeError, ValueError, TimelineEditError) as exc:
            self.statusBar().showMessage(f"No se pudo cambiar el efecto: {exc}", 5000)
            self._refresh_transform_inspector()
            return
        self._after_clip_effect_edit()

    def _move_selected_clip_effect(self, offset: int) -> None:
        selected = self._selected_effect_for_edit()
        if selected is None:
            return
        _track, clip, effect = selected
        try:
            current = next(
                index for index, item in enumerate(clip.effects)
                if item.effect_id == effect.effect_id
            )
            self._editor.move_clip_effect(
                clip.clip_id, effect.effect_id, current + int(offset),
            )
        except (TypeError, ValueError, TimelineEditError, StopIteration) as exc:
            self.statusBar().showMessage(f"No se pudo mover el efecto: {exc}", 4500)
            return
        self._after_clip_effect_edit()

    def _duplicate_selected_clip_effect(self) -> None:
        selected = self._selected_effect_for_edit()
        if selected is None:
            return
        _track, clip, effect = selected
        try:
            duplicate = self._editor.add_clip_effect(
                clip.clip_id, effect.kind, effect.parameter_values,
                enabled=effect.enabled, blend_mode=effect.blend_mode,
                keyframes=effect.keyframes,
            )
        except (TypeError, ValueError, TimelineEditError) as exc:
            self.statusBar().showMessage(f"No se pudo duplicar el efecto: {exc}", 4500)
            return
        self._effect_selected_id = duplicate.effect_id
        self._after_clip_effect_edit()
        self.statusBar().showMessage("Efecto duplicado.", 3500)

    def _remove_selected_clip_effect(self) -> None:
        selected = self._selected_effect_for_edit()
        if selected is None:
            return
        _track, clip, effect = selected
        try:
            self._editor.remove_clip_effect(clip.clip_id, effect.effect_id)
        except (TypeError, ValueError, TimelineEditError) as exc:
            self.statusBar().showMessage(f"No se pudo eliminar el efecto: {exc}", 4500)
            return
        self._effect_selected_id = ""
        self._after_clip_effect_edit()
        self.statusBar().showMessage("Efecto eliminado.", 3500)

    def _after_clip_effect_edit(self) -> None:
        """Actualiza el proyecto, el historial, la lista y el monitor compuesto."""
        self._stop_live_timeline_monitor()
        self._refresh_timeline()
        self._refresh_transform_inspector()
        if self._preview_worker is not None and self._preview_worker.isRunning():
            self._preview_refresh_pending = True
            self._preview_worker.cancel()
            self.statusBar().showMessage(
                "Actualizando efectos cuando termine la previsualización anterior…",
                4500,
            )
            return
        self._invalidate_timeline_preview()
        if _document_requires_rendered_preview(self._editor.document):
            self._prepare_timeline_preview()
        else:
            self._start_live_timeline_monitor()

    def _refresh_audio_inspector(
        self,
        track: TimelineTrack | None,
        clip: TimelineClip | None,
        asset: TimelineAsset | None,
    ) -> None:
        if not hasattr(self, "audio_clip_label"):
            return
        has_audio = bool(
            track is not None and clip is not None and asset is not None
            and (
                (track.kind == "audio" and asset.media_type in ("audio", "video"))
                or (asset.media_type == "video" and track.kind in ("video", "overlay"))
            )
        )
        can_edit = has_audio and not track.locked
        self.audio_clip_label.setText(
            Path(asset.path).name if has_audio else "Selecciona un clip de audio o vídeo con sonido"
        )
        for control in (
            self.audio_volume_spin,
            self.audio_fade_in_spin,
            self.audio_fade_out_spin,
            self.audio_keyframe_button,
            self.audio_normalize_check,
            self.audio_target_lufs_spin,
            self.audio_noise_reduction_spin,
            self.voice_denoise_model_button,
        ):
            control.setEnabled(can_edit)
        can_edit_track = bool(track is not None and has_audio and not track.locked)
        self.audio_track_volume_spin.setEnabled(can_edit_track)
        self.audio_role_combo.setEnabled(can_edit_track)
        self.audio_ducking_check.setEnabled(
            can_edit_track and track.audio_role == "music"
        )
        self.audio_ducking_threshold_spin.setEnabled(
            can_edit_track and track.audio_role == "music"
        )
        self.audio_ducking_ratio_spin.setEnabled(
            can_edit_track and track.audio_role == "music"
        )
        self.audio_ducking_attack_spin.setEnabled(
            can_edit_track and track.audio_role == "music"
        )
        self.audio_ducking_release_spin.setEnabled(
            can_edit_track and track.audio_role == "music"
        )
        self.audio_ducking_attenuation_spin.setEnabled(
            can_edit_track and track.audio_role == "music"
        )
        self.audio_separate_voice_button.setEnabled(can_edit)
        if not has_audio:
            self.remove_audio_keyframe_button.setEnabled(False)
            self.audio_keyframe_interpolation_combo.setEnabled(False)
            self.audio_keyframe_count_label.setText("Sin automatización")
            self.voice_denoise_model_edit.clear()
            return

        local_time = self._clip_local_time(clip)
        current_volume = clip.audio_volume_at(local_time)
        for spin, value in (
            (self.audio_volume_spin, current_volume * 100.0),
            (self.audio_track_volume_spin, track.volume * 100.0),
            (self.audio_fade_in_spin, clip.fade_in_seconds),
            (self.audio_fade_out_spin, clip.fade_out_seconds),
            (self.audio_target_lufs_spin, clip.audio_target_lufs),
            (self.audio_noise_reduction_spin, clip.audio_noise_reduction * 100.0),
            (self.audio_ducking_threshold_spin, track.ducking_threshold),
            (self.audio_ducking_ratio_spin, track.ducking_ratio),
            (self.audio_ducking_attack_spin, track.ducking_attack_ms),
            (self.audio_ducking_release_spin, track.ducking_release_ms),
            (self.audio_ducking_attenuation_spin, track.ducking_attenuation_db),
        ):
            spin.blockSignals(True)
            spin.setValue(value)
            spin.blockSignals(False)
        self.audio_normalize_check.blockSignals(True)
        self.audio_normalize_check.setChecked(clip.audio_normalize)
        self.audio_normalize_check.blockSignals(False)
        self.voice_denoise_model_edit.setText(clip.voice_denoise_model_path)
        self.audio_role_combo.blockSignals(True)
        role_index = self.audio_role_combo.findData(track.audio_role)
        self.audio_role_combo.setCurrentIndex(max(0, role_index))
        self.audio_role_combo.blockSignals(False)
        self.audio_ducking_check.blockSignals(True)
        self.audio_ducking_check.setChecked(track.ducking_enabled)
        self.audio_ducking_check.blockSignals(False)
        self.audio_keyframe_count_label.setText(
            f"{len(clip.audio_keyframes)} punto(s) · {self._format_time(local_time)}"
        )
        tolerance = 0.5 / self._editor.document.frame_rate
        current_frame = next(
            (
                frame for frame in clip.audio_keyframes
                if abs(frame.time_seconds - local_time) <= tolerance
            ),
            None,
        )
        self.remove_audio_keyframe_button.setEnabled(
            bool(can_edit and current_frame is not None)
        )
        self.audio_keyframe_button.setText(
            "◇ Actualizar punto" if current_frame is not None else "◇ Añadir punto de volumen"
        )
        self.audio_keyframe_interpolation_combo.blockSignals(True)
        combo_index = self.audio_keyframe_interpolation_combo.findData(
            current_frame.interpolation if current_frame else "linear"
        )
        self.audio_keyframe_interpolation_combo.setCurrentIndex(max(0, combo_index))
        self.audio_keyframe_interpolation_combo.setEnabled(
            bool(can_edit and current_frame is not None)
        )
        self.audio_keyframe_interpolation_combo.blockSignals(False)

    def _apply_clip_audio(self) -> None:
        clip = self._selected_clip()
        track, _selected = self._find_clip(self._selected_clip_id)
        if clip is None or track is None:
            return
        fade_in = self.audio_fade_in_spin.value()
        fade_out = self.audio_fade_out_spin.value()
        if fade_in + fade_out > clip.duration + 1e-6:
            self.statusBar().showMessage(
                "La suma de los fundidos no puede superar la duración del clip.",
                5000,
            )
            self._refresh_timeline()
            return
        try:
            if clip.audio_keyframes:
                self._editor.set_clip_audio_keyframe(
                    clip.clip_id,
                    self._clip_local_time(clip),
                    volume=self.audio_volume_spin.value() / 100.0,
                )
            else:
                self._editor.set_clip_audio_properties(
                    clip.clip_id,
                    volume=self.audio_volume_spin.value() / 100.0,
                )
            self._editor.set_clip_audio_properties(
                clip.clip_id,
                fade_in_seconds=fade_in,
                fade_out_seconds=fade_out,
            )
            self._editor.set_clip_audio_processing(
                clip.clip_id,
                normalize=self.audio_normalize_check.isChecked(),
                target_lufs=self.audio_target_lufs_spin.value(),
                noise_reduction=self.audio_noise_reduction_spin.value() / 100.0,
                voice_denoise_model_path=self.voice_denoise_model_edit.text().strip(),
            )
        except (TypeError, ValueError, TimelineEditError) as exc:
            self.statusBar().showMessage(f"No se pudo ajustar el audio: {exc}", 5000)
            self._refresh_timeline()
            return
        self._invalidate_timeline_preview()
        self._refresh_timeline()
        self.statusBar().showMessage("Volumen y fundidos actualizados.", 3500)

    def _apply_track_audio_volume(self) -> None:
        track, clip = self._find_clip(self._selected_clip_id)
        if track is None or clip is None:
            return
        try:
            self._editor.set_track_audio_volume(
                track.track_id, self.audio_track_volume_spin.value() / 100.0,
            )
        except (TypeError, ValueError, TimelineEditError) as exc:
            self.statusBar().showMessage(f"No se pudo ajustar la pista: {exc}", 5000)
            self._refresh_timeline()
            return
        self._invalidate_timeline_preview()
        self._refresh_timeline()
        self.statusBar().showMessage("Volumen de pista actualizado.", 3500)

    def _apply_track_audio_routing(self) -> None:
        track, clip = self._find_clip(self._selected_clip_id)
        if track is None or clip is None:
            return
        role = str(self.audio_role_combo.currentData() or "standard")
        try:
            self._editor.set_track_audio_routing(
                track.track_id,
                role=role,
                ducking_enabled=(
                    self.audio_ducking_check.isChecked() and role == "music"
                ),
                ducking_threshold=self.audio_ducking_threshold_spin.value(),
                ducking_ratio=self.audio_ducking_ratio_spin.value(),
                ducking_attenuation_db=self.audio_ducking_attenuation_spin.value(),
                ducking_attack_ms=round(self.audio_ducking_attack_spin.value()),
                ducking_release_ms=round(self.audio_ducking_release_spin.value()),
            )
        except (TypeError, ValueError, TimelineEditError) as exc:
            self.statusBar().showMessage(f"No se pudo ajustar la mezcla: {exc}", 5000)
            self._refresh_timeline()
            return
        self._invalidate_timeline_preview()
        self._refresh_timeline()
        self.statusBar().showMessage("Función y ducking de pista actualizados.", 3500)

    def _browse_voice_denoise_model(self) -> None:
        path, _selected_filter = QFileDialog.getOpenFileName(
            self,
            "Seleccionar modelo de reducción neuronal de ruido",
            "",
            "Modelos RNNoise (*.rnnn);;Todos los archivos (*.*)",
        )
        if not path:
            return
        self.voice_denoise_model_edit.setText(path)
        self._apply_clip_audio()

    def _separate_selected_clip_vocals(self) -> None:
        clip = self._selected_clip()
        track, _ = self._find_clip(self._selected_clip_id)
        if clip is None or track is None or track.locked:
            return
        asset = next(
            (item for item in self._editor.document.assets if item.asset_id == clip.asset_id),
            None,
        )
        if asset is None or asset.media_type not in {"audio", "video"}:
            self.statusBar().showMessage(
                "Selecciona un clip de audio o vídeo con sonido para separar la voz.",
                4500,
            )
            return
        if any(task.clip_id == clip.clip_id for task in self._audio_separation_tasks):
            self.statusBar().showMessage("La separación de este clip ya está en proceso.", 4000)
            return
        destination = (
            self._recovery_directory.parent
            / "audio-stems"
            / uuid4().hex
        )
        worker = AudioSeparationWorker(clip.clip_id, asset.path, destination)
        worker.signals.completed.connect(self._on_audio_separation_completed)
        worker.signals.failed.connect(self._on_audio_separation_failed)
        self._audio_separation_tasks.add(worker)
        QThreadPool.globalInstance().start(worker)
        self.audio_separate_voice_button.setEnabled(False)
        self.statusBar().showMessage(
            "Separando voz localmente con Demucs… el original no se modificará.",
        )

    def _discard_audio_separation_task(self, clip_id: str) -> None:
        self._audio_separation_tasks = {
            task for task in self._audio_separation_tasks
            if task.clip_id != clip_id
        }

    def _on_audio_separation_failed(self, clip_id: str, message: str) -> None:
        self._discard_audio_separation_task(clip_id)
        self._refresh_timeline()
        QMessageBox.warning(
            self,
            "No se pudo separar la voz",
            message,
        )

    def _on_audio_separation_completed(self, clip_id: str, vocals_path: str) -> None:
        self._discard_audio_separation_task(clip_id)
        source_track, source_clip = self._find_clip(clip_id)
        if source_clip is None or source_track is None:
            self.statusBar().showMessage(
                "La separación terminó, pero el clip de origen ya no está en el montaje.",
                6000,
            )
            return
        path = Path(vocals_path)
        try:
            self._register_asset(path)
            asset = next(
                item for item in self._editor.document.assets
                if Path(item.path).resolve(strict=False) == path.resolve(strict=False)
            )
            source_duration = float(asset.duration_seconds or 0.0)
            source_start = min(source_clip.source_start, max(0.0, source_duration - 0.05))
            source_end = min(source_clip.source_end, source_duration)
            if source_end <= source_start:
                raise ValueError("La pista vocal generada no cubre el fragmento seleccionado.")
            voice_track = next(
                (
                    item for item in self._editor.document.tracks
                    if item.kind == "audio" and item.audio_role == "voice" and not item.locked
                ),
                None,
            )
            if voice_track is None:
                voice_track = self._editor.add_track("Voz aislada", "audio")
                voice_track = self._editor.set_track_audio_routing(
                    voice_track.track_id, role="voice",
                )
            isolated_clip = self._editor.insert_clip(
                voice_track.track_id,
                asset.asset_id,
                source_clip.timeline_start,
                source_start,
                source_end,
                playback_rate=source_clip.playback_rate,
                speed_keyframes=source_clip.speed_keyframes,
                label=f"Voz aislada · {source_clip.label or path.stem}",
            )
        except (OSError, TypeError, ValueError, TimelineEditError) as exc:
            QMessageBox.warning(
                self,
                "No se pudo insertar la voz",
                f"El WAV se generó, pero no se añadió a la línea de tiempo: {exc}",
            )
            return
        self._invalidate_timeline_preview()
        self._refresh_asset_list()
        self._selected_asset_id = asset.asset_id
        self._selected_clip_id = isolated_clip.clip_id
        self._playhead_seconds = isolated_clip.timeline_start
        self._refresh_timeline()
        self.statusBar().showMessage(
            "Voz aislada añadida en una pista de narración; el audio original sigue intacto.",
            6000,
        )

    def _add_current_audio_keyframe(self) -> None:
        clip = self._selected_clip()
        if clip is None:
            return
        try:
            self._editor.set_clip_audio_keyframe(
                clip.clip_id,
                self._clip_local_time(clip),
                volume=self.audio_volume_spin.value() / 100.0,
            )
        except (TypeError, ValueError, TimelineEditError) as exc:
            self.statusBar().showMessage(f"No se pudo añadir el punto de volumen: {exc}", 5000)
            return
        self._invalidate_timeline_preview()
        self._refresh_timeline()

    def _remove_current_audio_keyframe(self) -> None:
        clip = self._selected_clip()
        if clip is None:
            return
        try:
            self._editor.remove_clip_audio_keyframe(
                clip.clip_id,
                self._clip_local_time(clip),
                tolerance_seconds=0.5 / self._editor.document.frame_rate,
            )
        except (TypeError, ValueError, TimelineEditError) as exc:
            self.statusBar().showMessage(str(exc), 4000)
            return
        self._invalidate_timeline_preview()
        self._refresh_timeline()

    def _set_current_audio_keyframe_interpolation(self, _index: int) -> None:
        clip = self._selected_clip()
        if clip is None or not clip.audio_keyframes:
            return
        try:
            self._editor.set_clip_audio_keyframe_interpolation(
                clip.clip_id,
                self._clip_local_time(clip),
                str(self.audio_keyframe_interpolation_combo.currentData() or "linear"),
                tolerance_seconds=0.5 / self._editor.document.frame_rate,
            )
        except (TypeError, ValueError, TimelineEditError) as exc:
            self.statusBar().showMessage(str(exc), 4000)
            self._refresh_timeline()
            return
        self._invalidate_timeline_preview()
        self._refresh_timeline()

    def _clip_local_time(self, clip: TimelineClip) -> float:
        elapsed = min(
            clip.duration,
            max(0.0, self._playhead_seconds - clip.timeline_start),
        )
        frame_rate = self._editor.document.frame_rate
        return min(clip.duration, round(elapsed * frame_rate) / frame_rate)

    def _set_current_keyframe_interpolation(self, _index: int) -> None:
        clip = self._selected_clip()
        if clip is None or not clip.keyframes:
            return
        try:
            self._editor.set_clip_keyframe_interpolation(
                clip.clip_id,
                self._clip_local_time(clip),
                str(self.keyframe_interpolation_combo.currentData() or "linear"),
                tolerance_seconds=0.5 / self._editor.document.frame_rate,
            )
        except (TypeError, ValueError, TimelineEditError) as exc:
            self.statusBar().showMessage(
                f"No se pudo cambiar la curva: {exc}", 4000,
            )
            self._refresh_transform_inspector()
            return
        self._invalidate_timeline_preview()
        self._refresh_timeline()
        self.statusBar().showMessage(
            "Curva de interpolación actualizada.", 3500,
        )

    def _apply_global_clip_speed(self) -> None:
        clip = self._selected_clip()
        if clip is None:
            return
        try:
            self._editor.set_clip_speed(
                clip.clip_id,
                self.speed_rate_spin.value(),
            )
        except (TypeError, ValueError, TimelineEditError) as exc:
            self.statusBar().showMessage(
                f"No se pudo cambiar la velocidad: {exc}", 4500,
            )
            return
        self._invalidate_timeline_preview()
        self._refresh_timeline()
        self.statusBar().showMessage(
            "Velocidad constante aplicada; se han quitado los puntos de curva.",
            3500,
        )

    def _add_current_speed_keyframe(self) -> None:
        clip = self._selected_clip()
        if clip is None:
            return
        source_offset = clip.source_offset_at_timeline_time(
            self._clip_local_time(clip),
        )
        try:
            self._editor.set_clip_speed_keyframe(
                clip.clip_id,
                source_offset,
                self.speed_rate_spin.value(),
                str(self.speed_interpolation_combo.currentData() or "linear"),
            )
        except (TypeError, ValueError, TimelineEditError) as exc:
            self.statusBar().showMessage(
                f"No se pudo actualizar la curva de velocidad: {exc}", 4500,
            )
            return
        self._invalidate_timeline_preview()
        self._refresh_timeline()
        self.statusBar().showMessage("Punto de velocidad actualizado.", 3000)

    def _remove_current_speed_keyframe(self) -> None:
        clip = self._selected_clip()
        if clip is None:
            return
        source_offset = clip.source_offset_at_timeline_time(
            self._clip_local_time(clip),
        )
        tolerance = (
            0.5 / self._editor.document.frame_rate
        ) * clip.speed_rate_at_elapsed(self._clip_local_time(clip))
        try:
            self._editor.remove_clip_speed_keyframe(
                clip.clip_id,
                source_offset,
                tolerance_seconds=tolerance,
            )
        except (TypeError, ValueError, TimelineEditError) as exc:
            self.statusBar().showMessage(str(exc), 4000)
            return
        self._invalidate_timeline_preview()
        self._refresh_timeline()
        self.statusBar().showMessage("Punto de velocidad eliminado.", 3000)

    def _set_current_speed_keyframe_interpolation(self, _index: int) -> None:
        clip = self._selected_clip()
        if clip is None or not clip.speed_keyframes:
            return
        local_time = self._clip_local_time(clip)
        source_offset = clip.source_offset_at_timeline_time(local_time)
        tolerance = (
            0.5 / self._editor.document.frame_rate
        ) * clip.speed_rate_at_elapsed(local_time)
        try:
            self._editor.set_clip_speed_keyframe_interpolation(
                clip.clip_id,
                source_offset,
                str(self.speed_interpolation_combo.currentData() or "linear"),
                tolerance_seconds=tolerance,
            )
        except (TypeError, ValueError, TimelineEditError) as exc:
            self.statusBar().showMessage(str(exc), 4000)
            self._refresh_transform_inspector()
            return
        self._invalidate_timeline_preview()
        self._refresh_timeline()

    def _move_clip_keyframe(
        self, clip_id: str, old_time: float, new_time: float,
    ) -> None:
        try:
            self._editor.move_clip_keyframe(
                clip_id,
                old_time,
                new_time,
                tolerance_seconds=0.5 / self._editor.document.frame_rate,
            )
        except (TypeError, ValueError, TimelineEditError) as exc:
            self.statusBar().showMessage(str(exc), 4500)
            self._refresh_timeline()
            return
        self._invalidate_timeline_preview()
        self._refresh_timeline()

    def _move_clip_speed_keyframe(
        self,
        clip_id: str,
        old_offset: float,
        new_offset: float,
        playback_rate: float,
    ) -> None:
        clip = self._find_clip(clip_id)[1]
        tolerance = (
            0.5 / self._editor.document.frame_rate
        ) * (
            clip.playback_rate_at_source_offset(old_offset)
            if clip is not None else 1.0
        )
        try:
            self._editor.move_clip_speed_keyframe(
                clip_id,
                old_offset,
                new_offset,
                playback_rate,
                tolerance_seconds=tolerance,
            )
        except (TypeError, ValueError, TimelineEditError) as exc:
            self.statusBar().showMessage(str(exc), 4500)
            self._refresh_timeline()
            return
        self._invalidate_timeline_preview()
        self._refresh_timeline()

    def _slip_clip(self, clip_id: str, delta_source_seconds: float) -> None:
        try:
            self._editor.slip_clip(clip_id, delta_source_seconds)
        except (TypeError, ValueError, TimelineEditError) as exc:
            self.statusBar().showMessage(f"No se pudo aplicar Slip: {exc}", 4500)
            self._refresh_timeline()
            return
        self._invalidate_timeline_preview()
        self._refresh_timeline()
        self.statusBar().showMessage("Slip aplicado: contenido movido sin desplazar el clip.", 3000)

    def _roll_edit(
        self, left_clip_id: str, right_clip_id: str, delta_seconds: float,
    ) -> None:
        try:
            self._editor.roll_edit(left_clip_id, right_clip_id, delta_seconds)
        except (TypeError, ValueError, TimelineEditError) as exc:
            self.statusBar().showMessage(f"No se pudo aplicar Roll: {exc}", 4500)
            self._refresh_timeline()
            return
        self._invalidate_timeline_preview()
        self._refresh_timeline()
        self.statusBar().showMessage("Roll aplicado: corte compartido desplazado.", 3000)

    def _add_current_keyframe(self) -> None:
        clip = self._selected_clip()
        if clip is None:
            return
        try:
            updated = self._editor.set_clip_keyframe(
                clip.clip_id,
                self._clip_local_time(clip),
                position_x=self.position_x_spin.value(),
                position_y=self.position_y_spin.value(),
                scale_x=self.scale_x_spin.value() / 100.0,
                scale_y=self.scale_y_spin.value() / 100.0,
                rotation_degrees=self.rotation_spin.value(),
                opacity=self.opacity_spin.value() / 100.0,
            )
        except (TypeError, ValueError, TimelineEditError) as exc:
            self.statusBar().showMessage(
                f"No se pudo añadir el fotograma clave: {exc}", 5000,
            )
            return
        if updated != clip:
            self._invalidate_timeline_preview()
            self._refresh_timeline()
            self.statusBar().showMessage("Fotograma clave añadido o actualizado.", 4000)

    def _remove_current_keyframe(self) -> None:
        clip = self._selected_clip()
        if clip is None:
            return
        try:
            self._editor.remove_clip_keyframe(
                clip.clip_id,
                self._clip_local_time(clip),
                tolerance_seconds=0.5 / self._editor.document.frame_rate,
            )
        except (TypeError, ValueError, TimelineEditError) as exc:
            self.statusBar().showMessage(str(exc), 4000)
            return
        self._invalidate_timeline_preview()
        self._refresh_timeline()
        self.statusBar().showMessage("Fotograma clave eliminado.", 3500)

    def _toggle_color_before_after(self, enabled: bool) -> None:
        has_color_grading = any(
            clip.has_color_grading
            for track in self._editor.document.tracks
            if not track.hidden
            for clip in track.clips
            if clip.enabled
        )
        if not has_color_grading:
            self._color_before_preview = False
            self.color_before_check.blockSignals(True)
            self.color_before_check.setChecked(False)
            self.color_before_check.blockSignals(False)
            return
        self._color_before_preview = bool(enabled)
        if self._preview_worker is not None and self._preview_worker.isRunning():
            self._preview_refresh_pending = True
            self._preview_worker.cancel()
            self.statusBar().showMessage(
                "Actualizando la comparación de color cuando termine la vista anterior…",
                4500,
            )
            return
        self._invalidate_timeline_preview()
        self._prepare_timeline_preview()

    def _reset_clip_color_grading(self) -> None:
        defaults = (0.0, 1.0, 1.0, 0.0, 0.0, 0.0, 0.0)
        for spin, value in zip(self._color_grading_spins, defaults):
            spin.blockSignals(True)
            spin.setValue(value)
            spin.blockSignals(False)
        self._apply_clip_color_grading()

    def _apply_clip_color_grading(self) -> None:
        clip = self._selected_clip()
        if clip is None:
            return
        track, _selected = self._find_clip(clip.clip_id)
        asset = next(
            (item for item in self._editor.document.assets if item.asset_id == clip.asset_id),
            None,
        )
        if (
            track is None or track.kind not in ("video", "overlay")
            or asset is None or asset.media_type not in ("video", "image")
        ):
            return
        try:
            updated = self._editor.set_clip_color_grading(
                clip.clip_id,
                exposure_ev=self.color_exposure_spin.value(),
                contrast=self.color_contrast_spin.value(),
                saturation=self.color_saturation_spin.value(),
                temperature=self.color_temperature_spin.value(),
                tint=self.color_tint_spin.value(),
                highlights=self.color_highlights_spin.value(),
                shadows=self.color_shadows_spin.value(),
            )
        except (TypeError, ValueError, TimelineEditError) as exc:
            self.statusBar().showMessage(
                f"No se pudo corregir el color: {exc}", 5000,
            )
            self._refresh_transform_inspector()
            return
        if updated == clip:
            return
        self._stop_live_timeline_monitor()
        self._invalidate_timeline_preview()
        self._refresh_timeline()
        if _document_requires_rendered_preview(self._editor.document):
            self._prepare_timeline_preview()
        else:
            self._start_live_timeline_monitor()
        self.statusBar().showMessage(
            "Corrección de color guardada en el clip; se actualizó la previsualización.",
            5000,
        )

    def _apply_clip_transform(self) -> None:
        clip = self._selected_clip()
        if clip is None:
            return
        track, _selected = self._find_clip(clip.clip_id)
        if track is None or track.kind not in ("video", "overlay"):
            return
        try:
            values = {
                "position_x": self.position_x_spin.value(),
                "position_y": self.position_y_spin.value(),
                "scale_x": self.scale_x_spin.value() / 100.0,
                "scale_y": self.scale_y_spin.value() / 100.0,
                "rotation_degrees": self.rotation_spin.value(),
                "opacity": self.opacity_spin.value() / 100.0,
            }
            if clip.keyframes:
                updated = self._editor.set_clip_keyframe(
                    clip.clip_id, self._clip_local_time(clip), **values,
                )
            else:
                updated = self._editor.set_clip_transform(
                    clip.clip_id, **values,
                )
        except (TypeError, ValueError, TimelineEditError) as exc:
            self.statusBar().showMessage(
                f"No se pudo transformar el clip: {exc}", 5000,
            )
            self._refresh_transform_inspector()
            return
        if updated != clip:
            self._invalidate_timeline_preview()
            self._refresh_timeline()
            self.statusBar().showMessage(
                "Transformación actualizada. Se aplicará al monitor compuesto y al exportar.",
                5000,
            )


    def eventFilter(self, watched, event) -> bool:  # noqa: N802 - Qt API
        if (
            watched is getattr(self, "preview_stack", None)
            and event.type() == QEvent.Type.Resize
            and hasattr(self, "transform_overlay")
        ):
            self.transform_overlay.setGeometry(self.preview_stack.rect())
            self.transform_overlay.raise_()
        return super().eventFilter(watched, event)

    def _raise_transform_overlay(self, _index: int) -> None:
        if hasattr(self, "transform_overlay"):
            self.transform_overlay.setGeometry(self.preview_stack.rect())
            self.transform_overlay.raise_()

    def _apply_monitor_transform(
        self,
        clip_id: str,
        position_x: float,
        position_y: float,
        scale_x: float,
        scale_y: float,
        rotation_degrees: float,
    ) -> None:
        track, clip = self._find_clip(clip_id)
        if (
            clip is None or track is None or track.locked
            or track.kind not in ("video", "overlay")
        ):
            self._refresh_transform_inspector()
            return
        local_time = self._clip_local_time(clip)
        current = clip.transform_at(local_time)
        values = {
            "position_x": position_x,
            "position_y": position_y,
            "scale_x": scale_x,
            "scale_y": scale_y,
            "rotation_degrees": rotation_degrees,
            "opacity": current.opacity,
        }
        try:
            if clip.keyframes:
                self._editor.set_clip_keyframe(
                    clip_id, local_time, **values,
                )
            else:
                self._editor.set_clip_transform(clip_id, **values)
        except (TypeError, ValueError, TimelineEditError) as exc:
            self.statusBar().showMessage(
                f"No se pudo transformar el clip desde el monitor: {exc}",
                5000,
            )
            self._refresh_timeline()
            return

        self._invalidate_timeline_preview()
        self._refresh_timeline()
        self.statusBar().showMessage(
            "Transformación confirmada. El monitor sigue mostrando el clip en vivo.",
            4000,
        )

    def _reset_selected_clip_transform(self) -> None:
        if self._selected_clip() is None:
            return
        try:
            self._editor.reset_clip_transform(self._selected_clip_id)
        except (TypeError, ValueError, TimelineEditError) as exc:
            self.statusBar().showMessage(str(exc), 4000)
            return
        self._invalidate_timeline_preview()
        self._refresh_timeline()

    def _add_timeline_marker(self) -> None:
        try:
            label = f"Marcador {len(self._editor.document.markers) + 1}"
            marker = self._editor.add_marker(
                self._playhead_seconds,
                label,
            )
        except (TypeError, ValueError, TimelineEditError) as exc:
            self.statusBar().showMessage(f"No se pudo añadir el marcador: {exc}", 5000)
            return
        self._selected_marker_id = marker.marker_id
        self._refresh_timeline()
        self.statusBar().showMessage(
            f"Marcador añadido en {self._format_time(marker.time_seconds)}",
            3000,
        )

    def _select_timeline_marker(self, marker_id: str) -> None:
        self._selected_marker_id = str(marker_id or "")
        self.timeline.set_selected_marker(self._selected_marker_id)
        self.delete_marker_button.setEnabled(bool(self._selected_marker_id))

    def _rename_timeline_marker(self, marker_id: str, label: str) -> None:
        try:
            self._editor.update_marker(marker_id, label=label)
        except (TypeError, ValueError, TimelineEditError) as exc:
            self.statusBar().showMessage(f"No se pudo renombrar el marcador: {exc}", 5000)
            return
        self._selected_marker_id = marker_id
        self._refresh_timeline()

    def _delete_timeline_marker(self, marker_id: str) -> None:
        try:
            self._editor.remove_marker(marker_id)
        except (TypeError, ValueError, TimelineEditError) as exc:
            self.statusBar().showMessage(f"No se pudo eliminar el marcador: {exc}", 5000)
            return
        if self._selected_marker_id == marker_id:
            self._selected_marker_id = ""
        self._refresh_timeline()

    def _delete_selected_marker(self) -> None:
        if self._selected_marker_id:
            self._delete_timeline_marker(self._selected_marker_id)

    def _next_clip_for_transition(self) -> tuple[TimelineTrack, TimelineClip, TimelineClip] | None:
        track, clip = self._find_clip(self._selected_clip_id)
        if track is None or clip is None or track.locked or track.kind not in {"video", "overlay"}:
            return None
        outgoing_asset = next(
            (asset for asset in self._editor.document.assets if asset.asset_id == clip.asset_id),
            None,
        )
        if outgoing_asset is None or outgoing_asset.media_type not in {"video", "image"}:
            return None
        ordered = sorted(track.clips, key=lambda item: (item.timeline_start, item.clip_id))
        index = next((i for i, item in enumerate(ordered) if item.clip_id == clip.clip_id), -1)
        if index < 0 or index + 1 >= len(ordered):
            return None
        incoming = ordered[index + 1]
        incoming_asset = next(
            (asset for asset in self._editor.document.assets if asset.asset_id == incoming.asset_id),
            None,
        )
        if incoming_asset is None or incoming_asset.media_type not in {"video", "image"}:
            return None
        if min(clip.duration, incoming.duration) <= 2.0 / self._editor.document.frame_rate:
            return None
        if any(
            transition.from_clip_id in {clip.clip_id, incoming.clip_id}
            or transition.to_clip_id in {clip.clip_id, incoming.clip_id}
            for transition in self._editor.document.transitions
        ):
            return None
        tolerance = 1.0 / self._editor.document.frame_rate + 1e-6
        gap = incoming.timeline_start - clip.timeline_end
        if gap < -1e-6 or gap > tolerance:
            return None
        return track, clip, incoming

    def _add_transition_after_selected_clip(self) -> None:
        pair = self._next_clip_for_transition()
        if pair is None:
            self.statusBar().showMessage(
                "Selecciona un clip visual seguido de otro clip contiguo en la misma pista.",
                5000,
            )
            return
        _track, outgoing, incoming = pair
        minimum = 1.0 / self._editor.document.frame_rate
        maximum = min(outgoing.duration, incoming.duration, 10.0) - minimum
        duration, accepted = QInputDialog.getDouble(
            self, "Disolución cruzada", "Duración de la transición (segundos):",
            min(0.5, maximum), minimum, maximum, 2,
        )
        if not accepted:
            return
        try:
            transition = self._editor.add_transition(outgoing.clip_id, incoming.clip_id, duration)
        except (TypeError, ValueError, TimelineEditError) as exc:
            self.statusBar().showMessage(f"No se pudo crear la transición: {exc}", 5000)
            return
        self._selected_transition_id = transition.transition_id
        self._playhead_seconds = outgoing.timeline_end - duration / 2.0
        self._invalidate_timeline_preview()
        self._refresh_timeline()
        self.statusBar().showMessage("Disolución cruzada añadida.", 3500)

    def _select_timeline_transition(self, transition_id: str) -> None:
        transition = next(
            (item for item in self._editor.document.transitions if item.transition_id == transition_id),
            None,
        )
        if transition is None:
            self._selected_transition_id = ""
            self._refresh_timeline()
            return
        self._selected_transition_id = transition_id
        self._selected_clip_id = transition.from_clip_id
        self._selected_clip_ids = {
            transition.from_clip_id, transition.to_clip_id,
        }
        outgoing = self._find_clip(transition.from_clip_id)[1]
        if outgoing is not None:
            self._playhead_seconds = outgoing.timeline_end - transition.duration_seconds / 2.0
        self._refresh_timeline()

    def _edit_selected_transition(self) -> None:
        transition = next(
            (item for item in self._editor.document.transitions if item.transition_id == self._selected_transition_id),
            None,
        )
        if transition is None:
            return
        outgoing = self._find_clip(transition.from_clip_id)[1]
        incoming = self._find_clip(transition.to_clip_id)[1]
        if outgoing is None or incoming is None:
            return
        minimum = 1.0 / self._editor.document.frame_rate
        maximum = min(outgoing.duration, incoming.duration, 10.0) - minimum
        duration, accepted = QInputDialog.getDouble(
            self, "Duración de la transición", "Duración en segundos:",
            transition.duration_seconds, minimum, maximum, 2,
        )
        if not accepted:
            return
        try:
            self._editor.update_transition(transition.transition_id, duration)
        except (TypeError, ValueError, TimelineEditError) as exc:
            self.statusBar().showMessage(f"No se pudo actualizar la transición: {exc}", 5000)
            return
        self._invalidate_timeline_preview()
        self._refresh_timeline()
        self.statusBar().showMessage("Duración de la transición actualizada.", 3500)

    def _remove_selected_transition(self) -> None:
        if not self._selected_transition_id:
            return
        try:
            self._editor.remove_transition(self._selected_transition_id)
        except (TypeError, ValueError, TimelineEditError) as exc:
            self.statusBar().showMessage(f"No se pudo quitar la transición: {exc}", 5000)
            return
        self._selected_transition_id = ""
        self._invalidate_timeline_preview()
        self._refresh_timeline()
        self.statusBar().showMessage("Transición eliminada; clips restaurados.", 3500)

    def _move_clip(self, clip_id: str, timeline_start: float, target_track_id: str) -> None:
        try:
            self._editor.move_clip(clip_id, timeline_start, target_track_id=target_track_id)
        except (ValueError, TimelineEditError) as exc:
            self.statusBar().showMessage(f"No se pudo mover el clip: {exc}", 5000)
            return
        self._invalidate_timeline_preview()
        self._refresh_timeline()

    def _selected_clip_ids_for_edit(self) -> tuple[str, ...]:
        if self._selected_clip_ids:
            return tuple(self._selected_clip_ids)
        return (self._selected_clip_id,) if self._selected_clip_id else ()

    def _copy_selected_clips(self) -> None:
        clip_ids = self._selected_clip_ids_for_edit()
        if not clip_ids:
            self.statusBar().showMessage("Selecciona uno o más clips para copiar.", 3500)
            return
        try:
            self._clipboard_clips = self._editor.copy_clips(clip_ids)
        except (ValueError, TimelineEditError) as exc:
            self.statusBar().showMessage(str(exc), 4500)
            return
        self.statusBar().showMessage(
            f"{len(self._clipboard_clips)} clip(s) copiados.", 2500,
        )
        self._refresh_edit_actions()

    def _paste_selected_clips(self) -> None:
        if not self._clipboard_clips:
            self.statusBar().showMessage("El portapapeles de Riluma está vacío.", 3000)
            return
        try:
            pasted = self._editor.paste_clips(
                self._clipboard_clips, self._playhead_seconds,
            )
        except (ValueError, TimelineEditError) as exc:
            self.statusBar().showMessage(str(exc), 4500)
            return
        self._selected_clip_ids = {clip.clip_id for clip in pasted}
        self._selected_clip_id = min(
            pasted, key=lambda item: (item.timeline_start, item.clip_id)
        ).clip_id
        self._playhead_seconds = min(clip.timeline_start for clip in pasted)
        self._invalidate_timeline_preview()
        self._refresh_timeline()
        self.statusBar().showMessage(f"{len(pasted)} clip(s) pegados.", 3000)

    def _duplicate_selected_clips(self) -> None:
        clip_ids = self._selected_clip_ids_for_edit()
        if not clip_ids:
            self.statusBar().showMessage("Selecciona clips para duplicar.", 3000)
            return
        try:
            copied = self._editor.copy_clips(clip_ids)
            paste_start = max(clip.timeline_end for clip in copied)
            pasted = self._editor.paste_clips(copied, paste_start)
        except (ValueError, TimelineEditError) as exc:
            self.statusBar().showMessage(str(exc), 4500)
            return
        self._selected_clip_ids = {clip.clip_id for clip in pasted}
        self._selected_clip_id = min(
            pasted, key=lambda item: (item.timeline_start, item.clip_id)
        ).clip_id
        self._playhead_seconds = min(clip.timeline_start for clip in pasted)
        self._invalidate_timeline_preview()
        self._refresh_timeline()
        self.statusBar().showMessage(f"{len(pasted)} clip(s) duplicados.", 3000)

    def _group_selected_clips(self) -> None:
        clip_ids = self._selected_clip_ids_for_edit()
        if not clip_ids:
            self.statusBar().showMessage("Selecciona al menos dos clips para agrupar.", 3000)
            return
        try:
            grouped = self._editor.group_clips(clip_ids)
        except (ValueError, TimelineEditError) as exc:
            self.statusBar().showMessage(str(exc), 4500)
            return
        self._selected_clip_ids = {clip.clip_id for clip in grouped}
        if self._selected_clip_id not in self._selected_clip_ids:
            self._selected_clip_id = grouped[0].clip_id
        self._refresh_timeline()
        self.statusBar().showMessage(f"{len(grouped)} clips agrupados.", 3000)

    def _ungroup_selected_clips(self) -> None:
        clip_ids = self._selected_clip_ids_for_edit()
        if not clip_ids:
            return
        try:
            ungrouped = self._editor.ungroup_clips(clip_ids)
        except (ValueError, TimelineEditError) as exc:
            self.statusBar().showMessage(str(exc), 4500)
            return
        self._selected_clip_ids = {clip.clip_id for clip in ungrouped}
        self._refresh_timeline()
        self.statusBar().showMessage(f"{len(ungrouped)} clips desagrupados.", 3000)

    def _delete_selected_clips(self) -> None:
        clip_ids = self._selected_clip_ids_for_edit()
        if not clip_ids:
            return
        try:
            removed = self._editor.remove_clips(clip_ids)
        except (ValueError, TimelineEditError) as exc:
            self.statusBar().showMessage(str(exc), 4500)
            return
        self._selected_clip_ids.clear()
        self._selected_clip_id = ""
        self._invalidate_timeline_preview()
        self._refresh_timeline()
        self.statusBar().showMessage(f"{len(removed)} clip(s) eliminados.", 3000)

    def _paste_clips_with_insert(self) -> None:
        if not self._clipboard_clips:
            self.statusBar().showMessage("El portapapeles de Riluma está vacío.", 3000)
            return
        try:
            inserted = self._editor.insert_clips_ripple(
                self._clipboard_clips, self._playhead_seconds,
            )
        except (ValueError, TimelineEditError) as exc:
            self.statusBar().showMessage(str(exc), 5000)
            return
        self._selected_clip_ids = {clip.clip_id for clip in inserted}
        self._selected_clip_id = min(
            inserted, key=lambda item: (item.timeline_start, item.clip_id)
        ).clip_id
        self._playhead_seconds = min(clip.timeline_start for clip in inserted)
        self._invalidate_timeline_preview()
        self._refresh_timeline()
        self.statusBar().showMessage(
            f"{len(inserted)} clip(s) pegados con inserción multipista.",
            3500,
        )

    def _paste_clips_overwrite(self) -> None:
        if not self._clipboard_clips:
            self.statusBar().showMessage("El portapapeles de Riluma está vacío.", 3000)
            return
        try:
            inserted = self._editor.overwrite_clips(
                self._clipboard_clips, self._playhead_seconds,
            )
        except (ValueError, TimelineEditError) as exc:
            self.statusBar().showMessage(str(exc), 5000)
            return
        self._selected_clip_ids = {clip.clip_id for clip in inserted}
        self._selected_clip_id = min(
            inserted, key=lambda item: (item.timeline_start, item.clip_id)
        ).clip_id
        self._playhead_seconds = min(clip.timeline_start for clip in inserted)
        self._invalidate_timeline_preview()
        self._refresh_timeline()
        self.statusBar().showMessage(
            f"{len(inserted)} clip(s) pegados sobrescribiendo sus intervalos.",
            3500,
        )

    def _ripple_delete_selected_clips(self) -> None:
        clip_ids = self._selected_clip_ids_for_edit()
        if not clip_ids:
            self.statusBar().showMessage("Selecciona clips de una misma pista para Ripple Delete.", 3500)
            return
        try:
            removed = self._editor.ripple_delete_clips(clip_ids)
        except (ValueError, TimelineEditError) as exc:
            self.statusBar().showMessage(str(exc), 5000)
            return
        self._selected_clip_ids.clear()
        self._selected_clip_id = ""
        self._invalidate_timeline_preview()
        self._refresh_timeline()
        self.statusBar().showMessage(
            f"Ripple Delete: {len(removed)} clip(s) eliminados y huecos cerrados.",
            4000,
        )

    def _move_clips(self, clip_ids: list[str], delta_seconds: float) -> None:
        try:
            self._editor.move_clips(clip_ids, delta_seconds)
        except (ValueError, TimelineEditError) as exc:
            self.statusBar().showMessage(str(exc), 4500)
            self._refresh_timeline()
            return
        self._invalidate_timeline_preview()
        self._refresh_timeline()

    def _move_clips_between_tracks(
        self,
        clip_ids: list[str],
        delta_seconds: float,
        anchor_clip_id: str,
        target_track_id: str,
    ) -> None:
        try:
            self._editor.move_clips_between_tracks(
                clip_ids,
                delta_seconds,
                anchor_clip_id=anchor_clip_id,
                target_track_id=target_track_id,
            )
        except (ValueError, TimelineEditError) as exc:
            self.statusBar().showMessage(str(exc), 4500)
            self._refresh_timeline()
            return
        self._invalidate_timeline_preview()
        self._refresh_timeline()

    def _refresh_edit_actions(self) -> None:
        if not hasattr(self, "edit_actions"):
            return
        selected = self._selected_clip_ids_for_edit()
        selected_clips = [
            self._find_clip(clip_id)[1]
            for clip_id in selected
            if self._find_clip(clip_id)[1] is not None
        ]
        has_selection = bool(selected_clips)
        grouped = any(clip.group_id for clip in selected_clips)
        transition_clip_ids = {
            clip_id
            for transition in self._editor.document.transitions
            for clip_id in (transition.from_clip_id, transition.to_clip_id)
        }
        selection_has_transition = any(
            clip.clip_id in transition_clip_ids for clip in selected_clips
        )
        same_track = len({
            self._find_clip(clip.clip_id)[0].track_id
            for clip in selected_clips
            if self._find_clip(clip.clip_id)[0] is not None
        }) == 1
        self.edit_actions["copy"].setEnabled(has_selection and not selection_has_transition)
        self.edit_actions["delete"].setEnabled(has_selection)
        self.edit_actions["duplicate"].setEnabled(has_selection and not selection_has_transition)
        self.edit_actions["group"].setEnabled(
            len(selected_clips) >= 2 and not selection_has_transition
        )
        self.edit_actions["ungroup"].setEnabled(grouped)
        self.edit_actions["ripple_delete"].setEnabled(
            has_selection and same_track and not selection_has_transition
        )
        has_clipboard = bool(self._clipboard_clips)
        self.edit_actions["paste"].setEnabled(has_clipboard)
        self.edit_actions["paste_insert"].setEnabled(has_clipboard)
        self.edit_actions["paste_overwrite"].setEnabled(has_clipboard)
        has_selected_asset = any(
            asset.asset_id == self._selected_asset_id
            for asset in self._editor.document.assets
        )
        self.edit_actions["insert"].setEnabled(has_selected_asset)
        self.edit_actions["overwrite"].setEnabled(has_selected_asset)
        self.edit_actions["ripple_delete_global"].setEnabled(
            has_selection and not selection_has_transition
        )

    def _trim_clip(self, clip_id: str, source_start: float, source_end: float) -> None:
        try:
            self._editor.trim_clip(clip_id, source_start, source_end)
        except (ValueError, TimelineEditError) as exc:
            self.statusBar().showMessage(f"No se pudo recortar el clip: {exc}", 5000)
            return
        self._invalidate_timeline_preview()
        self._refresh_timeline()

    def _seek_timeline(self, seconds: float) -> None:
        self._playhead_seconds = max(0.0, float(seconds))
        if self._live_compositor_mode and self._live_compositor is not None:
            self._live_compositor.seek(self._playhead_seconds)
            self._refresh_timeline()
            return
        if self._preview_mode and self.player is not None:
            self.player.setPosition(int(self._playhead_seconds * 1000))
            self._refresh_timeline()
            return
        _track, clip = self._clip_at_playhead()
        if clip is not None:
            self._selected_clip_id = clip.clip_id
            asset = next((item for item in self._editor.document.assets if item.asset_id == clip.asset_id), None)
            if asset is not None and asset.media_type == "image":
                was_playing_images = self._image_playback_timer.isActive()
                if was_playing_images:
                    self._playing_clip_id = clip.clip_id
                else:
                    if self.player is not None:
                        self.player.pause()
                    self._playing_clip_id = ""
                    self.play_button.setText("▶")
                self._show_asset_preview(asset)
            elif asset is not None:
                self._image_playback_timer.stop()
                if self._active_media_path != asset.path:
                    if self.player is not None:
                        self.player.pause()
                    self._playing_clip_id = ""
                    self.play_button.setText("▶")
                    self._show_asset_preview(asset)
                if self.player is not None:
                    self._playing_clip_id = clip.clip_id
                    local_time = self._playhead_seconds - clip.timeline_start
                    source_time = clip.source_position_at_elapsed(local_time)
                    self.player.setPlaybackRate(clip.speed_rate_at_elapsed(local_time))
                    self.player.setPosition(int(source_time * 1000))
        self._refresh_timeline()

    def _clip_at_playhead(self) -> tuple[TimelineTrack | None, TimelineClip | None]:
        video_tracks = sorted(
            (track for track in self._editor.document.tracks if track.kind == "video"),
            key=lambda item: item.order,
        )
        for track in video_tracks:
            for clip in track.clips:
                if clip.enabled and clip.timeline_start <= self._playhead_seconds < clip.timeline_end:
                    return track, clip
        return None, None

    def _selected_clip(self) -> TimelineClip | None:
        _track, clip = self._find_clip(self._selected_clip_id)
        return clip

    def _split_selected_clip(self) -> None:
        clip = self._selected_clip()
        if clip is None:
            self.statusBar().showMessage("Selecciona un clip para dividirlo.", 3500)
            return
        try:
            self._editor.split_clip(clip.clip_id, self._playhead_seconds)
        except (ValueError, TimelineEditError) as exc:
            self.statusBar().showMessage(str(exc), 4000)
            return
        self._invalidate_timeline_preview()
        self._refresh_timeline()

    def _remove_selected_clip(self) -> None:
        self._delete_selected_clips()

    def _undo(self) -> None:
        selected_clip_id = self._selected_clip_id
        if self._editor.undo():
            self._invalidate_timeline_preview()
            if self._find_clip(selected_clip_id)[1] is None:
                self._selected_clip_id = ""
            self._refresh_timeline()

    def _redo(self) -> None:
        selected_clip_id = self._selected_clip_id
        if self._editor.redo():
            self._invalidate_timeline_preview()
            if self._find_clip(selected_clip_id)[1] is None:
                self._selected_clip_id = ""
            self._refresh_timeline()

    def _refresh_timeline(self) -> None:
        self._update_monitor_scene_rect()
        if (
            self._live_compositor_mode
            and self._live_compositor is not None
            and self._live_compositor.document != self._editor.document
        ):
            self._live_compositor.set_document(
                self._editor.document,
                position_seconds=self._playhead_seconds,
            )
        known_clip_ids = {
            clip.clip_id
            for track in self._editor.document.tracks
            for clip in track.clips
        }
        self._selected_clip_ids.intersection_update(known_clip_ids)
        if self._selected_clip_id not in self._selected_clip_ids:
            self._selected_clip_id = next(iter(self._selected_clip_ids), "")
        self.timeline.set_state(
            self._editor.document, self._selected_clip_id,
            self._playhead_seconds,
            float(self.zoom_slider.value()) if hasattr(self, "zoom_slider") else 30.0,
            selected_clip_ids=self._selected_clip_ids,
        )
        if not any(
            marker.marker_id == self._selected_marker_id
            for marker in self._editor.document.markers
        ):
            self._selected_marker_id = ""
        self.timeline.set_selected_marker(self._selected_marker_id)
        if not any(
            transition.transition_id == self._selected_transition_id
            for transition in self._editor.document.transitions
        ):
            self._selected_transition_id = ""
        self.timeline.set_selected_transition(self._selected_transition_id)
        if hasattr(self, "delete_marker_button"):
            self.delete_marker_button.setEnabled(bool(self._selected_marker_id))
        self.undo_button.setEnabled(self._editor.can_undo)
        self.redo_button.setEnabled(self._editor.can_redo)
        self.split_button.setEnabled(self._selected_clip() is not None)
        self.remove_button.setEnabled(self._selected_clip() is not None)
        selected_clip = self._selected_clip()
        selected_asset = (
            next((item for item in self._editor.document.assets if item.asset_id == selected_clip.asset_id), None)
            if selected_clip is not None else None
        )
        has_selected_text = bool(
            selected_asset is not None and selected_asset.media_type == "text"
        )
        selected_track = (
            self._find_clip(selected_clip.clip_id)[0]
            if selected_clip is not None else None
        )
        has_selected_subtitle = bool(
            has_selected_text and selected_track is not None
            and selected_track.kind == "subtitle"
        )
        for text_button_name in (
            "edit_text_button", "text_tool_edit_button",
            "inspector_edit_text_button",
        ):
            text_button = getattr(self, text_button_name, None)
            if text_button is not None:
                text_button.setEnabled(has_selected_text)
        if hasattr(self, "subtitle_tool_edit_button"):
            self.subtitle_tool_edit_button.setEnabled(has_selected_subtitle)
        if hasattr(self, "add_transition_button"):
            self.add_transition_button.setEnabled(
                not self._selected_transition_id
                and self._next_clip_for_transition() is not None
            )
            has_selected_transition = bool(self._selected_transition_id)
            self.edit_transition_button.setEnabled(has_selected_transition)
            self.remove_transition_button.setEnabled(has_selected_transition)
            if hasattr(self, "transition_tool_add_button"):
                self.transition_tool_add_button.setEnabled(
                    self._next_clip_for_transition() is not None
                )
            if hasattr(self, "transition_tool_edit_button"):
                self.transition_tool_edit_button.setEnabled(has_selected_transition)
                self.transition_tool_remove_button.setEnabled(has_selected_transition)
        duration = self._editor.document.duration
        self.time_label.setText(f"{self._format_time(self._playhead_seconds)}  /  {self._format_time(duration)}")
        self.project_label.setText(self._editor.document.name)
        self._refresh_asset_list()
        self._refresh_transform_inspector()
        self._refresh_edit_actions()

    @staticmethod
    def _format_time(seconds: float) -> str:
        total_frames = max(0, int(round(float(seconds) * 30)))
        hours, remainder = divmod(total_frames // 30, 3600)
        minutes, whole_seconds = divmod(remainder, 60)
        frames = total_frames % 30
        return f"{hours:02d}:{minutes:02d}:{whole_seconds:02d}.{frames:02d}"

    def _zoom_changed(self, value: int) -> None:
        self._refresh_timeline()

    def _toggle_playback(self) -> None:
        if self._live_compositor_mode and self._live_compositor is not None:
            if self._live_compositor.is_playing:
                self._live_compositor.pause()
                self.play_button.setText("▶")
            else:
                self._live_compositor.play()
                self.play_button.setText("Ⅱ")
            return
        if self._preview_mode and self.player is not None:
            if self.player.playbackState() == QMediaPlayer.PlaybackState.PlayingState:
                self.player.pause()
                self.play_button.setText("▶")
                return
            if self._playhead_seconds >= self._editor.document.duration:
                self._playhead_seconds = 0.0
            self.player.setPosition(int(self._playhead_seconds * 1000))
            self.preview_stack.setCurrentWidget(self.video_widget)
            self.player.play()
            self.play_button.setText("Ⅱ")
            return
        if self._image_playback_timer.isActive():
            self._image_playback_timer.stop()
            self._playing_clip_id = ""
            self.play_button.setText("▶")
            return
        if self.player is not None and self.player.playbackState() == QMediaPlayer.PlaybackState.PlayingState:
            self.player.pause()
            self.play_button.setText("▶")
            return
        track, clip = self._clip_at_playhead()
        if clip is None:
            clip = self._selected_clip()
        if clip is None:
            self.statusBar().showMessage("Coloca el cursor sobre un clip para reproducir.", 3500)
            return
        asset = next((item for item in self._editor.document.assets if item.asset_id == clip.asset_id), None)
        if asset is None:
            return
        if asset.media_type != "image" and self.player is None:
            self.statusBar().showMessage("Instala PySide6-Addons para habilitar la reproducción.", 5000)
            return
        self._play_clip(clip)

    def _play_clip(self, clip: TimelineClip) -> None:
        self._preview_mode = False
        self.preview_button.setText("Previsualizar montaje")
        asset = next((item for item in self._editor.document.assets if item.asset_id == clip.asset_id), None)
        if asset is None or not Path(asset.path).is_file():
            self.statusBar().showMessage("El clip no tiene una fuente reproducible.", 3500)
            return
        self._playing_clip_id = clip.clip_id
        if asset.media_type == "image":
            if self.player is not None:
                self.player.pause()
            self._active_media_path = ""
            self._show_asset_preview(asset)
            self._playhead_seconds = clip.timeline_start
            self._image_playback_timer.start()
            self.play_button.setText("Ⅱ")
            self._refresh_timeline()
            return
        if self.player is None:
            self._playing_clip_id = ""
            self.statusBar().showMessage("Instala PySide6-Addons para habilitar la reproducción.", 5000)
            return
        self._image_playback_timer.stop()
        self._playhead_seconds = clip.timeline_start
        if self._active_media_path != asset.path:
            self.player.setSource(QUrl.fromLocalFile(asset.path))
            self._active_media_path = asset.path
        self._set_monitor_source(
            "video",
            asset.width or self._editor.document.width,
            asset.height or self._editor.document.height,
            asset_id=asset.asset_id,
        )
        self.preview_stack.setCurrentWidget(self.video_widget)
        self.player.setPosition(int(clip.source_start * 1000))
        self._refresh_transform_inspector()
        self.player.play()
        self.play_button.setText("Ⅱ")

    def _on_player_position(self, position_ms: int) -> None:
        if self._preview_mode:
            self._playhead_seconds = min(
                self._editor.document.duration, max(0.0, position_ms / 1000.0),
            )
            self.timeline.set_state(
                self._editor.document, self._selected_clip_id, self._playhead_seconds,
                float(self.zoom_slider.value()),
            )
            self.time_label.setText(
                f"{self._format_time(self._playhead_seconds)}  /  "
                f"{self._format_time(self._editor.document.duration)}"
            )
            self._refresh_transform_inspector()
            return
        clip = self._selected_playing_clip()
        if clip is None:
            return
        source_time = position_ms / 1000.0
        if source_time >= clip.source_end - 0.025:
            self._advance_playback(clip)
            return
        local_time = clip.timeline_time_at_source_offset(
            source_time - clip.source_start
        )
        self._playhead_seconds = max(0.0, clip.timeline_start + local_time)
        if self.player is not None:
            self.player.setPlaybackRate(clip.speed_rate_at_elapsed(local_time))
        self.timeline.set_state(
            self._editor.document, clip.clip_id, self._playhead_seconds,
            float(self.zoom_slider.value()),
        )
        self.time_label.setText(
            f"{self._format_time(self._playhead_seconds)}  /  "
            f"{self._format_time(self._editor.document.duration)}"
        )
        self._refresh_transform_inspector()

    def _selected_playing_clip(self) -> TimelineClip | None:
        _track, clip = self._find_clip(self._playing_clip_id)
        return clip

    def _advance_image_frame(self) -> None:
        clip = self._selected_playing_clip()
        if clip is None:
            self._image_playback_timer.stop()
            self._playing_clip_id = ""
            self.play_button.setText("▶")
            return
        next_position = self._playhead_seconds + self._image_playback_timer.interval() / 1000.0
        if next_position >= clip.timeline_end:
            self._image_playback_timer.stop()
            self._advance_playback(clip)
            return
        self._playhead_seconds = next_position
        self.timeline.set_state(
            self._editor.document, clip.clip_id, self._playhead_seconds,
            float(self.zoom_slider.value()),
        )
        self.time_label.setText(
            f"{self._format_time(self._playhead_seconds)}  /  "
            f"{self._format_time(self._editor.document.duration)}"
        )
        self._refresh_transform_inspector()

    def _advance_playback(self, current: TimelineClip) -> None:
        if self._playing_clip_id != current.clip_id:
            return
        self._image_playback_timer.stop()
        self._playing_clip_id = ""
        track, _clip = self._find_clip(current.clip_id)
        following = sorted(
            (item for item in track.clips if item.timeline_start >= current.timeline_end - 0.05),
            key=lambda item: item.timeline_start,
        ) if track is not None else []
        if following:
            self._playhead_seconds = following[0].timeline_start
            self._play_clip(following[0])
            return
        if self.player is not None:
            self.player.pause()
        self.play_button.setText("▶")
        self._playhead_seconds = current.timeline_end
        self._refresh_timeline()

    def _on_media_status(self, status) -> None:
        if QMediaPlayer is None or status != QMediaPlayer.MediaStatus.EndOfMedia:
            return
        if self._preview_mode:
            self._playhead_seconds = self._editor.document.duration
            self.play_button.setText("▶")
            self._refresh_timeline()
            return
        current = self._selected_playing_clip()
        if current is not None and self.player is not None:
            source_time = self.player.position() / 1000.0
            if source_time >= current.source_end - 0.05:
                self._advance_playback(current)

    def _on_player_error(self, _error) -> None:
        if self.player is not None:
            self.statusBar().showMessage(
                f"No se pudo reproducir el medio: {self.player.errorString()}", 6000,
            )
        self.play_button.setText("▶")

    def _new_project(self) -> None:
        if self._live_compositor_mode:
            self._stop_live_timeline_monitor()
        self._invalidate_timeline_preview()
        self._image_playback_timer.stop()
        if self.player is not None:
            self.player.stop()
        self._editor = TimelineEditor(TimelineDocument.empty("Proyecto sin título"))
        self._color_before_preview = False
        self._preview_refresh_pending = False
        self._project_path = None
        self._selected_clip_id = ""
        self._selected_clip_ids.clear()
        self._clipboard_clips = ()
        self._selected_asset_id = ""
        self._selected_marker_id = ""
        self._playhead_seconds = 0.0
        self._saved_session_signature = ""
        self._last_autosave_signature = ""
        self._playing_clip_id = ""
        self._refresh_timeline()
        self._saved_session_signature = self._session_signature()
        self.statusBar().showMessage("Nuevo proyecto", 3000)

    def _open_project(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Abrir proyecto Riluma", str(Path.home() / "Riluma"),
            "Proyectos Riluma (*.riluma.json);;Todos los archivos (*)",
        )
        if not path:
            return
        try:
            loaded = self._project_service.load_document(path, valid_option_keys=set())
            document = TimelineDocument.from_payload(loaded.timeline)
        except (OSError, ValueError, RuntimeError) as exc:
            QMessageBox.critical(self, "No se pudo abrir el proyecto", str(exc))
            return
        if self._live_compositor_mode:
            self._stop_live_timeline_monitor()
        self._invalidate_timeline_preview()
        self._image_playback_timer.stop()
        if self.player is not None:
            self.player.stop()
        self._playing_clip_id = ""
        self._active_media_path = ""
        self._editor = TimelineEditor(document)
        self._color_before_preview = False
        self._preview_refresh_pending = False
        self._project_path = Path(path).expanduser().resolve(strict=False)
        self._selected_clip_id = ""
        self._selected_clip_ids.clear()
        self._clipboard_clips = ()
        self._selected_asset_id = ""
        self._selected_marker_id = ""
        self._playhead_seconds = 0.0
        self._apply_editor_state(loaded.data.get("editor_state", {}))
        self._saved_session_signature = ""
        self._last_autosave_signature = ""
        self._refresh_timeline()
        self._saved_session_signature = self._session_signature()
        QTimer.singleShot(
            0,
            lambda: setattr(
                self,
                "_saved_session_signature",
                self._session_signature(),
            ),
        )
        self.statusBar().showMessage(f"Proyecto abierto: {self._project_path.name}", 5000)

    def _save_project(self) -> None:
        if self._project_path is None:
            path, _ = QFileDialog.getSaveFileName(
                self, "Guardar proyecto Riluma",
                str(Path.home() / "Riluma" / f"{self._editor.document.name}.riluma.json"),
                "Proyectos Riluma (*.riluma.json)",
            )
            if not path:
                return
            self._project_path = Path(path).expanduser().resolve(strict=False)
        document = self._editor.document
        state = self._project_state()
        try:
            self._project_service.save_document(
                self._project_path,
                state,
                base_dir=self._project_path.parent,
                relative_paths=True,
            )
        except (OSError, ValueError, RuntimeError) as exc:
            QMessageBox.critical(self, "No se pudo guardar el proyecto", str(exc))
            return
        self._saved_session_signature = self._session_signature()
        self._last_autosave_signature = ""
        self.statusBar().showMessage(f"Proyecto guardado: {self._project_path.name}", 5000)

    def _open_ai_generator(self) -> None:
        from .main import RilumaWindow

        self._generator_window = RilumaWindow()
        self._generator_window.show()
        self._generator_window.raise_()
        self._generator_window.activateWindow()

    def _start_live_timeline_monitor(self) -> None:
        if self._render_worker is not None and self._render_worker.isRunning():
            self.statusBar().showMessage("Espera a que termine la exportación.", 4000)
            return
        document = self._editor.document
        if document.duration <= 0:
            self.statusBar().showMessage("La línea de tiempo está vacía.", 3500)
            return
        if _document_requires_rendered_preview(document):
            self.statusBar().showMessage(
                "El color y los efectos se muestran mediante la previsualización renderizada para conservar los ajustes.",
                5000,
            )
            self._prepare_timeline_preview()
            return
        if self._live_compositor is None or self.video_widget is None:
            self.statusBar().showMessage(
                "El monitor multipista requiere Qt Multimedia (PySide6-Addons).",
                6000,
            )
            return
        if self._preview_worker is not None and self._preview_worker.isRunning():
            self._cancel_timeline_preview()
            self.statusBar().showMessage(
                "Se está cancelando la previsualización anterior. Vuelve a activar el monitor cuando termine.",
                5000,
            )
            return
        if self.player is not None:
            self.player.pause()
            self.player.setSource(QUrl())
        self._active_media_path = ""
        self._image_playback_timer.stop()
        self._playing_clip_id = ""
        if self._preview_mode:
            self._clear_preview_cache()
        self._preview_mode = False
        self._live_compositor_mode = True
        if self.image_item is not None:
            self.image_item.setVisible(False)
        if self.video_item is not None:
            self.video_item.setVisible(False)
        self._monitor_source_type = "composite"
        self._monitor_asset_id = ""
        self._live_compositor.set_document(
            document,
            position_seconds=self._playhead_seconds,
        )
        self._live_compositor.pause()
        self.preview_stack.setCurrentWidget(self.video_widget)
        self.preview_button.setText("Monitor multipista en vivo")
        self.preview_note.setText("Composición de vídeo y audio · capas sincronizadas")
        self.play_button.setText("▶")
        self.transform_overlay.set_state(
            "", None, document.width, document.height, enabled=False,
        )
        self._refresh_transform_inspector()
        self.statusBar().showMessage(
            "Monitor multipista en vivo listo. Reproduce para ver todas las pistas sincronizadas.",
            5000,
        )

    def _stop_live_timeline_monitor(self) -> None:
        if self._live_compositor is not None:
            self._live_compositor.stop()
        self._live_compositor_mode = False
        if hasattr(self, "transform_overlay"):
            self.transform_overlay.set_state(
                "", None,
                self._editor.document.width,
                self._editor.document.height,
                enabled=False,
            )

    def _on_live_monitor_position(self, seconds: float) -> None:
        if not self._live_compositor_mode:
            return
        self._playhead_seconds = min(
            self._editor.document.duration, max(0.0, float(seconds)),
        )
        self.timeline.set_state(
            self._editor.document,
            self._selected_clip_id,
            self._playhead_seconds,
            float(self.zoom_slider.value()),
        )
        self.time_label.setText(
            f"{self._format_time(self._playhead_seconds)}  /  "
            f"{self._format_time(self._editor.document.duration)}"
        )
        self._refresh_transform_inspector()

    def _on_live_monitor_finished(self) -> None:
        if not self._live_compositor_mode:
            return
        self._playhead_seconds = self._editor.document.duration
        self.play_button.setText("▶")
        self._refresh_timeline()

    def _document_for_preview(self) -> TimelineDocument:
        document = self._editor.document
        return (
            build_ungraded_document(document)
            if self._color_before_preview else document
        )

    def _prepare_timeline_preview(self) -> None:
        if self.player is None or self.video_item is None:
            self.statusBar().showMessage(
                "Instala PySide6-Addons para reproducir la previsualización.",
                6000,
            )
            return
        if self._render_worker is not None and self._render_worker.isRunning():
            self.statusBar().showMessage("Espera a que termine la exportación.", 4000)
            return
        if self._preview_worker is not None and self._preview_worker.isRunning():
            self.statusBar().showMessage("La previsualización ya se está preparando.", 4000)
            return
        document = self._document_for_preview()
        if document.duration <= 0:
            self.statusBar().showMessage("La línea de tiempo está vacía.", 3500)
            return
        if (
            self._preview_path
            and self._preview_document == document
            and Path(self._preview_path).is_file()
        ):
            self._activate_timeline_preview(self._preview_path)
            return

        self._clear_preview_cache()
        self._preview_temp_dir = tempfile.TemporaryDirectory(prefix="riluma_preview_")
        output_path = Path(self._preview_temp_dir.name) / "montaje-preview.mp4"
        self._preview_progress = QProgressDialog(
            "Actualizando la composición incremental…", "Cancelar", 0, 100, self,
        )
        self._preview_progress.setWindowTitle("Previsualización del montaje")
        self._preview_progress.setWindowModality(Qt.WindowModality.WindowModal)
        self._preview_progress.setMinimumDuration(0)
        self._preview_progress.setAutoClose(False)
        self._preview_progress.setAutoReset(False)
        self._preview_progress.canceled.connect(self._cancel_timeline_preview)

        worker = TimelinePreviewWorker(document, output_path, self)
        worker.progress.connect(self._update_preview_progress)
        worker.completed.connect(self._timeline_preview_completed)
        worker.failed.connect(self._timeline_preview_failed)
        worker.cancelled.connect(self._timeline_preview_cancelled)
        worker.finished.connect(self._timeline_preview_worker_finished)
        self._preview_worker = worker
        self.preview_button.setEnabled(False)
        self.export_button.setEnabled(False)
        self._preview_progress.show()
        worker.start()

    def _activate_timeline_preview(self, preview_path: str) -> None:
        if self._live_compositor_mode:
            self._stop_live_timeline_monitor()
        if self.player is None or self.video_item is None:
            return
        self._image_playback_timer.stop()
        self.player.stop()
        self.player.setSource(QUrl.fromLocalFile(preview_path))
        self._active_media_path = preview_path
        self._preview_path = preview_path
        self._preview_mode = True
        self._playing_clip_id = ""
        self._set_monitor_source(
            "video",
            self._editor.document.width,
            self._editor.document.height,
        )
        self.preview_stack.setCurrentWidget(self.video_widget)
        self._refresh_transform_inspector()
        self.preview_button.setText("Actualizar previsualización")
        self.preview_note.setText(
            "Vista original · sin corrección de color"
            if self._color_before_preview
            else "Montaje completo · color y efectos procesados · bloques en caché"
        )
        self.play_button.setText("▶")
        self.player.setPosition(int(self._playhead_seconds * 1000))
        self.statusBar().showMessage(
            "Monitor compuesto listo. La caché incremental queda disponible para futuras ediciones.",
            6000,
        )

    def _timeline_preview_completed(self, output_path: str) -> None:
        worker = self._preview_worker
        self._close_preview_progress()
        if worker is None or worker.document != self._document_for_preview():
            self.statusBar().showMessage(
                "El montaje cambió durante la preparación; vuelve a generar la previsualización.",
                6000,
            )
            self._clear_preview_cache()
            return
        self._preview_document = worker.document
        self._preview_path = output_path
        self._activate_timeline_preview(output_path)

    def _timeline_preview_failed(self, error: str) -> None:
        self._close_preview_progress()
        self._clear_preview_cache()
        self.statusBar().showMessage("No se pudo preparar la previsualización.", 6000)
        if not self._closing_after_preview:
            QMessageBox.warning(
                self, "Error de previsualización",
                f"No se pudo componer el monitor.\\n\\n{error}",
            )

    def _timeline_preview_cancelled(self) -> None:
        self._close_preview_progress()
        self._clear_preview_cache()
        self.statusBar().showMessage(
            "Previsualización cancelada. El proyecto y sus medios no se modificaron.",
            5000,
        )

    def _cancel_timeline_preview(self) -> None:
        if self._preview_worker is not None and self._preview_worker.isRunning():
            self._preview_worker.cancel()
            self.statusBar().showMessage("Cancelando previsualización…", 4000)

    def _update_preview_progress(self, value: int, message: str) -> None:
        if self._preview_progress is None:
            return
        self._preview_progress.setLabelText(str(message))
        if value >= 0:
            self._preview_progress.setValue(max(0, min(100, int(value))))

    def _close_preview_progress(self) -> None:
        if self._preview_progress is not None:
            self._preview_progress.close()
            self._preview_progress.deleteLater()
            self._preview_progress = None

    def _timeline_preview_worker_finished(self) -> None:
        worker = self._preview_worker
        self._preview_worker = None
        if worker is not None:
            worker.deleteLater()
        self.preview_button.setEnabled(True)
        self.export_button.setEnabled(True)
        if self._closing_after_preview:
            self._closing_after_preview = False
            self._preview_refresh_pending = False
            self.close()
        elif self._preview_refresh_pending:
            self._preview_refresh_pending = False
            QTimer.singleShot(0, self._prepare_timeline_preview)

    def _clear_preview_cache(self) -> None:
        if self._preview_mode and self.player is not None:
            self.player.stop()
            self.player.setSource(QUrl())
            self._active_media_path = ""
        self._preview_mode = False
        self._preview_path = ""
        self._preview_document = None
        if self._preview_temp_dir is not None:
            self._preview_temp_dir.cleanup()
            self._preview_temp_dir = None
        if hasattr(self, "preview_button"):
            self.preview_button.setText("Previsualizar montaje")

    def _invalidate_timeline_preview(self) -> None:
        if self._live_compositor_mode and self._live_compositor is not None:
            self._live_compositor.set_document(
                self._editor.document,
                position_seconds=self._playhead_seconds,
            )
            self.statusBar().showMessage(
                "Composición multipista actualizada en vivo.", 3000,
            )
            return
        if self._preview_worker is not None and self._preview_worker.isRunning():
            self._preview_worker.cancel()
            self.statusBar().showMessage(
                "El montaje cambió; se descartará la previsualización anterior.",
                4500,
            )
            return
        if self._preview_path or self._preview_mode:
            was_previewing_composite = self._preview_mode
            self._clear_preview_cache()
            if was_previewing_composite:
                self.preview_placeholder.setText(
                    "El montaje cambió. Actualiza el monitor; solo se recompondrán los bloques afectados."
                )
                self.preview_stack.setCurrentWidget(self.preview_placeholder)
            self.statusBar().showMessage(
                "Monitor desactualizado. Actualízalo para recomponer los bloques modificados.",
                4500,
            )

    def _export_timeline(self) -> None:
        if self._preview_worker is not None and self._preview_worker.isRunning():
            self.statusBar().showMessage("Espera a que termine la previsualización.", 4000)
            return
        if self._render_worker is not None and self._render_worker.isRunning():
            self.statusBar().showMessage("Ya hay una exportación en curso.", 4000)
            return
        if self._editor.document.duration <= 0:
            QMessageBox.information(
                self, "Línea de tiempo vacía",
                "Añade al menos un clip de vídeo o imagen antes de exportar.",
            )
            return

        default_path = Path.home() / "Riluma" / f"{self._editor.document.name}.mp4"
        selected_path, _filter = QFileDialog.getSaveFileName(
            self,
            "Exportar vídeo",
            str(default_path),
            "Vídeo MP4 (*.mp4)",
        )
        if not selected_path:
            return
        output_path = Path(selected_path).expanduser()
        if output_path.suffix.lower() != ".mp4":
            output_path = output_path.with_suffix(".mp4")

        self._export_progress = QProgressDialog(
            "Preparando composición multipista…", "Cancelar", 0, 100, self,
        )
        self._export_progress.setWindowTitle("Exportando vídeo")
        self._export_progress.setWindowModality(Qt.WindowModality.WindowModal)
        self._export_progress.setMinimumDuration(0)
        self._export_progress.setAutoClose(False)
        self._export_progress.setAutoReset(False)
        self._export_progress.canceled.connect(self._cancel_timeline_export)

        worker = TimelineRenderWorker(self._editor.document, output_path, self)
        worker.progress.connect(self._update_export_progress)
        worker.completed.connect(self._timeline_export_completed)
        worker.failed.connect(self._timeline_export_failed)
        worker.cancelled.connect(self._timeline_export_cancelled)
        worker.finished.connect(self._timeline_render_worker_finished)
        self._render_worker = worker
        self.export_button.setEnabled(False)
        self._export_progress.show()
        worker.start()

    def _cancel_timeline_export(self) -> None:
        if self._render_worker is not None and self._render_worker.isRunning():
            self._render_worker.cancel()
            self.statusBar().showMessage("Cancelando exportación…", 4000)

    def _update_export_progress(self, value: int, message: str) -> None:
        if self._export_progress is None:
            return
        self._export_progress.setLabelText(str(message))
        if value >= 0:
            self._export_progress.setValue(max(0, min(100, int(value))))

    def _close_export_progress(self) -> None:
        if self._export_progress is not None:
            self._export_progress.close()
            self._export_progress.deleteLater()
            self._export_progress = None
        self.export_button.setEnabled(True)

    def _timeline_export_completed(self, output_path: str) -> None:
        self._close_export_progress()
        self.statusBar().showMessage(f"Vídeo exportado: {Path(output_path).name}", 8000)
        if not self._closing_after_render:
            QMessageBox.information(
                self, "Exportación terminada",
                f"El vídeo se exportó correctamente:\\n{output_path}",
            )

    def _timeline_export_failed(self, error: str) -> None:
        self._close_export_progress()
        self.statusBar().showMessage("La exportación no se pudo completar.", 6000)
        if not self._closing_after_render:
            QMessageBox.critical(
                self, "Error al exportar",
                f"No se pudo generar el vídeo.\\n\\n{error}",
            )

    def _timeline_export_cancelled(self) -> None:
        self._close_export_progress()
        self.statusBar().showMessage("Exportación cancelada. No se publicó un archivo parcial.", 6000)

    def _timeline_render_worker_finished(self) -> None:
        worker = self._render_worker
        self._render_worker = None
        if worker is not None:
            worker.deleteLater()
        if self._closing_after_render:
            self._closing_after_render = False
            self.close()

    def closeEvent(self, event) -> None:  # noqa: N802 - Qt API
        if self._render_worker is not None and self._render_worker.isRunning():
            event.ignore()
            self._closing_after_render = True
            if self._export_progress is not None:
                self._export_progress.cancel()
            self._cancel_timeline_export()
            self.statusBar().showMessage("Cerrando después de cancelar la exportación…")
            return
        if self._preview_worker is not None and self._preview_worker.isRunning():
            event.ignore()
            self._closing_after_preview = True
            if self._preview_progress is not None:
                self._preview_progress.cancel()
            self._cancel_timeline_preview()
            self.statusBar().showMessage("Cerrando después de cancelar la previsualización…")
            return
        if hasattr(self, "_autosave_timer"):
            self._autosave_timer.stop()
        self._autosave_project(force=True)
        if (
            self._session_signature()
            == self._saved_session_signature
        ):
            try:
                ProjectRecoveryService.mark_clean_exit(self._clean_marker_path)
            except (OSError, RuntimeError):
                pass
        self._image_playback_timer.stop()
        if self.player is not None:
            self.player.stop()
        if self._live_compositor is not None:
            self._live_compositor.close()
        self._clear_preview_cache()
        event.accept()


__all__ = ["RilumaEditorWindow", "TimelineCanvas"]
