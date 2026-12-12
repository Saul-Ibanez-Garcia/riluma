"""Monitor de composición multipista en vivo con capas Qt independientes."""
from __future__ import annotations

from bisect import bisect_right
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

from PySide6.QtCore import QElapsedTimer, QObject, QTimer, QUrl, Qt, Signal, QSizeF, QPointF
from PySide6.QtGui import (
    QColor, QFont, QPen, QPixmap, QTextCharFormat, QTextCursor, QTextOption, QTransform,
)
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
from PySide6.QtMultimediaWidgets import QGraphicsVideoItem
from PySide6.QtWidgets import QGraphicsPixmapItem, QGraphicsScene, QGraphicsTextItem

from riluma_backend.domain.timeline_models import (
    TimelineAsset,
    TimelineClip,
    TimelineDocument,
    TimelineTrack,
)


@dataclass(frozen=True, slots=True)
class LiveLayerSpec:
    """Una capa visual o de audio que participa en la composición."""

    track: TimelineTrack
    clip: TimelineClip
    asset: TimelineAsset
    visual: bool
    layer_order: int


@dataclass(slots=True)
class _LiveLayer:
    spec: LiveLayerSpec
    item: QGraphicsVideoItem | QGraphicsPixmapItem | QGraphicsTextItem | None
    player: QMediaPlayer | None
    audio_output: QAudioOutput | None
    width: float
    height: float
    active: bool = False


def build_live_layer_specs(document: TimelineDocument) -> tuple[LiveLayerSpec, ...]:
    """Devuelve clips reproducibles en el orden de capas del renderizador."""
    assets = {asset.asset_id: asset for asset in document.assets}
    specs: list[LiveLayerSpec] = []
    for track in sorted(document.tracks, key=lambda item: (item.order, item.track_id)):
        if track.hidden:
            continue
        visual = track.kind in ("video", "overlay", "subtitle")
        audio = track.kind == "audio"
        if not visual and not audio:
            continue
        for clip_index, clip in enumerate(
            sorted(track.clips, key=lambda item: (item.timeline_start, item.clip_id))
        ):
            if not clip.enabled:
                continue
            asset = assets.get(clip.asset_id)
            if asset is None:
                continue
            if visual and asset.media_type not in ("video", "image", "text"):
                continue
            if audio and asset.media_type not in ("audio", "video"):
                continue
            specs.append(
                LiveLayerSpec(track, clip, asset, visual, clip_index)
            )
    return tuple(specs)


