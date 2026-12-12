from __future__ import annotations

import json
from pathlib import Path

import pytest

from project_service import LoadedProject, ProjectService
from subtitle_rendering import SUBTITLE_STYLE_PRESETS


def test_load_document_normalizes_paths_and_ignores_legacy_appearance(tmp_path: Path) -> None:
    project_dir = tmp_path / "project"
    project_dir.mkdir()
    source = project_dir / "Proyecto.riluma.json"
    payload = {
        "format": "riluma-project",
        "schema_version": 1,
        "paths_relative_to_project_when_possible": True,
        "project_name": "Proyecto de prueba",
        "paths": {"audio": "audio.wav", "clips": ["clip.mp4", "./clip.mp4", ""]},
        "options": {"whisper_model": "large-v3-turbo", "unknown": "discard"},
        "clip_trims": {
            "clip.mp4": {"start": 1.0, "end": 4.0},
            "bad.mp4": "invalid",
        },
        "generation": {"seed": 12},
        "appearance": {"theme": "Oscuro"},
    }
    source.write_text(json.dumps(payload), encoding="utf-8")

    loaded = ProjectService(tmp_path / "projects").load_document(
        source, valid_option_keys={"whisper_model"},
    )

    assert isinstance(loaded, LoadedProject)
    assert loaded.clips == [str((project_dir / "clip.mp4").resolve())]
    assert loaded.resolve_path("audio.wav") == str((project_dir / "audio.wav").resolve())
    assert loaded.options == {"whisper_model": "large-v3-turbo"}
    assert loaded.clip_trims == {
        str((project_dir / "clip.mp4").resolve()): {"start": 1.0, "end": 4.0}
    }
    assert loaded.generation == {"seed": 12}
    assert not hasattr(loaded, "theme")


def test_load_document_rejects_invalid_clip_list(tmp_path: Path) -> None:
    source = tmp_path / "invalid.riluma.json"
    source.write_text(json.dumps({
        "format": "riluma-project",
        "schema_version": 1,
        "paths": {"clips": ["ok.mp4", 7]},
        "options": {},
    }), encoding="utf-8")

    with pytest.raises(ValueError, match="lista de videos"):
        ProjectService(tmp_path / "projects").load_document(source, set())


def test_build_payload_does_not_persist_interface_appearance(tmp_path: Path) -> None:
    project_dir = tmp_path / "project"
    project_dir.mkdir()
    clip = project_dir / "clip.mp4"
    payload = ProjectService.build_payload(
        {
            "project_name": "Proyecto",
            "theme": "Oscuro",
            "paths": {"clips": [str(clip)]},
            "options": {"shot_duration": 4.0},
        },
        base_dir=project_dir,
    )

    assert "appearance" not in payload
    assert payload["paths"]["clips"] == ["clip.mp4"]
    assert payload["options"] == {"shot_duration": 4.0}


def test_write_json_atomic_leaves_valid_json_and_no_temporary_files(tmp_path: Path) -> None:
    target = tmp_path / "state.json"
    written = ProjectService.write_json_atomic(target, {"status": "ok", "count": 2})

    assert written == target
    assert json.loads(target.read_text(encoding="utf-8")) == {"status": "ok", "count": 2}
    assert list(tmp_path.glob("*.tmp")) == []
    assert list(tmp_path.glob(".*.tmp")) == []


def test_project_service_persists_through_injected_repository(tmp_path: Path) -> None:
    from riluma_backend.infrastructure.json_project_repository import JsonProjectRepository

    class RecordingRepository:
        def __init__(self):
            self.inner = JsonProjectRepository()
            self.saved = []
            self.loaded = []

        def save(self, destination, payload):
            self.saved.append((Path(destination), dict(payload)))
            return self.inner.save(destination, payload)

        def load(self, source):
            self.loaded.append(Path(source))
            return self.inner.load(source)

    repository = RecordingRepository()
    service = ProjectService(tmp_path / "projects", repository=repository)
    project_dir = tmp_path / "projects" / "Demo"
    project_dir.mkdir(parents=True)
    document_path = project_dir / "Proyecto.riluma.json"
    state = {
        "project_name": "Demo",
        "paths": {"clips": [str(project_dir / "clip.mp4")]},
        "options": {"shot_duration": 4.0},
    }

    service.save_document(document_path, state, base_dir=project_dir)
    loaded = service.load_document(document_path, {"shot_duration"})

    assert repository.saved and repository.loaded == [document_path]
    assert loaded.project_name == "Demo"
    assert loaded.clips == [str((project_dir / "clip.mp4").resolve())]


