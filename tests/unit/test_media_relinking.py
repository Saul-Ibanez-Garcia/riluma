from __future__ import annotations

from pathlib import Path

import pytest

from media_relinking import MediaRelinkError, MediaRelinkingService


class RecordingProjects:
    def __init__(self, root: Path):
        self.root = root
        self.calls = []

    def import_asset(self, project_dir, source, category):
        self.calls.append((Path(project_dir), Path(source), category))
        destination = self.root / category / Path(source).name
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(Path(source).read_bytes())
        return destination


def test_relink_updates_multiple_references_and_copies_asset_categories(tmp_path: Path) -> None:
    source = tmp_path / "new.mp4"
    source.write_bytes(b"video")
    old = str((tmp_path / "missing" / "old.mp4").resolve())
    project = tmp_path / "project"
    projects = RecordingProjects(tmp_path / "copied")
    service = MediaRelinkingService(projects)
    result = service.relink(
        old, str(source), project,
        {"audio": "", "closing": "", "music": "", "watermark": "", "subtitle_srt": ""},
        [old, str(tmp_path / "other.mp4")], {old: {"start": 1.0, "end": 3.0}}, old,
    )
    assert result.replaced is True
    assert result.clips[0] == result.new_path
    assert result.preview_relinked is True
    assert result.clip_trims[result.new_path] == {"start": 1.0, "end": 3.0}
    assert len(projects.calls) == 1
    assert projects.calls[0][2] == "clips"


def test_relink_without_project_updates_path_references_without_copying(tmp_path: Path) -> None:
    source = tmp_path / "new.wav"
    source.write_bytes(b"audio")
    old = str((tmp_path / "missing.wav").resolve())
    service = MediaRelinkingService(RecordingProjects(tmp_path / "copied"))
    result = service.relink(
        old, str(source), None, {"audio": old}, [], {}, "",
    )
    assert result.paths["audio"] == str(source.resolve())
    assert result.replaced is True
    assert result.copied_assets == ()


@pytest.mark.parametrize("old_suffix,new_suffix", [
    (".mp4", ".wav"), (".wav", ".png"), (".png", ".mp4"), (".srt", ".txt"),
])
def test_relink_rejects_incompatible_file_types(tmp_path: Path, old_suffix: str, new_suffix: str) -> None:
    source = tmp_path / f"replacement{new_suffix}"
    source.write_bytes(b"asset")
    service = MediaRelinkingService(RecordingProjects(tmp_path / "copied"))
    with pytest.raises(MediaRelinkError, match="reemplazo"):
        service.relink(str(tmp_path / f"old{old_suffix}"), str(source), None, {}, [], {}, "")


def test_relink_rejects_missing_source_and_reports_import_failure(tmp_path: Path) -> None:
    service = MediaRelinkingService(RecordingProjects(tmp_path / "copied"))
    with pytest.raises(MediaRelinkError, match="archivo existente"):
        service.relink("old.mp4", str(tmp_path / "missing.mp4"), None, {}, [], {}, "")

    source = tmp_path / "replacement.mp4"
    source.write_bytes(b"video")

    class FailingProjects:
        def import_asset(self, *_args):
            raise OSError("disk full")

    failing = MediaRelinkingService(FailingProjects())
    old = str((tmp_path / "old.mp4").resolve())
    with pytest.raises(MediaRelinkError, match="archivo original permanece intacto"):
        failing.relink(old, str(source), tmp_path, {}, [old], {}, "")
