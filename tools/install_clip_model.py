#!/usr/bin/env python3
"""Download and verify the pinned local CLIP model during Flatpak build."""
from __future__ import annotations

import hashlib
import shutil
import sys
from pathlib import Path

REPO_ID = "openai/clip-vit-base-patch32"
REVISION = "c7244be81152024ce0e99ac8d2e373a8953d9f9a"
MODEL_SHA256 = "99d28a652e6ec46629ab7047a0ac82c69b1fe11e0ce672c43af65d3a9a3fc05d"
FILES = [
    "config.json",
    "preprocessor_config.json",
    "processor_config.json",
    "tokenizer.json",
    "tokenizer_config.json",
    "special_tokens_map.json",
    "vocab.json",
    "merges.txt",
    "added_tokens.json",
    "model.safetensors",
]
REQUIRED = ["config.json", "preprocessor_config.json", "tokenizer.json", "vocab.json", "merges.txt", "model.safetensors"]


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(8 * 1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def verify_model(directory: Path) -> None:
    missing = [name for name in REQUIRED if not (directory / name).is_file()]
    if missing:
        raise RuntimeError("Faltan archivos esenciales del modelo CLIP: " + ", ".join(missing))
    weights = directory / "model.safetensors"
    actual = sha256(weights)
    if actual != MODEL_SHA256:
        raise RuntimeError(f"SHA-256 de model.safetensors incorrecto: {actual}; esperado: {MODEL_SHA256}")


def install_model(directory: Path) -> None:
    from huggingface_hub import snapshot_download

    directory.mkdir(parents=True, exist_ok=True)
    try:
        verify_model(directory)
    except (RuntimeError, OSError):
        print(f"Descargando CLIP fijado: {REPO_ID}@{REVISION} (~605 MB de pesos)…", flush=True)
        snapshot_download(
            repo_id=REPO_ID,
            revision=REVISION,
            local_dir=str(directory),
            allow_patterns=FILES,
            force_download=True,
        )
        verify_model(directory)
    else:
        print("CLIP local ya existe y su SHA-256 es correcto; se reutiliza sin descargar.", flush=True)
    shutil.rmtree(directory / ".cache", ignore_errors=True)
    print("CLIP_MODEL_SHA256_OK: modelo CLIP local instalado y verificado.", flush=True)


def main() -> int:
    if len(sys.argv) > 2:
        print(f"Uso: {Path(sys.argv[0]).name} [carpeta_destino]", file=sys.stderr)
        return 2
    destination = (
        Path(sys.argv[1]).expanduser() if len(sys.argv) == 2
        else Path.home() / ".cache" / "riluma" / "models" / "clip-vit-base-patch32"
    )
    print(f"Destino del modelo CLIP: {destination}", flush=True)
    try:
        install_model(destination)
    except Exception as exc:
        print(f"CLIP_MODEL_INSTALL_FAIL: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
