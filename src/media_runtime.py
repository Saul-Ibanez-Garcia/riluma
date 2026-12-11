#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Infraestructura común de procesos multimedia: FFmpeg, FFprobe y cancelación."""
import json
import math
import os
import queue
import threading
import re
import shutil
import subprocess
import sys
import time
from fractions import Fraction
from pathlib import Path

MEDIA_OUTPUT_QUEUE_MAX_LINES = 256
MEDIA_OUTPUT_TAIL_MAX_LINES = 250
MEDIA_OUTPUT_MAX_LINE_CHARS = 4096
MACOS_MEDIA_BIN_DIRS = (
    Path("/opt/homebrew/bin"),  # Homebrew en Apple Silicon.
    Path("/usr/local/bin"),    # Homebrew en Intel y algunas instalaciones migradas.
    Path("/opt/local/bin"),    # MacPorts.
)


class GenerationCancelled(Exception):
    """Señala una cancelación solicitada por el usuario."""

def _check_cancel(cancel_event):
    if cancel_event is not None and cancel_event.is_set():
        raise GenerationCancelled("Generación cancelada por el usuario.")

def _find_bundled_media_tool(name: str) -> str | None:
    """Busca FFmpeg/FFprobe dentro de una distribución PyInstaller, si existe.

    PyInstaller extrae los binarios incluidos en ``sys._MEIPASS`` (también
    durante ejecuciones ``--onefile``). En modo ``--onedir`` esa carpeta suele
    ser ``_internal``. La búsqueda se limita a ubicaciones propias del paquete;
    después se conserva el fallback habitual a PATH.
    """
    executable = name + (".exe" if os.name == "nt" else "")
    roots: list[Path] = []
    bundle_root = getattr(sys, "_MEIPASS", None)
    if bundle_root:
        roots.append(Path(bundle_root))
    if getattr(sys, "frozen", False):
        roots.append(Path(sys.executable).resolve().parent)

    seen: set[str] = set()
    for root in roots:
        for candidate in (root / "bin" / executable, root / executable):
            key = os.path.normcase(str(candidate))
            if key in seen:
                continue
            seen.add(key)
            if candidate.is_file():
                return str(candidate)
    return None

def _find_system_media_tool(name: str) -> str | None:
    """Busca herramientas multimedia en PATH y ubicaciones habituales de macOS.

    Las aplicaciones abiertas desde Finder no heredan necesariamente el PATH
    configurado en la shell del usuario. Se revisan los prefijos conocidos de
    Homebrew y MacPorts antes del fallback estándar.
    """
    executable = name + (".exe" if os.name == "nt" else "")
    if sys.platform == "darwin":
        for directory in MACOS_MEDIA_BIN_DIRS:
            candidate = directory / executable
            if candidate.is_file() and os.access(candidate, os.X_OK):
                return str(candidate)
    return shutil.which(executable)


def _bundled_media_required() -> bool:
    return os.environ.get("RILUMA_REQUIRE_BUNDLED_MEDIA", "").strip().lower() in {"1", "true", "yes"}

def find_ffmpeg():
    bundled = _find_bundled_media_tool("ffmpeg")
    if bundled or _bundled_media_required():
        return bundled
    return _find_system_media_tool("ffmpeg")

def find_ffprobe():
    bundled = _find_bundled_media_tool("ffprobe")
    if bundled:
        return bundled
    if _bundled_media_required():
        return None
    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        return None
    companion = Path(ffmpeg).with_name("ffprobe.exe" if os.name == "nt" else "ffprobe")
    if companion.is_file():
        return str(companion)
    return _find_system_media_tool("ffprobe")

def _build_progress_command(command, progress_callback):
    if progress_callback is None or "-progress" in command:
        return command
    return [command[0], "-progress", "pipe:1", "-nostats", *command[1:]]


def _start_media_process(command):
    try:
        return subprocess.Popen(
            command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, errors="replace", bufsize=1,
        )
    except FileNotFoundError as exc:
        raise RuntimeError(
            "No se pudo iniciar FFmpeg/FFprobe. Comprueba que la distribución incluya los binarios requeridos."
            if _bundled_media_required() else
            "No se pudo iniciar FFmpeg/FFprobe. Comprueba la instalación y el PATH."
        ) from exc


