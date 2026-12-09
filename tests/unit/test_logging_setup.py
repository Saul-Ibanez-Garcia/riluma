from __future__ import annotations

import logging
import sys
import threading
from pathlib import Path
from types import SimpleNamespace

import logging_setup
from logging_setup import RedactingFormatter


def _reset_logger():
    logger = logging.getLogger(logging_setup.LOGGER_NAME)
    for handler in list(logger.handlers):
        logger.removeHandler(handler)
        handler.close()
    return logger


def test_default_log_directory_respects_override_and_linux_state_home(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("RILUMA_LOG_DIR", str(tmp_path / "override"))
    assert logging_setup.default_log_dir() == tmp_path / "override"
    monkeypatch.delenv("RILUMA_LOG_DIR")
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    monkeypatch.setattr(logging_setup.sys, "platform", "linux")
    assert logging_setup.default_log_dir() == tmp_path / "state" / "riluma" / "logs"
    monkeypatch.setattr(logging_setup.sys, "platform", "win32")
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    assert logging_setup.default_log_dir() == tmp_path / "local" / "Riluma" / "logs"
    monkeypatch.setattr(logging_setup.sys, "platform", "darwin")
    assert logging_setup.default_log_dir() == Path.home() / "Library" / "Logs" / "Riluma"


def test_redacting_formatter_hides_home_directory(monkeypatch) -> None:
    monkeypatch.setattr(logging_setup.Path, "home", staticmethod(lambda: Path("/home/test-user")))
    formatter = RedactingFormatter("%(message)s")
    record = logging.LogRecord("test", logging.INFO, "", 1, "/home/test-user/media/clip.mp4", (), None)
    assert formatter.format(record) == "~/media/clip.mp4"


def test_configure_logging_is_idempotent_and_creates_private_file(tmp_path: Path) -> None:
    logger = _reset_logger()
    try:
        configured, path = logging_setup.configure_logging(tmp_path)
        second_logger, second_path = logging_setup.configure_logging(tmp_path / "ignored")
        assert configured is logger is second_logger
        assert path == second_path == tmp_path / "riluma.log"
        assert len(logger.handlers) == 1
        assert path.is_file()
        if logging_setup.os.name != "nt":
            assert path.stat().st_mode & 0o777 == 0o600
        logger.info("test log")
        assert "test log" in path.read_text(encoding="utf-8")
    finally:
        _reset_logger()


def test_configure_logging_falls_back_to_stderr_when_directory_fails(tmp_path: Path, monkeypatch, capsys) -> None:
    logger = _reset_logger()
    original_mkdir = Path.mkdir

    def fail_mkdir(self, *args, **kwargs):
        if self == tmp_path / "blocked":
            raise OSError("permission denied")
        return original_mkdir(self, *args, **kwargs)

    monkeypatch.setattr(Path, "mkdir", fail_mkdir)
    try:
        configured, path = logging_setup.configure_logging(tmp_path / "blocked")
        assert configured is logger
        assert path is None
        assert "no se pudo habilitar" in capsys.readouterr().err
    finally:
        _reset_logger()


def test_legacy_log_migration_copies_old_log_once(tmp_path: Path, monkeypatch) -> None:
    source = tmp_path / "state" / "riluma-legacy" / "logs" / "riluma-legacy.log"
    source.parent.mkdir(parents=True)
    source.write_text("old log", encoding="utf-8")
    monkeypatch.setattr(logging_setup.Path, "home", staticmethod(lambda: tmp_path))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    monkeypatch.delenv("RILUMA_LOG_DIR", raising=False)
    target = tmp_path / "new" / "riluma.log"
    logging_setup._migrate_legacy_log(target)
    assert target.read_text(encoding="utf-8") == "old log"
    target.write_text("keep", encoding="utf-8")
    logging_setup._migrate_legacy_log(target)
    assert target.read_text(encoding="utf-8") == "keep"


def test_install_exception_hooks_capture_main_and_thread_errors(monkeypatch) -> None:
    logger = logging.getLogger("riluma-hook-test")
    calls = []
    monkeypatch.setattr(logger, "critical", lambda *args, **kwargs: calls.append((args, kwargs)))
    original_main = sys.excepthook
    original_thread = getattr(threading, "excepthook", None)
    try:
        logging_setup.install_exception_hooks(logger)
        try:
            raise RuntimeError("unhandled")
        except RuntimeError as error:
            sys.excepthook(type(error), error, error.__traceback__)
        if original_thread is not None:
            args = SimpleNamespace(thread=SimpleNamespace(name="worker"), exc_type=RuntimeError,
                                    exc_value=RuntimeError("worker failed"), exc_traceback=None)
            threading.excepthook(args)
        assert len(calls) >= 1
    finally:
        sys.excepthook = original_main
        if original_thread is not None:
            threading.excepthook = original_thread