class LiveTimelineCompositor(QObject):
    """Sincroniza reproductores por clip y superpone sus gráficos en una escena."""

    position_changed = Signal(float)
    playback_finished = Signal()
    media_error = Signal(str)

    TIMER_INTERVAL_MS = 33
    RESYNC_THRESHOLD_SECONDS = 0.22

    def __init__(self, scene: QGraphicsScene, parent=None) -> None:
        super().__init__(parent)
        self._scene = scene
        self._document = TimelineDocument.empty("Monitor en vivo")
        self._layers: dict[str, _LiveLayer] = {}
        self._active_layer_ids: set[str] = set()
        self._ordered_layer_ids: tuple[str, ...] = ()
        self._layer_start_times: tuple[float, ...] = ()
        self._next_layer_start_index = 0
        self._position = 0.0
        self._clock_origin = 0.0
        self._clock = QElapsedTimer()
        self._playing = False
        self._preview_transforms: dict[str, tuple[float, float, float, float, float, float]] = {}
        self._timer = QTimer(self)
        self._timer.setInterval(self.TIMER_INTERVAL_MS)
        self._timer.timeout.connect(self._tick)

    @property
    def document(self) -> TimelineDocument:
        return self._document

    @property
    def position(self) -> float:
        return self._position_at_clock() if self._playing else self._position

    @property
    def is_playing(self) -> bool:
        return self._playing

    @property
    def duration(self) -> float:
        return self._document.duration

    def set_document(
        self,
        document: TimelineDocument,
        *,
        position_seconds: float | None = None,
    ) -> None:
        if not isinstance(document, TimelineDocument):
            raise TypeError("Se esperaba un documento de línea de tiempo válido.")
        was_playing = self._playing
        current_position = (
            self.position if position_seconds is None else max(0.0, float(position_seconds))
        )
        if document != self._document:
            self._dispose_layers()
            self._document = document
            self._preview_transforms.clear()
            self._create_layers(build_live_layer_specs(document))
        self.seek(current_position, keep_playing=was_playing)

    def _create_layers(self, specs: Iterable[LiveLayerSpec]) -> None:
        for spec in specs:
            clip, asset, track = spec.clip, spec.asset, spec.track
            width = float(asset.width or self._document.width)
            height = float(asset.height or self._document.height)
            item = None
            if spec.visual:
                if asset.media_type == "text":
                    item = QGraphicsTextItem(asset.text_content)
                    item.setFont(QFont(asset.font_family, asset.font_size))
                    item.setDefaultTextColor(QColor(asset.font_color))
                    text_cursor = QTextCursor(item.document())
                    text_cursor.select(QTextCursor.SelectionType.Document)
                    text_format = QTextCharFormat()
                    text_format.setForeground(QColor(asset.font_color))
                    if asset.outline_width > 0:
                        text_format.setTextOutline(
                            QPen(QColor(asset.outline_color), asset.outline_width)
                        )
                    if asset.background_color:
                        background = QColor(asset.background_color)
                        background.setAlpha(140)
                        text_format.setBackground(background)
                    text_cursor.mergeCharFormat(text_format)
                    item.setTextWidth(max(100.0, self._document.width * 0.9))
                    text_option = QTextOption()
                    text_option.setAlignment(
                        Qt.AlignmentFlag.AlignLeft if asset.alignment == "left"
                        else Qt.AlignmentFlag.AlignRight if asset.alignment == "right"
                        else Qt.AlignmentFlag.AlignHCenter
                    )
                    text_option.setWrapMode(QTextOption.WrapMode.WordWrap)
                    item.document().setDefaultTextOption(text_option)
                    bounds = item.boundingRect()
                    width, height = max(1.0, bounds.width()), max(1.0, bounds.height())
                    item.setTransformOriginPoint(bounds.center())
                elif asset.media_type == "image":
                    pixmap = QPixmap(asset.path)
                    if pixmap.isNull():
                        self.media_error.emit(
                            f"No se pudo cargar la imagen de '{Path(asset.path).name}'."
                        )
                        continue
                    item = QGraphicsPixmapItem(pixmap)
                    width, height = float(pixmap.width()), float(pixmap.height())
                    item.setOffset(QPointF(-width / 2.0, -height / 2.0))
                else:
                    item = QGraphicsVideoItem()
                    item.setAspectRatioMode(Qt.AspectRatioMode.KeepAspectRatio)
                    item.setSize(QSizeF(width, height))
                    item.setOffset(QPointF(-width / 2.0, -height / 2.0))
                    item.nativeSizeChanged.connect(
                        lambda size, clip_id=clip.clip_id: self._native_size_changed(
                            clip_id, size
                        )
                    )
                # Menor orden de pista significa una capa visual superior.
                item.setZValue(1_000_000.0 - track.order * 1_000.0 + spec.layer_order)
                if isinstance(item, QGraphicsTextItem):
                    item.setTransformOriginPoint(QPointF(width / 2.0, height / 2.0))
                else:
                    item.setTransformOriginPoint(QPointF(0.0, 0.0))
                item.setVisible(False)
                self._scene.addItem(item)

            self._layers[clip.clip_id] = _LiveLayer(
                spec, item, None, None, width, height,
            )

        self._ordered_layer_ids = tuple(sorted(
            self._layers,
            key=lambda clip_id: (
                self._layers[clip_id].spec.clip.timeline_start,
                clip_id,
            ),
        ))
        self._layer_start_times = tuple(
            self._layers[clip_id].spec.clip.timeline_start
            for clip_id in self._ordered_layer_ids
        )
        self._next_layer_start_index = 0

    def _create_layer_player(self, layer: _LiveLayer) -> QMediaPlayer:
        """Crea el decodificador solo cuando el cabezal entra en el clip."""
        if layer.player is not None:
            return layer.player

        clip = layer.spec.clip
        asset = layer.spec.asset
        player = QMediaPlayer(self)
        audio_output = QAudioOutput(self)
        clip_time = max(0.0, self._position - clip.timeline_start)
        audio_output.setVolume(clip.audio_gain_at(
            clip_time,
            track_volume=layer.spec.track.volume,
            muted=layer.spec.track.muted,
        ))
        player.setAudioOutput(audio_output)
        if isinstance(layer.item, QGraphicsVideoItem):
            player.setVideoOutput(layer.item)
        player.setSource(QUrl.fromLocalFile(asset.path))
        player.setPlaybackRate(clip.playback_rate)
        player.errorOccurred.connect(
            lambda _error, _message, name=Path(asset.path).name:
            self.media_error.emit(f"No se pudo reproducir '{name}'.")
        )
        layer.player = player
        layer.audio_output = audio_output
        return player

    def _release_layer_player(self, layer: _LiveLayer) -> None:
        """Libera el decodificador de un clip que ya salió del intervalo activo."""
        player = layer.player
        audio_output = layer.audio_output
        if player is not None:
            player.stop()
            try:
                player.setVideoOutput(None)
                player.setAudioOutput(None)
                player.setSource(QUrl())
            except (RuntimeError, TypeError):
                pass
            player.deleteLater()
        if audio_output is not None:
            audio_output.deleteLater()
        layer.player = None
        layer.audio_output = None

    def _deactivate_layer(self, clip_id: str) -> None:
        layer = self._layers.get(clip_id)
        if layer is None:
            self._active_layer_ids.discard(clip_id)
            return
        self._release_layer_player(layer)
        if layer.item is not None:
            layer.item.setVisible(False)
        layer.active = False
        self._active_layer_ids.discard(clip_id)

    def _rebuild_active_layers(self, position: float) -> None:
        """Reconstruye el conjunto activo al buscar o cambiar de documento."""
        next_index = bisect_right(self._layer_start_times, position)
        next_active = {
            clip_id
            for clip_id in self._ordered_layer_ids[:next_index]
            if self._layers[clip_id].spec.clip.timeline_end > position
        }
        for clip_id in self._active_layer_ids - next_active:
            self._deactivate_layer(clip_id)
        for clip_id in next_active:
            layer = self._layers[clip_id]
            if layer.item is not None:
                layer.item.setVisible(True)
            if clip_id not in self._active_layer_ids:
                layer.active = False
        self._active_layer_ids = next_active
        self._next_layer_start_index = next_index

    def _advance_active_layers(self, position: float) -> None:
        """Procesa solo nuevos inicios y finales desde el último fotograma."""
        while self._next_layer_start_index < len(self._ordered_layer_ids):
            clip_id = self._ordered_layer_ids[self._next_layer_start_index]
            if self._layer_start_times[self._next_layer_start_index] > position:
                break
            self._next_layer_start_index += 1
            layer = self._layers[clip_id]
            if layer.spec.clip.timeline_end > position:
                self._active_layer_ids.add(clip_id)
                if layer.item is not None:
                    layer.item.setVisible(True)

        for clip_id in tuple(self._active_layer_ids):
            if self._layers[clip_id].spec.clip.timeline_end <= position:
                self._deactivate_layer(clip_id)

    def _native_size_changed(self, clip_id: str, size: QSizeF) -> None:
        layer = self._layers.get(clip_id)
        if layer is None or size.width() <= 0 or size.height() <= 0:
            return
        layer.width = float(size.width())
        layer.height = float(size.height())
        if isinstance(layer.item, QGraphicsVideoItem):
            layer.item.setSize(size)
            layer.item.setOffset(
                QPointF(-layer.width / 2.0, -layer.height / 2.0)
            )
            if layer.active:
                self._apply_visual_transform(layer, self.position)

    def _position_at_clock(self) -> float:
        if not self._playing or not self._clock.isValid():
            return self._position
        elapsed = max(0.0, self._clock.elapsed() / 1000.0)
        return min(self.duration, self._clock_origin + elapsed)

    def _clip_source_time(self, clip: TimelineClip, position: float) -> float:
        elapsed = min(clip.duration, max(0.0, position - clip.timeline_start))
        return clip.source_position_at_elapsed(elapsed)

    def _clip_transform(self, clip: TimelineClip, position: float):
        local_time = min(clip.duration, max(0.0, position - clip.timeline_start))
        values = clip.transform_at(local_time)
        override = self._preview_transforms.get(clip.clip_id)
        if override is None:
            return values
        return values.__class__(
            values.time_seconds,
            override[0], override[1], override[2], override[3],
            override[4], override[5], values.interpolation,
        )

    def _apply_visual_transform(self, layer: _LiveLayer, position: float) -> None:
        item = layer.item
        if item is None:
            return
        transform = self._clip_transform(layer.spec.clip, position)
        project_width = float(self._document.width)
        project_height = float(self._document.height)
        fit = min(
            project_width / max(1.0, layer.width),
            project_height / max(1.0, layer.height),
        )
        item.setTransform(
            QTransform().scale(
                fit * transform.scale_x,
                fit * transform.scale_y,
            )
        )
        item.setRotation(transform.rotation_degrees)
        if isinstance(item, QGraphicsTextItem):
            item.setPos(
                project_width / 2.0 + transform.position_x - layer.width / 2.0,
                project_height / 2.0 + transform.position_y - layer.height / 2.0,
            )
        else:
            item.setPos(
                project_width / 2.0 + transform.position_x,
                project_height / 2.0 + transform.position_y,
            )
        transition = next(
            (
                item for item in self._document.transitions
                if item.to_clip_id == layer.spec.clip.clip_id
            ),
            None,
        )
        transition_opacity = 1.0
        if transition is not None:
            elapsed = position - layer.spec.clip.timeline_start
            transition_opacity = max(
                0.0,
                min(1.0, elapsed / transition.duration_seconds),
            )
        item.setOpacity(transform.opacity * transition_opacity)

    def _ducking_gain_at(self, music_track: TimelineTrack, position: float) -> float:
        """Atenúa música alrededor de clips de voz para reflejar el sidechain en vivo."""
        if music_track.audio_role != "music" or not music_track.ducking_enabled:
            return 1.0
        target_gain = 10.0 ** (-music_track.ducking_attenuation_db / 20.0)
        gain = 1.0
        attack = music_track.ducking_attack_ms / 1000.0
        release = music_track.ducking_release_ms / 1000.0
        for voice_layer in self._layers.values():
            voice_track = voice_layer.spec.track
            voice_clip = voice_layer.spec.clip
            if (
                voice_track.audio_role != "voice"
                or voice_track.muted
                or voice_track.hidden
                or not voice_clip.enabled
            ):
                continue
            start = voice_clip.timeline_start
            end = voice_clip.timeline_end
            if start <= position <= end:
                return target_gain
            if attack > 0.0 and start - attack < position < start:
                progress = (position - (start - attack)) / attack
                gain = min(gain, 1.0 - ((1.0 - target_gain) * progress))
            if release > 0.0 and end < position < end + release:
                progress = (position - end) / release
                gain = min(gain, target_gain + ((1.0 - target_gain) * progress))
        return max(target_gain, min(1.0, gain))

    def _update_layer_audio_gain(self, layer: _LiveLayer, position: float) -> None:
        """Mantiene volumen, fundidos y ducking alineados con la mezcla."""
        if layer.audio_output is None:
            return
        clip = layer.spec.clip
        track = layer.spec.track
        local_time = max(0.0, min(clip.duration, position - clip.timeline_start))
        base_gain = clip.audio_gain_at(
            local_time,
            track_volume=track.volume,
            muted=track.muted,
        )
        layer.audio_output.setVolume(
            max(0.0, min(1.0, base_gain * self._ducking_gain_at(track, position)))
        )

    def _sync_layers(self, *, force_seek: bool = False) -> None:
        position = self._position
        if force_seek:
            self._rebuild_active_layers(position)
        else:
            self._advance_active_layers(position)

        for clip_id in tuple(self._active_layer_ids):
            layer = self._layers[clip_id]
            clip = layer.spec.clip
            if layer.item is not None:
                layer.item.setVisible(True)
                self._apply_visual_transform(layer, position)
            if layer.spec.asset.media_type in ("image", "text"):
                layer.active = True
                continue

            player = self._create_layer_player(layer)
            self._update_layer_audio_gain(layer, position)
            local_time = min(
                clip.duration, max(0.0, position - clip.timeline_start),
            )
            source_time = self._clip_source_time(clip, position)
            expected_ms = max(0, round(source_time * 1000))
            actual_seconds = player.position() / 1000.0
            drift = abs(actual_seconds - source_time)
            player.setPlaybackRate(clip.speed_rate_at_elapsed(local_time))
            if force_seek or not layer.active or drift > self.RESYNC_THRESHOLD_SECONDS:
                player.setPosition(expected_ms)
            if self._playing:
                if player.playbackState() != QMediaPlayer.PlaybackState.PlayingState:
                    player.play()
            elif player.playbackState() == QMediaPlayer.PlaybackState.PlayingState:
                player.pause()
            layer.active = True

    def seek(self, seconds: float, *, keep_playing: bool | None = None) -> None:
        try:
            position = float(seconds)
        except (TypeError, ValueError, OverflowError) as exc:
            raise ValueError("La posición del monitor debe ser numérica.") from exc
        if not (position >= 0.0):
            raise ValueError("La posición del monitor no puede ser negativa.")
        was_playing = self._playing if keep_playing is None else bool(keep_playing)
        self._position = min(self.duration, position)
        self._clock_origin = self._position
        if was_playing:
            self._clock.start()
            self._playing = True
            self._timer.start()
        else:
            self._playing = False
            self._timer.stop()
        self._sync_layers(force_seek=True)
        self.position_changed.emit(self._position)

    def play(self) -> None:
        if self.duration <= 0 or not self._layers:
            return
        if self._position >= self.duration:
            self._position = 0.0
        if self._playing:
            return
        self._clock_origin = self._position
        self._clock.start()
        self._playing = True
        self._sync_layers(force_seek=True)
        self._timer.start()
        self.position_changed.emit(self._position)

    def pause(self) -> None:
        if not self._playing:
            return
        self._position = self._position_at_clock()
        self._playing = False
        self._timer.stop()
        for clip_id in tuple(self._active_layer_ids):
            layer = self._layers[clip_id]
            if layer.player is not None:
                layer.player.pause()
        self.position_changed.emit(self._position)

    def _tick(self) -> None:
        if not self._playing:
            self._timer.stop()
            return
        self._position = self._position_at_clock()
        self._sync_layers()
        self.position_changed.emit(self._position)
        if self._position >= self.duration:
            self._playing = False
            self._timer.stop()
            for clip_id in tuple(self._active_layer_ids):
                self._deactivate_layer(clip_id)
            self.playback_finished.emit()

    def clip_size(self, clip_id: str) -> tuple[float, float] | None:
        layer = self._layers.get(str(clip_id))
        if layer is None or layer.item is None:
            return None
        return layer.width, layer.height

    def is_clip_active(self, clip_id: str) -> bool:
        layer = self._layers.get(str(clip_id))
        return bool(
            layer is not None
            and layer.spec.clip.timeline_start <= self.position < layer.spec.clip.timeline_end
            and layer.item is not None
        )

    def preview_transform(
        self,
        clip_id: str,
        position_x: float,
        position_y: float,
        scale_x: float,
        scale_y: float,
        rotation_degrees: float,
        opacity: float,
    ) -> None:
        layer = self._layers.get(str(clip_id))
        if layer is None or layer.item is None or not layer.active:
            return
        self._preview_transforms[str(clip_id)] = (
            float(position_x), float(position_y), float(scale_x),
            float(scale_y), float(rotation_degrees), float(opacity),
        )
        self._apply_visual_transform(layer, self.position)

    def _dispose_layers(self) -> None:
        self._timer.stop()
        self._playing = False
        for layer in self._layers.values():
            if layer.player is not None:
                layer.player.stop()
                layer.player.setSource(QUrl())
                try:
                    layer.player.setVideoOutput(None)
                    layer.player.setAudioOutput(None)
                except (RuntimeError, TypeError):
                    pass
                layer.player.deleteLater()
            if layer.audio_output is not None:
                layer.audio_output.deleteLater()
            if layer.item is not None:
                self._scene.removeItem(layer.item)
                if isinstance(layer.item, QGraphicsVideoItem):
                    layer.item.deleteLater()
        self._layers.clear()
        self._active_layer_ids.clear()
        self._ordered_layer_ids = ()
        self._layer_start_times = ()
        self._next_layer_start_index = 0
        self._preview_transforms.clear()
        self._document = TimelineDocument.empty("Monitor en vivo")

    def stop(self) -> None:
        self.pause()
        self._dispose_layers()

    def close(self) -> None:
        self._dispose_layers()


__all__ = [
    "LiveLayerSpec",
    "LiveTimelineCompositor",
    "build_live_layer_specs",
]
