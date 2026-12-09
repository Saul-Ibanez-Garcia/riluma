#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Análisis de audio y similitud visual para ondas y deduplicación de clips."""
import array
import hashlib
import math
import subprocess
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from media_runtime import _check_cancel, find_ffmpeg, probe_media

_PERCEPTUAL_FINGERPRINT_CACHE = {}

_PERCEPTUAL_FINGERPRINT_CACHE_LOCK = threading.Lock()

def deduplicate_identical_files(valid_clips, log, reserved_paths=()):
    """Elimina fuentes binarias duplicadas, incluso si tienen nombres distintos.

    También puede reservar archivos externos al montaje principal (por ejemplo, el
    video de cierre) para garantizar que su contenido no se repita al final.
    SHA-256 solo se calcula entre archivos de tamaño idéntico para evitar leer
    innecesariamente todos los archivos seleccionados.
    """
    by_size = {}
    for item in valid_clips:
        try:
            by_size.setdefault(Path(item[0]).stat().st_size, []).append(item)
        except OSError:
            by_size.setdefault(-1, []).append(item)
    reserved_by_size = {}
    for path in reserved_paths or ():
        try:
            candidate = Path(path)
            reserved_by_size.setdefault(candidate.stat().st_size, []).append(candidate)
        except OSError:
            continue

    result = []
    seen_hashes = set()
    for size, group in by_size.items():
        reserved_group = reserved_by_size.get(size, [])
        if (len(group) == 1 and not reserved_group) or size < 0:
            result.extend(group)
            continue
        reserved_hashes = set()
        for reserved_path in reserved_group:
            digest = hashlib.sha256()
            try:
                with reserved_path.open("rb") as stream:
                    for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                        digest.update(chunk)
                reserved_hashes.add((size, digest.hexdigest()))
            except OSError as exc:
                log(f"Aviso: no se pudo comparar la fuente reservada {reserved_path.name}: {exc}")
        for path, duration in group:
            _path = Path(path)
            digest = hashlib.sha256()
            try:
                with _path.open("rb") as stream:
                    for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                        digest.update(chunk)
                key = (size, digest.hexdigest())
            except OSError as exc:
                log(f"Aviso: no se pudo comparar el contenido de {_path.name}: {exc}")
                result.append((path, duration))
                continue
            if key in reserved_hashes:
                log(f"Aviso: { _path.name } tiene contenido idéntico al video de cierre reservado y se excluirá del montaje principal.")
                continue
            if key in seen_hashes:
                log(f"Aviso: contenido idéntico descartado aunque el nombre sea distinto: {_path.name}")
                continue
            seen_hashes.add(key)
            result.append((path, duration))
    return result

def _waveform_sample_rate(duration, width, max_samples_per_column=100):
    """Elige una frecuencia que limite la forma de onda a un presupuesto de muestras.

    Para una miniatura de onda no hace falta decodificar todo el audio a 6 kHz:
    basta con mantener una envolvente razonable por píxel. El número de muestras
    queda acotado aproximadamente a ``width * max_samples_per_column`` incluso
    en narraciones de varias horas.
    """
    try:
        length = max(0.01, float(duration))
        pixels = max(160, min(4096, int(width)))
        per_column = max(8, min(500, int(max_samples_per_column)))
    except (TypeError, ValueError, OverflowError):
        return 6000
    return max(1, min(6000, int(math.ceil(pixels * per_column / length))))

