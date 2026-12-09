#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Ejecución de colas de Reels en segundo plano."""
from __future__ import annotations

import copy
import logging
import threading
from pathlib import Path
from typing import Any, Callable, Mapping

try:
    from . import delivery_pack, production_queue
    from .media_runtime import GenerationCancelled, find_ffmpeg, find_ffprobe
except ImportError:
    import delivery_pack
    import production_queue
    from media_runtime import GenerationCancelled, find_ffmpeg, find_ffprobe


class BatchGenerationService:
    """Fachada compatible que delega cada render al caso de uso RenderProject."""

    def __init__(self, renderer=None) -> None:
        if renderer is None:
            try:
                from .riluma_backend.application.use_cases import RenderProject
                from .riluma_backend.infrastructure.adapters import LegacyRenderAdapter
            except ImportError:
                from riluma_backend.application.use_cases import RenderProject
                from riluma_backend.infrastructure.adapters import LegacyRenderAdapter
            renderer = RenderProject(LegacyRenderAdapter())
        self._render_project = renderer

    def start(
        self,
        state: Mapping[str, Any],
        indices: list[int],
        clips: list[Path],
        music: Path | None,
        closing_video: Path | None,
        settings: Mapping[str, Any],
        cancel_event: threading.Event,
        on_state_changed: Callable[[dict[str, Any]], None],
        on_log: Callable[[str], None],
        on_progress: Callable[[int, str], None],
        on_finished: Callable[[str, str], None],
        logger: logging.Logger,
    ) -> threading.Thread:
        worker = threading.Thread(
            target=self._run,
            args=(state, indices, clips, music, closing_video, settings, cancel_event,
                  on_state_changed, on_log, on_progress, on_finished, logger),
            name="RilumaProductionQueueWorker",
            daemon=True,
        )
        worker.start()
        return worker

    @staticmethod
    def _publish_state(state: dict[str, Any], callback: Callable[[dict[str, Any]], None]) -> None:
        state["updated_at"] = production_queue.utc_now()
        callback(copy.deepcopy(state))

    @staticmethod
    def _set_task_state(
        state: dict[str, Any], index: int, status: str, error: str = "",
        increment_attempt: bool = False, finish: bool = False,
    ) -> None:
        item = state["items"][index]
        item["status"] = status
        item["error"] = str(error or "")[:2000]
        if increment_attempt:
            item["attempts"] = int(item.get("attempts", 0) or 0) + 1
            item["started_at"] = production_queue.utc_now()
            item["finished_at"] = ""
        if finish:
            item["finished_at"] = production_queue.utc_now()

    def _render_task(
        self, audio: Path, output: Path, clips: list[Path], music: Path | None,
        closing_video: Path | None, settings: Mapping[str, Any],
        cancel_event: threading.Event, progress: Callable[[int, str], None],
        on_log: Callable[[str], None], logger: logging.Logger,
    ) -> None:
        try:
            from .riluma_backend.domain.models import RenderRequest
        except ImportError:
            from riluma_backend.domain.models import RenderRequest
        request = RenderRequest(
            audio_path=audio, clips=tuple(clips), output_path=output,
            settings=dict(settings), music_path=music,
            closing_video_path=closing_video,
        )
        self._render_project.execute(request, on_log, cancel_event, progress)
        BatchGenerationService._create_delivery_package(
            audio, output, clips, music, closing_video, settings, on_log, logger
        )

    @staticmethod
    def _create_delivery_package(
        audio: Path, output: Path, clips: list[Path], music: Path | None,
        closing_video: Path | None, settings: Mapping[str, Any],
        on_log: Callable[[str], None], logger: logging.Logger,
    ) -> None:
        watermark = (
            str(settings.get("watermark_image", "") or "")
            if settings.get("watermark_enabled") and settings.get("watermark_mode") == "Imagen"
            else ""
        )
        try:
            package = delivery_pack.create_delivery_bundle(
                output_path=output, narration_path=audio, settings=dict(settings),
                video_sources=clips, music_path=music, closing_video=closing_video,
                watermark_path=watermark, ffmpeg_path=find_ffmpeg(),
                ffprobe_path=find_ffprobe(),
            )
        except Exception as exc:
            logger.exception("No se pudo crear el paquete de publicación para %s", output.name)
            on_log(f"AVISO: {output.name} se exportó, pero falló su paquete de publicación: {exc}")
            return
        on_log(f"Paquete de publicación: {package['directory']}")
        on_log(f"Control técnico de {output.name}: {package['quality_status']}")
        for warning in package.get("warnings", []):
            on_log("REVISAR: " + str(warning))
        for error in package.get("errors", []):
            on_log("ERROR CONTROL TÉCNICO: " + str(error))

    @staticmethod
    def _finalize_state(
        state: dict[str, Any], cancelled: bool,
    ) -> tuple[str, list[int], int, int]:
        remaining = production_queue.resumable_indices(state)
        failed_count = sum(item.get("status") == "failed" for item in state["items"])
        completed_count = sum(item.get("status") == "succeeded" for item in state["items"])
        if cancelled:
            status = "cancelled"
        elif remaining:
            status = "partial" if completed_count or failed_count else "queued"
        elif failed_count:
            status = "partial"
        else:
            status = "completed"
        state["status"] = status
        state["last_message"] = (
            f"Completados: {completed_count}; fallidos: {failed_count}; "
            f"pendientes: {len(remaining)}."
        )
        return status, remaining, completed_count, failed_count

    @staticmethod
    def _result_message(
        state: Mapping[str, Any], status: str, remaining: list[int],
        completed: int, failed: int, successes: list[str],
    ) -> tuple[str, str]:
        items = state.get("items", [])
        if status == "cancelled":
            pending = len(remaining)
            return "cancelled", (
                f"Lote pausado/cancelado. Completados: {completed}; fallidos: {failed}; "
                f"pendientes para reanudar: {pending}."
            )
        if remaining or failed:
            message = f"Lote revisado. Correctos: {completed}; fallidos: {failed}; pendientes: {len(remaining)}."
            errors = [
                f"{Path(item.get('audio', '')).name}: {item.get('error', '')}"
                for item in items if item.get("status") == "failed"
            ]
            if errors:
                message += "\n\n" + "\n".join(errors[:8])
            return "partial", message
        return "batch_success", f"Lote completado: {completed} Reel(s).\n\n" + "\n".join(successes[:8])

    def _run(
        self, raw_state: Mapping[str, Any], indices: list[int], clips: list[Path],
        music: Path | None, closing_video: Path | None, settings: Mapping[str, Any],
        cancel_event: threading.Event,
        on_state_changed: Callable[[dict[str, Any]], None],
        on_log: Callable[[str], None], on_progress: Callable[[int, str], None],
        on_finished: Callable[[str, str], None], logger: logging.Logger,
    ) -> None:
        state = copy.deepcopy(dict(raw_state))
        state["status"] = "running"
        state["last_message"] = "Producción en ejecución."
        BatchGenerationService._publish_state(state, on_state_changed)
        items = state.get("items", [])
        total = len(items)
        done_count = sum(item.get("status") == "succeeded" for item in items)
        successes = [str(item.get("output", "")) for item in items if item.get("status") == "succeeded"]
        cancelled = False

        for index in indices:
            if cancel_event.is_set():
                cancelled = True
                break
            task = items[index]
            audio = Path(task["audio"]).expanduser().resolve(strict=False)
            output = Path(task["output"]).expanduser().resolve(strict=False)
            BatchGenerationService._set_task_state(state, index, "running", increment_attempt=True)
            BatchGenerationService._publish_state(state, on_state_changed)
            on_log(f"\n[{done_count + 1}/{total}] Generando {audio.name}…")

            def report_progress(value: int, label: str, prior_done: int = done_count) -> None:
                safe_value = max(0, min(100, int(value)))
                overall = int(((prior_done + safe_value / 100.0) / max(1, total)) * 100)
                on_progress(overall, f"Reel {min(total, prior_done + 1)}/{total} · {label}")

            try:
                self._render_task(
                    audio, output, clips, music, closing_video, settings,
                    cancel_event, report_progress, on_log, logger,
                )
                successes.append(str(output))
                BatchGenerationService._set_task_state(state, index, "succeeded", finish=True)
            except GenerationCancelled:
                cancelled = True
                BatchGenerationService._set_task_state(
                    state, index, "pending",
                    "Cancelado por el usuario; pendiente de reintento.", finish=True,
                )
                BatchGenerationService._publish_state(state, on_state_changed)
                break
            except Exception as exc:
                logger.exception("Falló un elemento de la cola de producción")
                BatchGenerationService._set_task_state(state, index, "failed", str(exc), finish=True)
                on_log(f"ERROR en {audio.name}: {exc}")

            done_count += 1
            BatchGenerationService._publish_state(state, on_state_changed)
            on_progress(
                int(done_count * 100 / max(1, total)),
                f"Cola · {done_count}/{total} trabajos revisados",
            )

        cancelled = cancelled or cancel_event.is_set()
        status, remaining, completed, failed = BatchGenerationService._finalize_state(state, cancelled)
        BatchGenerationService._publish_state(state, on_state_changed)
        result_kind, result_message = BatchGenerationService._result_message(
            state, status, remaining, completed, failed, successes
        )
        on_finished(result_kind, result_message)