def _terminate_media_process(process):
    if process.poll() is not None:
        return
    process.terminate()
    try:
        process.wait(timeout=3)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait()


def _append_output_line(line, output_tail):
    cleaned = str(line).strip()
    if len(cleaned) > MEDIA_OUTPUT_MAX_LINE_CHARS:
        cleaned = cleaned[-MEDIA_OUTPUT_MAX_LINE_CHARS:]
    output_tail.append(cleaned)
    if len(output_tail) > MEDIA_OUTPUT_TAIL_MAX_LINES:
        del output_tail[:len(output_tail) - MEDIA_OUTPUT_TAIL_MAX_LINES]
    return cleaned


def _enqueue_latest_output(output_queue, line) -> None:
    """Encola salida sin permitir que un proceso multimedia consuma memoria ilimitada.

    La cola conserva la salida más reciente. Perder líneas antiguas de progreso
    no afecta al resultado del render y el búfer final mantiene el diagnóstico
    más útil cuando FFmpeg produce demasiados mensajes.
    """
    try:
        output_queue.put_nowait(line)
    except queue.Full:
        try:
            output_queue.get_nowait()
        except queue.Empty:
            pass
        try:
            output_queue.put_nowait(line)
        except queue.Full:
            # Otro consumidor pudo llenar la cola entre get_nowait y put_nowait.
            # Se prefiere descartar esta línea a bloquear el hilo que drena FFmpeg.
            return


def _emit_ffmpeg_progress(line, progress_callback, progress_duration,
                          progress_start, progress_end):
    if "=" not in line:
        return
    key, value = line.split("=", 1)
    if key in ("out_time_us", "out_time_ms"):
        try:
            current_time = max(0.0, float(value) / 1_000_000.0)
            total = float(progress_duration or 0.0)
            if total > 0:
                fraction = min(1.0, max(0.0, current_time / total))
                percentage = float(progress_start) + fraction * (float(progress_end) - float(progress_start))
                progress_callback(
                    int(percentage),
                    f"Renderizando video… {current_time:.1f} / {total:.1f} s",
                )
        except (TypeError, ValueError, OverflowError):
            return
    elif key == "progress" and value == "end":
        progress_callback(int(progress_end), "Renderizado de video terminado…")


def _read_progress_output(process, cancel_event, progress_callback,
                          progress_duration, progress_start, progress_end, deadline=None, timeout=None):
    """Lee salida en un hilo y conserva un búfer acotado de las líneas recientes."""
    output_queue = queue.Queue(maxsize=MEDIA_OUTPUT_QUEUE_MAX_LINES)
    sentinel = object()

    def consume_stdout():
        try:
            if process.stdout is not None:
                # Limitar readline también protege frente a una línea anormalmente
                # grande emitida por FFmpeg o por un wrapper multimedia.
                while True:
                    line = process.stdout.readline(MEDIA_OUTPUT_MAX_LINE_CHARS + 1)
                    if not line:
                        break
                    _enqueue_latest_output(output_queue, line)
        finally:
            _enqueue_latest_output(output_queue, sentinel)

    reader = threading.Thread(target=consume_stdout, name="RilumaFFmpegOutput", daemon=True)
    reader.start()
    output_tail = []
    try:
        while True:
            _check_cancel(cancel_event)
            if deadline is not None and time.monotonic() >= deadline:
                raise subprocess.TimeoutExpired(process.args, timeout)
            wait_interval = 0.20
            if deadline is not None:
                wait_interval = max(0.01, min(wait_interval, deadline - time.monotonic()))
            try:
                line = output_queue.get(timeout=wait_interval)
            except queue.Empty:
                if process.poll() is not None and not reader.is_alive():
                    break
                continue
            if line is sentinel:
                break
            cleaned = _append_output_line(line, output_tail)
            if cleaned and progress_callback is not None:
                _emit_ffmpeg_progress(
                    cleaned, progress_callback, progress_duration,
                    progress_start, progress_end,
                )
    except BaseException:
        _terminate_media_process(process)
        reader.join(timeout=1.0)
        raise
    reader.join(timeout=1.0)
    return "\n".join(output_tail)


def _wait_for_media_process(process, cancel_event, deadline=None, timeout=None):
    while process.poll() is None:
        _check_cancel(cancel_event)
        if deadline is not None and time.monotonic() >= deadline:
            raise subprocess.TimeoutExpired(process.args, timeout)
        wait_interval = 0.20
        if deadline is not None:
            wait_interval = max(0.01, min(wait_interval, deadline - time.monotonic()))
        try:
            process.wait(timeout=wait_interval)
        except subprocess.TimeoutExpired:
            continue


