from __future__ import annotations

import json
import os
from pathlib import Path

from project_recovery import ProjectRecoveryService


def valid_autosave() -> dict:
    return {
        "format": "riluma-project",
        "schema_version": 1,
        "autosave": True,
        "paths": {"clips": ["clip.mp4"]},
        "options": {},
    }


def test_recovery_inspection_explains_valid_pending_checkpoint(tmp_path: Path) -> None:
    autosave = tmp_path / "session_autosave.json"
    marker = tmp_path / "clean_exit.marker"
    autosave.write_text(json.dumps(valid_autosave()), encoding="utf-8")
    os.utime(autosave, ns=(2_000_000_000, 2_000_000_000))

    result = ProjectRecoveryService.inspect_recovery(autosave, marker)
    assert result.available
    assert "cambios posteriores" in result.reason
    assert ProjectRecoveryService.is_available(autosave, marker)


def test_recovery_is_not_available_after_newer_clean_marker(tmp_path: Path) -> None:
    autosave = tmp_path / "session_autosave.json"
    marker = tmp_path / "clean_exit.marker"
    autosave.write_text(json.dumps(valid_autosave()), encoding="utf-8")
    marker.write_text("ok", encoding="utf-8")
    os.utime(autosave, ns=(2_000_000_000, 2_000_000_000))
    os.utime(marker, ns=(3_000_000_000, 3_000_000_000))

    result = ProjectRecoveryService.inspect_recovery(autosave, marker)
    assert not result.available
    assert "cierre fue limpio" in result.reason


def test_recovery_rejects_corrupt_checkpoint_with_reason(tmp_path: Path) -> None:
    autosave = tmp_path / "session_autosave.json"
    autosave.write_text(json.dumps({**valid_autosave(), "paths": {"clips": [7]}}), encoding="utf-8")

    result = ProjectRecoveryService.inspect_recovery(autosave, tmp_path / "missing.marker")
    assert not result.available
    assert "lista de clips" in result.reason


def test_recovery_writes_atomic_autosave_and_clean_marker(tmp_path: Path) -> None:
    autosave = tmp_path / "session_autosave.json"
    marker = tmp_path / "clean_exit.marker"
    payload = {
        "format": "riluma-project",
        "schema_version": 1,
        "project_name": "Recuperable",
        "paths": {"clips": ["clip.mp4"]},
        "options": {},
        "generation": {},
        "clip_trims": {},
    }

    ProjectRecoveryService.write_autosave(autosave, payload)
    assert json.loads(autosave.read_text(encoding="utf-8"))["autosave"] is True
    assert ProjectRecoveryService.inspect_recovery(autosave, marker).available

    ProjectRecoveryService.mark_clean_exit(marker)
    assert not ProjectRecoveryService.inspect_recovery(autosave, marker).available
    assert marker.read_text(encoding="utf-8").startswith("clean-exit ")


def test_restore_autosave_creates_normal_project_document(tmp_path: Path) -> None:
    autosave = tmp_path / "session_autosave.json"
    restored = tmp_path / "restored.riluma.json"
    payload = {**valid_autosave(), "project_name": "Recuperado", "generation": {}, "clip_trims": {}}
    autosave.write_text(json.dumps(payload), encoding="utf-8")

    result = ProjectRecoveryService.restore_autosave(autosave, restored)
    stored = json.loads(result.read_text(encoding="utf-8"))

    assert result == restored
    assert "autosave" not in stored
    assert "project_dir" not in stored
    assert stored["project_name"] == "Recuperado"


def test_cleanup_removes_only_old_orphaned_temp_files(tmp_path: Path) -> None:
    old_file = tmp_path / ".project.json.abandoned.tmp"
    recent_file = tmp_path / ".project.json.active.tmp"
    old_file.write_text("partial", encoding="utf-8")
    recent_file.write_text("active", encoding="utf-8")
    os.utime(old_file, ns=(1_000_000_000, 1_000_000_000))
    os.utime(recent_file, ns=(9_000_000_000, 9_000_000_000))

    removed = ProjectRecoveryService.cleanup_stale_temporary_files(
        tmp_path, older_than_seconds=5, now_ns=10_000_000_000,
    )

    assert removed == (old_file,)
    assert not old_file.exists()
    assert recent_file.exists()


def test_recovery_inspection_reports_missing_and_malformed_autosaves(tmp_path: Path) -> None:
    missing = tmp_path / "missing.json"
    result = ProjectRecoveryService.inspect_recovery(missing, tmp_path / "marker")
    assert not result.available
    assert "No existe" in result.reason
    malformed = tmp_path / "malformed.json"
    malformed.write_text("{broken", encoding="utf-8")
    result = ProjectRecoveryService.inspect_recovery(malformed, tmp_path / "marker")
    assert not result.available
    assert "No se pudo validar" in result.reason


def test_migrate_legacy_state_copies_only_missing_recovery_files(tmp_path: Path, monkeypatch) -> None:
    home = tmp_path / "home"
    old = tmp_path / "old-data" / "Riluma"
    target = tmp_path / "new-state"
    old.mkdir(parents=True)
    (old / "session_autosave.json").write_text(json.dumps(valid_autosave()), encoding="utf-8")
    (old / "clean_exit.marker").write_text("clean", encoding="utf-8")
    monkeypatch.setattr(Path, "home", classmethod(lambda _cls: home))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "old-data"))
    import logging
    logger = logging.getLogger("recovery-migration")
    ProjectRecoveryService.migrate_legacy_state(target, logger)
    assert (target / "session_autosave.json").is_file()
    assert (target / "clean_exit.marker").read_text(encoding="utf-8") == "clean"
    (target / "session_autosave.json").write_text("newer", encoding="utf-8")
    ProjectRecoveryService.migrate_legacy_state(target, logger)
    assert (target / "session_autosave.json").read_text(encoding="utf-8") == "newer"


def test_migrate_legacy_state_does_not_copy_from_same_directory(tmp_path: Path, monkeypatch) -> None:
    target = tmp_path / "state"
    target.mkdir()
    (target / "session_autosave.json").write_text(json.dumps(valid_autosave()), encoding="utf-8")
    monkeypatch.setattr(Path, "home", classmethod(lambda _cls: tmp_path))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / ".local" / "share"))
    ProjectRecoveryService.migrate_legacy_state(target)
    assert (target / "session_autosave.json").exists()


def test_write_autosave_rejects_invalid_project_document(tmp_path: Path) -> None:
    import pytest
    with pytest.raises(Exception):
        ProjectRecoveryService.write_autosave(tmp_path / "bad.json", {"not": "a project"})


def test_cleanup_ignores_recent_and_symlink_temporary_files(tmp_path: Path) -> None:
    recent = tmp_path / ".recent.tmp"
    recent.write_text("recent", encoding="utf-8")
    link = tmp_path / ".link.tmp"
    target = tmp_path / "target"
    target.write_text("target", encoding="utf-8")
    try:
        link.symlink_to(target)
    except OSError:
        link = None
    now = 10_000_000_000
    import os
    os.utime(recent, ns=(now, now))
    removed = ProjectRecoveryService.cleanup_stale_temporary_files(tmp_path, older_than_seconds=5, now_ns=now)
    assert removed == ()
    assert recent.exists()
    assert target.exists()
    if link is not None:
        assert link.is_symlink()
