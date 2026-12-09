#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Genera control técnico y paquete de publicación después de exportar un Reel.

No publica automáticamente ni declara licencias que Riluma no haya verificado.
Los títulos y textos son borradores derivados del nombre o de una transcripción
proporcionada por el usuario; requieren revisión humana antes de publicar.
"""
from __future__ import annotations

import html
import json
import os
import re
import shutil
import subprocess
from collections import Counter
from datetime import datetime, timezone
from fractions import Fraction
from pathlib import Path
from typing import Any, Iterable
import unicodedata

from reel_constants import APP_VERSION

SCHEMA_VERSION = 1
STOPWORDS_ES = {
    "para", "como", "pero", "porque", "cuando", "donde", "desde", "hasta", "sobre",
    "entre", "esto", "esta", "este", "estas", "estos", "aquel", "aquella", "ellos",
    "ellas", "usted", "ustedes", "nosotros", "nosotras", "tambien", "solo", "sólo",
    "muy", "mas", "más", "menos", "cada", "todo", "toda", "todos", "todas", "algo",
    "algun", "alguna", "algunos", "algunas", "alguien", "nadie", "tiene", "tienen",
    "hacer", "hace", "hizo", "puede", "pueden", "ser", "estar", "son", "era", "fue",
    "han", "hay", "habia", "había", "del", "las", "los", "una", "uno", "unos", "unas",
    "que", "qué", "con", "sin", "por", "sus", "les", "eso", "esa", "ese", "aqui",
    "aquí", "ahora", "despues", "después", "antes", "dicho", "parte", "cada", "video",
    "vídeo", "reel", "narracion", "narración", "realidad", "bugs",
}


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _atomic_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    try:
        with temp.open("w", encoding="utf-8", newline="\n") as handle:
            json.dump(payload, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp, path)
    finally:
        try:
            temp.unlink(missing_ok=True)
        except OSError:
            pass


def _clean_text(value: str) -> str:
    value = html.unescape(str(value or ""))
    value = re.sub(r"<[^>]*>", " ", value)
    value = re.sub(r"\[/?(?:i|b|u|font|color)[^\]]*\]", " ", value, flags=re.I)
    value = re.sub(r"\s+([,.;:!?…])", r"\1", value)
    value = re.sub(r"([¿¡])\s+", r"\1", value)
    value = re.sub(r"\s+", " ", value)
    return value.strip()


def _srt_text(path: Path) -> str:
    raw = path.read_text(encoding="utf-8-sig", errors="replace")
    lines = []
    for line in raw.splitlines():
        item = line.strip()
        if not item or item.isdigit() or "-->" in item:
            continue
        item = re.sub(r"<[^>]*>", " ", item)
        item = re.sub(r"\{\\[^}]*\}", " ", item)
        item = _clean_text(item)
        if item:
            lines.append(item)
    # Whisper/SRT sometimes repeats the same line for adjacent word groups.
    result: list[str] = []
    for line in lines:
        if not result or result[-1] != line:
            result.append(line)
    return _clean_text(" ".join(result))


def transcript_from_settings(settings: dict[str, Any] | None) -> tuple[str, str]:
    settings = settings if isinstance(settings, dict) else {}
    mode = str(settings.get("subtitle_mode", ""))
    if mode == "Archivo SRT":
        raw_path = str(settings.get("subtitle_srt_path", "") or "").strip()
        if raw_path:
            try:
                path = Path(raw_path).expanduser()
                if path.is_file():
                    return _srt_text(path), "srt"
            except OSError:
                pass
        return "", "srt_unavailable"
    if mode == "Texto manual":
        return _clean_text(str(settings.get("manual_subtitle_text", "") or "")), "manual"
    cached_transcript = _clean_text(str(settings.get("_delivery_transcript_text", "") or ""))
    if cached_transcript:
        return cached_transcript, "whisper"
    return "", "not_available"


def _slug_words(text: str) -> list[str]:
    normalized = unicodedata.normalize("NFKD", text.casefold())
    normalized = "".join(char for char in normalized if not unicodedata.combining(char))
    return re.findall(r"[a-z0-9]{4,}", normalized)


def suggested_hashtags(text: str, limit: int = 5) -> list[str]:
    """Produce heuristics only; it does not pretend these are trend-verified tags."""
    words = [word for word in _slug_words(text) if word not in STOPWORDS_ES and not word.isdigit()]
    counts = Counter(words)
    tags = ["#Ciencia", "#Curiosidades"]
    for word, _count in counts.most_common(max(0, limit - len(tags))):
        tag = "#" + word[:28]
        if tag.casefold() not in {item.casefold() for item in tags}:
            tags.append(tag)
        if len(tags) >= limit:
            break
    return tags[:max(0, limit)]


def _suggest_title(audio_path: Path, transcript: str) -> str:
    stem = re.sub(r"[_\-.]+", " ", audio_path.stem)
    stem = re.sub(r"\b(?:voz|voice|audio|narracion|narración|final|finalizado|reel)\b", " ", stem, flags=re.I)
    candidate = ""
    if transcript:
        candidate = re.split(r"(?<=[.!?])\s+", transcript, maxsplit=1)[0]
        candidate = candidate.strip(" .!?\n\t\"'“”")
    if not candidate:
        candidate = _clean_text(stem)
    if len(candidate) > 82:
        candidate = candidate[:79].rsplit(" ", 1)[0].rstrip(" .,:;-") + "…"
    return candidate or "Reel sin título: revisar antes de publicar"


def _rate(value: Any) -> float | None:
    try:
        raw = str(value or "")
        if not raw or raw in {"0/0", "N/A"}:
            return None
        return float(Fraction(raw))
    except (ValueError, ZeroDivisionError, TypeError, OverflowError):
        return None


def _inventory_entry(role: str, raw_path: str | Path | None) -> dict[str, Any] | None:
    if not raw_path:
        return None
    path = Path(raw_path).expanduser().resolve(strict=False)
    if not str(raw_path).strip():
        return None
    item: dict[str, Any] = {
        "role": role,
        "name": path.name,
        "path": str(path),
        "exists": path.is_file(),
        "rights_status": "pending_manual_verification",
        "license_name": None,
        "attribution_required": None,
        "note": "Riluma no ha verificado la licencia ni los derechos de este archivo.",
    }
    if path.is_file():
        try:
            stat = path.stat()
            item["size_bytes"] = stat.st_size
            item["modified_at"] = datetime.fromtimestamp(stat.st_mtime, timezone.utc).isoformat(timespec="seconds")
        except OSError:
            pass
    return item


def _probe_output(ffprobe_path: str, video_path: Path) -> tuple[dict[str, Any] | None, str]:
    command = [
        str(ffprobe_path), "-v", "error", "-show_entries",
        "format=duration,size,format_name:stream=codec_type,codec_name,width,height,avg_frame_rate,sample_rate,channels",
        "-of", "json", str(video_path),
    ]
    try:
        proc = subprocess.run(command, capture_output=True, text=True, timeout=45, check=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return None, f"No se pudo ejecutar FFprobe: {exc}"
    if proc.returncode != 0:
        return None, (proc.stderr.strip() or f"FFprobe terminó con código {proc.returncode}")[:1200]
    try:
        data = json.loads(proc.stdout)
    except json.JSONDecodeError as exc:
        return None, f"FFprobe no devolvió JSON válido: {exc}"
    if not isinstance(data, dict):
        return None, "FFprobe devolvió una estructura inesperada."
    return data, ""


def _make_thumbnail(ffmpeg_path: str, video_path: Path, destination: Path, duration: float) -> tuple[bool, str]:
    # Evita los primeros fotogramas negros del inicio y selecciona un punto medio-temprano.
    timestamp = max(0.0, min(duration * 0.22, max(0.0, duration - 0.12)))
    cmd = [
        str(ffmpeg_path), "-hide_banner", "-loglevel", "error", "-y",
        "-ss", f"{timestamp:.3f}", "-i", str(video_path), "-frames:v", "1",
        "-vf", "scale=640:640:force_original_aspect_ratio=decrease",
        "-q:v", "3", str(destination),
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=45, check=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return False, f"No se pudo ejecutar FFmpeg para la miniatura: {exc}"
    if proc.returncode != 0 or not destination.is_file() or destination.stat().st_size <= 0:
        return False, (proc.stderr.strip() or "FFmpeg no generó una miniatura válida.")[:1200]
    return True, ""


def _check_output_file(output, checks, errors):
    if not output.is_file() or output.stat().st_size <= 0:
        detail = "El archivo MP4 de salida no existe o está vacío."
        errors.append(detail)
        checks.append({"status": "failed", "check": "output_exists", "detail": detail})
        return False
    checks.append({"status": "passed", "check": "output_exists", "detail": "El archivo MP4 existe y no está vacío."})
    return True


def _load_export_metadata(ffprobe, output, checks, errors):
    payload, error = _probe_output(ffprobe, output)
    if payload is None:
        errors.append(error)
        checks.append({"status": "failed", "check": "ffprobe", "detail": error})
        return None
    streams = payload.get("streams") if isinstance(payload.get("streams"), list) else []
    format_info = payload.get("format") if isinstance(payload.get("format"), dict) else {}
    try:
        duration = float(format_info.get("duration", 0.0) or 0.0)
    except (TypeError, ValueError, OverflowError):
        duration = 0.0
    video_streams = [stream for stream in streams if isinstance(stream, dict) and stream.get("codec_type") == "video"]
    audio_streams = [stream for stream in streams if isinstance(stream, dict) and stream.get("codec_type") == "audio"]
    return {
        "duration": duration,
        "format_info": format_info,
        "video_streams": video_streams,
        "audio_streams": audio_streams,
    }


def _validate_video_stream(video_streams, config, media, checks, errors, warnings):
    if not video_streams:
        detail = "El archivo no contiene una pista de vídeo."
        errors.append(detail)
        checks.append({"status": "failed", "check": "video_stream", "detail": detail})
        return False
    video = video_streams[0]
    width, height = int(video.get("width") or 0), int(video.get("height") or 0)
    fps = _rate(video.get("avg_frame_rate"))
    media.update({
        "video_codec": str(video.get("codec_name", "")),
        "width": width, "height": height,
        "fps": round(fps, 3) if fps is not None else None,
        "is_vertical": bool(height > width) if width and height else False,
    })
    checks.append({
        "status": "passed", "check": "video_stream",
        "detail": f"Vídeo {width}×{height} ({video.get('codec_name', 'códec desconocido')}).",
    })
    if width <= 0 or height <= 0:
        detail = "La pista de vídeo informa dimensiones inválidas."
        errors.append(detail)
        checks.append({"status": "failed", "check": "dimensions", "detail": detail})
    elif width >= height:
        detail = "El vídeo no está en orientación vertical; revisa si el perfil elegido era el esperado."
        warnings.append(detail)
        checks.append({"status": "warning", "check": "portrait_format", "detail": detail})
    target_width, target_height = config.get("width"), config.get("height")
    if target_width and target_height and width > 0 and height > 0:
        if width != int(target_width) or height != int(target_height):
            detail = f"La resolución exportada ({width}×{height}) difiere de la configurada ({target_width}×{target_height})."
            warnings.append(detail)
            checks.append({"status": "warning", "check": "target_resolution", "detail": detail})
    return True


def _validate_audio_stream(audio_streams, media, checks, errors):
    if not audio_streams:
        detail = "El archivo no contiene pista de audio; revisa la narración y la mezcla."
        errors.append(detail)
        checks.append({"status": "failed", "check": "audio_stream", "detail": detail})
        return
    audio = audio_streams[0]
    media.update({
        "audio_codec": str(audio.get("codec_name", "")),
        "sample_rate": audio.get("sample_rate"),
        "audio_channels": audio.get("channels"),
    })
    checks.append({
        "status": "passed", "check": "audio_stream",
        "detail": f"Audio presente ({audio.get('codec_name', 'códec desconocido')}).",
    })


def _validate_export_duration(duration, checks, errors, warnings):
    if duration <= 0:
        detail = "La duración del vídeo no es válida."
        errors.append(detail)
        checks.append({"status": "failed", "check": "duration", "detail": detail})
    elif duration < 3.0:
        detail = "El vídeo dura menos de 3 segundos; confirma que la exportación no se haya truncado."
        warnings.append(detail)
        checks.append({"status": "warning", "check": "duration", "detail": detail})
    elif duration > 180.0:
        detail = "El vídeo supera 3 minutos; verifica la duración máxima admitida por el destino de publicación."
        warnings.append(detail)
        checks.append({"status": "warning", "check": "duration", "detail": detail})
    else:
        checks.append({"status": "passed", "check": "duration", "detail": f"Duración detectada: {duration:.2f} s."})


def _inspect_export(output, config, ffmpeg, ffprobe, thumbnail_path):
    checks, errors, warnings, media = [], [], [], {}
    if not _check_output_file(output, checks, errors):
        return media, checks, errors, warnings
    metadata = _load_export_metadata(ffprobe, output, checks, errors)
    if metadata is None:
        return media, checks, errors, warnings
    format_info = metadata["format_info"]
    video_streams, audio_streams = metadata["video_streams"], metadata["audio_streams"]
    duration = metadata["duration"]
    media = {
        "path": str(output), "size_bytes": output.stat().st_size,
        "duration_seconds": round(duration, 3),
        "format_name": str(format_info.get("format_name", "")),
        "video_streams": len(video_streams), "audio_streams": len(audio_streams),
    }
    _validate_video_stream(video_streams, config, media, checks, errors, warnings)
    _validate_audio_stream(audio_streams, media, checks, errors)
    _validate_export_duration(duration, checks, errors, warnings)
    if duration > 0 and video_streams:
        thumb_ok, thumb_error = _make_thumbnail(ffmpeg, output, thumbnail_path, duration)
        if thumb_ok:
            checks.append({"status": "passed", "check": "thumbnail", "detail": "Miniatura JPG generada a partir del vídeo exportado."})
        else:
            warnings.append(thumb_error)
            checks.append({"status": "warning", "check": "thumbnail", "detail": thumb_error})
    return media, checks, errors, warnings


def _build_transcript_draft(config, narration, warnings):
    transcript, source = transcript_from_settings(config)
    if source == "srt_unavailable":
        warnings.append("El SRT configurado ya no está disponible; no se pudo derivar el borrador del texto.")
    title = _suggest_title(narration, transcript)
    if transcript:
        description = transcript[:700].rstrip()
        if len(transcript) > 700:
            description = description.rsplit(" ", 1)[0].rstrip(" ,.;:") + "…"
        basis = {
            "srt": "transcripción SRT proporcionada",
            "manual": "texto manual proporcionado",
            "whisper": "transcripción generada por Whisper durante la exportación",
        }.get(source, "transcripción disponible")
    else:
        description = (
            "Completa esta descripción con la idea central del Reel y sus fuentes verificables. "
            f"Audio de origen: {narration.stem}."
        )
        basis = "nombre_de_archivo; completar_manualmente"
        warnings.append("No hay transcripción textual disponible para el paquete de publicación; título y descripción requieren edición manual.")
    return transcript, source, title, description, basis


def _collect_source_assets(narration, video_sources, music_path, closing_video, watermark_path):
    assets = []
    narration_entry = _inventory_entry("narration_audio", narration)
    if narration_entry:
        assets.append(narration_entry)
    for path in video_sources or ():
        entry = _inventory_entry("video_candidate_source", path)
        if entry:
            assets.append(entry)
    for role, path in (
        ("background_music", music_path),
        ("closing_video", closing_video),
        ("watermark_image", watermark_path),
    ):
        entry = _inventory_entry(role, path)
        if entry:
            assets.append(entry)
    return assets


def _build_qc_report(status, media, checks, errors, warnings):
    return {
        "schema_version": SCHEMA_VERSION,
        "created_at_utc": _utc_now(),
        "application": "Riluma",
        "application_version": APP_VERSION,
        "quality_status": status,
        "output": media,
        "checks": checks,
        "errors": errors,
        "warnings": warnings,
        "limitations": [
            "La comprobación usa metadatos de FFprobe y una extracción de miniatura; no decodifica el vídeo entero.",
            "No verifica la verdad factual, la legibilidad real de cada subtítulo ni los derechos de los recursos.",
        ],
    }


def _build_publication_report(output, platform, title, description, transcript, transcript_source, text_basis):
    return {
        "schema_version": SCHEMA_VERSION,
        "created_at_utc": _utc_now(),
        "platform_target": platform,
        "video_file": str(output),
        "title_suggestion": title,
        "description_draft": description,
        "hashtags_suggested": suggested_hashtags(transcript or title),
        "text_basis": text_basis,
        "transcript_source": transcript_source,
        "transcript_excerpt_available": bool(transcript),
        "human_review_required": True,
        "facts_verified": False,
        "ready_to_publish": False,
        "checklist": [
            "Revisar el título y la descripción.",
            "Verificar las afirmaciones factuales y añadir fuentes.",
            "Confirmar derechos y condiciones de cada clip, música, audio e imagen.",
            "Revisar la miniatura y reproducir el MP4 completo.",
        ],
    }


def _build_inventory_report(assets):
    return {
        "schema_version": SCHEMA_VERSION,
        "created_at_utc": _utc_now(),
        "notice": "Este inventario registra los recursos encontrados; no constituye prueba de licencia ni de titularidad.",
        "assets": assets,
        "manual_review_required": True,
    }


def _write_delivery_readme(path, output, status):
    path.write_text(
        "PAQUETE DE PUBLICACIÓN DE RILUMA\n\n"
        f"Vídeo: {output}\n"
        f"Estado del control técnico: {status}\n\n"
        "Archivos:\n"
        "- miniatura.jpg: fotograma sugerido como portada, si se pudo generar.\n"
        "- control_calidad.json: comprobaciones técnicas del contenedor y pistas.\n"
        "- datos_publicacion.json: borradores de título, descripción y hashtags.\n"
        "- fuentes_y_licencias.json: inventario para revisar los derechos de los recursos.\n\n"
        "Riluma no publica automáticamente. Revisa todo el material antes de publicar.\n"
        "Los informes pueden contener rutas locales; revísalos antes de compartirlos.\n",
        encoding="utf-8",
    )


def _delivery_paths(output):
    package_dir = output.parent / "Riluma_Publicacion" / output.stem
    package_dir.mkdir(parents=True, exist_ok=True)
    return {
        "directory": package_dir,
        "thumbnail": package_dir / "miniatura.jpg",
        "qc": package_dir / "control_calidad.json",
        "publication": package_dir / "datos_publicacion.json",
        "inventory": package_dir / "fuentes_y_licencias.json",
        "readme": package_dir / "LEEME.txt",
    }


def _write_delivery_reports(paths, output, platform, status, media, checks,
                            errors, warnings, title, description, transcript,
                            transcript_source, text_basis, assets):
    _atomic_json(paths["qc"], _build_qc_report(
        status, media or {"path": str(output), "exists": output.is_file()},
        checks, errors, warnings,
    ))
    _atomic_json(paths["publication"], _build_publication_report(
        output, platform, title, description, transcript, transcript_source, text_basis,
    ))
    _atomic_json(paths["inventory"], _build_inventory_report(assets))
    _write_delivery_readme(paths["readme"], output, status)


def create_delivery_bundle(
    output_path: str | Path,
    narration_path: str | Path,
    settings: dict[str, Any] | None,
    video_sources: Iterable[str | Path] = (),
    music_path: str | Path | None = None,
    closing_video: str | Path | None = None,
    watermark_path: str | Path | None = None,
    ffmpeg_path: str | None = None,
    ffprobe_path: str | None = None,
    platform: str = "Facebook Reels",
) -> dict[str, Any]:
    """Genera informes QC, miniatura e información de publicación revisable."""
    output = Path(output_path).expanduser().resolve(strict=False)
    narration = Path(narration_path).expanduser().resolve(strict=False)
    paths = _delivery_paths(output)
    ffprobe = ffprobe_path or shutil.which("ffprobe") or "ffprobe"
    ffmpeg = ffmpeg_path or shutil.which("ffmpeg") or "ffmpeg"
    media, checks, errors, warnings = _inspect_export(
        output, dict(settings or {}), ffmpeg, ffprobe, paths["thumbnail"],
    )
    transcript, source, title, description, text_basis = _build_transcript_draft(
        dict(settings or {}), narration, warnings,
    )
    assets = _collect_source_assets(narration, video_sources, music_path, closing_video, watermark_path)
    _append_missing_asset_warning(assets, warnings)
    status = _delivery_quality_status(errors, warnings)
    _write_delivery_reports(
        paths, output, platform, status, media, checks, errors, warnings,
        title, description, transcript, source, text_basis, assets,
    )
    return _delivery_result(paths, output, status, title, errors, warnings)


def _append_missing_asset_warning(assets, warnings):
    missing = [asset["name"] for asset in assets if not asset.get("exists")]
    if missing:
        warnings.append("Algunos recursos fuente no están disponibles: " + ", ".join(missing[:8]))


def _delivery_quality_status(errors, warnings):
    return "failed" if errors else ("passed_with_warnings" if warnings else "passed")


def _delivery_result(paths, output, status, title, errors, warnings):
    thumbnail = paths["thumbnail"]
    return {
        "directory": str(paths["directory"]),
        "quality_status": status,
        "thumbnail": str(thumbnail) if thumbnail.is_file() else "",
        "qc_report": str(paths["qc"]),
        "publication_data": str(paths["publication"]),
        "source_inventory": str(paths["inventory"]),
        "title_suggestion": title,
        "errors": errors,
        "warnings": warnings,
    }


__all__ = ["SCHEMA_VERSION", "transcript_from_settings", "suggested_hashtags", "create_delivery_bundle"]
