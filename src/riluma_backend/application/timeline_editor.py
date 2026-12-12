"""Operaciones de edición no destructiva para documentos de línea de tiempo."""
from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import replace
import math
from uuid import uuid4

from ..domain.timeline_visual_presets import get_clip_visual_preset
from ..domain.timeline_models import (
    TRACK_MEDIA_TYPES, AudioKeyframe, EffectKeyframe, TimelineAsset, TimelineClip,
    TimelineDocument, TimelineEffect, TimelineMarker, TimelineTrack, TimelineTransition,
    TransformKeyframe,
)


class TimelineEditError(ValueError):
    """Operación de edición no válida para el estado actual de la línea de tiempo."""


def _effect_interpolation_at(effect: TimelineEffect, time_seconds: float) -> str:
    return next(
        (
            frame.interpolation for frame in reversed(effect.keyframes)
            if frame.time_seconds <= time_seconds + 1e-6
        ),
        "linear",
    )


def _snapshot_effect_keyframe(
    effect: TimelineEffect,
    source_time: float,
    target_time: float,
) -> EffectKeyframe | None:
    source_time = max(0.0, source_time)
    active_parameters = {
        name: effect.parameter_at(name, source_time)
        for name in effect.parameter_values
        if any(
            name in frame.parameter_values
            and frame.time_seconds <= source_time + 1e-6
            for frame in effect.keyframes
        )
    }
    if not active_parameters:
        return None
    return EffectKeyframe(
        time_seconds=max(0.0, target_time),
        parameters=active_parameters,
        interpolation=_effect_interpolation_at(effect, source_time),
    )


def _split_effect_stack(
    effects: tuple[TimelineEffect, ...],
    split_time: float,
) -> tuple[tuple[TimelineEffect, ...], tuple[TimelineEffect, ...]]:
    """Divide la animación de efectos y crea un estado coincidente en ambos cortes."""
    left_effects: list[TimelineEffect] = []
    right_effects: list[TimelineEffect] = []
    for effect in effects:
        if not effect.keyframes:
            left_effects.append(effect)
            right_effects.append(effect)
            continue
        snapshot = _snapshot_effect_keyframe(effect, split_time, split_time)
        left_frames = (
            *(
                frame for frame in effect.keyframes
                if frame.time_seconds < split_time - 1e-6
            ),
            *((snapshot,) if snapshot is not None else ()),
        )
        right_frames = (
            *((replace(snapshot, time_seconds=0.0),) if snapshot is not None else ()),
            *(
                replace(frame, time_seconds=frame.time_seconds - split_time)
                for frame in effect.keyframes
                if frame.time_seconds > split_time + 1e-6
            ),
        )
        left_effects.append(replace(effect, keyframes=left_frames))
        right_effects.append(replace(effect, keyframes=right_frames))
    return tuple(left_effects), tuple(right_effects)


def _trim_effect_stack(
    effects: tuple[TimelineEffect, ...],
    start_time: float,
    end_time: float,
) -> tuple[TimelineEffect, ...]:
    """Ajusta los keyframes al nuevo intervalo de tiempo local del clip."""
    updated: list[TimelineEffect] = []
    for effect in effects:
        if not effect.keyframes:
            updated.append(effect)
            continue
        if start_time > 1e-6:
            snapshot = _snapshot_effect_keyframe(effect, start_time, 0.0)
            frames = (
                *((snapshot,) if snapshot is not None else ()),
                *(
                    replace(frame, time_seconds=frame.time_seconds - start_time)
                    for frame in effect.keyframes
                    if (
                        frame.time_seconds > start_time + 1e-6
                        and frame.time_seconds <= end_time + 1e-6
                    )
                ),
            )
        elif start_time < -1e-6:
            frames = tuple(
                replace(frame, time_seconds=frame.time_seconds - start_time)
                for frame in effect.keyframes
                if (
                    frame.time_seconds > start_time + 1e-6
                    and frame.time_seconds <= end_time + 1e-6
                )
            )
        else:
            frames = tuple(
                frame for frame in effect.keyframes
                if frame.time_seconds <= end_time + 1e-6
            )
        updated.append(replace(effect, keyframes=frames))
    return tuple(updated)


def _shift_effect_stack(
    effects: tuple[TimelineEffect, ...],
    offset: float,
) -> tuple[TimelineEffect, ...]:
    return tuple(
        replace(
            effect,
            keyframes=tuple(
                replace(frame, time_seconds=frame.time_seconds + offset)
                for frame in effect.keyframes
            ),
        ) if effect.keyframes else effect
        for effect in effects
    )