def test_project_service_loads_legacy_document_without_project_name(tmp_path: Path) -> None:
    source = tmp_path / "Legacy.riluma.json"
    source.write_text(json.dumps({
        "format": "riluma-project",
        "schema_version": 1,
        "paths": {"clips": []},
        "options": {},
    }), encoding="utf-8")

    loaded = ProjectService(tmp_path / "projects").load_document(source, set())

    assert loaded.project_name == "Legacy.riluma"


def test_project_service_delegates_workspace_operations_to_adapter(tmp_path: Path) -> None:
    from riluma_backend.infrastructure.adapters import LocalProjectWorkspaceAdapter

    class RecordingWorkspace(LocalProjectWorkspaceAdapter):
        def __init__(self):
            self.calls = []

        def ensure_structure(self, project_dir):
            self.calls.append(("ensure", Path(project_dir)))
            return Path(project_dir)

        def create(self, root_dir, name):
            self.calls.append(("create", Path(root_dir), name))
            project_dir = Path(root_dir) / name
            return project_dir, name, project_dir / "Exportaciones" / "render.mp4"

        def create_unique(self, root_dir, name):
            self.calls.append(("unique", Path(root_dir), name))
            return Path(root_dir) / name, name

        def output_path(self, project_dir, name):
            self.calls.append(("output", Path(project_dir), name))
            return Path(project_dir) / f"{name}.mp4"

        def import_asset(self, project_dir, source, category):
            self.calls.append(("import", Path(project_dir), Path(source), category))
            return Path(project_dir) / category / Path(source).name

    workspace = RecordingWorkspace()
    service = ProjectService(tmp_path / "projects", workspace=workspace)

    service.ensure_structure(tmp_path / "workspace")
    service.create("Demo")
    service.create_unique("Import")
    service.output_path(tmp_path / "workspace", "Demo")
    service.import_asset(tmp_path / "workspace", tmp_path / "clip.mp4", "clips")

    assert [call[0] for call in workspace.calls] == ["ensure", "create", "unique", "output", "import"]


def test_default_workspace_adapter_creates_real_project_workspace(tmp_path: Path) -> None:
    service = ProjectService(tmp_path / "projects")

    directory, safe_name, output_path = service.create("Prueba Backend")

    assert directory.is_dir()
    assert safe_name == "Prueba Backend"
    assert (directory / "Recursos" / "Videos").is_dir()
    assert output_path.parent.name == "Exportaciones"


def test_loaded_project_exposes_persisted_identity_and_revision(tmp_path: Path) -> None:
    service = ProjectService(tmp_path / "projects")
    project_dir = tmp_path / "project"
    project_dir.mkdir()
    source = project_dir / "Proyecto.riluma.json"
    service.save_document(
        source,
        {"project_name": "Con identidad", "paths": {"clips": []}, "options": {}},
        base_dir=project_dir,
    )

    loaded = service.load_document(source, set())

    assert loaded.project_id
    assert loaded.document_revision == 1
    assert loaded.data["schema_version"] == 2


def test_build_payload_serializes_external_absolute_paths_and_autosave_metadata(tmp_path: Path):
    project = tmp_path / "project"
    project.mkdir()
    external = tmp_path / "outside" / "clip.mp4"
    payload = ProjectService.build_payload({
        "project_name": "Demo", "project_dir": str(project),
        "paths": {"audio": str(external), "clips": [str(project / "clip.mp4"), ""]},
        "clip_trims": {str(project / "clip.mp4"): {"start": 1, "end": 2}},
        "generation": {"seed": 42}, "options": {"subtitles": True},
        "project_id": "id", "document_revision": 3,
    }, base_dir=project, relative_paths=True, autosave=True)
    assert payload["paths"]["audio"] == str(external.resolve())
    assert payload["paths"]["clips"] == ["clip.mp4", ""]
    assert payload["clip_trims"] == {"clip.mp4": {"start": 1, "end": 2}}
    assert payload["autosave"] is True
    assert payload["project_dir"] == str(project)
    assert payload["project_id"] == "id"
    assert payload["document_revision"] == 3