def _waveform_envelope(samples, width):
    """Calcula pico y envolvente por píxel en una sola pasada por las muestras.

    Se conservan exactamente los límites de columnas usados por la miniatura
    anterior, incluida la repetición de muestras cuando hay menos muestras que
    píxeles. La salida ocupa O(width) memoria y evita recorrer dos veces el audio.
    """
    count = len(samples)
    width = max(1, int(width))
    peak = 0.0
    lows = [math.inf] * width
    highs = [-math.inf] * width
    if count < 1:
        return peak, lows, highs

    for x in range(width):
        begin = min(count - 1, (x * count) // width)
        finish = min(count, max(begin + 1, ((x + 1) * count) // width))
        low = math.inf
        high = -math.inf
        for sample_index in range(begin, finish):
            value = samples[sample_index]
            if not math.isfinite(value):
                continue
            magnitude = abs(value)
            if magnitude > peak:
                peak = magnitude
            if value < low:
                low = value
            if value > high:
                high = value
        lows[x] = low
        highs[x] = high
    return peak, lows, highs

def render_audio_waveform(audio_path, output_path, width=1200, height=64):
    """Genera una forma de onda PNG transparente con uso de memoria acotado.

    Se adapta la frecuencia de muestreo a la duración y al ancho de salida. Así
    una narración de varias horas no se decodifica innecesariamente a 6 kHz: la
    salida de FFmpeg queda acotada al presupuesto de muestras de la miniatura.
    """
    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        raise RuntimeError("FFmpeg no está disponible para generar la forma de onda.")
    audio_path = Path(audio_path).expanduser().resolve(strict=False)
    output_path = Path(output_path).expanduser()
    if not audio_path.is_file():
        raise RuntimeError(f"No se encuentra el audio para la forma de onda: {audio_path}")
    width, height = int(width), int(height)
    if not (160 <= width <= 4096 and 24 <= height <= 256):
        raise ValueError("Dimensiones de forma de onda fuera de límites.")
    duration, stream_types = probe_media(audio_path, "audio")
    if "audio" not in stream_types or duration <= 0:
        raise RuntimeError("El archivo no contiene una pista de audio utilizable para la forma de onda.")
    sample_rate = _waveform_sample_rate(duration, width)
    cmd = [ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin", "-i", str(audio_path),
           "-map", "0:a:0", "-vn", "-ac", "1", "-ar", str(sample_rate),
           "-f", "f32le", "-acodec", "pcm_f32le", "pipe:1"]
    try:
        proc = subprocess.run(cmd, capture_output=True, timeout=90)
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError("La forma de onda tardó demasiado. Puedes continuar sin ella.") from exc
    if proc.returncode != 0 or len(proc.stdout) < 4:
        detail = (proc.stderr or b"").decode("utf-8", "replace")[-1200:]
        raise RuntimeError("No se pudo extraer la forma de onda del audio. " + detail)
    try:
        from array import array
        from PIL import Image, ImageDraw
        samples = array("f")
        samples.frombytes(proc.stdout[:len(proc.stdout) - (len(proc.stdout) % samples.itemsize)])
        if sys.byteorder != "little":
            samples.byteswap()
        count = len(samples)
        if count < 1:
            raise RuntimeError("El archivo de audio no contiene muestras decodificables.")
        # Pico y mínimos/máximos por columna se calculan juntos: cada muestra
        # se inspecciona una sola vez (salvo columnas vacías con muestras escasas).
        peak, lows, highs = _waveform_envelope(samples, width)
        image = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        draw = ImageDraw.Draw(image)
        center = (height - 1) / 2.0
        draw.line((0, int(center), width - 1, int(center)), fill=(88, 119, 239, 45), width=1)
        if peak > 1e-7:
            half_height = max(1.0, (height / 2.0) - 2.0)
            for x, (low, high) in enumerate(zip(lows, highs)):
                if not math.isfinite(low) or not math.isfinite(high):
                    continue
                y_top = int(round(center - (high / peak) * half_height))
                y_bottom = int(round(center - (low / peak) * half_height))
                draw.line((x, max(1, y_top), x, min(height - 2, y_bottom)),
                          fill=(88, 119, 239, 220), width=1)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        image.save(output_path, format="PNG", optimize=True)
    except Exception as exc:
        raise RuntimeError(f"No se pudo preparar la imagen de forma de onda: {exc}") from exc
    return str(output_path)

def _fingerprint_hamming(first, second):
    """Distancia de Hamming para dos huellas dHash de 64 bits."""
    return int((int(first) ^ int(second)).bit_count())

def _perceptual_fingerprint(path, duration=None):
    """Extrae huellas dHash y color en 25 %, 50 % y 75 % del video.

    Usa un único proceso FFmpeg y fotogramas RGB 9x8 para evitar dependencias de
    modelos de IA. Combinar forma y color reduce falsos positivos en escenas planas.
    No es un clasificador semántico.
    """
    path = Path(path).resolve(strict=False)
    try:
        stat = path.stat()
        cache_key = (str(path), stat.st_size, stat.st_mtime_ns)
    except OSError:
        return None
    with _PERCEPTUAL_FINGERPRINT_CACHE_LOCK:
        cached_fingerprint = _PERCEPTUAL_FINGERPRINT_CACHE.get(cache_key)
    if cached_fingerprint is not None:
        return cached_fingerprint
    ffmpeg = find_ffmpeg()
    if not ffmpeg or not path.is_file():
        return None
    if duration is None or not float(duration) > 0:
        try:
            duration, types = probe_media(path, "video")
            if "video" not in types:
                return None
        except Exception:
            return None
    duration = max(0.5, float(duration))
    fps_expr = f"4/{duration:.6f}"
    try:
        proc = subprocess.run(
            [ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin", "-i", str(path),
             "-vf", f"fps={fps_expr},scale=9:8:flags=area,format=rgb24",
             "-frames:v", "4", "-f", "rawvideo", "-pix_fmt", "rgb24", "pipe:1"],
            capture_output=True, timeout=8,
        )
        frame_size = 9 * 8 * 3
        if proc.returncode != 0 or len(proc.stdout) < frame_size * 4:
            return None
        hashes = []
        # Se omite la primera imagen para reducir falsos positivos por fotogramas negros de entrada.
        for frame_index in (1, 2, 3):
            frame = proc.stdout[frame_index * frame_size:(frame_index + 1) * frame_size]
            pixels = [tuple(frame[pos:pos + 3]) for pos in range(0, len(frame), 3)]
            luma = [0.2126 * r + 0.7152 * g + 0.0722 * b for r, g, b in pixels]
            value = 0
            bit = 0
            for row in range(8):
                for col in range(8):
                    left = luma[row * 9 + col]
                    right = luma[row * 9 + col + 1]
                    if left > right:
                        value |= 1 << bit
                    bit += 1
            means = tuple(sum(pixel[channel] for pixel in pixels) / len(pixels) for channel in range(3))
            mean_luma = sum(luma) / len(luma)
            std_luma = math.sqrt(sum((value_luma - mean_luma) ** 2 for value_luma in luma) / len(luma))
            hashes.append((value, round(means[0]), round(means[1]), round(means[2]), round(mean_luma), round(std_luma)))
        result = tuple(hashes)
        with _PERCEPTUAL_FINGERPRINT_CACHE_LOCK:
            _PERCEPTUAL_FINGERPRINT_CACHE[cache_key] = result
            if len(_PERCEPTUAL_FINGERPRINT_CACHE) > 512:
                for stale_key in list(_PERCEPTUAL_FINGERPRINT_CACHE)[:128]:
                    _PERCEPTUAL_FINGERPRINT_CACHE.pop(stale_key, None)
        return result
    except (OSError, subprocess.TimeoutExpired):
        return None

def _fingerprints_look_same(first, second):
    """Umbral estricto de forma y color para reducir falsos positivos."""
    if not first or not second or len(first) != len(second):
        return False
    # Compatibilidad con fingerprints sencillos usados por pruebas u otras integraciones.
    if isinstance(first[0], int) and isinstance(second[0], int):
        distances = [_fingerprint_hamming(a, b) for a, b in zip(first, second)]
        return sum(distances) / len(distances) <= 3.5 and max(distances) <= 7
    shape_distances = []
    color_distances = []
    contrast_distances = []
    for a, b in zip(first, second):
        if not isinstance(a, (tuple, list)) or not isinstance(b, (tuple, list)) or len(a) < 6 or len(b) < 6:
            return False
        shape_distances.append(_fingerprint_hamming(a[0], b[0]))
        color_distances.append(sum(abs(float(a[i]) - float(b[i])) for i in (1, 2, 3)) / 3.0)
        contrast_distances.append(abs(float(a[5]) - float(b[5])))
    return (
        sum(shape_distances) / len(shape_distances) <= 3.5
        and max(shape_distances) <= 7
        and sum(color_distances) / len(color_distances) <= 8.0
        and max(color_distances) <= 16.0
        and sum(contrast_distances) / len(contrast_distances) <= 10.0
        and max(contrast_distances) <= 20.0
    )

def deduplicate_visually_similar_files(valid_clips, log, reserved_paths=(), cancel_event=None,
                                       fingerprint_fn=None, max_candidates=60):
    """Excluye re-encodes/cambios de nombre visualmente casi idénticos.

    Para no volver lenta una importación masiva, limita la comparación perceptual
    a bibliotecas de hasta `max_candidates` clips; los duplicados binarios se
    siguen detectando sin ese límite en deduplicate_identical_files().
    `fingerprint_fn` se puede inyectar en pruebas deterministas.
    """
    items = list(valid_clips)
    if not items:
        return items
    if len(items) > int(max_candidates):
        log(f"Aviso: hay {len(items)} fuentes; se omite la comparación visual de casi-duplicados para mantener un tiempo de análisis razonable. Los duplicados binarios sí se detectan.")
        return items
    fp_fn = fingerprint_fn or _perceptual_fingerprint
    reserved_fingerprints = []
    for reserved in reserved_paths or ():
        _check_cancel(cancel_event)
        try:
            duration, types = probe_media(reserved, "video")
            if "video" not in types:
                continue
            fingerprint = fp_fn(reserved, duration)
            if fingerprint:
                reserved_fingerprints.append((Path(reserved), fingerprint))
        except Exception:
            continue
    accepted = []
    accepted_fingerprints = []

    def fingerprint_item(item):
        _check_cancel(cancel_event)
        path, duration = item
        return fp_fn(path, duration)

    # El análisis de un clip inicia FFmpeg y extrae tres fotogramas. Ejecutar
    # hasta tres análisis a la vez reduce la espera en bibliotecas medianas sin
    # cambiar el orden determinista ni el resultado de las comparaciones.
    if len(items) > 1:
        with ThreadPoolExecutor(max_workers=min(3, len(items)), thread_name_prefix="ReelsFingerprint") as executor:
            fingerprints = list(executor.map(fingerprint_item, items))
    else:
        fingerprints = [fingerprint_item(items[0])]

    for (path, duration), fingerprint in zip(items, fingerprints):
        _check_cancel(cancel_event)
        if not fingerprint:
            accepted.append((path, duration))
            continue
        duplicate_of = None
        for other_path, other_fingerprint in reserved_fingerprints:
            if _fingerprints_look_same(fingerprint, other_fingerprint):
                duplicate_of = (other_path, True)
                break
        if duplicate_of is None:
            for other_path, other_fingerprint in accepted_fingerprints:
                if _fingerprints_look_same(fingerprint, other_fingerprint):
                    duplicate_of = (other_path, False)
                    break
        if duplicate_of:
            other_path, is_reserved = duplicate_of
            if is_reserved:
                log(f"Aviso: {Path(path).name} parece visualmente idéntico al video de cierre {other_path.name}; se excluirá del montaje principal.")
            else:
                log(f"Aviso: posible video duplicado visual descartado: {Path(path).name} (se conserva {other_path.name}).")
            continue
        accepted.append((path, duration))
        accepted_fingerprints.append((Path(path), fingerprint))
    if len(accepted) < len(items):
        log(f"Comparación visual terminada: {len(items) - len(accepted)} fuente(s) visualmente duplicadas excluidas.")
    else:
        log("Comparación visual de duplicados finalizada; no se detectaron fuentes casi idénticas.")
    return accepted
