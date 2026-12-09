from __future__ import annotations

from pathlib import Path

import pytest

import project_workspace as workspace


def test_sanitize_project_name_preserves_unicode_and_replaces_invalid_characters():
    assert workspace.sanitize_project_name("  Mi: Proyecto/2026  ") == "Mi- Proyecto-2026"
    assert workspace.sanitize_project_name("Proyecto\ncon\tespacios") == "Proyecto con espacios"
    assert workspace.sanitize_project_name("CON") == "Proyecto-CON"
    with pytest.raises(workspace.ProjectWorkspaceError):
        workspace.sanitize_project_name(" . / ")


def test_projects_root_uses_home_riluma_directory(tmp_path: Path):
    assert workspace.projects_root(tmp_path) == tmp_path / "Riluma"


def test_create_project_workspace_builds_structure_and_rejects_casefold_collision(tmp_path: Path):
    project = workspace.create_project_workspace(tmp_path, "Demo")
    assert project.is_dir()
    assert (project / "Recursos" / "Videos").is_dir()
    assert (project / "Exportaciones").is_dir()
    with pytest.raises(FileExistsError):
        workspace.create_project_workspace(tmp_path, "demo")


def test_create_unique_workspace_generates_import_suffix(tmp_path: Path):
    first, first_name = workspace.create_unique_project_workspace(tmp_path, "Importación")
    second, second_name = workspace.create_unique_project_workspace(tmp_path, "Importación")
    assert first_name == "Importación"
    assert second_name == "Importación (importado 2)"
    assert first != second
    with pytest.raises(workspace.ProjectWorkspaceError):
        workspace.create_unique_project_workspace(tmp_path, "Importación", max_attempts=1)


def test_ensure_project_structure_is_idempotent_and_preserves_existing_files(tmp_path: Path):
    project = tmp_path / "existing"
    project.mkdir()
    existing = project / "keep.txt"
    existing.write_text("keep", encoding="utf-8")
    assert workspace.ensure_project_structure(project) == project.resolve()
    assert workspace.ensure_project_structure(project) == project.resolve()
    assert existing.read_text(encoding="utf-8") == "keep"


def test_inside_check_and_copy_comparison(tmp_path: Path):
    directory = tmp_path / "root"
    directory.mkdir()
    inside = directory / "inside.txt"
    inside.write_text("same", encoding="utf-8")
    outside = tmp_path / "outside.txt"
    outside.write_text("same", encoding="utf-8")
    assert workspace._is_inside(inside, directory)
    assert not workspace._is_inside(outside, directory)
    assert workspace._same_copied_file(inside, inside)
    copied = directory / "copy.txt"
    copied.write_text("same", encoding="utf-8")
    import os
    os.utime(copied, ns=(inside.stat().st_atime_ns, inside.stat().st_mtime_ns))
    assert workspace._same_copied_file(inside, copied)
    assert not workspace._same_copied_file(inside, tmp_path / "missing")


def test_copy_project_asset_copies_and_deduplicates_without_moving_source(tmp_path: Path):
    project = tmp_path / "project"
    source = tmp_path / "source.wav"
    source.write_bytes(b"audio-data")
    copied = workspace.copy_project_asset(project, source, "narration")
    assert copied.is_file()
    assert copied.read_bytes() == source.read_bytes()
    assert source.is_file()
    assert workspace.copy_project_asset(project, source, "narration") == copied
    assert not list(copied.parent.glob("*.tmp"))


def test_copy_project_asset_returns_source_when_already_managed(tmp_path: Path):
    project = workspace.ensure_project_structure(tmp_path / "project")
    source = project / "Recursos" / "Videos" / "clip.mp4"
    source.write_bytes(b"clip")
    assert workspace.copy_project_asset(project, source, "clips") == source.resolve()


def test_copy_project_asset_uses_suffix_for_different_same_name_and_validates(tmp_path: Path):
    source_one = tmp_path / "one" / "clip.mp4"
    source_two = tmp_path / "two" / "clip.mp4"
    source_one.parent.mkdir()
    source_two.parent.mkdir()
    source_one.write_bytes(b"one")
    source_two.write_bytes(b"two")
    project = tmp_path / "project"
    first = workspace.copy_project_asset(project, source_one, "clips")
    second = workspace.copy_project_asset(project, source_two, "clips")
    assert first.name == "clip.mp4"
    assert second.name == "clip (2).mp4"
    with pytest.raises(workspace.ProjectWorkspaceError, match="Categoría"):
        workspace.copy_project_asset(project, source_one, "unknown")
    with pytest.raises(FileNotFoundError):
        workspace.copy_project_asset(project, tmp_path / "absent", "clips")


def test_project_output_path_sanitizes_name_and_creates_export_folder(tmp_path: Path):
    output = workspace.project_output_path(tmp_path / "project", "My: Reel")
    assert output.name == "My- Reel.mp4"
    assert output.parent.is_dir()


def test_next_available_asset_path_avoids_files_and_symlinks(tmp_path: Path):
    first = workspace.next_available_asset_path(tmp_path / "assets", "Voice.wav")
    assert first.name == "Voice.wav"
    first.touch()
    second = workspace.next_available_asset_path(first.parent, "Voice.wav")
    assert second.name == "Voice (2).wav"
    second.touch()
    third = workspace.next_available_asset_path(first.parent, "Voice.wav")
    assert third.name == "Voice (3).wav"
    with pytest.raises(workspace.ProjectWorkspaceError):
        workspace.next_available_asset_path(tmp_path, "../")