def test_load_document_resolves_autosave_identity_and_filters_options(tmp_path: Path):
    source = tmp_path / "autosave.json"
    source.write_text(json.dumps({
        "format": "riluma-project", "schema_version": 1,
        "autosave": True, "project_name": "Saved", "project_dir": str(tmp_path / "Demo"),
        "paths": {"clips": []}, "options": {"unknown": 1, "subtitles": True},
    }), encoding="utf-8")
    loaded = ProjectService(tmp_path / "projects").load_document(
        source, {"subtitles"}, current_project_dir=tmp_path / "Current", current_project_name="Current Name",
    )
    assert loaded.is_autosave is True
    assert loaded.incoming_project_dir == str(tmp_path / "Demo")
    assert loaded.project_name == "Saved"
    assert loaded.options == {"subtitles": True}


def test_normalize_options_clamps_and_rejects_invalid_values():
    bool_parser = lambda value: str(value).lower() in {"true", "1", "yes"}
    normalized = ProjectService.normalize_options({
        "music_volume": 5, "watermark_opacity": -1, "watermark_size": 99,
        "subtitle_font_scale": 0.1, "subtitles": "yes", "subtitle_mode": "wrong",
        "subtitle_position": "wrong", "subtitle_style": "wrong", "manual_subtitle_text": 12,
        "whisper_model": "wrong", "whisper_language": "xx", "whisper_accuracy": "bad",
        "whisper_prompt": "x" * 700, "export_profile": "bad", "encoding_quality": "bad",
        "shot_duration": 4.26, "montage_order": "bad", "watermark_mode": "bad",
        "watermark_position": "bad", "framing": "bad", "watermark_text": 5,
        "unknown": object(),
    }, ("Auto",), ("Arriba",), ("Karaoke",), ("Vertical",), ("Equilibrada",), ("Automático",), bool_parser)
    assert normalized["music_volume"] == 0.35
    assert normalized["watermark_opacity"] == 0.15
    assert normalized["watermark_size"] == 40.0
    assert normalized["subtitle_font_scale"] == 0.55
    assert normalized["subtitles"] is True
    assert normalized["subtitle_mode"] == "Auto"
    assert normalized["subtitle_position"] == "Abajo"
    assert normalized["subtitle_style"] == "Karaoke"
    assert normalized["manual_subtitle_text"] == ""
    assert normalized["whisper_model"] == "medium"
    assert normalized["whisper_language"] == "es"
    assert normalized["whisper_accuracy"] == "balanced"
    assert len(normalized["whisper_prompt"]) == 650
    assert normalized["export_profile"] == "Vertical"
    assert normalized["encoding_quality"] == "Equilibrada"
    assert normalized["shot_duration"] == 4.5
    assert normalized["montage_order"] == "Automático"
    assert normalized["watermark_mode"] == "Texto"
    assert normalized["watermark_position"] == "Abajo derecha"
    assert normalized["framing"] == "Rellenar y recortar"
    assert "watermark_text" not in normalized
    assert "unknown" in normalized


def test_resolve_workspace_reuses_managed_workspace_or_creates_new(tmp_path: Path):
    service = ProjectService(tmp_path / "projects")
    project_dir, name, _ = service.create("Managed")
    managed_doc = service.load_document(
        service.save_document(project_dir / "Proyecto.riluma.json", {
            "project_name": "Managed", "project_dir": str(project_dir),
            "paths": {"clips": []}, "options": {},
        }, base_dir=project_dir), set(),
    )
    resolved, resolved_name = service.resolve_workspace(managed_doc)
    assert resolved == project_dir
    assert resolved_name == "Managed"

    external_dir = tmp_path / "external"
    external_dir.mkdir()
    source = external_dir / "Portable.riluma.json"
    service.save_document(source, {"project_name": "Portable", "paths": {"clips": []}, "options": {}})
    loaded = service.load_document(source, set())
    copied_dir, copied_name = service.resolve_workspace(loaded)
    assert copied_dir.parent == service.root_dir
    assert copied_name == "Portable"


def test_adopt_assets_copies_existing_resources_and_remaps_trims(tmp_path: Path):
    source = tmp_path / "clip.mp4"
    source.write_bytes(b"clip")
    paths = {"audio": str(source), "music": str(tmp_path / "missing.wav")}
    trims = {str(source.resolve()): {"start": 1.0, "end": 3.0}}
    copied = []
    def copy_asset(value, category):
        destination = str(tmp_path / f"{category}-{Path(value).name}")
        copied.append((value, category, destination))
        return destination
    new_paths, clips, new_trims = ProjectService.adopt_assets(
        paths, [str(source), str(tmp_path / "missing.mp4")], trims, copy_asset,
    )
    assert new_paths["audio"].endswith("narration-clip.mp4")
    assert new_paths["music"] == paths["music"]
    assert clips[0].endswith("clips-clip.mp4")
    assert clips[1].endswith("missing.mp4")
    assert new_trims[clips[0]] == {"start": 1.0, "end": 3.0}
    assert len(copied) == 2


