#!/usr/bin/env python3
"""Registro local, rotativo y con redacción básica para Riluma.

No registra nombres de medios ni sus rutas de forma proactiva. Los mensajes de
bibliotecas de terceros aún pueden incluir rutas en el texto de una excepción;
por eso los registros se mantienen locales y deben revisarse antes de compartirlos.
"""
from __future__ import annotations

import logging
import os
import shutil
import sys
import threading
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Optional

LOGGER_NAME = "riluma"
LOG_FILENAME = "riluma.log"
MAX_BYTES = 2 * 1024 * 1024
BACKUP_COUNT = 3


def default_log_dir() -> Path:
    """Devuelve una ubicación de registro por usuario según la plataforma."""
    override = os.environ.get("RILUMA_LOG_DIR", "").strip()
    if override:
        return Path(override).expanduser()

    home = Path.home()
    if sys.platform == "win32":
        base = Path(os.environ.get("LOCALAPPDATA", home / "AppData" / "Local"))
        return base / "Riluma" / "logs"
    if sys.platform == "darwin":
        return home / "Library" / "Logs" / "Riluma"
    state_home = Path(os.environ.get("XDG_STATE_HOME", home / ".local" / "state")).expanduser()
    return state_home / "riluma" / "logs"


class RedactingFormatter(logging.Formatter):
    """Oculta la carpeta personal del usuario en los registros locales."""

    def format(self, record: logging.LogRecord) -> str:
        rendered = super().format(record)
        home = str(Path.home())
        if home and home != "/":
            rendered = rendered.replace(home, "~")
            rendered = rendered.replace(home.replace("\\", "/"), "~")
        return rendered


def _migrate_legacy_log(destination: Path) -> None:
    """Preserva el registro anterior al cambiar la carpeta visible de marca."""
    if destination.exists() or os.environ.get("RILUMA_LOG_DIR", "").strip():
        return
    home = Path.home()
    state_home = Path(os.environ.get("XDG_STATE_HOME", home / ".local" / "state")).expanduser()
    candidates = [state_home / "riluma-legacy" / "logs" / "riluma-legacy.log"]
    if sys.platform == "win32":
        local = Path(os.environ.get("LOCALAPPDATA", home / "AppData" / "Local"))
        candidates.insert(0, local / "Riluma" / "logs" / "riluma-legacy.log")
    elif sys.platform == "darwin":
        candidates.insert(0, home / "Library" / "Logs" / "Riluma" / "riluma-legacy.log")
    for source in candidates:
        try:
            if source.is_file() and source.resolve(strict=False) != destination.resolve(strict=False):
                destination.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
                shutil.copy2(source, destination)
                return
        except OSError:
            continue


def configure_logging(log_dir: Optional[Path] = None) -> tuple[logging.Logger, Optional[Path]]:
    """Configura un log rotativo de usuario; cae a stderr si no puede escribir.

    La función es idempotente para no añadir handlers duplicados cuando se llama
    desde pruebas o puntos de entrada alternativos.
    """
    logger = logging.getLogger(LOGGER_NAME)
    logger.setLevel(logging.INFO)
    logger.propagate = False
    for handler in logger.handlers:
        if getattr(handler, "_riluma_handler", False):
            existing_path = getattr(handler, "baseFilename", None)
            return logger, Path(existing_path) if existing_path else None

    destination = (log_dir or default_log_dir()) / LOG_FILENAME
    if log_dir is None:
        _migrate_legacy_log(destination)
    handler: logging.Handler
    try:
        destination.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        if os.name != "nt":
            try:
                destination.parent.chmod(0o700)
            except OSError:
                pass
        file_handler = RotatingFileHandler(
            destination, maxBytes=MAX_BYTES, backupCount=BACKUP_COUNT,
            encoding="utf-8", delay=False,
        )
        if os.name != "nt":
            try:
                destination.chmod(0o600)
            except OSError:
                pass
        handler = file_handler
        log_path: Optional[Path] = destination
    except OSError as exc:
        handler = logging.StreamHandler(sys.stderr)
        log_path = None
        handler.setLevel(logging.WARNING)
        # This diagnostic deliberately avoids serializing the supplied path.
        print(f"AVISO: no se pudo habilitar el registro local ({type(exc).__name__}).", file=sys.stderr)

    handler._riluma_handler = True  # type: ignore[attr-defined]
    handler.setFormatter(RedactingFormatter(
        fmt="%(asctime)s %(levelname)s %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    ))
    logger.addHandler(handler)
    logger.info("Registro local inicializado; los medios no se registran de forma proactiva.")
    return logger, log_path


def install_exception_hooks(logger: logging.Logger) -> None:
    """Registra excepciones inesperadas del hilo principal y de hilos de trabajo."""
    default_hook = sys.__excepthook__

    def main_exception_hook(exc_type, exc_value, exc_traceback) -> None:
        if issubclass(exc_type, KeyboardInterrupt):
            default_hook(exc_type, exc_value, exc_traceback)
            return
        logger.critical(
            "Excepción no controlada en el hilo principal",
            exc_info=(exc_type, exc_value, exc_traceback),
        )

    sys.excepthook = main_exception_hook

    if hasattr(threading, "excepthook"):
        def thread_exception_hook(args) -> None:
            logger.critical(
                "Excepción no controlada en hilo de trabajo %s",
                getattr(args.thread, "name", "desconocido"),
                exc_info=(args.exc_type, args.exc_value, args.exc_traceback),
            )
        threading.excepthook = thread_exception_hook