class TimelineEditor:
    """Edita el documento mediante reemplazos inmutables y un historial acotado."""

    def __init__(self, document: TimelineDocument, history_limit: int = 100) -> None:
        if not isinstance(document, TimelineDocument):
            raise TypeError("TimelineEditor requiere un TimelineDocument.")
        self._document = document
        self._history_limit = max(2, int(history_limit))
        self._history = [document]
        self._history_index = 0

    @property
    def document(self) -> TimelineDocument:
        return self._document

    @property
    def can_undo(self) -> bool:
        return self._history_index > 0

    @property
    def can_redo(self) -> bool:
        return self._history_index < len(self._history) - 1

    def add_asset(self, asset: TimelineAsset) -> None:
        if any(item.asset_id == asset.asset_id for item in self._document.assets):
            raise TimelineEditError(f"Ya existe el medio '{asset.asset_id}'.")
        self._commit(replace(self._document, assets=(*self._document.assets, asset)))

    def update_text_asset(
        self,
        asset_id: str,
        *,
        text_content: str | None = None,
        font_family: str | None = None,
        font_size: int | None = None,
        font_color: str | None = None,
        outline_color: str | None = None,
        outline_width: float | None = None,
        background_color: str | None = None,
        alignment: str | None = None,
    ) -> TimelineAsset:
        """Actualiza un título/subtítulo y registra el cambio en undo/redo."""
        current = self._asset(asset_id)
        if current.media_type != "text":
            raise TimelineEditError("El medio seleccionado no es un clip de texto.")
        changes = {
            key: value for key, value in {
                "text_content": text_content,
                "font_family": font_family,
                "font_size": font_size,
                "font_color": font_color,
                "outline_color": outline_color,
                "outline_width": outline_width,
                "background_color": background_color,
                "alignment": alignment,
            }.items() if value is not None
        }
        try:
            updated = replace(current, **changes)
            assets = tuple(updated if item.asset_id == asset_id else item for item in self._document.assets)
            self._commit(replace(self._document, assets=assets))
        except (TypeError, ValueError) as exc:
            raise TimelineEditError(str(exc)) from exc
        return updated

    def add_track(
        self,
        name: str,
        kind: str,
        *,
        track_id: str | None = None,
        order: int | None = None,
    ) -> TimelineTrack:
        track = TimelineTrack(
            track_id=track_id or str(uuid4()),
            name=name,
            kind=kind,
            order=(
                max((item.order for item in self._document.tracks), default=-1) + 1
                if order is None else int(order)
            ),
        )
        self._commit(replace(self._document, tracks=(*self._document.tracks, track)))
        return track

    def insert_clip(
        self,
        track_id: str,
        asset_id: str,
        timeline_start: float,
        source_start: float,
        source_end: float,
        *,
        playback_rate: float = 1.0,
        speed_keyframes: tuple[SpeedKeyframe, ...] = (),
        clip_id: str | None = None,
        label: str = "",
        position_x: float = 0.0,
        position_y: float = 0.0,
    ) -> TimelineClip:
        track = self._track(track_id)
        self._require_unlocked(track)
        asset = self._asset(asset_id)
        if asset.duration_seconds is not None and float(source_end) > asset.duration_seconds + 1e-6:
            raise TimelineEditError("El clip supera la duración del medio.")
        clip = TimelineClip(
            clip_id=clip_id or str(uuid4()),
            asset_id=asset_id,
            track_id=track_id,
            timeline_start=timeline_start,
            source_start=source_start,
            source_end=source_end,
            playback_rate=playback_rate,
            speed_keyframes=speed_keyframes,
            label=label,
            position_x=position_x,
            position_y=position_y,
        )
        updated_track = replace(track, clips=(*track.clips, clip))
        self._replace_track(updated_track)
        return clip

    def split_clip(self, clip_id: str, timeline_position: float, *, right_clip_id: str | None = None) -> TimelineClip:
        track, clip = self._find_clip(clip_id)
        self._require_unlocked(track)
        self._require_transition_free(clip_id)
        position = float(timeline_position)
        tolerance = 1e-6
        if not clip.timeline_start + tolerance < position < clip.timeline_end - tolerance:
            raise TimelineEditError("El corte debe quedar dentro del clip, no en sus extremos.")
        split_offset = position - clip.timeline_start
        source_offset = clip.source_offset_at_timeline_time(split_offset)
        source_position = clip.source_start + source_offset
        split_speed_rate = clip.playback_rate_at_source_offset(source_offset)
        split_speed_key = next(
            (
                frame for frame in clip.speed_keyframes
                if abs(frame.time_seconds - source_offset) <= 1e-6
            ),
            None,
        )
        split_interpolation = (
            split_speed_key.interpolation
            if split_speed_key is not None
            else next(
                (
                    frame.interpolation for frame in reversed(clip.speed_keyframes)
                    if frame.time_seconds < source_offset
                ),
                "linear",
            )
        )
        left_speed_keyframes = (
            *(
                frame for frame in clip.speed_keyframes
                if frame.time_seconds < source_offset - 1e-6
            ),
            SpeedKeyframe(
                source_offset, split_speed_rate, split_interpolation,
            ),
        ) if clip.speed_keyframes else ()
        right_speed_keyframes = (
            SpeedKeyframe(0.0, split_speed_rate, split_interpolation),
            *(
                replace(frame, time_seconds=frame.time_seconds - source_offset)
                for frame in clip.speed_keyframes
                if frame.time_seconds > source_offset + 1e-6
            ),
        ) if clip.speed_keyframes else ()
        right_id = right_clip_id or str(uuid4())
        if any(existing.clip_id == right_id for item in self._document.tracks for existing in item.clips):
            raise TimelineEditError(f"Ya existe el clip '{right_id}'.")
        split_transform = clip.transform_at(split_offset)
        split_audio_volume = clip.audio_volume_at(split_offset)
        left_keyframes = clip.keyframes
        right_keyframes: tuple[TransformKeyframe, ...] = ()
        left_audio_keyframes = clip.audio_keyframes
        right_audio_keyframes = ()
        if clip.keyframes:
            left_keyframes = tuple(
                frame for frame in clip.keyframes
                if frame.time_seconds < split_offset - 1e-6
            ) + (split_transform,)
            right_keyframes = (
                replace(split_transform, time_seconds=0.0),
                *(
                    replace(frame, time_seconds=frame.time_seconds - split_offset)
                    for frame in clip.keyframes
                    if frame.time_seconds > split_offset + 1e-6
                ),
            )
        if clip.audio_keyframes:
            left_audio_keyframes = tuple(
                frame for frame in clip.audio_keyframes
                if frame.time_seconds < split_offset - 1e-6
            ) + (AudioKeyframe(
                split_offset, split_audio_volume,
                interpolation=next(
                    (
                        frame.interpolation for frame in clip.audio_keyframes
                        if abs(frame.time_seconds - split_offset) <= 1e-6
                    ),
                    "linear",
                ),
            ),)
            right_audio_keyframes = (
                AudioKeyframe(0.0, split_audio_volume),
                *(
                    replace(frame, time_seconds=frame.time_seconds - split_offset)
                    for frame in clip.audio_keyframes
                    if frame.time_seconds > split_offset + 1e-6
                ),
            )
        left_effects, right_effects = _split_effect_stack(clip.effects, split_offset)
        left_duration = split_offset
        right_duration = clip.duration - split_offset
        left_fade_in = min(clip.fade_in_seconds, left_duration)
        fade_out_start = clip.duration - clip.fade_out_seconds
        left_fade_out = max(0.0, split_offset - max(0.0, fade_out_start))
        right_fade_in = max(0.0, clip.fade_in_seconds - split_offset)
        right_fade_out = min(clip.fade_out_seconds, right_duration)
        left_clip = replace(
            clip, source_end=source_position,
            speed_keyframes=left_speed_keyframes,
            keyframes=left_keyframes,
            audio_keyframes=left_audio_keyframes,
            effects=left_effects,
            fade_in_seconds=left_fade_in,
            fade_out_seconds=left_fade_out,
        )
        right_clip = replace(
            clip,
            clip_id=right_id,
            timeline_start=position,
            source_start=source_position,
            playback_rate=split_speed_rate,
            speed_keyframes=right_speed_keyframes,
            position_x=split_transform.position_x if clip.keyframes else clip.position_x,
            position_y=split_transform.position_y if clip.keyframes else clip.position_y,
            scale_x=split_transform.scale_x if clip.keyframes else clip.scale_x,
            scale_y=split_transform.scale_y if clip.keyframes else clip.scale_y,
            rotation_degrees=split_transform.rotation_degrees if clip.keyframes else clip.rotation_degrees,
            opacity=split_transform.opacity if clip.keyframes else clip.opacity,
            keyframes=right_keyframes,
            volume=split_audio_volume if clip.audio_keyframes else clip.volume,
            audio_keyframes=right_audio_keyframes,
            effects=right_effects,
            fade_in_seconds=right_fade_in,
            fade_out_seconds=right_fade_out,
        )
        updated_clips: list[TimelineClip] = []
        for item in track.clips:
            if item.clip_id == clip_id:
                updated_clips.extend((left_clip, right_clip))
            else:
                updated_clips.append(item)
        self._replace_track(replace(track, clips=tuple(updated_clips)))
        return right_clip

    def trim_clip(self, clip_id: str, source_start: float, source_end: float) -> TimelineClip:
        """Ajusta los límites de fuente y desplaza el inicio según los fotogramas retirados."""
        track, clip = self._find_clip(clip_id)
        self._require_unlocked(track)
        self._require_transition_free(clip_id)
        try:
            new_start, new_end = float(source_start), float(source_end)
        except (TypeError, ValueError, OverflowError) as exc:
            raise TimelineEditError("Los límites del recorte no son numéricos.") from exc
        if new_start < 0 or new_end <= new_start:
            raise TimelineEditError("Los límites del recorte no son válidos.")
        asset = self._asset(clip.asset_id)
        if asset.duration_seconds is not None and new_end > asset.duration_seconds + 1e-6:
            raise TimelineEditError("El recorte supera la duración del medio.")
        source_offset_start = new_start - clip.source_start
        source_offset_end = new_end - clip.source_start
        trim_offset = clip.timeline_time_at_source_offset(source_offset_start)
        trim_end_time = clip.timeline_time_at_source_offset(source_offset_end)
        new_speed_rate = clip.playback_rate_at_source_offset(source_offset_start)
        new_speed_keyframes: tuple[SpeedKeyframe, ...] = ()
        if clip.speed_keyframes:
            interpolation = next(
                (
                    frame.interpolation for frame in reversed(clip.speed_keyframes)
                    if frame.time_seconds <= source_offset_start + 1e-6
                ),
                "linear",
            )
            end_interpolation = next(
                (
                    frame.interpolation
                    for frame in reversed(clip.speed_keyframes)
                    if frame.time_seconds <= source_offset_end + 1e-6
                ),
                "linear",
            )
            new_speed_keyframes = (
                SpeedKeyframe(0.0, new_speed_rate, interpolation),
                *(
                    replace(
                        frame,
                        time_seconds=frame.time_seconds - source_offset_start,
                    )
                    for frame in clip.speed_keyframes
                    if source_offset_start + 1e-6 < frame.time_seconds
                    < source_offset_end - 1e-6
                ),
                SpeedKeyframe(
                    new_end - new_start,
                    clip.playback_rate_at_source_offset(source_offset_end),
                    end_interpolation,
                ),
            )
        new_duration = replace(
            clip,
            source_start=new_start,
            source_end=new_end,
            playback_rate=new_speed_rate,
            speed_keyframes=new_speed_keyframes,
            keyframes=(),
            audio_keyframes=(),
            effects=(),
            fade_in_seconds=0.0,
            fade_out_seconds=0.0,
        ).duration
        effects = _trim_effect_stack(clip.effects, trim_offset, trim_end_time)
        new_timeline_start = clip.timeline_start + trim_offset
        keyframes = clip.keyframes
        if keyframes:
            start_transform = clip.transform_at(max(0.0, trim_offset))
            keyframes = (
                replace(start_transform, time_seconds=0.0),
                *(
                    replace(frame, time_seconds=frame.time_seconds - trim_offset)
                    for frame in clip.keyframes
                    if trim_offset + 1e-6 < frame.time_seconds <= trim_end_time + 1e-6
                ),
            )
        audio_keyframes = clip.audio_keyframes
        audio_volume = clip.volume
        if audio_keyframes:
            audio_volume = clip.audio_volume_at(max(0.0, trim_offset))
            audio_keyframes = (
                AudioKeyframe(0.0, audio_volume),
                *(
                    replace(frame, time_seconds=frame.time_seconds - trim_offset)
                    for frame in clip.audio_keyframes
                    if trim_offset + 1e-6 < frame.time_seconds <= trim_end_time + 1e-6
                ),
            )
        removed_tail = max(0.0, clip.duration - trim_end_time)
        fade_in = max(0.0, min(
            new_duration, clip.fade_in_seconds - max(0.0, trim_offset),
        ))
        fade_out = max(0.0, min(
            new_duration, clip.fade_out_seconds - removed_tail,
        ))
        if fade_in + fade_out > new_duration:
            fade_out = max(0.0, new_duration - fade_in)
        try:
            updated_clip = replace(
                clip, timeline_start=new_timeline_start,
                source_start=new_start, source_end=new_end,
                playback_rate=new_speed_rate,
                speed_keyframes=new_speed_keyframes,
                keyframes=keyframes,
                volume=audio_volume,
                audio_keyframes=audio_keyframes,
                effects=effects,
                fade_in_seconds=fade_in,
                fade_out_seconds=fade_out,
            )
            self._replace_clip(track, updated_clip)
        except ValueError as exc:
            raise TimelineEditError(str(exc)) from exc
        return updated_clip


    def slip_clip(self, clip_id: str, delta_source_seconds: float) -> TimelineClip:
        """Desliza el contenido fuente sin mover ni cambiar la duración del clip."""
        track, clip = self._find_clip(clip_id)
        self._require_unlocked(track)
        self._require_transition_free(clip_id)
        try:
            delta = float(delta_source_seconds)
            if not math.isfinite(delta):
                raise ValueError("El desplazamiento Slip debe ser finito.")
            new_start = clip.source_start + delta
            new_end = clip.source_end + delta
            asset = self._asset(clip.asset_id)
            if new_start < -1e-6:
                raise ValueError("Slip no puede leer antes del inicio del medio.")
            if asset.duration_seconds is not None and new_end > asset.duration_seconds + 1e-6:
                raise ValueError("Slip no puede superar el final del medio.")
            updated = replace(
                clip,
                source_start=max(0.0, new_start),
                source_end=new_end,
            )
            self._replace_clip(track, updated)
        except (TypeError, ValueError, OverflowError) as exc:
            raise TimelineEditError(str(exc)) from exc
        return updated

    def roll_edit(
        self,
        left_clip_id: str,
        right_clip_id: str,
        delta_seconds: float,
    ) -> tuple[TimelineClip, TimelineClip]:
        """Mueve el corte compartido preservando el inicio y final del conjunto."""
        left_track, left = self._find_clip(left_clip_id)
        right_track, right = self._find_clip(right_clip_id)
        if left_track.track_id != right_track.track_id:
            raise TimelineEditError("Roll requiere dos clips de la misma pista.")
        self._require_unlocked(left_track)
        self._require_transition_free(left_clip_id)
        self._require_transition_free(right_clip_id)
        ordered = sorted(
            left_track.clips,
            key=lambda item: (item.timeline_start, item.clip_id),
        )
        left_index = next(
            (i for i, item in enumerate(ordered) if item.clip_id == left_clip_id),
            -1,
        )
        if left_index < 0 or left_index + 1 >= len(ordered) or ordered[left_index + 1].clip_id != right_clip_id:
            raise TimelineEditError("Roll requiere dos clips consecutivos de la misma pista.")
        if not math.isclose(left.timeline_end, right.timeline_start, abs_tol=1e-4):
            raise TimelineEditError("Roll requiere clips contiguos sin huecos ni solapamientos.")

        try:
            delta = float(delta_seconds)
            if not math.isfinite(delta):
                raise ValueError("El desplazamiento Roll debe ser finito.")
            left_rate = left.playback_rate_at_source_offset(
                left.source_end - left.source_start,
            )
            right_rate = right.playback_rate_at_source_offset(0.0)
            left_asset = self._asset(left.asset_id)
            frame_duration = 1.0 / self._document.frame_rate
            minimum_delta = max(
                frame_duration - left.duration,
                -right.source_start / right_rate,
            )
            maximum_delta = min(
                (
                    (left_asset.duration_seconds - left.source_end) / left_rate
                    if left_asset.duration_seconds is not None else float("inf")
                ),
                right.duration - frame_duration,
            )
            if delta < minimum_delta - 1e-6 or delta > maximum_delta + 1e-6:
                raise ValueError("El Roll supera los límites de fuente de alguno de los clips.")

            new_left_end = (
                left.source_end + delta * left_rate
                if delta >= 0.0
                else left.source_position_at_elapsed(left.duration + delta)
            )
            right_source_delta = (
                right.source_offset_at_timeline_time(delta)
                if delta >= 0.0
                else delta * right_rate
            )
            new_right_start = right.source_start + right_source_delta
            new_left_source_duration = new_left_end - left.source_start
            new_right_source_duration = right.source_end - new_right_start
            left_speed_keys = (
                *(
                    frame for frame in left.speed_keyframes
                    if frame.time_seconds < new_left_source_duration - 1e-6
                ),
                SpeedKeyframe(
                    new_left_source_duration,
                    left.playback_rate_at_source_offset(new_left_source_duration),
                    next(
                        (
                            frame.interpolation for frame in reversed(left.speed_keyframes)
                            if frame.time_seconds <= new_left_source_duration + 1e-6
                        ),
                        "linear",
                    ),
                ),
            ) if left.speed_keyframes else ()
            candidate_left = replace(
                left,
                source_end=new_left_end,
                speed_keyframes=left_speed_keys,
                keyframes=(),
                audio_keyframes=(),
                effects=(),
                fade_in_seconds=0.0,
                fade_out_seconds=0.0,
            )
            left_effects = _trim_effect_stack(
                left.effects, 0.0, candidate_left.duration,
            )
            updated_left = replace(
                candidate_left,
                effects=left_effects,
                keyframes=tuple(
                    frame for frame in left.keyframes
                    if frame.time_seconds <= candidate_left.duration + 1e-6
                ),
                audio_keyframes=tuple(
                    frame for frame in left.audio_keyframes
                    if frame.time_seconds <= candidate_left.duration + 1e-6
                ),
                fade_in_seconds=left.fade_in_seconds,
                fade_out_seconds=left.fade_out_seconds,
            )
            left_fade_in = min(left.fade_in_seconds, updated_left.duration)
            left_fade_out = min(left.fade_out_seconds, updated_left.duration)
            if left_fade_in + left_fade_out > updated_left.duration:
                left_fade_out = max(0.0, updated_left.duration - left_fade_in)
            updated_left = replace(
                updated_left,
                fade_in_seconds=left_fade_in,
                fade_out_seconds=left_fade_out,
            )

            right_changes: dict[str, object] = {
                "source_start": new_right_start,
                "timeline_start": right.timeline_start + delta,
            }
            if delta >= 0.0:
                removed_output_time = delta
                speed_rate_at_new_start = right.playback_rate_at_source_offset(
                    right_source_delta,
                )
                speed_interpolation = next(
                    (
                        frame.interpolation
                        for frame in reversed(right.speed_keyframes)
                        if frame.time_seconds <= right_source_delta + 1e-6
                    ),
                    "linear",
                )
                right_changes["playback_rate"] = speed_rate_at_new_start
                right_changes["speed_keyframes"] = (
                    SpeedKeyframe(
                        0.0, speed_rate_at_new_start, speed_interpolation,
                    ),
                    *(
                        replace(
                            frame,
                            time_seconds=frame.time_seconds - right_source_delta,
                        )
                        for frame in right.speed_keyframes
                        if frame.time_seconds > right_source_delta + 1e-6
                    ),
                ) if right.speed_keyframes else ()
                right_changes["keyframes"] = (
                    (
                        replace(
                            right.transform_at(removed_output_time),
                            time_seconds=0.0,
                        ),
                    )
                    + tuple(
                        replace(
                            frame,
                            time_seconds=frame.time_seconds - removed_output_time,
                        )
                        for frame in right.keyframes
                        if (
                            frame.time_seconds > removed_output_time + 1e-6
                            and frame.time_seconds <= right.duration - removed_output_time + 1e-6
                        )
                    )
                ) if right.keyframes else ()
                right_changes["effects"] = _trim_effect_stack(
                    right.effects, removed_output_time, right.duration,
                )
                if right.audio_keyframes:
                    right_volume = right.audio_volume_at(removed_output_time)
                    right_changes["volume"] = right_volume
                    right_changes["audio_keyframes"] = (
                        AudioKeyframe(0.0, right_volume),
                        *(
                            replace(
                                frame,
                                time_seconds=frame.time_seconds - removed_output_time,
                            )
                            for frame in right.audio_keyframes
                            if (
                                frame.time_seconds > removed_output_time + 1e-6
                                and frame.time_seconds <= right.duration - removed_output_time + 1e-6
                            )
                        ),
                    )
                remaining_right_duration = max(
                    0.0, right.duration - removed_output_time,
                )
                remaining_fade_in = min(
                    remaining_right_duration,
                    max(0.0, right.fade_in_seconds - removed_output_time),
                )
                right_changes["fade_in_seconds"] = remaining_fade_in
                right_changes["fade_out_seconds"] = min(
                    right.fade_out_seconds,
                    max(0.0, remaining_right_duration - remaining_fade_in),
                )
            else:
                source_extension = -right_source_delta
                if right.speed_keyframes:
                    right_changes["playback_rate"] = right_rate
                    right_changes["speed_keyframes"] = (
                        SpeedKeyframe(
                            0.0, right_rate,
                            right.speed_keyframes[0].interpolation,
                        ),
                        *(
                            replace(
                                frame,
                                time_seconds=frame.time_seconds + source_extension,
                            )
                            for frame in right.speed_keyframes
                        ),
                    )
                right_changes["keyframes"] = tuple(
                    replace(frame, time_seconds=frame.time_seconds - delta)
                    for frame in right.keyframes
                )
                right_changes["audio_keyframes"] = tuple(
                    replace(frame, time_seconds=frame.time_seconds - delta)
                    for frame in right.audio_keyframes
                )
                right_changes["effects"] = _shift_effect_stack(right.effects, -delta)
                right_changes["fade_in_seconds"] = 0.0

            updated_right = replace(right, **right_changes)
            if (
                updated_left.duration < frame_duration
                or updated_right.duration < frame_duration
            ):
                raise ValueError("Roll debe conservar al menos un fotograma en cada clip.")
            updated_clips = tuple(
                updated_left if clip.clip_id == left_clip_id
                else updated_right if clip.clip_id == right_clip_id
                else clip
                for clip in left_track.clips
            )
            self._replace_track(replace(left_track, clips=updated_clips))
        except (TypeError, ValueError, OverflowError) as exc:
            raise TimelineEditError(str(exc)) from exc
        return updated_left, updated_right

    def move_clip(
        self, clip_id: str, timeline_start: float, *, target_track_id: str | None = None,
    ) -> TimelineClip:
        source_track, clip = self._find_clip(clip_id)
        self._require_unlocked(source_track)
        self._require_transition_free(clip_id)
        destination = self._track(target_track_id or source_track.track_id)
        self._require_unlocked(destination)
        asset = self._asset(clip.asset_id)
        if asset.media_type not in TRACK_MEDIA_TYPES[destination.kind]:
            raise TimelineEditError(
                f"El medio '{asset.asset_id}' no es compatible con la pista '{destination.name}'."
            )
        updated_clip = replace(
            clip, track_id=destination.track_id, timeline_start=timeline_start,
        )
        if destination.track_id == source_track.track_id:
            updated_track = replace(
                source_track,
                clips=tuple(updated_clip if item.clip_id == clip_id else item for item in source_track.clips),
            )
            self._replace_track(updated_track)
        else:
            source_updated = replace(
                source_track, clips=tuple(item for item in source_track.clips if item.clip_id != clip_id),
            )
            destination_updated = replace(destination, clips=(*destination.clips, updated_clip))
            tracks = tuple(
                source_updated if item.track_id == source_track.track_id
                else destination_updated if item.track_id == destination.track_id
                else item
                for item in self._document.tracks
            )
            self._commit(replace(self._document, tracks=tracks))
        return updated_clip

    def set_clip_speed(self, clip_id: str, playback_rate: float) -> TimelineClip:
        track, clip = self._find_clip(clip_id)
        self._require_unlocked(track)
        self._require_transition_free(clip_id)
        try:
            new_rate = float(playback_rate)
            if not 0.1 <= new_rate <= 16.0:
                raise ValueError("La velocidad del clip debe estar entre 0.1x y 16x.")
        except (TypeError, ValueError, OverflowError) as exc:
            raise TimelineEditError(str(exc)) from exc
        updated_clip = self._retime_speed_curve(
            clip, (), playback_rate=new_rate,
        )
        self._replace_clip(track, updated_clip)
        return updated_clip


    @staticmethod
    def _retime_speed_curve(
        clip: TimelineClip,
        speed_keyframes: tuple[SpeedKeyframe, ...],
        *,
        playback_rate: float | None = None,
    ) -> TimelineClip:
        """Mantiene cada automatización ligada a su posición en el medio fuente."""
        candidate = replace(
            clip,
            playback_rate=(
                clip.playback_rate if playback_rate is None else playback_rate
            ),
            speed_keyframes=speed_keyframes,
            keyframes=(),
            audio_keyframes=(),
            effects=(),
            fade_in_seconds=0.0,
            fade_out_seconds=0.0,
        )

        def map_local_time(local_time: float) -> float:
            source_offset = clip.source_offset_at_timeline_time(local_time)
            return candidate.timeline_time_at_source_offset(source_offset)

        keyframes = tuple(
            replace(frame, time_seconds=map_local_time(frame.time_seconds))
            for frame in clip.keyframes
        )
        audio_keyframes = tuple(
            replace(frame, time_seconds=map_local_time(frame.time_seconds))
            for frame in clip.audio_keyframes
        )
        effects = tuple(
            replace(
                effect,
                keyframes=tuple(
                    replace(frame, time_seconds=map_local_time(frame.time_seconds))
                    for frame in effect.keyframes
                ),
            ) if effect.keyframes else effect
            for effect in clip.effects
        )
        fade_in = map_local_time(clip.fade_in_seconds)
        fade_out_start = max(0.0, clip.duration - clip.fade_out_seconds)
        fade_out = candidate.duration - map_local_time(fade_out_start)
        return replace(
            candidate,
            keyframes=keyframes,
            audio_keyframes=audio_keyframes,
            effects=effects,
            fade_in_seconds=min(candidate.duration, max(0.0, fade_in)),
            fade_out_seconds=min(candidate.duration, max(0.0, fade_out)),
        )

    def set_clip_speed_keyframe(
        self,
        clip_id: str,
        source_offset_seconds: float,
        playback_rate: float,
        interpolation: str = "linear",
    ) -> TimelineClip:
        """Añade o actualiza un punto de velocidad en segundos de fuente relativos."""
        track, clip = self._find_clip(clip_id)
        self._require_unlocked(track)
        self._require_transition_free(clip_id)
        try:
            offset = float(source_offset_seconds)
            keyframe = SpeedKeyframe(
                time_seconds=offset,
                playback_rate=playback_rate,
                interpolation=interpolation,
            )
            source_duration = clip.source_end - clip.source_start
            if keyframe.time_seconds > source_duration + 1e-6:
                raise ValueError("El punto de velocidad supera la duración de fuente del clip.")
            remaining = tuple(
                frame for frame in clip.speed_keyframes
                if abs(frame.time_seconds - keyframe.time_seconds) > 1e-6
            )
            updated = self._retime_speed_curve(
                clip,
                tuple(sorted(
                    (*remaining, keyframe),
                    key=lambda frame: frame.time_seconds,
                )),
            )
            self._replace_clip(track, updated)
        except (TypeError, ValueError, OverflowError) as exc:
            raise TimelineEditError(str(exc)) from exc
        return updated

    def remove_clip_speed_keyframe(
        self,
        clip_id: str,
        source_offset_seconds: float,
        *,
        tolerance_seconds: float = 0.0,
    ) -> TimelineClip:
        """Elimina el punto de velocidad más próximo dentro de la tolerancia."""
        track, clip = self._find_clip(clip_id)
        self._require_unlocked(track)
        self._require_transition_free(clip_id)
        try:
            target = float(source_offset_seconds)
            tolerance = float(tolerance_seconds)
            if (
                not math.isfinite(target) or not math.isfinite(tolerance)
                or target < 0.0 or tolerance < 0.0
            ):
                raise ValueError("El tiempo o la tolerancia del punto de velocidad no son válidos.")
            if not clip.speed_keyframes:
                raise ValueError("El clip no contiene puntos de velocidad.")
            nearest = min(
                clip.speed_keyframes,
                key=lambda frame: abs(frame.time_seconds - target),
            )
            if abs(nearest.time_seconds - target) > tolerance + 1e-6:
                raise ValueError("No hay un punto de velocidad en la posición actual.")
            updated = self._retime_speed_curve(
                clip,
                tuple(
                    frame for frame in clip.speed_keyframes if frame != nearest
                ),
            )
            self._replace_clip(track, updated)
        except (TypeError, ValueError, OverflowError) as exc:
            raise TimelineEditError(str(exc)) from exc
        return updated

    def move_clip_speed_keyframe(
        self,
        clip_id: str,
        source_offset_seconds: float,
        new_source_offset_seconds: float,
        playback_rate: float,
        *,
        tolerance_seconds: float = 0.0,
    ) -> TimelineClip:
        """Mueve y cambia un punto de la curva sin crear puntos duplicados."""
        track, clip = self._find_clip(clip_id)
        self._require_unlocked(track)
        self._require_transition_free(clip_id)
        try:
            old_offset = float(source_offset_seconds)
            new_offset = float(new_source_offset_seconds)
            tolerance = float(tolerance_seconds)
            if (
                not math.isfinite(old_offset) or not math.isfinite(new_offset)
                or not math.isfinite(tolerance) or tolerance < 0.0
            ):
                raise ValueError("La posición del punto de velocidad no es válida.")
            nearest = min(
                clip.speed_keyframes,
                key=lambda frame: abs(frame.time_seconds - old_offset),
                default=None,
            )
            if nearest is None or abs(nearest.time_seconds - old_offset) > tolerance + 1e-6:
                raise ValueError("No se encontró el punto de velocidad que se quiere mover.")
            moved = SpeedKeyframe(
                time_seconds=new_offset,
                playback_rate=playback_rate,
                interpolation=nearest.interpolation,
            )
            if moved.time_seconds > clip.source_end - clip.source_start + 1e-6:
                raise ValueError("El punto de velocidad no puede salir del clip.")
            if any(
                frame != nearest
                and abs(frame.time_seconds - moved.time_seconds) <= 1e-6
                for frame in clip.speed_keyframes
            ):
                raise ValueError("Ya existe un punto de velocidad en ese instante.")
            updated = self._retime_speed_curve(
                clip,
                tuple(sorted(
                    (
                        moved if frame == nearest else frame
                        for frame in clip.speed_keyframes
                    ),
                    key=lambda frame: frame.time_seconds,
                )),
            )
            self._replace_clip(track, updated)
        except (TypeError, ValueError, OverflowError) as exc:
            raise TimelineEditError(str(exc)) from exc
        return updated

    def set_clip_speed_keyframe_interpolation(
        self,
        clip_id: str,
        source_offset_seconds: float,
        interpolation: str,
        *,
        tolerance_seconds: float = 0.0,
    ) -> TimelineClip:
        track, clip = self._find_clip(clip_id)
        self._require_unlocked(track)
        self._require_transition_free(clip_id)
        try:
            target = float(source_offset_seconds)
            tolerance = float(tolerance_seconds)
            nearest = min(
                clip.speed_keyframes,
                key=lambda frame: abs(frame.time_seconds - target),
                default=None,
            )
            if (
                nearest is None
                or not math.isfinite(target)
                or not math.isfinite(tolerance)
                or tolerance < 0.0
                or abs(nearest.time_seconds - target) > tolerance + 1e-6
            ):
                raise ValueError("No hay un punto de velocidad en la posición actual.")
            updated_frame = replace(nearest, interpolation=interpolation)
            updated = self._retime_speed_curve(
                clip,
                tuple(
                    updated_frame if frame == nearest else frame
                    for frame in clip.speed_keyframes
                ),
            )
            self._replace_clip(track, updated)
        except (TypeError, ValueError, OverflowError) as exc:
            raise TimelineEditError(str(exc)) from exc
        return updated

    def set_clip_keyframe(
        self,
        clip_id: str,
        time_seconds: float,
        *,
        position_x: float | None = None,
        position_y: float | None = None,
        scale_x: float | None = None,
        scale_y: float | None = None,
        rotation_degrees: float | None = None,
        opacity: float | None = None,
    ) -> TimelineClip:
        """Inserta o actualiza una instantánea en el tiempo local del clip."""
        track, clip = self._find_clip(clip_id)
        self._require_unlocked(track)
        try:
            key_time = float(time_seconds)
            current = clip.transform_at(key_time)
            existing = next(
                (
                    item for item in clip.keyframes
                    if abs(item.time_seconds - key_time) <= 1e-6
                ),
                None,
            )
            frame = TransformKeyframe(
                time_seconds=key_time,
                position_x=current.position_x if position_x is None else position_x,
                position_y=current.position_y if position_y is None else position_y,
                scale_x=current.scale_x if scale_x is None else scale_x,
                scale_y=current.scale_y if scale_y is None else scale_y,
                rotation_degrees=(
                    current.rotation_degrees
                    if rotation_degrees is None else rotation_degrees
                ),
                opacity=current.opacity if opacity is None else opacity,
                interpolation=existing.interpolation if existing else current.interpolation,
            )
            if frame.time_seconds > clip.duration + 1e-6:
                raise ValueError("El fotograma clave supera la duración del clip.")
            remaining = tuple(
                item for item in clip.keyframes
                if abs(item.time_seconds - frame.time_seconds) > 1e-6
            )
            updated = replace(
                clip,
                keyframes=tuple(sorted((*remaining, frame), key=lambda item: item.time_seconds)),
            )
            self._replace_clip(track, updated)
        except (TypeError, ValueError) as exc:
            raise TimelineEditError(str(exc)) from exc
        return updated


    def move_clip_keyframe(
        self,
        clip_id: str,
        time_seconds: float,
        new_time_seconds: float,
        *,
        tolerance_seconds: float = 0.0,
    ) -> TimelineClip:
        """Mueve un rombo de transformación desde la propia línea de tiempo."""
        track, clip = self._find_clip(clip_id)
        self._require_unlocked(track)
        try:
            old_time = float(time_seconds)
            new_time = float(new_time_seconds)
            tolerance = float(tolerance_seconds)
            if (
                not math.isfinite(old_time) or not math.isfinite(new_time)
                or not math.isfinite(tolerance) or tolerance < 0.0
                or new_time < 0.0 or new_time > clip.duration + 1e-6
            ):
                raise ValueError("El tiempo de destino del fotograma clave no es válido.")
            nearest = min(
                clip.keyframes,
                key=lambda frame: abs(frame.time_seconds - old_time),
                default=None,
            )
            if nearest is None or abs(nearest.time_seconds - old_time) > tolerance + 1e-6:
                raise ValueError("No se encontró el fotograma clave que se quiere mover.")
            if any(
                frame != nearest and abs(frame.time_seconds - new_time) <= 1e-6
                for frame in clip.keyframes
            ):
                raise ValueError("Ya existe un fotograma clave en ese instante.")
            updated_frame = replace(nearest, time_seconds=new_time)
            updated = replace(
                clip,
                keyframes=tuple(sorted(
                    (
                        updated_frame if frame == nearest else frame
                        for frame in clip.keyframes
                    ),
                    key=lambda frame: frame.time_seconds,
                )),
            )
            self._replace_clip(track, updated)
        except (TypeError, ValueError, OverflowError) as exc:
            raise TimelineEditError(str(exc)) from exc
        return updated

    def remove_clip_keyframe(
        self,
        clip_id: str,
        time_seconds: float,
        *,
        tolerance_seconds: float = 0.0,
    ) -> TimelineClip:
        """Elimina el fotograma clave más próximo dentro de la tolerancia dada."""
        track, clip = self._find_clip(clip_id)
        self._require_unlocked(track)
        try:
            target_time = float(time_seconds)
            tolerance = float(tolerance_seconds)
        except (TypeError, ValueError, OverflowError) as exc:
            raise TimelineEditError("El tiempo del fotograma clave no es válido.") from exc
        if (
            not math.isfinite(target_time)
            or not math.isfinite(tolerance)
            or target_time < 0
            or tolerance < 0
        ):
            raise TimelineEditError("El tiempo o la tolerancia del fotograma clave no son válidos.")
        if not clip.keyframes:
            raise TimelineEditError("El clip no contiene fotogramas clave.")
        nearest = min(
            clip.keyframes,
            key=lambda frame: abs(frame.time_seconds - target_time),
        )
        if abs(nearest.time_seconds - target_time) > tolerance + 1e-6:
            raise TimelineEditError("No hay un fotograma clave en la posición actual.")
        updated = replace(
            clip,
            keyframes=tuple(frame for frame in clip.keyframes if frame != nearest),
        )
        self._replace_clip(track, updated)
        return updated

    def set_clip_keyframe_interpolation(
        self,
        clip_id: str,
        time_seconds: float,
        interpolation: str,
        *,
        tolerance_seconds: float = 0.0,
    ) -> TimelineClip:
        """Cambia la curva de salida del fotograma clave hacia el siguiente."""
        track, clip = self._find_clip(clip_id)
        self._require_unlocked(track)
        try:
            target_time = float(time_seconds)
            tolerance = float(tolerance_seconds)
            if (
                not math.isfinite(target_time)
                or not math.isfinite(tolerance)
                or target_time < 0
                or tolerance < 0
            ):
                raise ValueError("El tiempo o la tolerancia del fotograma clave no son válidos.")
            nearest = min(
                clip.keyframes,
                key=lambda frame: abs(frame.time_seconds - target_time),
            )
            if abs(nearest.time_seconds - target_time) > tolerance + 1e-6:
                raise ValueError("No hay un fotograma clave en la posición actual.")
            updated_frame = replace(nearest, interpolation=interpolation)
        except (TypeError, ValueError, OverflowError) as exc:
            raise TimelineEditError(str(exc)) from exc
        updated = replace(
            clip,
            keyframes=tuple(
                updated_frame if frame == nearest else frame
                for frame in clip.keyframes
            ),
        )
        self._replace_clip(track, updated)
        return updated

    def set_clip_transform(
        self,
        clip_id: str,
        *,
        position_x: float | None = None,
        position_y: float | None = None,
        scale_x: float | None = None,
        scale_y: float | None = None,
        rotation_degrees: float | None = None,
        opacity: float | None = None,
    ) -> TimelineClip:
        """Actualiza la transformación visual de un clip con historial reversible."""
        track, clip = self._find_clip(clip_id)
        self._require_unlocked(track)
        changes = {
            key: value
            for key, value in {
                "position_x": position_x,
                "position_y": position_y,
                "scale_x": scale_x,
                "scale_y": scale_y,
                "rotation_degrees": rotation_degrees,
                "opacity": opacity,
            }.items()
            if value is not None
        }
        if not changes:
            return clip
        try:
            updated_clip = replace(clip, **changes)
        except (TypeError, ValueError) as exc:
            raise TimelineEditError(str(exc)) from exc
        self._replace_clip(track, updated_clip)
        return updated_clip

    def add_clip_effect(
        self,
        clip_id: str,
        kind: str,
        parameters: Mapping[str, float] | None = None,
        *,
        effect_id: str | None = None,
        enabled: bool = True,
        blend_mode: str = "screen",
        keyframes: tuple[EffectKeyframe, ...] = (),
    ) -> TimelineEffect:
        """Añade un efecto visual al final de la pila de un clip."""
        track, clip = self._find_clip(clip_id)
        self._require_unlocked(track)
        if self._asset(clip.asset_id).media_type not in {"video", "image"}:
            raise TimelineEditError("Los efectos solo se aplican a vídeo e imágenes.")
        try:
            effect = TimelineEffect(
                effect_id=effect_id or uuid4().hex,
                kind=kind,
                parameters=parameters or {},
                enabled=enabled,
                blend_mode=blend_mode,
                keyframes=keyframes,
            )
            updated_clip = replace(clip, effects=(*clip.effects, effect))
        except (TypeError, ValueError) as exc:
            raise TimelineEditError(str(exc)) from exc
        self._replace_clip(track, updated_clip)
        return effect

    def update_clip_effect(
        self,
        clip_id: str,
        effect_id: str,
        *,
        parameters: Mapping[str, float] | None = None,
        enabled: bool | None = None,
        blend_mode: str | None = None,
    ) -> TimelineEffect:
        """Actualiza parámetros, mezcla o activación sin cambiar el orden."""
        track, clip = self._find_clip(clip_id)
        self._require_unlocked(track)
        effect = next((item for item in clip.effects if item.effect_id == effect_id), None)
        if effect is None:
            raise TimelineEditError(f"No existe el efecto '{effect_id}' en el clip.")
        changes: dict[str, object] = {}
        if parameters is not None:
            if not isinstance(parameters, Mapping):
                raise TimelineEditError("Los parámetros del efecto deben ser un objeto.")
            merged = effect.parameter_values
            merged.update(parameters)
            changes["parameters"] = merged
        if enabled is not None:
            changes["enabled"] = enabled
        if blend_mode is not None:
            changes["blend_mode"] = blend_mode
        if not changes:
            return effect
        try:
            updated_effect = replace(effect, **changes)
            updated_effects = tuple(
                updated_effect if item.effect_id == effect_id else item
                for item in clip.effects
            )
            updated_clip = replace(clip, effects=updated_effects)
        except (TypeError, ValueError) as exc:
            raise TimelineEditError(str(exc)) from exc
        self._replace_clip(track, updated_clip)
        return updated_effect

    def set_clip_effect_keyframe(
        self,
        clip_id: str,
        effect_id: str,
        time_seconds: float,
        parameters: Mapping[str, float],
        interpolation: str = "linear",
    ) -> TimelineEffect:
        """Inserta o actualiza valores animados en tiempo local del clip."""
        track, clip = self._find_clip(clip_id)
        self._require_unlocked(track)
        effect = next((item for item in clip.effects if item.effect_id == effect_id), None)
        if effect is None:
            raise TimelineEditError(f"No existe el efecto '{effect_id}' en el clip.")
        if effect.kind not in {"ellipse_mask", "rectangle_mask"}:
            raise TimelineEditError("Los fotogramas de efecto solo se admiten en máscaras geométricas.")
        try:
            key_time = float(time_seconds)
            if not math.isfinite(key_time) or key_time < 0.0 or key_time > clip.duration + 1e-6:
                raise ValueError("El tiempo del fotograma de máscara supera la duración del clip.")
            if not isinstance(parameters, Mapping) or not parameters:
                raise ValueError("Indica al menos un parámetro para animar la máscara.")
            existing = next(
                (
                    frame for frame in effect.keyframes
                    if abs(frame.time_seconds - key_time) <= 1e-6
                ),
                None,
            )
            merged = existing.parameter_values if existing is not None else {}
            merged.update(parameters)
            frame = EffectKeyframe(
                time_seconds=key_time,
                parameters=merged,
                interpolation=interpolation if existing is None else interpolation,
            )
            remaining = tuple(
                item for item in effect.keyframes
                if abs(item.time_seconds - key_time) > 1e-6
            )
            updated_effect = replace(
                effect,
                keyframes=tuple(sorted(
                    (*remaining, frame),
                    key=lambda item: item.time_seconds,
                )),
            )
            updated_clip = replace(
                clip,
                effects=tuple(
                    updated_effect if item.effect_id == effect_id else item
                    for item in clip.effects
                ),
            )
        except (TypeError, ValueError, OverflowError) as exc:
            raise TimelineEditError(str(exc)) from exc
        self._replace_clip(track, updated_clip)
        return updated_effect

    def remove_clip_effect_keyframe(
        self,
        clip_id: str,
        effect_id: str,
        time_seconds: float,
        *,
        tolerance_seconds: float = 0.0,
    ) -> TimelineEffect:
        """Elimina el fotograma de máscara más próximo dentro de una tolerancia."""
        track, clip = self._find_clip(clip_id)
        self._require_unlocked(track)
        effect = next((item for item in clip.effects if item.effect_id == effect_id), None)
        if effect is None:
            raise TimelineEditError(f"No existe el efecto '{effect_id}' en el clip.")
        try:
            target = float(time_seconds)
            tolerance = float(tolerance_seconds)
            if (
                not math.isfinite(target) or not math.isfinite(tolerance)
                or target < 0.0 or tolerance < 0.0
            ):
                raise ValueError("El tiempo o la tolerancia del fotograma de máscara no son válidos.")
            if not effect.keyframes:
                raise ValueError("La máscara no contiene fotogramas clave.")
            nearest = min(
                effect.keyframes,
                key=lambda frame: abs(frame.time_seconds - target),
            )
            if abs(nearest.time_seconds - target) > tolerance + 1e-6:
                raise ValueError("No hay un fotograma de máscara en la posición actual.")
            updated_effect = replace(
                effect,
                keyframes=tuple(frame for frame in effect.keyframes if frame != nearest),
            )
            updated_clip = replace(
                clip,
                effects=tuple(
                    updated_effect if item.effect_id == effect_id else item
                    for item in clip.effects
                ),
            )
        except (TypeError, ValueError, OverflowError) as exc:
            raise TimelineEditError(str(exc)) from exc
        self._replace_clip(track, updated_clip)
        return updated_effect


    def move_clip_effect(self, clip_id: str, effect_id: str, new_index: int) -> TimelineEffect:
        """Reordena la pila; el índice cero se procesa primero."""
        track, clip = self._find_clip(clip_id)
        self._require_unlocked(track)
        if type(new_index) is not int or not 0 <= new_index < len(clip.effects):
            raise TimelineEditError("La nueva posición del efecto no es válida.")
        old_index = next(
            (index for index, item in enumerate(clip.effects) if item.effect_id == effect_id),
            None,
        )
        if old_index is None:
            raise TimelineEditError(f"No existe el efecto '{effect_id}' en el clip.")
        if old_index == new_index:
            return clip.effects[old_index]
        effects = list(clip.effects)
        moved = effects.pop(old_index)
        effects.insert(new_index, moved)
        self._replace_clip(track, replace(clip, effects=tuple(effects)))
        return moved

    def remove_clip_effect(self, clip_id: str, effect_id: str) -> TimelineEffect:
        """Elimina un efecto y devuelve la instancia retirada."""
        track, clip = self._find_clip(clip_id)
        self._require_unlocked(track)
        effect = next((item for item in clip.effects if item.effect_id == effect_id), None)
        if effect is None:
            raise TimelineEditError(f"No existe el efecto '{effect_id}' en el clip.")
        self._replace_clip(
            track,
            replace(clip, effects=tuple(item for item in clip.effects if item.effect_id != effect_id)),
        )
        return effect

    def apply_clip_visual_preset(self, clip_id: str, preset_id: str) -> TimelineClip:
        """Reemplaza color y pila de efectos con un preset en una sola operación reversible."""
        track, clip = self._find_clip(clip_id)
        self._require_unlocked(track)
        if self._asset(clip.asset_id).media_type not in {"video", "image"}:
            raise TimelineEditError("Los presets visuales solo se aplican a vídeo e imágenes.")
        preset = get_clip_visual_preset(preset_id)
        if preset is None:
            raise TimelineEditError(f"No existe el preset visual '{preset_id}'.")

        effects = tuple(
            TimelineEffect(
                effect_id=uuid4().hex,
                kind=kind,
                parameters=parameters,
            )
            for kind, parameters in preset.effect_recipes
        )
        try:
            updated_clip = replace(
                clip,
                **preset.color_grading_values,
                effects=effects,
            )
        except (TypeError, ValueError) as exc:
            raise TimelineEditError(str(exc)) from exc
        self._replace_clip(track, updated_clip)
        return updated_clip

    def set_clip_color_grading(
        self,
        clip_id: str,
        *,
        exposure_ev: float | None = None,
        contrast: float | None = None,
        saturation: float | None = None,
        temperature: float | None = None,
        tint: float | None = None,
        highlights: float | None = None,
        shadows: float | None = None,
    ) -> TimelineClip:
        """Aplica corrección de color no destructiva a un clip visual."""
        track, clip = self._find_clip(clip_id)
        self._require_unlocked(track)
        asset = self._asset(clip.asset_id)
        if asset.media_type not in {"video", "image"}:
            raise TimelineEditError("La corrección de color solo se aplica a vídeo e imágenes.")
        changes = {
            key: value for key, value in {
                "exposure_ev": exposure_ev,
                "contrast": contrast,
                "saturation": saturation,
                "temperature": temperature,
                "tint": tint,
                "highlights": highlights,
                "shadows": shadows,
            }.items() if value is not None
        }
        if not changes:
            return clip
        try:
            updated_clip = replace(clip, **changes)
        except (TypeError, ValueError) as exc:
            raise TimelineEditError(str(exc)) from exc
        self._replace_clip(track, updated_clip)
        return updated_clip

    def set_clip_audio_properties(
        self,
        clip_id: str,
        *,
        volume: float | None = None,
        fade_in_seconds: float | None = None,
        fade_out_seconds: float | None = None,
    ) -> TimelineClip:
        """Actualiza volumen y fundidos de un clip con undo/redo."""
        track, clip = self._find_clip(clip_id)
        self._require_unlocked(track)
        changes = {
            key: value
            for key, value in {
                "volume": volume,
                "fade_in_seconds": fade_in_seconds,
                "fade_out_seconds": fade_out_seconds,
            }.items()
            if value is not None
        }
        if not changes:
            return clip
        try:
            updated = replace(clip, **changes)
        except (TypeError, ValueError) as exc:
            raise TimelineEditError(str(exc)) from exc
        self._replace_clip(track, updated)
        return updated

    def set_track_audio_volume(self, track_id: str, volume: float) -> TimelineTrack:
        """Cambia el nivel general de una pista de audio con historial reversible."""
        track = self._track(track_id)
        self._require_unlocked(track)
        try:
            updated = replace(track, volume=volume)
        except (TypeError, ValueError) as exc:
            raise TimelineEditError(str(exc)) from exc
        self._replace_track(updated)
        return updated

    def set_clip_audio_processing(
        self,
        clip_id: str,
        *,
        normalize: bool | None = None,
        target_lufs: float | None = None,
        noise_reduction: float | None = None,
        voice_denoise_model_path: str | None = None,
    ) -> TimelineClip:
        """Configura normalización y reducción local de ruido con undo/redo."""
        track, clip = self._find_clip(clip_id)
        self._require_unlocked(track)
        changes = {
            key: value
            for key, value in {
                "audio_normalize": normalize,
                "audio_target_lufs": target_lufs,
                "audio_noise_reduction": noise_reduction,
                "voice_denoise_model_path": voice_denoise_model_path,
            }.items()
            if value is not None
        }
        if not changes:
            return clip
        try:
            updated = replace(clip, **changes)
        except (TypeError, ValueError) as exc:
            raise TimelineEditError(str(exc)) from exc
        self._replace_clip(track, updated)
        return updated

    def set_track_audio_routing(
        self,
        track_id: str,
        *,
        role: str | None = None,
        ducking_enabled: bool | None = None,
        ducking_threshold: float | None = None,
        ducking_ratio: float | None = None,
        ducking_attenuation_db: float | None = None,
        ducking_attack_ms: int | None = None,
        ducking_release_ms: int | None = None,
    ) -> TimelineTrack:
        """Define si una pista es voz/música y cómo se activa el ducking."""
        track = self._track(track_id)
        self._require_unlocked(track)
        changes = {
            key: value
            for key, value in {
                "audio_role": role,
                "ducking_enabled": ducking_enabled,
                "ducking_threshold": ducking_threshold,
                "ducking_ratio": ducking_ratio,
                "ducking_attenuation_db": ducking_attenuation_db,
                "ducking_attack_ms": ducking_attack_ms,
                "ducking_release_ms": ducking_release_ms,
            }.items()
            if value is not None
        }
        if not changes:
            return track
        try:
            updated = replace(track, **changes)
        except (TypeError, ValueError) as exc:
            raise TimelineEditError(str(exc)) from exc
        self._replace_track(updated)
        return updated

    def set_clip_audio_keyframe(
        self,
        clip_id: str,
        time_seconds: float,
        *,
        volume: float | None = None,
    ) -> TimelineClip:
        """Inserta o actualiza un punto de automatización en tiempo local."""
        track, clip = self._find_clip(clip_id)
        self._require_unlocked(track)
        try:
            key_time = float(time_seconds)
            current = clip.audio_volume_at(key_time)
            frame = AudioKeyframe(
                time_seconds=key_time,
                volume=current if volume is None else volume,
                interpolation=next(
                    (
                        item.interpolation for item in clip.audio_keyframes
                        if abs(item.time_seconds - key_time) <= 1e-6
                    ),
                    "linear",
                ),
            )
            if frame.time_seconds > clip.duration + 1e-6:
                raise ValueError("El fotograma de audio supera la duración del clip.")
            remaining = tuple(
                item for item in clip.audio_keyframes
                if abs(item.time_seconds - frame.time_seconds) > 1e-6
            )
            updated = replace(
                clip,
                audio_keyframes=tuple(sorted(
                    (*remaining, frame), key=lambda item: item.time_seconds,
                )),
            )
        except (TypeError, ValueError, OverflowError) as exc:
            raise TimelineEditError(str(exc)) from exc
        self._replace_clip(track, updated)
        return updated

    def remove_clip_audio_keyframe(
        self,
        clip_id: str,
        time_seconds: float,
        *,
        tolerance_seconds: float = 0.0,
    ) -> TimelineClip:
        """Elimina el punto de automatización más cercano a la posición dada."""
        track, clip = self._find_clip(clip_id)
        self._require_unlocked(track)
        try:
            target = float(time_seconds)
            tolerance = float(tolerance_seconds)
            if (
                not math.isfinite(target) or not math.isfinite(tolerance)
                or target < 0.0 or tolerance < 0.0
            ):
                raise ValueError("El tiempo o la tolerancia del fotograma de audio no son válidos.")
            if not clip.audio_keyframes:
                raise ValueError("El clip no contiene fotogramas de audio.")
            nearest = min(
                clip.audio_keyframes,
                key=lambda item: abs(item.time_seconds - target),
            )
            if abs(nearest.time_seconds - target) > tolerance + 1e-6:
                raise ValueError("No hay un fotograma de audio en la posición actual.")
            updated = replace(
                clip,
                audio_keyframes=tuple(
                    item for item in clip.audio_keyframes if item != nearest
                ),
            )
        except (TypeError, ValueError, OverflowError) as exc:
            raise TimelineEditError(str(exc)) from exc
        self._replace_clip(track, updated)
        return updated

    def set_clip_audio_keyframe_interpolation(
        self,
        clip_id: str,
        time_seconds: float,
        interpolation: str,
        *,
        tolerance_seconds: float = 0.0,
    ) -> TimelineClip:
        """Cambia la curva de salida del punto de volumen seleccionado."""
        track, clip = self._find_clip(clip_id)
        self._require_unlocked(track)
        try:
            target = float(time_seconds)
            tolerance = float(tolerance_seconds)
            if (
                not math.isfinite(target) or not math.isfinite(tolerance)
                or target < 0.0 or tolerance < 0.0
            ):
                raise ValueError("El tiempo o la tolerancia del fotograma de audio no son válidos.")
            if not clip.audio_keyframes:
                raise ValueError("El clip no contiene fotogramas de audio.")
            nearest = min(
                clip.audio_keyframes,
                key=lambda item: abs(item.time_seconds - target),
            )
            if abs(nearest.time_seconds - target) > tolerance + 1e-6:
                raise ValueError("No hay un fotograma de audio en la posición actual.")
            updated_frame = replace(nearest, interpolation=interpolation)
            updated = replace(
                clip,
                audio_keyframes=tuple(
                    updated_frame if item == nearest else item
                    for item in clip.audio_keyframes
                ),
            )
        except (TypeError, ValueError, OverflowError) as exc:
            raise TimelineEditError(str(exc)) from exc
        self._replace_clip(track, updated)
        return updated

    def reset_clip_transform(self, clip_id: str) -> TimelineClip:
        """Restablece la transformación base y elimina la animación del clip."""
        track, clip = self._find_clip(clip_id)
        self._require_unlocked(track)
        updated = replace(
            clip,
            position_x=0.0,
            position_y=0.0,
            scale_x=1.0,
            scale_y=1.0,
            rotation_degrees=0.0,
            opacity=1.0,
            keyframes=(),
        )
        self._replace_clip(track, updated)
        return updated

    def _expand_group_clip_ids(self, clip_ids: Iterable[str]) -> tuple[str, ...]:
        """Expande cualquier selección para incluir todos los miembros de sus grupos."""
        requested = tuple(dict.fromkeys(str(value or "").strip() for value in clip_ids))
        if not requested:
            raise TimelineEditError("Selecciona al menos un clip.")
        selected = set(requested)
        group_ids: set[str] = set()
        for clip_id in requested:
            _track, clip = self._find_clip(clip_id)
            if clip.group_id:
                group_ids.add(clip.group_id)
        if group_ids:
            selected.update(
                clip.clip_id
                for track in self._document.tracks
                for clip in track.clips
                if clip.group_id in group_ids
            )
        return tuple(
            clip.clip_id
            for track in sorted(self._document.tracks, key=lambda item: item.order)
            for clip in sorted(track.clips, key=lambda item: (item.timeline_start, item.clip_id))
            if clip.clip_id in selected
        )

    def copy_clips(self, clip_ids: Iterable[str]) -> tuple[TimelineClip, ...]:
        """Devuelve una instantánea inmutable de los clips seleccionados, sin tocar el historial."""
        expanded = set(self._expand_group_clip_ids(clip_ids))
        if any(
            clip_id in {transition.from_clip_id, transition.to_clip_id}
            for transition in self._document.transitions
            for clip_id in expanded
        ):
            raise TimelineEditError(
                "Quita primero las transiciones asociadas antes de copiar esos clips."
            )
        return tuple(
            clip
            for track in sorted(self._document.tracks, key=lambda item: item.order)
            for clip in sorted(track.clips, key=lambda item: (item.timeline_start, item.clip_id))
            if clip.clip_id in expanded
        )

    def paste_clips(
        self,
        copied_clips: Iterable[TimelineClip],
        timeline_start: float,
    ) -> tuple[TimelineClip, ...]:
        """Pega una instantánea en el cabezal, conservando tiempos relativos y grupos."""
        try:
            source_clips = tuple(copied_clips)
            target_start = float(timeline_start)
        except (TypeError, ValueError, OverflowError) as exc:
            raise TimelineEditError("Los datos del portapapeles o el destino no son válidos.") from exc
        if not source_clips or any(not isinstance(item, TimelineClip) for item in source_clips):
            raise TimelineEditError("El portapapeles no contiene clips válidos.")
        if not math.isfinite(target_start) or target_start < 0.0:
            raise TimelineEditError("La posición de pegado debe ser un tiempo válido y no negativo.")

        source_ids = {clip.clip_id for clip in source_clips}
        if any(
            transition.from_clip_id in source_ids or transition.to_clip_id in source_ids
            for transition in self._document.transitions
        ):
            raise TimelineEditError(
                "Quita primero las transiciones asociadas antes de pegar esos clips."
            )

        origin = min(clip.timeline_start for clip in source_clips)
        group_map: dict[str, str] = {}
        track_map = {track.track_id: track for track in self._document.tracks}
        by_track: dict[str, list[TimelineClip]] = {}
        pasted: list[TimelineClip] = []
        for source in source_clips:
            track = track_map.get(source.track_id)
            if track is None:
                raise TimelineEditError(f"No existe la pista de destino '{source.track_id}'.")
            self._require_unlocked(track)
            self._asset(source.asset_id)
            new_group_id = ""
            if source.group_id:
                new_group_id = group_map.setdefault(source.group_id, str(uuid4()))
            try:
                clip = replace(
                    source,
                    clip_id=str(uuid4()),
                    timeline_start=target_start + source.timeline_start - origin,
                    group_id=new_group_id,
                )
            except (TypeError, ValueError) as exc:
                raise TimelineEditError(str(exc)) from exc
            by_track.setdefault(track.track_id, []).append(clip)
            pasted.append(clip)

        tracks = tuple(
            replace(track, clips=(*track.clips, *by_track[track.track_id]))
            if track.track_id in by_track else track
            for track in self._document.tracks
        )
        self._commit(replace(self._document, tracks=tracks))
        return tuple(pasted)

    def group_clips(self, clip_ids: Iterable[str]) -> tuple[TimelineClip, ...]:
        """Agrupa clips de una o varias pistas; seleccionar un miembro representa al grupo."""
        expanded = self._expand_group_clip_ids(clip_ids)
        if len(expanded) < 2:
            raise TimelineEditError("Selecciona al menos dos clips para agrupar.")
        selected = set(expanded)
        if any(
            {transition.from_clip_id, transition.to_clip_id} & selected
            for transition in self._document.transitions
        ):
            raise TimelineEditError(
                "Quita primero las transiciones asociadas antes de agrupar esos clips."
            )
        group_id = str(uuid4())
        tracks: list[TimelineTrack] = []
        updated: list[TimelineClip] = []
        for track in self._document.tracks:
            changed = False
            clips: list[TimelineClip] = []
            if any(clip.clip_id in selected for clip in track.clips):
                self._require_unlocked(track)
            for clip in track.clips:
                if clip.clip_id in selected:
                    clip = replace(clip, group_id=group_id)
                    changed = True
                    updated.append(clip)
                clips.append(clip)
            tracks.append(replace(track, clips=tuple(clips)) if changed else track)
        self._commit(replace(self._document, tracks=tuple(tracks)))
        return tuple(updated)

    def ungroup_clips(self, clip_ids: Iterable[str]) -> tuple[TimelineClip, ...]:
        """Desagrupa todos los miembros de los grupos representados por la selección."""
        expanded = self._expand_group_clip_ids(clip_ids)
        selected = set(expanded)
        grouped = {
            clip.clip_id
            for track in self._document.tracks
            for clip in track.clips
            if clip.clip_id in selected and clip.group_id
        }
        if not grouped:
            raise TimelineEditError("La selección no pertenece a ningún grupo.")
        tracks: list[TimelineTrack] = []
        updated: list[TimelineClip] = []
        for track in self._document.tracks:
            changed = False
            clips: list[TimelineClip] = []
            if any(clip.clip_id in grouped for clip in track.clips):
                self._require_unlocked(track)
            for clip in track.clips:
                if clip.clip_id in grouped:
                    clip = replace(clip, group_id="")
                    changed = True
                    updated.append(clip)
                clips.append(clip)
            tracks.append(replace(track, clips=tuple(clips)) if changed else track)
        self._commit(replace(self._document, tracks=tuple(tracks)))
        return tuple(updated)


    def move_clips_between_tracks(
        self,
        clip_ids: Iterable[str],
        delta_seconds: float,
        *,
        anchor_clip_id: str,
        target_track_id: str,
    ) -> tuple[TimelineClip, ...]:
        """Mueve una selección conservando su desplazamiento relativo entre filas."""
        expanded = self._expand_group_clip_ids(clip_ids)
        selected = set(expanded)
        anchor_id = str(anchor_clip_id or "").strip()
        if anchor_id not in selected:
            raise TimelineEditError("El clip de referencia debe formar parte de la selección.")
        try:
            delta = float(delta_seconds)
        except (TypeError, ValueError, OverflowError) as exc:
            raise TimelineEditError("El desplazamiento no es numérico.") from exc
        if not math.isfinite(delta):
            raise TimelineEditError("El desplazamiento debe ser finito.")

        ordered_tracks = sorted(self._document.tracks, key=lambda item: item.order)
        track_indices = {
            track.track_id: index for index, track in enumerate(ordered_tracks)
        }
        anchor_track, _anchor = self._find_clip(anchor_id)
        destination = self._track(target_track_id)
        row_delta = track_indices[destination.track_id] - track_indices[anchor_track.track_id]
        if row_delta == 0:
            return self.move_clips(expanded, delta)

        moved_by_id: dict[str, TimelineClip] = {}
        for source_track in self._document.tracks:
            for clip in source_track.clips:
                if clip.clip_id not in selected:
                    continue
                self._require_unlocked(source_track)
                self._require_transition_free(clip.clip_id)
                source_index = track_indices[source_track.track_id]
                destination_index = source_index + row_delta
                if not 0 <= destination_index < len(ordered_tracks):
                    raise TimelineEditError(
                        "El movimiento dejaría un clip fuera de las pistas disponibles."
                    )
                target_track = ordered_tracks[destination_index]
                self._require_unlocked(target_track)
                asset = self._asset(clip.asset_id)
                if asset.media_type not in TRACK_MEDIA_TYPES[target_track.kind]:
                    raise TimelineEditError(
                        f"El medio '{asset.asset_id}' no es compatible con la pista '{target_track.name}'."
                    )
                next_start = clip.timeline_start + delta
                if next_start < -1e-6:
                    raise TimelineEditError(
                        "El movimiento dejaría un clip antes del inicio de la línea de tiempo."
                    )
                moved_by_id[clip.clip_id] = replace(
                    clip,
                    track_id=target_track.track_id,
                    timeline_start=max(0.0, next_start),
                )

        updated_tracks: list[TimelineTrack] = []
        for track in self._document.tracks:
            retained = [
                clip for clip in track.clips
                if clip.clip_id not in selected
            ]
            additions = [
                moved for moved in moved_by_id.values()
                if moved.track_id == track.track_id
            ]
            if additions or len(retained) != len(track.clips):
                clips = tuple(sorted(
                    (*retained, *additions),
                    key=lambda item: (item.timeline_start, item.clip_id),
                ))
                updated_tracks.append(replace(track, clips=clips))
            else:
                updated_tracks.append(track)

        self._commit(replace(self._document, tracks=tuple(updated_tracks)))
        return tuple(moved_by_id[clip_id] for clip_id in expanded)

    def move_clips(
        self,
        clip_ids: Iterable[str],
        delta_seconds: float,
    ) -> tuple[TimelineClip, ...]:
        """Desplaza la selección o el grupo completo el mismo intervalo temporal."""
        expanded = self._expand_group_clip_ids(clip_ids)
        try:
            delta = float(delta_seconds)
        except (TypeError, ValueError, OverflowError) as exc:
            raise TimelineEditError("El desplazamiento no es numérico.") from exc
        if not math.isfinite(delta):
            raise TimelineEditError("El desplazamiento debe ser finito.")
        selected = set(expanded)
        updated: list[TimelineClip] = []
        tracks: list[TimelineTrack] = []
        for track in self._document.tracks:
            changed = False
            clips: list[TimelineClip] = []
            if any(clip.clip_id in selected for clip in track.clips):
                self._require_unlocked(track)
            for clip in track.clips:
                if clip.clip_id in selected:
                    self._require_transition_free(clip.clip_id)
                    next_start = clip.timeline_start + delta
                    if next_start < -1e-6:
                        raise TimelineEditError("El desplazamiento dejaría un clip antes del inicio de la línea de tiempo.")
                    clip = replace(clip, timeline_start=max(0.0, next_start))
                    changed = True
                    updated.append(clip)
                clips.append(clip)
            tracks.append(replace(track, clips=tuple(clips)) if changed else track)
        self._commit(replace(self._document, tracks=tuple(tracks)))
        return tuple(updated)

    def remove_clips(self, clip_ids: Iterable[str]) -> tuple[TimelineClip, ...]:
        """Elimina una selección completa con una única operación reversible."""
        expanded = self._expand_group_clip_ids(clip_ids)
        selected = set(expanded)
        for transition in self._document.transitions:
            endpoints = {transition.from_clip_id, transition.to_clip_id}
            if endpoints & selected and not endpoints <= selected:
                raise TimelineEditError(
                    "Selecciona ambos clips de la transición o quítala antes de eliminar."
                )
        removed: list[TimelineClip] = []
        tracks: list[TimelineTrack] = []
        for track in self._document.tracks:
            if any(clip.clip_id in selected for clip in track.clips):
                self._require_unlocked(track)
            kept = []
            for clip in track.clips:
                if clip.clip_id in selected:
                    removed.append(clip)
                else:
                    kept.append(clip)
            tracks.append(replace(track, clips=tuple(kept)) if len(kept) != len(track.clips) else track)
        transitions = tuple(
            transition for transition in self._document.transitions
            if transition.from_clip_id not in selected
            and transition.to_clip_id not in selected
        )
        self._commit(replace(
            self._document,
            tracks=tuple(tracks),
            transitions=transitions,
        ))
        return tuple(removed)


    def insert_clips_ripple(
        self,
        incoming_clips: Iterable[TimelineClip],
        timeline_start: float,
    ) -> tuple[TimelineClip, ...]:
        """Inserta una secuencia y abre el mismo espacio en todas las pistas."""
        pasted, target_start, insert_duration = self._prepare_incoming_clips(
            incoming_clips, timeline_start,
        )
        tolerance = 1e-6
        for transition in self._document.transitions:
            for clip_id in (transition.from_clip_id, transition.to_clip_id):
                _track, clip = self._find_clip(clip_id)
                if clip.timeline_start + tolerance < target_start < clip.timeline_end - tolerance:
                    raise TimelineEditError(
                        "No se puede insertar dentro de un clip que participa en una transición."
                    )

        incoming_by_track: dict[str, list[TimelineClip]] = {}
        for clip in pasted:
            incoming_by_track.setdefault(clip.track_id, []).append(clip)

        updated_tracks: list[TimelineTrack] = []
        for track in self._document.tracks:
            changed = False
            shifted_clips: list[TimelineClip] = []
            for clip in track.clips:
                if clip.timeline_end <= target_start + tolerance:
                    shifted_clips.append(clip)
                    continue
                changed = True
                if clip.timeline_start >= target_start - tolerance:
                    shifted_clips.append(replace(
                        clip, timeline_start=clip.timeline_start + insert_duration,
                    ))
                    continue

                left = self._clip_segment(
                    clip, clip.timeline_start, target_start, clip_id=clip.clip_id,
                )
                right = self._clip_segment(
                    clip, target_start, clip.timeline_end, clip_id=str(uuid4()),
                )
                shifted_clips.extend((
                    left,
                    replace(
                        right,
                        timeline_start=target_start + insert_duration,
                    ),
                ))
            if changed:
                self._require_unlocked(track)
            additions = incoming_by_track.get(track.track_id, ())
            updated_tracks.append(replace(
                track,
                clips=tuple(sorted(
                    (*shifted_clips, *additions),
                    key=lambda item: (item.timeline_start, item.clip_id),
                )),
            ))

        markers = tuple(
            replace(marker, time_seconds=marker.time_seconds + insert_duration)
            if marker.time_seconds >= target_start - tolerance else marker
            for marker in self._document.markers
        )
        try:
            updated = replace(
                self._document,
                tracks=tuple(updated_tracks),
                markers=markers,
            )
            self._commit(updated)
        except (TypeError, ValueError) as exc:
            raise TimelineEditError(str(exc)) from exc
        return pasted

    def overwrite_clips(
        self,
        incoming_clips: Iterable[TimelineClip],
        timeline_start: float,
    ) -> tuple[TimelineClip, ...]:
        """Sobrescribe los intervalos entrantes sin desplazar el contenido posterior."""
        pasted, _target_start, _span = self._prepare_incoming_clips(
            incoming_clips, timeline_start,
        )
        incoming_by_track: dict[str, list[TimelineClip]] = {}
        intervals_by_track: dict[str, list[tuple[float, float]]] = {}
        for clip in pasted:
            incoming_by_track.setdefault(clip.track_id, []).append(clip)
            intervals_by_track.setdefault(clip.track_id, []).append(
                (clip.timeline_start, clip.timeline_end)
            )
        merged_by_track = {
            track_id: self._merge_time_intervals(intervals)
            for track_id, intervals in intervals_by_track.items()
        }

        for transition in self._document.transitions:
            for clip_id in (transition.from_clip_id, transition.to_clip_id):
                track, clip = self._find_clip(clip_id)
                intervals = merged_by_track.get(track.track_id, ())
                if any(
                    clip.timeline_start < end - 1e-6
                    and clip.timeline_end > start + 1e-6
                    for start, end in intervals
                ):
                    raise TimelineEditError(
                        "No se puede sobrescribir un clip que participa en una transición."
                    )

        updated_tracks: list[TimelineTrack] = []
        for track in self._document.tracks:
            intervals = merged_by_track.get(track.track_id)
            if not intervals:
                updated_tracks.append(track)
                continue
            self._require_unlocked(track)
            remaining: list[TimelineClip] = []
            for clip in track.clips:
                remaining.extend(self._subtract_clip_intervals(clip, intervals))
            remaining.extend(incoming_by_track[track.track_id])
            updated_tracks.append(replace(
                track,
                clips=tuple(sorted(
                    remaining,
                    key=lambda item: (item.timeline_start, item.clip_id),
                )),
            ))

        try:
            self._commit(replace(self._document, tracks=tuple(updated_tracks)))
        except (TypeError, ValueError) as exc:
            raise TimelineEditError(str(exc)) from exc
        return pasted

    def ripple_delete_all_tracks(
        self,
        clip_ids: Iterable[str],
    ) -> tuple[TimelineClip, ...]:
        """Elimina los intervalos seleccionados en toda la línea de tiempo y la sincroniza."""
        selected_ids = set(self._expand_group_clip_ids(clip_ids))
        selected_clips = [
            clip
            for track in self._document.tracks
            for clip in track.clips
            if clip.clip_id in selected_ids
        ]
        intervals = self._merge_time_intervals(
            (clip.timeline_start, clip.timeline_end) for clip in selected_clips
        )
        if not intervals:
            raise TimelineEditError("Selecciona al menos un clip.")

        for transition in self._document.transitions:
            for clip_id in (transition.from_clip_id, transition.to_clip_id):
                _track, clip = self._find_clip(clip_id)
                if any(
                    clip.timeline_start < end - 1e-6
                    and clip.timeline_end > start + 1e-6
                    for start, end in intervals
                ):
                    raise TimelineEditError(
                        "Ripple Delete global no puede cortar clips que participan en transiciones."
                    )

        removed: list[TimelineClip] = []
        updated_tracks: list[TimelineTrack] = []
        for track in self._document.tracks:
            updated_clips: list[TimelineClip] = []
            changed = False
            for clip in track.clips:
                segments = self._subtract_clip_intervals(clip, intervals)
                if not segments:
                    removed.append(clip)
                    changed = True
                    continue
                if len(segments) != 1 or segments[0] != clip:
                    changed = True
                for segment in segments:
                    shifted_start = self._compress_time(segment.timeline_start, intervals)
                    if shifted_start < segment.timeline_start - 1e-6:
                        changed = True
                        segment = replace(segment, timeline_start=shifted_start)
                    updated_clips.append(segment)
            if changed:
                self._require_unlocked(track)
            updated_tracks.append(replace(
                track,
                clips=tuple(sorted(
                    updated_clips,
                    key=lambda item: (item.timeline_start, item.clip_id),
                )),
            ))

        markers = tuple(
            replace(
                marker,
                time_seconds=self._compress_time(marker.time_seconds, intervals),
            )
            for marker in self._document.markers
        )
        try:
            self._commit(replace(
                self._document,
                tracks=tuple(updated_tracks),
                markers=markers,
            ))
        except (TypeError, ValueError) as exc:
            raise TimelineEditError(str(exc)) from exc
        return tuple(removed)

    def _prepare_incoming_clips(
        self,
        incoming_clips: Iterable[TimelineClip],
        timeline_start: float,
    ) -> tuple[tuple[TimelineClip, ...], float, float]:
        try:
            source_clips = tuple(incoming_clips)
            target_start = float(timeline_start)
        except (TypeError, ValueError, OverflowError) as exc:
            raise TimelineEditError("Los clips entrantes o el destino no son válidos.") from exc
        if not source_clips or any(not isinstance(item, TimelineClip) for item in source_clips):
            raise TimelineEditError("No hay clips válidos para insertar.")
        if not math.isfinite(target_start) or target_start < 0.0:
            raise TimelineEditError("La posición de edición debe ser válida y no negativa.")

        source_ids = {clip.clip_id for clip in source_clips}
        if any(
            transition.from_clip_id in source_ids or transition.to_clip_id in source_ids
            for transition in self._document.transitions
        ):
            raise TimelineEditError(
                "Quita primero las transiciones asociadas antes de insertar estos clips."
            )
        origin = min(clip.timeline_start for clip in source_clips)
        latest_end = max(clip.timeline_end for clip in source_clips)
        span = latest_end - origin
        if span <= 1e-6:
            raise TimelineEditError("La secuencia entrante debe tener una duración positiva.")

        groups: dict[str, str] = {}
        tracks_by_id = {track.track_id: track for track in self._document.tracks}
        pasted: list[TimelineClip] = []
        for source in source_clips:
            destination = tracks_by_id.get(source.track_id)
            if destination is None:
                raise TimelineEditError(
                    f"No existe la pista de destino '{source.track_id}'."
                )
            self._require_unlocked(destination)
            self._asset(source.asset_id)
            group_id = groups.setdefault(source.group_id, str(uuid4())) if source.group_id else ""
            try:
                pasted.append(replace(
                    source,
                    clip_id=str(uuid4()),
                    timeline_start=target_start + source.timeline_start - origin,
                    group_id=group_id,
                ))
            except (TypeError, ValueError) as exc:
                raise TimelineEditError(str(exc)) from exc
        return tuple(pasted), target_start, span

    @staticmethod
    def _merge_time_intervals(
        intervals: Iterable[tuple[float, float]],
    ) -> list[tuple[float, float]]:
        ordered = sorted((float(start), float(end)) for start, end in intervals)
        merged: list[tuple[float, float]] = []
        for start, end in ordered:
            if merged and start <= merged[-1][1] + 1e-6:
                merged[-1] = (merged[-1][0], max(merged[-1][1], end))
            else:
                merged.append((start, end))
        return merged

    @staticmethod
    def _compress_time(
        time_seconds: float,
        intervals: Iterable[tuple[float, float]],
    ) -> float:
        removed = sum(
            max(0.0, min(time_seconds, end) - start)
            for start, end in intervals
        )
        return max(0.0, time_seconds - removed)

    def _subtract_clip_intervals(
        self,
        clip: TimelineClip,
        intervals: Iterable[tuple[float, float]],
    ) -> list[TimelineClip]:
        """Devuelve los fragmentos del clip que quedan fuera de los intervalos dados."""
        pieces: list[tuple[float, float]] = []
        cursor = clip.timeline_start
        end_of_clip = clip.timeline_end
        for start, end in intervals:
            if end <= cursor + 1e-6:
                continue
            if start >= end_of_clip - 1e-6:
                break
            if start > cursor + 1e-6:
                pieces.append((cursor, min(start, end_of_clip)))
            cursor = max(cursor, end)
            if cursor >= end_of_clip - 1e-6:
                break
        if cursor < end_of_clip - 1e-6:
            pieces.append((cursor, end_of_clip))
        if len(pieces) == 1 and math.isclose(
            pieces[0][0], clip.timeline_start, abs_tol=1e-6
        ) and math.isclose(pieces[0][1], clip.timeline_end, abs_tol=1e-6):
            return [clip]
        return [
            self._clip_segment(
                clip, start, end,
                clip_id=clip.clip_id if index == 0 else str(uuid4()),
            )
            for index, (start, end) in enumerate(pieces)
            if end - start > 1e-6
        ]

    @staticmethod
    def _clip_segment(
        clip: TimelineClip,
        timeline_start: float,
        timeline_end: float,
        *,
        clip_id: str,
    ) -> TimelineClip:
        """Crea un segmento con fuente, keyframes y fundidos ajustados al nuevo tramo."""
        start_offset = max(0.0, timeline_start - clip.timeline_start)
        end_offset = min(clip.duration, timeline_end - clip.timeline_start)
        segment_duration = end_offset - start_offset
        if segment_duration <= 1e-6:
            raise TimelineEditError("El fragmento resultante sería demasiado corto.")

        source_offset_start = clip.source_offset_at_timeline_time(start_offset)
        source_offset_end = clip.source_offset_at_timeline_time(end_offset)
        source_start = clip.source_start + source_offset_start
        source_end = clip.source_start + source_offset_end
        start_rate = clip.playback_rate_at_source_offset(source_offset_start)
        speed_interpolation = next(
            (
                frame.interpolation for frame in reversed(clip.speed_keyframes)
                if frame.time_seconds <= source_offset_start + 1e-6
            ),
            "linear",
        )
        end_speed_interpolation = next(
            (
                frame.interpolation for frame in reversed(clip.speed_keyframes)
                if frame.time_seconds <= source_offset_end + 1e-6
            ),
            "linear",
        )
        speed_keyframes = (
            SpeedKeyframe(0.0, start_rate, speed_interpolation),
            *(
                replace(
                    frame,
                    time_seconds=frame.time_seconds - source_offset_start,
                )
                for frame in clip.speed_keyframes
                if source_offset_start + 1e-6 < frame.time_seconds
                < source_offset_end - 1e-6
            ),
            SpeedKeyframe(
                source_offset_end - source_offset_start,
                clip.playback_rate_at_source_offset(source_offset_end),
                end_speed_interpolation,
            ),
        ) if clip.speed_keyframes else ()
        changes = {
            "clip_id": clip_id,
            "timeline_start": timeline_start,
            "source_start": source_start,
            "source_end": source_end,
            "playback_rate": start_rate,
            "speed_keyframes": speed_keyframes,
        }
        if clip.keyframes:
            initial = clip.transform_at(start_offset)
            changes.update({
                "position_x": initial.position_x,
                "position_y": initial.position_y,
                "scale_x": initial.scale_x,
                "scale_y": initial.scale_y,
                "rotation_degrees": initial.rotation_degrees,
                "opacity": initial.opacity,
                "keyframes": (
                    replace(initial, time_seconds=0.0),
                    *(
                        replace(
                            frame,
                            time_seconds=frame.time_seconds - start_offset,
                        )
                        for frame in clip.keyframes
                        if start_offset + 1e-6 < frame.time_seconds < end_offset - 1e-6
                    ),
                ),
            })
        if clip.audio_keyframes:
            initial_volume = clip.audio_volume_at(start_offset)
            interpolation = next(
                (
                    frame.interpolation for frame in reversed(clip.audio_keyframes)
                    if frame.time_seconds <= start_offset + 1e-6
                ),
                "linear",
            )
            changes.update({
                "volume": initial_volume,
                "audio_keyframes": (
                    AudioKeyframe(0.0, initial_volume, interpolation),
                    *(
                        replace(
                            frame,
                            time_seconds=frame.time_seconds - start_offset,
                        )
                        for frame in clip.audio_keyframes
                        if start_offset + 1e-6 < frame.time_seconds < end_offset - 1e-6
                    ),
                ),
            })
        fade_in = max(0.0, min(
            segment_duration, clip.fade_in_seconds - start_offset,
        ))
        fade_out_start = clip.duration - clip.fade_out_seconds
        fade_out = max(0.0, min(
            segment_duration, end_offset - max(start_offset, fade_out_start),
        ))
        if fade_in + fade_out > segment_duration:
            fade_out = max(0.0, segment_duration - fade_in)
        changes["fade_in_seconds"] = fade_in
        changes["fade_out_seconds"] = fade_out
        try:
            return replace(clip, **changes)
        except (TypeError, ValueError) as exc:
            raise TimelineEditError(str(exc)) from exc

    def ripple_delete_clips(self, clip_ids: Iterable[str]) -> tuple[TimelineClip, ...]:
        """Elimina clips de una misma pista y cierra sus huecos sin tocar las demás pistas."""
        expanded = self._expand_group_clip_ids(clip_ids)
        selected = set(expanded)
        selected_clips = [
            (track, clip)
            for track in self._document.tracks
            for clip in track.clips
            if clip.clip_id in selected
        ]
        track_ids = {track.track_id for track, _clip in selected_clips}
        if len(track_ids) != 1:
            raise TimelineEditError(
                "Ripple Delete requiere clips de una misma pista para no desincronizar otras pistas."
            )
        track, _first_clip = selected_clips[0]
        self._require_unlocked(track)
        for clip_id in selected:
            self._require_transition_free(clip_id)

        intervals = sorted(
            (clip.timeline_start, clip.timeline_end)
            for _track, clip in selected_clips
        )
        merged: list[tuple[float, float]] = []
        for start, end in intervals:
            if merged and start <= merged[-1][1] + 1e-6:
                merged[-1] = (merged[-1][0], max(merged[-1][1], end))
            else:
                merged.append((start, end))

        for clip in track.clips:
            if clip.clip_id in selected:
                continue
            if any(
                clip.timeline_start < end - 1e-6
                and clip.timeline_end > start + 1e-6
                for start, end in merged
            ):
                raise TimelineEditError(
                    f"El clip '{clip.label or clip.clip_id}' se solapa con el espacio que se quiere cerrar."
                )

        removed: list[TimelineClip] = []
        remaining: list[TimelineClip] = []
        for clip in track.clips:
            if clip.clip_id in selected:
                removed.append(clip)
                continue
            shift = sum(
                end - start
                for start, end in merged
                if end <= clip.timeline_start + 1e-6
            )
            remaining.append(
                replace(clip, timeline_start=max(0.0, clip.timeline_start - shift))
                if shift > 1e-6 else clip
            )
        updated_track = replace(track, clips=tuple(remaining))
        tracks = tuple(
            updated_track if item.track_id == track.track_id else item
            for item in self._document.tracks
        )
        self._commit(replace(self._document, tracks=tracks))
        return tuple(removed)

    def remove_clip(self, clip_id: str) -> None:
        track, _clip = self._find_clip(clip_id)
        self._require_unlocked(track)
        self._require_transition_free(clip_id)
        updated_track = replace(
            track, clips=tuple(item for item in track.clips if item.clip_id != clip_id),
        )
        self._replace_track(updated_track)

    def add_transition(
        self,
        from_clip_id: str,
        to_clip_id: str,
        duration_seconds: float = 0.5,
        *,
        kind: str = "crossfade",
        transition_id: str | None = None,
    ) -> TimelineTransition:
        """Crea una disolución solapando clips visuales adyacentes y desplazando lo posterior."""
        from_track, outgoing = self._find_clip(from_clip_id)
        to_track, incoming = self._find_clip(to_clip_id)
        if from_track.track_id != to_track.track_id:
            raise TimelineEditError("Los clips deben estar en la misma pista para crear una transición.")
        self._require_unlocked(from_track)
        if from_track.kind not in {"video", "overlay"}:
            raise TimelineEditError("Las transiciones solo están disponibles en pistas de vídeo.")
        if self._asset(outgoing.asset_id).media_type not in {"video", "image"}:
            raise TimelineEditError("El clip de origen no es visual.")
        if self._asset(incoming.asset_id).media_type not in {"video", "image"}:
            raise TimelineEditError("El clip de destino no es visual.")
        self._require_transition_free(from_clip_id)
        self._require_transition_free(to_clip_id)

        ordered = sorted(from_track.clips, key=lambda item: (item.timeline_start, item.clip_id))
        try:
            index = next(i for i, item in enumerate(ordered) if item.clip_id == from_clip_id)
        except StopIteration as exc:
            raise TimelineEditError(f"No existe el clip '{from_clip_id}'.") from exc
        if index + 1 >= len(ordered) or ordered[index + 1].clip_id != to_clip_id:
            raise TimelineEditError("Selecciona dos clips consecutivos de la misma pista.")
        tolerance = 1.0 / self._document.frame_rate + 1e-6
        gap = incoming.timeline_start - outgoing.timeline_end
        if gap < -1e-6:
            raise TimelineEditError("Los clips ya se solapan; elimina ese solapamiento antes de añadir la transición.")
        if gap > tolerance:
            raise TimelineEditError("Los clips deben estar contiguos para añadir la transición.")

        try:
            duration = float(duration_seconds)
            transition = TimelineTransition(
                transition_id=transition_id or str(uuid4()),
                from_clip_id=from_clip_id,
                to_clip_id=to_clip_id,
                kind=kind,
                duration_seconds=duration,
            )
        except (TypeError, ValueError, OverflowError) as exc:
            raise TimelineEditError(str(exc)) from exc
        if duration + 1e-6 < 1.0 / self._document.frame_rate:
            raise TimelineEditError("La transición debe durar al menos un fotograma.")
        maximum_duration = min(outgoing.duration, incoming.duration) - (1.0 / self._document.frame_rate)
        if duration > maximum_duration + 1e-6:
            raise TimelineEditError("La transición debe dejar al menos un fotograma visible de cada clip.")
        transition_start = outgoing.timeline_end - duration
        if any(
            item.clip_id not in {from_clip_id, to_clip_id}
            and item.enabled
            and max(item.timeline_start, transition_start)
            < min(item.timeline_end, outgoing.timeline_end) - 1e-6
            for item in from_track.clips
        ):
            raise TimelineEditError("Otro clip ocupa el espacio de la transición en esta pista.")

        shift_amount = incoming.timeline_start - transition_start
        shifted = tuple(
            replace(item, timeline_start=item.timeline_start - shift_amount)
            if item.timeline_start >= incoming.timeline_start - 1e-6
            else item
            for item in from_track.clips
        )
        updated_track = replace(from_track, clips=shifted)
        tracks = tuple(
            updated_track if item.track_id == from_track.track_id else item
            for item in self._document.tracks
        )
        self._commit(replace(
            self._document,
            tracks=tracks,
            transitions=(*self._document.transitions, transition),
        ))
        return transition

    def update_transition(
        self,
        transition_id: str,
        duration_seconds: float,
    ) -> TimelineTransition:
        """Cambia la duración y desplaza de forma solidaria los clips posteriores."""
        current = self._find_transition(transition_id)
        track, outgoing = self._find_clip(current.from_clip_id)
        _incoming_track, incoming = self._find_clip(current.to_clip_id)
        self._require_unlocked(track)
        try:
            updated = replace(current, duration_seconds=duration_seconds)
        except (TypeError, ValueError) as exc:
            raise TimelineEditError(str(exc)) from exc
        if updated.duration_seconds + 1e-6 < 1.0 / self._document.frame_rate:
            raise TimelineEditError("La transición debe durar al menos un fotograma.")
        maximum_duration = min(outgoing.duration, incoming.duration) - (1.0 / self._document.frame_rate)
        if updated.duration_seconds > maximum_duration + 1e-6:
            raise TimelineEditError("La transición debe dejar al menos un fotograma visible de cada clip.")
        next_start = outgoing.timeline_end - updated.duration_seconds
        previous_start = incoming.timeline_start
        delta = previous_start - next_start
        if any(
            item.clip_id not in {outgoing.clip_id, incoming.clip_id}
            and item.enabled
            and max(item.timeline_start, next_start)
            < min(item.timeline_end, outgoing.timeline_end) - 1e-6
            for item in track.clips
        ):
            raise TimelineEditError("Otro clip ocupa el espacio solicitado para la transición.")
        shifted = tuple(
            replace(item, timeline_start=item.timeline_start - delta)
            if item.timeline_start >= previous_start - 1e-6
            else item
            for item in track.clips
        )
        updated_track = replace(track, clips=shifted)
        tracks = tuple(
            updated_track if item.track_id == track.track_id else item
            for item in self._document.tracks
        )
        transitions = tuple(
            updated if item.transition_id == transition_id else item
            for item in self._document.transitions
        )
        self._commit(replace(self._document, tracks=tracks, transitions=transitions))
        return updated

    def remove_transition(self, transition_id: str) -> None:
        """Quita la disolución y recupera el montaje contiguo desplazando el resto."""
        current = self._find_transition(transition_id)
        track, outgoing = self._find_clip(current.from_clip_id)
        _incoming_track, incoming = self._find_clip(current.to_clip_id)
        self._require_unlocked(track)
        delta = current.duration_seconds
        restore_from = incoming.timeline_start
        shifted = tuple(
            replace(item, timeline_start=item.timeline_start + delta)
            if item.timeline_start >= restore_from - 1e-6
            else item
            for item in track.clips
        )
        updated_track = replace(track, clips=shifted)
        tracks = tuple(
            updated_track if item.track_id == track.track_id else item
            for item in self._document.tracks
        )
        transitions = tuple(
            item for item in self._document.transitions
            if item.transition_id != transition_id
        )
        self._commit(replace(self._document, tracks=tracks, transitions=transitions))

    def add_marker(
        self,
        time_seconds: float,
        label: str = "Marcador",
        *,
        marker_id: str | None = None,
    ) -> TimelineMarker:
        """Añade un marcador temporal dentro de la duración del montaje."""
        try:
            marker = TimelineMarker(
                marker_id=marker_id or str(uuid4()),
                time_seconds=time_seconds,
                label=label,
            )
            if marker.time_seconds > self._document.duration + 1e-6:
                raise ValueError("El marcador no puede superar la duración de la línea de tiempo.")
            self._commit(replace(
                self._document,
                markers=(*self._document.markers, marker),
            ))
        except (TypeError, ValueError) as exc:
            raise TimelineEditError(str(exc)) from exc
        return marker

    def update_marker(
        self,
        marker_id: str,
        *,
        time_seconds: float | None = None,
        label: str | None = None,
    ) -> TimelineMarker:
        """Actualiza el tiempo o nombre de un marcador con historial reversible."""
        current = next(
            (item for item in self._document.markers if item.marker_id == marker_id),
            None,
        )
        if current is None:
            raise TimelineEditError(f"No existe el marcador '{marker_id}'.")
        try:
            updated = TimelineMarker(
                marker_id=current.marker_id,
                time_seconds=current.time_seconds if time_seconds is None else time_seconds,
                label=current.label if label is None else label,
            )
            if updated.time_seconds > self._document.duration + 1e-6:
                raise ValueError("El marcador no puede superar la duración de la línea de tiempo.")
            self._commit(replace(
                self._document,
                markers=tuple(
                    updated if item.marker_id == marker_id else item
                    for item in self._document.markers
                ),
            ))
        except (TypeError, ValueError) as exc:
            raise TimelineEditError(str(exc)) from exc
        return updated

    def remove_marker(self, marker_id: str) -> None:
        """Elimina un marcador temporal mediante una operación reversible."""
        if not any(item.marker_id == marker_id for item in self._document.markers):
            raise TimelineEditError(f"No existe el marcador '{marker_id}'.")
        self._commit(replace(
            self._document,
            markers=tuple(
                item for item in self._document.markers
                if item.marker_id != marker_id
            ),
        ))

    def undo(self) -> bool:
        if not self.can_undo:
            return False
        self._history_index -= 1
        self._document = self._history[self._history_index]
        return True

    def redo(self) -> bool:
        if not self.can_redo:
            return False
        self._history_index += 1
        self._document = self._history[self._history_index]
        return True

    def _find_transition(self, transition_id: str) -> TimelineTransition:
        transition = next(
            (item for item in self._document.transitions if item.transition_id == transition_id),
            None,
        )
        if transition is None:
            raise TimelineEditError(f"No existe la transición '{transition_id}'.")
        return transition

    def _require_transition_free(self, clip_id: str) -> None:
        if any(
            clip_id in {item.from_clip_id, item.to_clip_id}
            for item in self._document.transitions
        ):
            raise TimelineEditError(
                "Quita primero la transición asociada antes de dividir, recortar, mover o eliminar este clip."
            )

    def _asset(self, asset_id: str) -> TimelineAsset:
        for asset in self._document.assets:
            if asset.asset_id == asset_id:
                return asset
        raise TimelineEditError(f"No existe el medio '{asset_id}'.")

    def _track(self, track_id: str) -> TimelineTrack:
        for track in self._document.tracks:
            if track.track_id == track_id:
                return track
        raise TimelineEditError(f"No existe la pista '{track_id}'.")

    def _find_clip(self, clip_id: str) -> tuple[TimelineTrack, TimelineClip]:
        for track in self._document.tracks:
            for clip in track.clips:
                if clip.clip_id == clip_id:
                    return track, clip
        raise TimelineEditError(f"No existe el clip '{clip_id}'.")

    @staticmethod
    def _require_unlocked(track: TimelineTrack) -> None:
        if track.locked:
            raise TimelineEditError(f"La pista '{track.name}' está bloqueada.")

    def _replace_clip(self, track: TimelineTrack, updated_clip: TimelineClip) -> None:
        updated_track = replace(
            track,
            clips=tuple(updated_clip if item.clip_id == updated_clip.clip_id else item for item in track.clips),
        )
        self._replace_track(updated_track)

    def _replace_track(self, updated_track: TimelineTrack) -> None:
        tracks = tuple(
            updated_track if item.track_id == updated_track.track_id else item
            for item in self._document.tracks
        )
        self._commit(replace(self._document, tracks=tracks))

    def _commit(self, document: TimelineDocument) -> None:
        if document == self._document:
            return
        del self._history[self._history_index + 1:]
        self._history.append(document)
        if len(self._history) > self._history_limit:
            del self._history[:len(self._history) - self._history_limit]
        self._history_index = len(self._history) - 1
        self._document = document


__all__ = ["TimelineEditError", "TimelineEditor"]