def test_migrate_legacy_session_copies_assets_and_returns_workspace(tmp_path: Path):
    service = ProjectService(tmp_path / "projects")
    audio = tmp_path / "voice.wav"
    clip = tmp_path / "clip.mp4"
    audio.write_bytes(b"voice")
    clip.write_bytes(b"clip")
    result = service.migrate_legacy_session(
        {"audio": str(audio), "music": "", "closing": ""}, [str(clip)],
        {str(clip.resolve()): {"start": 0.5, "end": 2.5}},
    )
    assert result is not None
    assert result.project_dir.is_dir()
    assert Path(result.media_paths["audio"]).is_file()
    assert Path(result.clips[0]).is_file()
    assert result.clip_trims[result.clips[0]] == {"start": 0.5, "end": 2.5}
    assert result.output_path.parent.name == "Exportaciones"
    assert service.migrate_legacy_session({}, [], {}) is None


@pytest.mark.parametrize("style", tuple(SUBTITLE_STYLE_PRESETS))
def test_project_settings_preserve_every_registered_subtitle_style(style: str) -> None:
    bool_parser = lambda value: str(value).lower() in {"true", "1", "yes"}
    normalized = ProjectService.normalize_options(
        {"subtitle_style": style},
        ("Automáticos (Whisper)", "Archivo SRT", "Texto manual"),
        ("Abajo", "Centro", "Arriba"),
        tuple(SUBTITLE_STYLE_PRESETS),
        ("Vertical",),
        ("Equilibrada",),
        ("AutoDirector (edición inteligente)",),
        bool_parser,
    )
    assert normalized["subtitle_style"] == style



def test_project_service_persists_timeline_with_relative_media_paths(tmp_path: Path) -> None:
    from riluma_backend.domain.timeline_models import (
        TimelineAsset, TimelineClip, TimelineDocument, TimelineTrack,
    )

    project_dir = tmp_path / "Demo"
    project_dir.mkdir()
    media_path = project_dir / "Recursos" / "Videos" / "clip.mp4"
    asset = TimelineAsset(
        "asset-1", str(media_path), "video", 12.0, 1920, 1080, 30.0,
    )
    clip = TimelineClip("clip-1", "asset-1", "video-1", 3.0, 1.0, 6.0)
    timeline = TimelineDocument(
        "Demo",
        assets=(asset,),
        tracks=(
            TimelineTrack("video-1", "Vídeo 1", "video", 0, (clip,)),
            TimelineTrack("audio-1", "Audio 1", "audio", 1),
        ),
    )
    document_path = project_dir / "Proyecto.riluma.json"
    service = ProjectService(tmp_path / "projects")

    service.save_document(
        document_path,
        {
            "project_name": "Demo",
            "paths": {"clips": [str(media_path)]},
            "options": {},
            "timeline": timeline,
        },
        base_dir=project_dir,
    )

    saved = json.loads(document_path.read_text(encoding="utf-8"))
    loaded = service.load_document(document_path, set())

    assert saved["timeline"]["assets"][0]["path"] == "Recursos/Videos/clip.mp4"
    assert loaded.timeline["assets"][0]["path"] == str(media_path.resolve())
    assert loaded.timeline["tracks"][0]["clips"][0]["timeline_start"] == 3.0


def test_legacy_project_loads_with_an_empty_editable_timeline(tmp_path: Path) -> None:
    source = tmp_path / "Legacy.riluma.json"
    source.write_text(json.dumps({
        "format": "riluma-project",
        "schema_version": 1,
        "project_name": "Legacy",
        "paths": {"clips": []},
        "options": {},
    }), encoding="utf-8")

    loaded = ProjectService(tmp_path / "projects").load_document(source, set())

    assert loaded.timeline["format"] == "riluma-timeline"
    assert loaded.timeline["name"] == "Legacy"
    assert [track["kind"] for track in loaded.timeline["tracks"]] == ["video", "audio"]