def _raise_media_process_failure(process, output):
    if process.returncode == 0:
        return
    detail = (output or "").strip()
    message = detail[-9000:] if detail else "FFmpeg terminó con error sin proporcionar detalles."
    raise RuntimeError(message)


def run(cmd, log, cancel_event=None, progress_callback=None, progress_duration=None,
        progress_start=0.0, progress_end=100.0, timeout=None):
    """Ejecuta FFmpeg con salida acotada, progreso, cancelación y timeout opcional."""
    _check_cancel(cancel_event)
    timeout_value = None
    if timeout is not None:
        try:
            timeout_value = float(timeout)
        except (TypeError, ValueError, OverflowError) as exc:
            raise ValueError("El timeout del proceso multimedia debe ser un número positivo.") from exc
        if not math.isfinite(timeout_value) or timeout_value <= 0:
            raise ValueError("El timeout del proceso multimedia debe ser un número positivo.")
    deadline = time.monotonic() + timeout_value if timeout_value is not None else None
    command = [str(value) for value in cmd]
    command = _build_progress_command(command, progress_callback)
    brief = " ".join(command[:7]) + (" …" if len(command) > 7 else "")
    log("Ejecutando: " + brief)
    process = _start_media_process(command)
    try:
        output = _read_progress_output(
            process, cancel_event, progress_callback, progress_duration,
            progress_start, progress_end, deadline, timeout_value,
        )
        _wait_for_media_process(process, cancel_event, deadline, timeout_value)
    except GenerationCancelled:
        _terminate_media_process(process)
        raise
    except BaseException:
        _terminate_media_process(process)
        raise
    finally:
        if process.stdout is not None:
            process.stdout.close()

    _check_cancel(cancel_event)
    _raise_media_process_failure(process, output)
    return output

def _probe_json(command, timeout, timeout_message, failure_message, file_name):
    try:
        process = subprocess.run(
            command, capture_output=True, text=True, errors="replace", timeout=timeout,
        )
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(timeout_message.format(path=file_name)) from exc
    if process.returncode != 0:
        detail = (process.stderr or process.stdout or "formato no reconocido").strip()
        raise RuntimeError(f"{failure_message.format(path=file_name)}: {detail[-1000:]}")
    try:
        return json.loads(process.stdout or "{}")
    except (json.JSONDecodeError, TypeError) as exc:
        raise RuntimeError(f"FFprobe no devolvió datos JSON válidos para {file_name}.") from exc


def _media_duration(data, streams, preferred_stream):
    raw_duration = (data.get("format") or {}).get("duration")
    format_duration = None
    if raw_duration not in (None, "N/A", ""):
        try:
            format_duration = float(raw_duration)
        except (TypeError, ValueError, OverflowError):
            format_duration = None
    stream_durations, preferred_durations = [], []
    for stream in streams:
        try:
            value = stream.get("duration")
            if value in (None, "N/A", ""):
                continue
            seconds = float(value)
            stream_durations.append(seconds)
            if preferred_stream and stream.get("codec_type") == preferred_stream:
                preferred_durations.append(seconds)
        except (TypeError, ValueError, OverflowError):
            continue
    if preferred_durations:
        return max(preferred_durations)
    if format_duration is not None:
        return format_duration
    return max(stream_durations) if stream_durations else 0.0


def probe_media(path, preferred_stream=None):
    """Devuelve duración en segundos y tipos de flujo detectados."""
    ffprobe = find_ffprobe()
    if not ffprobe:
        raise RuntimeError("No encuentro FFprobe. Instala el paquete completo de FFmpeg y asegúrate de que esté en PATH.")
    media_path = Path(path)
    command = [
        ffprobe, "-v", "error", "-show_entries",
        "format=duration:stream=codec_type,duration", "-of", "json", str(media_path),
    ]
    data = _probe_json(
        command, 30, "FFprobe tardó demasiado en analizar: {path}",
        "No se pudo analizar el archivo {path}", media_path,
    )
    streams = data.get("streams", [])
    if not isinstance(streams, list):
        raise RuntimeError(f"FFprobe devolvió una lista de pistas inválida para {media_path.name}.")
    stream_types = {
        stream.get("codec_type") for stream in streams
        if isinstance(stream, dict) and stream.get("codec_type")
    }
    if not stream_types:
        raise RuntimeError(f"No se encontraron pistas de audio o video en {media_path.name}.")
    duration = _media_duration(data, streams, preferred_stream)
    if not math.isfinite(duration) or duration <= 0:
        raise RuntimeError(f"No se pudo determinar una duración válida para {media_path.name}.")
    return duration, stream_types

