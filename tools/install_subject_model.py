#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Descarga y verifica YOLOS-tiny para seguimiento local de personas/objetos."""
from __future__ import annotations

import hashlib
import shutil
import sys
from pathlib import Path

REPO_ID = "hustvl/yolos-tiny"
REVISION = "1a00cc14a139ff40bac9aa00c745915cb7b5b751"
MODEL_SHA256 = "5a6a017a20cb522dd347271fa5bd670467e456176aaccd940090e50985ac6e74"
FILES = ["config.json", "preprocessor_config.json", "model.safetensors"]
REQUIRED = tuple(FILES)


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(8 * 1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def verify_model(directory: Path) -> None:
    missing = [name for name in REQUIRED if not (directory / name).is_file()]
    if missing:
        raise RuntimeError("Faltan archivos esenciales de YOLOS: " + ", ".join(missing))
    actual = sha256(directory / "model.safetensors")
    if actual != MODEL_SHA256:
        raise RuntimeError(f"SHA-256 de YOLOS incorrecto: {actual}; esperado: {MODEL_SHA256}")


def install_model(directory: Path) -> None:
    from huggingface_hub import snapshot_download

    directory.mkdir(parents=True, exist_ok=True)
    try:
        verify_model(directory)
    except (RuntimeError, OSError):
        print(f"Descargando YOLOS-tiny fijado: {REPO_ID}@{REVISION} (~52 MB)…", flush=True)
        snapshot_download(
            repo_id=REPO_ID,
            revision=REVISION,
            local_dir=str(directory),
            allow_patterns=FILES,
            force_download=True,
        )
        verify_model(directory)
    else:
        print("YOLOS local ya existe y su SHA-256 es correcto; se reutiliza.", flush=True)
    shutil.rmtree(directory / ".cache", ignore_errors=True)
    print("YOLOS_MODEL_SHA256_OK: detector local instalado y verificado.", flush=True)


def main() -> int:
    if len(sys.argv) > 2:
        print(f"Uso: {Path(sys.argv[0]).name} [carpeta_destino]", file=sys.stderr)
        return 2
    destination = (
        Path(sys.argv[1]).expanduser() if len(sys.argv) == 2
        else Path.home() / ".cache" / "riluma" / "models" / "yolos-tiny"
    )
    print(f"Destino del modelo YOLOS: {destination}", flush=True)
    try:
        install_model(destination)
    except Exception as exc:
        print(f"YOLOS_MODEL_INSTALL_FAIL: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
