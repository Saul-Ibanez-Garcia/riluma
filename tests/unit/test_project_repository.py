from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from riluma_backend.domain.models import ProjectSnapshot
from riluma_backend.infrastructure.json_project_repository import (
    JsonProjectRepository, ProjectStorageError,
)
from riluma_backend.application.use_cases import LoadProject, SaveProject


def make_payload(index: int) -> dict:
    return ProjectSnapshot(
        f"Proyecto {index}", {"clips": [f"clip-{index}.mp4"]},
        {"shot_duration": 4.0}, {"seed": index},
    ).to_payload()


def test_repository_saves_and_loads_a_project(tmp_path: Path) -> None:
    repository = JsonProjectRepository()
    destination = tmp_path / "projects" / "project.riluma.json"
    snapshot = ProjectSnapshot("Prueba", {"clips": ["clip.mp4"]}, {"subtitles": True})

    SaveProject(repository).execute(destination, snapshot)
    loaded = LoadProject(repository).execute(destination)

    assert loaded["project_name"] == "Prueba"
    assert loaded["paths"]["clips"] == ["clip.mp4"]


def test_repository_rejects_wrong_project_schema(tmp_path: Path) -> None:
    repository = JsonProjectRepository()
    invalid = tmp_path / "invalid.json"
    invalid.write_text(json.dumps({"schema_version": 99}), encoding="utf-8")
    with pytest.raises(ProjectStorageError, match="formato de proyecto"):
        repository.load(invalid)


def test_concurrent_atomic_saves_never_leave_partial_json(tmp_path: Path) -> None:
    repository = JsonProjectRepository()
    destination = tmp_path / "shared.riluma.json"
    payloads = [make_payload(index) for index in range(24)]

    with ThreadPoolExecutor(max_workers=8) as executor:
        futures = [executor.submit(repository.save, destination, payload) for payload in payloads]
        for future in futures:
            assert future.result(timeout=3) == destination

    final_payload = repository.load(destination)
    assert final_payload["project_name"] in {item["project_name"] for item in payloads}
    assert final_payload["paths"]["clips"]
    assert not list(tmp_path.glob(".shared.riluma.json.*.tmp"))


def test_concurrent_legacy_atomic_writes_remain_valid(tmp_path: Path) -> None:
    from project_service import ProjectService

    destination = tmp_path / "legacy.json"
    payloads = [{"worker": index, "values": list(range(index + 1))} for index in range(20)]
    with ThreadPoolExecutor(max_workers=6) as executor:
        futures = [executor.submit(ProjectService.write_json_atomic, destination, payload) for payload in payloads]
        for future in futures:
            future.result(timeout=3)
    result = json.loads(destination.read_text(encoding="utf-8"))
    assert result in payloads
    assert not list(tmp_path.glob(".*.tmp"))


def test_repository_migrates_v1_in_memory_without_modifying_source(tmp_path: Path) -> None:
    source = tmp_path / "legacy.riluma.json"
    legacy = {
        "format": "riluma-project", "schema_version": 1,
        "project_name": "Legacy", "paths": {"clips": ["clip.mp4"]},
        "options": {}, "generation": {}, "clip_trims": {},
    }
    source.write_text(json.dumps(legacy), encoding="utf-8")

    loaded = JsonProjectRepository().load(source)

    assert loaded["schema_version"] == 2
    assert loaded["document_revision"] == 1
    assert loaded["project_id"]
    assert loaded["created_at"] == loaded["updated_at"]
    assert json.loads(source.read_text(encoding="utf-8")) == legacy
    repeated = JsonProjectRepository().load(source)
    assert repeated["project_id"] == loaded["project_id"]
    assert repeated["created_at"] == loaded["created_at"]


def test_repository_migrates_file_with_non_destructive_backup(tmp_path: Path) -> None:
    source = tmp_path / "Proyecto.riluma.json"
    legacy = {
        "format": "riluma-project", "schema_version": 1,
        "project_name": "Legacy", "paths": {"clips": []}, "options": {},
    }
    source.write_text(json.dumps(legacy), encoding="utf-8")

    repository = JsonProjectRepository()
    identity_before_migration = repository.load(source)["project_id"]
    result = repository.migrate_file(source)

    backup = tmp_path / "Proyecto.riluma.json.v1.bak"
    migrated = json.loads(source.read_text(encoding="utf-8"))
    assert result.changed
    assert result.previous_version == 1 and result.current_version == 2
    assert result.backup_path == backup
    assert json.loads(backup.read_text(encoding="utf-8")) == legacy
    assert migrated["schema_version"] == 2
    assert migrated["project_id"] == identity_before_migration
    assert repository.migrate_file(source).changed is False


def test_repository_increments_revision_and_preserves_project_identity(tmp_path: Path) -> None:
    repository = JsonProjectRepository()
    destination = tmp_path / "project.riluma.json"
    first = make_payload(1)
    repository.save(destination, first)
    initial = repository.load(destination)

    repository.save(destination, make_payload(2))
    updated = repository.load(destination)

    assert updated["project_id"] == initial["project_id"]
    assert updated["created_at"] == initial["created_at"]
    assert updated["document_revision"] == initial["document_revision"] + 1
    assert updated["updated_at"] >= initial["updated_at"]
    assert updated["project_name"] == "Proyecto 2"


def test_repository_serializes_concurrent_revision_updates(tmp_path: Path) -> None:
    repository = JsonProjectRepository()
    destination = tmp_path / "concurrent.riluma.json"
    payloads = [make_payload(index) for index in range(40)]
    with ThreadPoolExecutor(max_workers=12) as executor:
        futures = [executor.submit(repository.save, destination, payload) for payload in payloads]
        for future in futures:
            future.result(timeout=5)
    loaded = repository.load(destination)
    assert loaded["document_revision"] == 40
    assert loaded["project_id"]


def test_repository_refuses_to_overwrite_corrupted_existing_project(tmp_path: Path) -> None:
    destination = tmp_path / "damaged.riluma.json"
    destination.write_text("{not-json", encoding="utf-8")
    with pytest.raises(ProjectStorageError, match="No se sobrescribirá"):
        JsonProjectRepository().save(destination, make_payload(3))
    assert destination.read_text(encoding="utf-8") == "{not-json"


def test_repository_path_lock_registry_does_not_grow_with_every_project(tmp_path: Path) -> None:
    import gc
    from riluma_backend.infrastructure import json_project_repository as repository_module

    repository = JsonProjectRepository()
    for index in range(80):
        repository.save(tmp_path / f"project-{index}.json", make_payload(index))
    gc.collect()
    assert len(repository_module._PATH_LOCKS) < 5


def test_repository_rejects_invalid_project_metadata(tmp_path: Path) -> None:
    repository = JsonProjectRepository()
    destination = tmp_path / "invalid-metadata.json"
    payload = make_payload(7)
    payload.update({
        "schema_version": 2, "project_id": "not-a-uuid", "document_revision": 0,
        "created_at": "yesterday", "updated_at": "yesterday",
    })
    with pytest.raises(ProjectStorageError, match="identificador UUID"):
        repository.save(destination, payload)
    assert not destination.exists()
