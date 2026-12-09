#!/usr/bin/env python3
"""Mide inferencia real de modelos locales; no descarga ni sustituye los pesos."""
from __future__ import annotations

import argparse
import json
import os
import time
from pathlib import Path
from typing import Any


def benchmark_whisper(audio_path: Path, model_dir: Path, language: str, model_size: str) -> dict[str, Any]:
    if not audio_path.is_file():
        raise FileNotFoundError(f"No existe el audio: {audio_path}")
    if not (model_dir / "model.bin").is_file():
        raise FileNotFoundError(f"La carpeta Whisper no contiene model.bin: {model_dir}")
    os.environ["RILUMA_WHISPER_MODEL"] = str(model_dir.resolve())
    from transcription import transcribe_words
    from media_runtime import probe_media

    duration, _streams = probe_media(audio_path, "audio")
    started = time.perf_counter()
    words = transcribe_words(
        audio_path, lambda _message: None, model_size=model_size,
        language=language, accuracy="balanced",
    )
    elapsed = max(0.000001, time.perf_counter() - started)
    return {
        "engine": "faster-whisper",
        "model": model_size,
        "model_path": str(model_dir.resolve()),
        "audio_seconds": round(float(duration), 3),
        "inference_seconds": round(elapsed, 3),
        "real_time_factor": round(elapsed / max(0.001, float(duration)), 4),
        "words": len(words),
        "device": "cpu",
        "compute_type": "int8",
    }


def benchmark_clip(video_path: Path, model_dir: Path, prompt: str) -> dict[str, Any]:
    if not video_path.is_file():
        raise FileNotFoundError(f"No existe el video: {video_path}")
    if not (model_dir / "config.json").is_file():
        raise FileNotFoundError(f"La carpeta CLIP no contiene config.json: {model_dir}")
    from media_runtime import probe_media
    from semantic_montage import score_sources

    duration, stream_types = probe_media(video_path, "video")
    if "video" not in stream_types or duration <= 0:
        raise ValueError("El archivo de prueba no contiene video utilizable.")
    words = [{"start": 0.0, "end": float(duration), "word": prompt.strip()}]
    source = {"path": str(video_path.resolve()), "source_offset": 0.0, "duration": float(duration)}
    started = time.perf_counter()
    scored = score_sources(
        [source], words, float(duration), prompt.strip(), str(model_dir),
        lambda _message: None,
    )
    elapsed = max(0.000001, time.perf_counter() - started)
    return {
        "engine": "clip-local",
        "model_path": str(model_dir.resolve()),
        "video_seconds": round(float(duration), 3),
        "analysis_seconds": round(elapsed, 3),
        "analysis_seconds_per_video_second": round(elapsed / max(0.001, float(duration)), 4),
        "sources_scored": len(scored),
        "candidates": sum(len(item.get("scene_candidates", [])) for item in scored),
        "requested_device": os.environ.get("RILUMA_CLIP_DEVICE", "auto"),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--whisper-audio", type=Path)
    parser.add_argument("--whisper-model-dir", type=Path)
    parser.add_argument("--whisper-model", default="large-v3-turbo", choices=("small", "medium", "large-v3-turbo", "large-v3"))
    parser.add_argument("--language", default="es")
    parser.add_argument("--clip-video", type=Path)
    parser.add_argument("--clip-model-dir", type=Path)
    parser.add_argument("--clip-prompt", default="Una escena visual que representa la narración.")
    args = parser.parse_args()

    if bool(args.whisper_audio) != bool(args.whisper_model_dir):
        parser.error("--whisper-audio y --whisper-model-dir deben utilizarse juntos.")
    if bool(args.clip_video) != bool(args.clip_model_dir):
        parser.error("--clip-video y --clip-model-dir deben utilizarse juntos.")
    if not args.whisper_audio and not args.clip_video:
        parser.error("Indica una prueba real con Whisper y/o CLIP; los modelos deben estar ya descargados.")

    report = {"benchmarks": [], "note": "Inferencia local real; no se descargan pesos automáticamente por esta herramienta."}
    try:
        if args.whisper_audio:
            report["benchmarks"].append(benchmark_whisper(
                args.whisper_audio, args.whisper_model_dir, args.language, args.whisper_model,
            ))
        if args.clip_video:
            report["benchmarks"].append(benchmark_clip(
                args.clip_video, args.clip_model_dir, args.clip_prompt,
            ))
    except Exception as exc:
        report["error"] = f"{type(exc).__name__}: {exc}"
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 1
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