def _parse_loudness_number(match):
    if not match:
        return None
    value = match.group(1).lower()
    if value in ("-inf", "inf"):
        return None
    try:
        return float(value)
    except ValueError:
        return None


def _parse_loudness_output(output):
    integrated = re.search(
        r"Integrated loudness:\s*I:\s*(-?(?:inf|\d+(?:\.\d+)?))\s*LUFS",
        output, re.IGNORECASE,
    )
    peak = re.search(
        r"True peak:\s*Peak:\s*(-?(?:inf|\d+(?:\.\d+)?))\s*dBFS",
        output, re.IGNORECASE,
    )
    return {
        "integrated_lufs": _parse_loudness_number(integrated),
        "true_peak_dbfs": _parse_loudness_number(peak),
    }


def measure_audio_loudness(path, timeout=90):
    """Mide LUFS integrados y pico mediante EBU R128 sin modificar el archivo."""
    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        raise RuntimeError("No se encuentra FFmpeg para medir la sonoridad final.")
    target = Path(path).expanduser()
    if not target.is_file():
        raise RuntimeError(f"No existe el archivo de audio/video a medir: {target}")
    command = [
        ffmpeg, "-hide_banner", "-nostdin", "-nostats", "-i", str(target),
        "-map", "0:a:0", "-vn", "-af", "ebur128=peak=true", "-f", "null", "-",
    ]
    try:
        output = run(
            command, lambda _message: None, timeout=max(5, int(timeout)),
        )
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError("La medición EBU R128 tardó demasiado.") from exc
    except RuntimeError as exc:
        detail = str(exc).strip()
        raise RuntimeError("FFmpeg no pudo medir la pista de audio: " + detail[-900:]) from exc
    return _parse_loudness_output(output)

def _stream_duration(stream):
    value = stream.get("duration")
    if value not in (None, "", "N/A"):
        try:
            duration = float(value)
            if math.isfinite(duration) and duration > 0:
                return duration
        except (TypeError, ValueError, OverflowError):
            pass
    try:
        ticks = int(stream.get("duration_ts"))
        duration = float(ticks * Fraction(str(stream.get("time_base"))))
    except (TypeError, ValueError, ZeroDivisionError, OverflowError):
        return None
    return duration if math.isfinite(duration) and duration > 0 else None


def probe_stream_durations(path, timeout=20):
    """Devuelve duración de audio y vídeo; usa duration_ts × time_base como respaldo."""
    ffprobe = find_ffprobe()
    if not ffprobe:
        raise RuntimeError("No encuentro FFprobe para comprobar la sincronía de las pistas.")
    media_path = Path(path).expanduser()
    command = [
        ffprobe, "-v", "error", "-show_entries",
        "stream=codec_type,duration,duration_ts,time_base", "-of", "json", str(media_path),
    ]
    data = _probe_json(
        command, max(3, int(timeout)),
        "FFprobe tardó demasiado al medir la duración de las pistas.",
        "No se pudieron medir las duraciones por pista", media_path,
    )
    streams = data.get("streams", [])
    if not isinstance(streams, list):
        raise RuntimeError("FFprobe devolvió una lista de pistas inválida para las duraciones.")
    collected = {"audio": [], "video": []}
    for stream in streams:
        if not isinstance(stream, dict):
            continue
        kind = stream.get("codec_type")
        if kind in collected:
            duration = _stream_duration(stream)
            if duration is not None:
                collected[kind].append(duration)
    return {kind: max(values) if values else None for kind, values in collected.items()}

def escape_filter_path(path):
    """Escapa una ruta para el parser de filtros de FFmpeg."""
    value = str(Path(path).resolve()).replace("\\", "/")
    for char in ("\\", "'", ":", ",", "[", "]"):
        value = value.replace(char, "\\" + char)
    return value
