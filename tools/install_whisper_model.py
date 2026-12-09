#!/usr/bin/env python3
"""Download and verify the pinned Whisper Medium CTranslate2 model."""
from __future__ import annotations

import hashlib
import shutil
import sys
from pathlib import Path

REPO_ID = "Systran/faster-whisper-medium"
REVISION = "4d9f76bb96174a5625e9ed85e89be563d98d528c"
MODEL_SHA256 = "9b45e1009dcc4ab601eff815b61d80e60ce3fd8c74c1a14f4a282258286b51ae"
FILES = ("config.json", "model.bin", "tokenizer.json", "vocabulary.txt")
REQUIRED = FILES


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(8 * 1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def verify_model(directory: Path) -> None:
    missing = [name for name in REQUIRED if not (directory / name).is_file()]
    if missing:
        raise RuntimeError("Faltan archivos esenciales de Whisper Medium: " + ", ".join(missing))
    actual = sha256(directory / "model.bin")
    if actual != MODEL_SHA256:
        raise RuntimeError(f"SHA-256 de Whisper Medium incorrecto: {actual}; esperado: {MODEL_SHA256}")


def install_model(directory: Path) -> None:
    from huggingface_hub import snapshot_download

    directory.mkdir(parents=True, exist_ok=True)
    try:
        verify_model(directory)
    except (RuntimeError, OSError):
        print(f"Descargando Whisper Medium fijado: {REPO_ID}@{REVISION} (~1.53 GB)…", flush=True)
        snapshot_download(
            repo_id=REPO_ID,
            revision=REVISION,
            local_dir=str(directory),
            allow_patterns=list(FILES),
            force_download=True,
        )
        verify_model(directory)
    else:
        print("Whisper Medium ya existe y su SHA-256 es correcto; se reutiliza.", flush=True)
    shutil.rmtree(directory / ".cache", ignore_errors=True)
    print("WHISPER_MEDIUM_SHA256_OK: modelo local instalado y verificado.", flush=True)


def main() -> int:
    if len(sys.argv) > 2:
        print(f"Uso: {Path(sys.argv[0]).name} [carpeta_destino]", file=sys.stderr)
        return 2
    destination = (
        Path(sys.argv[1]).expanduser() if len(sys.argv) == 2
        else Path.home() / ".cache" / "riluma" / "models" / "whisper-medium"
    )
    print(f"Destino de Whisper Medium: {destination}", flush=True)
    try:
        install_model(destination)
    except Exception as exc:
        print(f"WHISPER_MODEL_INSTALL_FAIL: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
