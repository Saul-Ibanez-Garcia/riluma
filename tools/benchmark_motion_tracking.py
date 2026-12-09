#!/usr/bin/env python3
"""Evalúa seguimiento y composición de YOLOS sobre un video local del usuario.

El informe solo conserva métricas normalizadas y el nombre del archivo; no copia
fotogramas, rostros, rutas absolutas ni el contenido del video.
"""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
SOURCE_ROOT = ROOT / "src"
if str(SOURCE_ROOT) not in sys.path:
    sys.path.insert(0, str(SOURCE_ROOT))

from subject_tracking import track_montage_subjects  # noqa: E402


def _probe_video(ffprobe: str, path: Path) -> dict[str, Any]:
    result = subprocess.run([
        ffprobe, "-v", "error", "-show_entries",
        "format=duration:stream=codec_type,width,height,avg_frame_rate",
        "-of", "json", str(path),
    ], capture_output=True, text=True, timeout=30, check=False)
    if result.returncode != 0:
        raise RuntimeError(result.stderr[-500:] or "FFprobe no pudo leer el video.")
    payload = json.loads(result.stdout or "{}")
    stream = next((item for item in payload.get("streams", []) if item.get("codec_type") == "video"), None)
    if stream is None:
        raise RuntimeError("El archivo no contiene una pista de video.")
    rate = str(stream.get("avg_frame_rate", "0/1"))
    try:
        numerator, denominator = rate.split("/", 1)
        fps = float(numerator) / max(1e-9, float(denominator))
    except (TypeError, ValueError, ZeroDivisionError):
        fps = 0.0
    return {
        "duration": max(0.0, float(payload.get("format", {}).get("duration", 0.0))),
        "width": int(stream.get("width", 0)),
        "height": int(stream.get("height", 0)),
        "fps": round(fps, 3),
    }


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("video", type=Path, help="Video local que se desea evaluar (no se modifica).")
    parser.add_argument("--start", type=float, default=0.0, help="Inicio del fragmento en segundos.")
    parser.add_argument("--duration", type=float, help="Duración a analizar; por defecto hasta el final.")
    parser.add_argument("--narration", default="", help="Texto opcional para priorizar la categoría del sujeto.")
    parser.add_argument("--focus-x", type=float, help="Foco horizontal normalizado 0–1, si se conoce.")
    parser.add_argument("--focus-y", type=float, help="Foco vertical normalizado 0–1, si se conoce.")
    parser.add_argument("--motion-strength", type=float, default=0.0, help="Movimiento estimado 0–1; controla la densidad de muestras.")
    parser.add_argument("--model-dir", type=Path, help="Carpeta local YOLOS-tiny; si se omite se usan las rutas habituales de Riluma.")
    parser.add_argument("--output", type=Path, help="Informe JSON; por defecto se guarda junto al video.")
    return parser


def main() -> int:
    args = _parser().parse_args()
    video = args.video.expanduser().resolve()
    if not video.is_file():
        print(f"No se encontró el video: {video}", file=sys.stderr)
        return 2
    if args.start < 0 or (args.duration is not None and args.duration <= 0):
        print("--start debe ser >= 0 y --duration debe ser > 0.", file=sys.stderr)
        return 2
    if not 0.0 <= args.motion_strength <= 1.0:
        print("--motion-strength debe estar entre 0 y 1.", file=sys.stderr)
        return 2
    if (args.focus_x is None) != (args.focus_y is None):
        print("Especifica --focus-x y --focus-y juntos.", file=sys.stderr)
        return 2
    if args.focus_x is not None and not (0.0 <= args.focus_x <= 1.0 and 0.0 <= args.focus_y <= 1.0):
        print("El foco debe estar entre 0 y 1.", file=sys.stderr)
        return 2

    ffmpeg, ffprobe = shutil.which("ffmpeg"), shutil.which("ffprobe")
    if not ffmpeg or not ffprobe:
        print("Se necesitan FFmpeg y FFprobe en PATH.", file=sys.stderr)
        return 3
    try:
        media = _probe_video(ffprobe, video)
        available = media["duration"] - args.start
        duration = min(available, args.duration) if args.duration is not None else available
        if duration <= 0.15:
            raise ValueError("El fragmento solicitado queda fuera de la duración del video.")
        plan: dict[str, Any] = {
            "path": str(video), "start": args.start, "take": duration,
            "semantic_text": args.narration,
            "motion_strength": args.motion_strength,
        }
        if args.focus_x is not None:
            plan["semantic_focus"] = {"x": args.focus_x, "y": args.focus_y, "source": "benchmark_user_hint"}
        logs: list[str] = []
        tracks = track_montage_subjects(
            [plan], logs.append, model_dir=args.model_dir, ffmpeg=ffmpeg,
        )
        track = tracks[0] if tracks else None
        report = {
            "schema_version": 1,
            "tool": "Riluma Motion Tracking Benchmark",
            "video": {"name": video.name, **media, "analyzed_start": args.start, "analyzed_duration": duration},
            "status": "tracked" if track else "fallback_no_reliable_subject",
            "tracking": None if not track else {
                "category": track.get("label"),
                "confidence": track.get("confidence"),
                "track_quality": track.get("track_quality"),
                "identity_persistence": track.get("identity_persistence"),
                "temporal_coverage": track.get("track_temporal_coverage"),
                "samples": track.get("sample_count"),
                "detections": track.get("detected_count"),
                "interpolated": track.get("interpolated_count"),
                "track_selection_reason": track.get("track_selection_reason"),
                "composition": track.get("composition"),
                "action_story": track.get("action_story"),
            },
            "logs": logs,
            "limitations": [
                "Los IDs de sujeto solo persisten dentro de este fragmento.",
                "Las señales de acción son geométricas; no equivalen a reconocimiento neuronal de acciones.",
                "Una prueba de seguimiento no certifica por sí sola la calidad estética del montaje completo.",
            ],
        }
        output = args.output.expanduser().resolve() if args.output else video.with_suffix(".motion-report.json")
        output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(json.dumps({"status": report["status"], "report": str(output), "tracking": report["tracking"]}, ensure_ascii=False, indent=2))
        return 0 if track else 4
    except Exception as exc:
        print(f"No se pudo completar el benchmark: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 5


if __name__ == "__main__":
    raise SystemExit(main())
