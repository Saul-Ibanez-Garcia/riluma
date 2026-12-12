"""Separación local de voz/música mediante Demucs, sin subir medios a servicios externos."""
from __future__ import annotations

import importlib.util
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Callable, Sequence


class AudioStemSeparationError(RuntimeError):
    """No se pudo separar una pista de voz localmente."""


def _demucs_prefix() -> list[str]:
    executable = shutil.which("demucs")
    if executable:
        return [executable]
    if importlib.util.find_spec("demucs") is not None:
        return [sys.executable, "-m", "demucs"]
    raise AudioStemSeparationError(
        "Demucs no está instalado. Instala el extra opcional con "
        "'pip install -e .[audio-separation]' y vuelve a intentarlo."
    )


def separate_vocals(
    source_path: str | Path,
    output_directory: str | Path,
    *,
    model: str = "htdemucs",
    timeout_seconds: int = 3600,
    command_prefix: Sequence[str] | None = None,
    runner: Callable[..., subprocess.CompletedProcess] = subprocess.run,
) -> Path:
    """Extrae la voz con el modelo Demucs y devuelve el WAV local generado.

    Demucs se ejecuta como proceso local. La primera ejecución puede descargar
    los pesos del modelo; el archivo de origen nunca se modifica ni se envía.
    """
    source = Path(source_path).expanduser().resolve(strict=True)
    if not source.is_file():
        raise AudioStemSeparationError(f"No existe el medio de audio: {source}")
    safe_model = str(model or "").strip()
    if not re.fullmatch(r"[A-Za-z0-9_.-]{1,80}", safe_model):
        raise AudioStemSeparationError("El nombre del modelo Demucs no es válido.")
    try:
        timeout = int(timeout_seconds)
    except (TypeError, ValueError, OverflowError) as exc:
        raise AudioStemSeparationError("El límite de tiempo de separación no es válido.") from exc
    if not 1 <= timeout <= 86400:
        raise AudioStemSeparationError("El límite de tiempo debe estar entre 1 y 86400 segundos.")

    output_root = Path(output_directory).expanduser().resolve(strict=False)
    try:
        if output_root == source or output_root in source.parents:
            raise AudioStemSeparationError(
                "La carpeta de stems no puede contener ni reemplazar el medio original."
            )
        output_root.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise AudioStemSeparationError(f"No se pudo preparar la carpeta de stems: {exc}") from exc

    prefix = list(command_prefix) if command_prefix is not None else _demucs_prefix()
    if not prefix or any(not str(part).strip() for part in prefix):
        raise AudioStemSeparationError("No se pudo localizar el ejecutable Demucs.")
    command = [
        *prefix,
        "--two-stems=vocals",
        "-n", safe_model,
        "-o", str(output_root),
        str(source),
    ]
    try:
        result = runner(
            command,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise AudioStemSeparationError(
            "La separación superó el tiempo límite. El original sigue intacto."
        ) from exc
    except OSError as exc:
        raise AudioStemSeparationError(f"No se pudo iniciar Demucs: {exc}") from exc

    if int(getattr(result, "returncode", 1)) != 0:
        detail = str(getattr(result, "stderr", "") or getattr(result, "stdout", ""))[-1600:]
        raise AudioStemSeparationError(
            "Demucs no pudo separar la voz."
            + (f" Detalle: {detail}" if detail else "")
        )

    expected = output_root / safe_model / source.stem / "vocals.wav"
    if expected.is_file():
        return expected
    candidates = list(output_root.glob(f"{safe_model}/**/vocals.wav"))
    if len(candidates) == 1 and candidates[0].is_file():
        return candidates[0]
    raise AudioStemSeparationError(
        "Demucs terminó sin generar una única pista vocals.wav reconocible."
    )


__all__ = ["AudioStemSeparationError", "separate_vocals"]
