#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Ejecución local del análisis semántico de escenas."""
from __future__ import annotations

from dataclasses import dataclass
import json
import logging
from pathlib import Path
import threading
from typing import Callable

try:
    from .project_service import ProjectService
    from .riluma_backend.domain.scene_models import SceneAnalysisCommand
except ImportError:
    from project_service import ProjectService
    from riluma_backend.domain.scene_models import SceneAnalysisCommand


@dataclass(frozen=True)
class ScenePlanRequest:
    audio_path: str
    clips: tuple[str, ...]
    model_path: str
    context: str
    shot_duration: float
    framing: str
    width: int
    height: int
    trim_ranges: dict[str, dict[str, float]]
    closing_video: str
    report_directory: Path
    whisper_model: str = "medium"
    whisper_language: str = "es"
    whisper_prompt: str = ""
    whisper_accuracy: str = "balanced"


class ScenePlanValidationError(ValueError):
    """Error de entrada que conserva el título y detalle legibles para cualquier cliente."""

    def __init__(self, title: str, detail: str) -> None:
        super().__init__(detail)
        self.title = title


@dataclass(frozen=True)
class ScenePlanResult:
    report: dict[str, object]
    items: tuple[dict[str, object], ...]
    summary: str


class ScenePlanningService:
    """Valida peticiones y coordina el caso de uso de planificación narrativa."""

    def __init__(self, planner=None) -> None:
        if planner is None:
            try:
                from .riluma_backend import build_backend_runtime
            except ImportError:
                from riluma_backend import build_backend_runtime
            planner = build_backend_runtime().plan_scene_montage
        self._planner = planner

    @staticmethod
    def parse_report(payload: str) -> ScenePlanResult:
        try:
            report = json.loads(payload)
        except (json.JSONDecodeError, TypeError) as exc:
            raise ValueError("El informe del director de escenas no se pudo leer.") from exc
        if not isinstance(report, dict):
            raise ValueError("El informe del director de escenas no contiene un objeto válido.")
        scenes = report.get("scenes", [])
        if not isinstance(scenes, list):
            raise ValueError("El informe no contiene una lista de escenas válida.")
        items = tuple(dict(item) for item in scenes if isinstance(item, dict))
        try:
            review_count = int(report.get("review_recommended_count", 0) or 0)
        except (TypeError, ValueError) as exc:
            raise ValueError("El informe contiene un contador de revisión inválido.") from exc
        report_path = str(report.get("report_path", ""))
        summary = (
            f"{len(items)} escenas propuestas · {review_count} para revisión"
            + (f" · informe: {Path(report_path).name}" if report_path else "")
        )
        return ScenePlanResult(report=report, items=items, summary=summary)

    @staticmethod
    def prepare_request(
        audio_path: str | Path,
        clips: tuple[str, ...] | list[str],
        model_path: str | Path,
        context: str,
        shot_duration: float,
        framing: str,
        width: int,
        height: int,
        trim_ranges: dict[str, dict[str, float]],
        closing_video: str,
        report_directory: str | Path,
        module_available: Callable[[str], bool],
        whisper_model: str = "medium",
        whisper_language: str = "es",
        whisper_prompt: str = "",
        whisper_accuracy: str = "balanced",
    ) -> ScenePlanRequest:
        audio = Path(audio_path).expanduser().resolve(strict=False) if audio_path else None
        if not audio or not audio.is_file():
            raise ScenePlanValidationError("Narración no disponible", "Selecciona primero una narración existente.")

        clip_paths = tuple(str(Path(item).expanduser().resolve(strict=False)) for item in clips if str(item).strip())
        if not clip_paths or any(not Path(item).is_file() for item in clip_paths):
            raise ScenePlanValidationError("Videos no disponibles", "Añade videos fuente existentes antes de analizar las escenas.")

        model = Path(model_path).expanduser().resolve(strict=False) if model_path else None
        if not model or not model.is_dir() or not (model / "config.json").is_file():
            raise ScenePlanValidationError("Modelo CLIP no disponible", "Selecciona una carpeta válida del modelo CLIP local.")

        dependencies = (
            ("torch", "Dependencias CLIP no disponibles", "El planificador necesita PyTorch y Transformers."),
            ("transformers", "Dependencias CLIP no disponibles", "El planificador necesita PyTorch y Transformers."),
            ("faster_whisper", "Whisper no disponible", "El director de escenas utiliza Whisper para alinear las escenas con la narración."),
        )
        for name, title, detail in dependencies:
            if not module_available(name):
                raise ScenePlanValidationError(title, detail)

        return ScenePlanRequest(
            audio_path=str(audio),
            clips=clip_paths,
            model_path=str(model),
            context=str(context or ""),
            shot_duration=float(shot_duration),
            framing=str(framing),
            width=int(width),
            height=int(height),
            trim_ranges=trim_ranges,
            closing_video=str(closing_video or ""),
            report_directory=Path(report_directory).expanduser().resolve(strict=False),
            whisper_model=str(whisper_model),
            whisper_language=str(whisper_language),
            whisper_prompt=str(whisper_prompt or "")[:650],
            whisper_accuracy=str(whisper_accuracy),
        )

    def start(
        self,
        request: ScenePlanRequest,
        cancel_event: threading.Event,
        on_log: Callable[[str], None],
        on_finished: Callable[[str, str], None],
        logger: logging.Logger,
    ) -> threading.Thread:
        worker = threading.Thread(
            target=self._run,
            args=(request, cancel_event, on_log, on_finished, logger),
            name="RilumaSceneDirectorWorker",
            daemon=True,
        )
        worker.start()
        return worker

    def _run(
        self,
        request: ScenePlanRequest,
        cancel_event: threading.Event,
        on_log: Callable[[str], None],
        on_finished: Callable[[str, str], None],
        logger: logging.Logger,
    ) -> None:
        try:
            command = SceneAnalysisCommand(
                audio_path=Path(request.audio_path),
                clips=tuple(Path(item) for item in request.clips),
                model_path=Path(request.model_path),
                context=request.context,
                shot_duration=request.shot_duration,
                framing=request.framing,
                width=request.width,
                height=request.height,
                trim_ranges=request.trim_ranges,
                closing_video=Path(request.closing_video) if request.closing_video else None,
                whisper_model=request.whisper_model,
                whisper_language=request.whisper_language,
                whisper_prompt=request.whisper_prompt,
                whisper_accuracy=request.whisper_accuracy,
            )
            report = dict(self._planner.execute(command, on_log, cancel_event))
            request.report_directory.mkdir(parents=True, exist_ok=True)
            report_path = request.report_directory / f"{Path(request.audio_path).stem}.scene-plan.json"
            report["report_path"] = str(report_path)
            ProjectService.write_json_atomic(report_path, report)
            on_finished(json.dumps(report, ensure_ascii=False), "")
        except Exception as exc:
            logger.exception("No se pudo preparar el plan de escenas")
            on_finished("", str(exc))


__all__ = ["ScenePlanRequest", "ScenePlanResult", "ScenePlanValidationError", "ScenePlanningService"]