def test_project_service_preserves_editor_state_in_recovery_checkpoint(tmp_path: Path):
    from riluma_backend.domain.timeline_models import TimelineDocument, TimelineMarker

    marker = TimelineMarker("marker-1", 0.0, "Inicio")
    timeline = TimelineDocument.empty("Proyecto recuperable")
    timeline = TimelineDocument(
        timeline.name,
        width=timeline.width,
        height=timeline.height,
        frame_rate=timeline.frame_rate,
        tracks=timeline.tracks,
        markers=(marker,),
    )
    autosave_path = tmp_path / "session_autosave.json"
    service = ProjectService(tmp_path / "projects")
    state = {
        "project_name": timeline.name,
        "project_dir": str(tmp_path),
        "paths": {"clips": []},
        "options": {},
        "timeline": timeline,
        "editor_state": {
            "playhead_seconds": 0.0,
            "selected_marker_id": "marker-1",
            "zoom": 45,
        },
    }
    service.save_document(
        autosave_path,
        state,
        base_dir=tmp_path,
        relative_paths=False,
        autosave=True,
    )

    saved = json.loads(autosave_path.read_text(encoding="utf-8"))
    loaded = service.load_document(autosave_path, set())

    assert saved["editor_state"]["selected_marker_id"] == "marker-1"
    assert loaded.data["editor_state"]["zoom"] == 45
    assert loaded.timeline["markers"][0]["label"] == "Inicio"



def test_project_service_persists_inline_title_without_a_source_file(tmp_path: Path):
    from riluma_backend.domain.timeline_models import (
        TimelineAsset, TimelineClip, TimelineDocument, TimelineTrack,
    )

    title = TimelineAsset(
        "title-asset", "", "text", 4.0,
        text_content="Título guardado",
        font_family="DejaVu Sans",
        font_size=82,
        font_color="#FFCC00",
        outline_color="#111111",
        outline_width=4.0,
        background_color="#000000",
        alignment="right",
    )
    clip = TimelineClip(
        "title-clip", "title-asset", "overlay-1",
        1.25, 0.0, 4.0, position_x=18.0, position_y=-110.0,
    )
    overlay = TimelineTrack("overlay-1", "Títulos", "overlay", 0, (clip,))
    video_asset = TimelineAsset("image", str(tmp_path / "background.png"), "image", 6.0)
    (tmp_path / "background.png").write_bytes(b"image")
    background = TimelineClip("background-clip", "image", "video-1", 0, 0, 6)
    video = TimelineTrack("video-1", "Vídeo", "video", 1, (background,))
    timeline = TimelineDocument(
        "Proyecto con título",
        width=1280, height=720,
        assets=(title, video_asset), tracks=(overlay, video),
    )
    service = ProjectService(tmp_path / "projects")
    destination = tmp_path / "Proyecto.riluma.json"

    service.save_document(
        destination,
        {
            "project_name": timeline.name,
            "paths": {"clips": [str(tmp_path / "background.png")]},
            "options": {},
            "generation": {},
            "clip_trims": {},
            "timeline": timeline,
        },
    )
    loaded = service.load_document(destination, set())
    restored = TimelineDocument.from_payload(loaded.timeline)

    restored_title = next(asset for asset in restored.assets if asset.asset_id == "title-asset")
    assert restored_title.path == ""
    assert restored_title.text_content == "Título guardado"
    assert restored_title.font_size == 82
    assert restored_title.alignment == "right"
    assert restored.tracks[0].clips[0].position_y == -110.0



def test_project_service_persists_crossfade_transition_and_overlapped_clip_positions(tmp_path: Path):
    from riluma_backend.domain.timeline_models import (
        TimelineAsset, TimelineClip, TimelineDocument, TimelineTrack, TimelineTransition,
    )

    media = tmp_path / "footage.mp4"
    media.write_bytes(b"media")
    asset = TimelineAsset("footage", str(media), "video", 12.0)
    outgoing = TimelineClip("clip-a", "footage", "video-1", 0.0, 0.0, 4.0)
    incoming = TimelineClip("clip-b", "footage", "video-1", 3.5, 4.0, 8.0)
    track = TimelineTrack("video-1", "Vídeo 1", "video", 0, (outgoing, incoming))
    transition = TimelineTransition("fade-1", "clip-a", "clip-b", duration_seconds=0.5)
    timeline = TimelineDocument(
        "Proyecto con transición", assets=(asset,), tracks=(track,),
        transitions=(transition,),
    )
    service = ProjectService(tmp_path / "projects")
    destination = tmp_path / "Transicion.riluma.json"
    service.save_document(
        destination,
        {
            "project_name": timeline.name,
            "paths": {"clips": [str(media)]},
            "options": {},
            "generation": {},
            "clip_trims": {},
            "timeline": timeline,
        },
    )

    loaded = service.load_document(destination, set())
    restored = TimelineDocument.from_payload(loaded.timeline)

    assert restored.transitions == (transition,)
    assert restored.tracks[0].clips[1].timeline_start == pytest.approx(3.5)
