from __future__ import annotations

from pathlib import Path

import pytest

import semantic_montage as semantic



def test_portrait_focus_crops_offer_center_and_side_regions_for_landscape_frames() -> None:
    from PIL import Image

    image = Image.new("RGB", (224, 126), "white")
    crops = semantic._portrait_focus_crops(image)

    assert len(crops) == 3
    assert [(round(x, 2), round(y, 2)) for _crop, x, y in crops] == [
        (0.5, 0.5), (0.0, 0.5), (1.0, 0.5),
    ]
    assert all(crop.width / crop.height == pytest.approx(9 / 16, abs=0.01) for crop, _, _ in crops)


def test_portrait_focus_crops_use_vertical_positions_for_tall_frames() -> None:
    from PIL import Image

    image = Image.new("RGB", (100, 240), "white")
    crops = semantic._portrait_focus_crops(image)

    assert len(crops) == 3
    assert [(round(x, 2), round(y, 2)) for _crop, x, y in crops] == [
        (0.5, 0.5), (0.5, 0.0), (0.5, 1.0),
    ]
    assert all(crop.width / crop.height == pytest.approx(9 / 16, abs=0.01) for crop, _, _ in crops)




def test_extract_image_features_returns_global_and_portrait_region_embeddings(monkeypatch) -> None:
    torch = pytest.importorskip("torch")
    from PIL import Image

    class Processor:
        def __call__(self, *, images, return_tensors):
            assert return_tensors == "pt"
            rows = []
            for image in images:
                red, green, blue = image.resize((1, 1)).getpixel((0, 0))
                rows.append([red / 255.0, green / 255.0, blue / 255.0])
            return {"pixel_values": torch.tensor(rows, dtype=torch.float32)}

    class Model:
        def get_image_features(self, pixel_values):
            return pixel_values

    frame = Image.new("RGB", (224, 126), "red")
    frame.paste(Image.new("RGB", (74, 126), "green"), (75, 0))
    frame.paste(Image.new("RGB", (75, 126), "blue"), (149, 0))
    monkeypatch.setattr(semantic, "_extract_frame", lambda *_args: frame.copy())

    global_features, quality, regional_features, regional_focuses = semantic._extract_image_features(
        torch, Model(), Processor(), "cpu", [(0, 0, Path("clip.mp4"), 1.0)],
        "ffmpeg", None,
    )

    key = (0, 0)
    assert key in global_features and 0.0 <= quality[key] <= 1.0
    assert len(regional_features[key]) == 3
    assert regional_focuses[key] == [(0.5, 0.5), (0.0, 0.5), (1.0, 0.5)]

def test_image_text_similarity_blends_global_and_best_regional_match() -> None:
    torch = pytest.importorskip("torch")
    records = [{"scene_candidates": [{"offset": 1.0, "scores": []}]}]
    image_vectors = [torch.tensor([1.0, 0.0])]
    text_matrix = torch.tensor([
        [1.0, 0.2],
        [0.0, 1.0],
    ])
    regional = {(0, 0): [torch.tensor([0.0, 1.0]), torch.tensor([1.0, 0.0])]}
    focuses = {(0, 0): [(0.0, 0.5), (1.0, 0.5)]}

    semantic._apply_image_text_similarities(
        torch, records, [(0, 0)], image_vectors, text_matrix,
        regional_features=regional, regional_focuses=focuses,
    )

    candidate = records[0]["scene_candidates"][0]
    assert candidate["scores"] == pytest.approx([1.0, 0.504])
    assert candidate["focuses"] == [[1.0, 0.5], [0.0, 0.5]]

def test_semantic_cache_validates_region_focuses_against_segment_scores() -> None:
    valid = [{
        "offset": 1.0, "scores": [0.21, 0.32],
        "focuses": [[0.5, 0.5], [1.0, 0.5]],
    }]
    assert semantic._validate_cached_candidates(valid) == valid
    assert semantic._validate_cached_candidates([{
        "offset": 1.0, "scores": [0.21, 0.32], "focuses": [[0.5, 0.5]],
    }]) is None
    assert semantic._validate_cached_candidates([{
        "offset": 1.0, "scores": [0.21], "focuses": [[1.2, 0.5]],
    }]) is None

def test_transcript_segments_assigns_words_by_midpoint_and_keeps_context() -> None:
    words = [
        {"word": "Hola", "start": 0.0, "end": 0.4},
        {"word": "mundo", "start": 1.0, "end": 1.4},
        {"word": "final", "start": 4.2, "end": 4.8},
    ]

    segments = semantic.transcript_segments(words, target_duration=6.0, context="Ciencia")

    assert len(segments) == 2
    assert "Hola mundo" in segments[0]["text"]
    assert "Ciencia" in segments[0]["text"]
    assert "final" in segments[1]["text"]


def test_transcript_segments_rejects_empty_timed_transcript() -> None:
    with pytest.raises(RuntimeError, match="No hay transcripción temporizada"):
        semantic.transcript_segments([], target_duration=4.0)


def test_transcript_segments_clips_words_to_actual_media_duration() -> None:
    words = [
        {"word": "fuera_inicio", "start": -2.0, "end": -1.0},
        {"word": "inicio", "start": -0.5, "end": 1.0},
        {"word": "final", "start": 3.5, "end": 8.0},
        {"word": "fuera_final", "start": 5.0, "end": 6.0},
    ]

    segments = semantic.transcript_segments(words, target_duration=4.0)

    assert len(segments) == 1
    assert "inicio" in segments[0]["text"]
    assert "final" in segments[0]["text"]
    assert "fuera_inicio" not in segments[0]["text"]
    assert "fuera_final" not in segments[0]["text"]


def test_transcript_segments_sorts_words_and_ignores_non_finite_timestamps() -> None:
    words = [
        {"word": "mundo", "start": 0.8, "end": 1.0},
        {"word": "invalida_nan", "start": float("nan"), "end": 1.1},
        {"word": "invalida_infinito", "start": 0.4, "end": float("inf")},
        {"word": "Hola", "start": 0.0, "end": 0.2},
    ]

    segments = semantic.transcript_segments(words, target_duration=2.0)

    assert "Hola mundo" in segments[0]["text"]
    assert "invalida_nan" not in segments[0]["text"]
    assert "invalida_infinito" not in segments[0]["text"]


def test_transcript_segments_rejects_transcript_outside_media_duration() -> None:
    words = [
        {"word": "futura", "start": 8.0, "end": 9.0},
        {"word": "anterior", "start": -3.0, "end": -1.0},
    ]

    with pytest.raises(RuntimeError, match="dentro de la duración"):
        semantic.transcript_segments(words, target_duration=4.0)


@pytest.mark.parametrize("duration", [0.0, -1.0, float("nan"), float("inf")])
def test_transcript_segments_rejects_invalid_media_duration(duration: float) -> None:
    with pytest.raises(ValueError, match="finito y positivo"):
        semantic.transcript_segments(
            [{"word": "hola", "start": 0.0, "end": 0.2}],
            target_duration=duration,
        )


@pytest.mark.parametrize("segment_seconds", [0.0, -1.0, float("nan"), float("inf")])
def test_transcript_segments_rejects_invalid_segment_duration(segment_seconds: float) -> None:
    with pytest.raises(ValueError, match="segmentos"):
        semantic.transcript_segments(
            [{"word": "hola", "start": 0.0, "end": 0.2}],
            target_duration=4.0,
            segment_seconds=segment_seconds,
        )


def test_maximum_weight_assignment_finds_global_optimum_and_unique_columns() -> None:
    assignment = semantic._maximum_weight_assignment([
        [10.0, 9.0],
        [9.0, 0.0],
    ])

    assert assignment == [1, 0]
    assert len(set(assignment)) == 2


def test_maximum_weight_assignment_rejects_non_square_matrix() -> None:
    with pytest.raises(ValueError, match="cuadrada"):
        semantic._maximum_weight_assignment([[1.0, 2.0], [3.0]])


def test_parse_scene_offsets_converts_source_timestamps_to_trim_relative_time() -> None:
    result = semantic._parse_scene_offsets(
        "pts_time:10.00 pts_time:10.50 pts_time:10.55 pts_time:14.90",
        source_offset=10.0,
        duration=5.0,
    )

    assert result == [0.5]


def test_finalize_source_scores_uses_semantic_and_technical_quality() -> None:
    item = {"path": Path("clip.mp4"), "score": 0.75}
    records = [{
        "item": item,
        "length": 5.0,
        "scene_candidates": [
            {"offset": 1.0, "scores": [0.2, 0.9]},
            {"offset": 3.0, "scores": [0.8, 0.4]},
        ],
    }]
    logs: list[str] = []

    result = semantic._finalize_source_scores(records, [{"text": "a"}, {"text": "b"}], [item], logs.append)

    assert result[0]["semantic_scores"] == [0.8, 0.9]
    assert result[0]["semantic_coverage"] == pytest.approx(0.85)
    assert result[0]["semantic_relevance"] == pytest.approx(0.865)
    assert result[0]["selection_score"] == pytest.approx(0.57)
    assert any("CLIP comparó 1 fuentes" in message for message in logs)


def test_prepare_source_records_builds_cache_key_and_pending_entry(tmp_path: Path) -> None:
    source = tmp_path / "clip.mp4"
    source.write_bytes(b"video")

    records, pending = semantic._prepare_source_records(
        [{"path": source, "duration": 3.0}],
        tmp_path / "model", "model-signature", "text-hash", lambda _message: None, None,
    )

    assert len(records) == 1
    assert len(records[0]["key"]) == 8
    assert records[0]["scene_candidates"] == []
    assert len(pending) == 1


def test_order_sources_for_story_assigns_unique_sources_and_annotations(tmp_path: Path) -> None:
    first = {"path": tmp_path / "first.mp4", "duration": 6.0, "selection_score": 0.8,
             "semantic_scores": [0.9, 0.1],
             "scene_candidates": [{"offset": 2.0, "scores": [0.9, 0.1]}]}
    second = {"path": tmp_path / "second.mp4", "duration": 6.0, "selection_score": 0.7,
              "semantic_scores": [0.1, 0.95],
              "scene_candidates": [{"offset": 4.0, "scores": [0.1, 0.95]}]}
    logs: list[str] = []

    ordered = semantic.order_sources_for_story(
        [first, second], [{"text": "one"}, {"text": "two"}], logs.append,
    )

    assert len({str(item["path"]) for item in ordered}) == 2
    assert first["semantic_assigned_segment"] == 0
    assert second["semantic_assigned_segment"] == 1
    assert first["semantic_start_offset"] == 2.0
    assert second["semantic_start_offset"] == 4.0
    assert any("asignación global" in message for message in logs)


def test_candidate_offsets_prioritize_detected_scenes(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setattr(semantic, "_detect_scene_offsets", lambda *_args: [2.0, 6.0])

    offsets = semantic._candidate_offsets(tmp_path / "clip.mp4", 0.0, 10.0, "ffmpeg", max_candidates=4)

    assert len(offsets) <= 4
    assert any(2.0 < offset < 2.3 for offset in offsets)
    assert any(6.0 < offset < 6.3 for offset in offsets)


def test_score_sources_preserves_public_return_contract_and_mutates_source_items(
    tmp_path: Path, monkeypatch,
) -> None:
    import hashlib
    import shutil
    from collections import OrderedDict

    source = tmp_path / "clip.mp4"
    source.write_bytes(b"cached-video")
    model_dir = tmp_path / "clip-model"
    model_dir.mkdir()
    words = [{"word": "bosque", "start": 0.0, "end": 1.0}]
    segments = semantic.transcript_segments(words, 4.0, "naturaleza")
    text_hash = hashlib.sha256("\n".join(segment["text"] for segment in segments).encode("utf-8")).hexdigest()
    stat = source.stat()
    key = (
        str(source.resolve()), stat.st_size, stat.st_mtime_ns, str(model_dir.resolve()),
        "model-signature", text_hash, 0.0, 4.0,
    )
    monkeypatch.setattr(semantic, "_load_semantic_cache", lambda: None)
    monkeypatch.setattr(semantic, "_model_cache_signature", lambda _path: "model-signature")
    monkeypatch.setattr(shutil, "which", lambda _name: "/usr/bin/ffmpeg")
    monkeypatch.setattr(semantic, "_SEMANTIC_CACHE", OrderedDict({
        key: {"scene_candidates": [{"offset": 1.0, "scores": [0.75]}]},
    }))
    items = [{"path": source, "duration": 4.0, "score": 0.8}]

    result = semantic.score_sources(
        items, words, 4.0, "naturaleza", str(model_dir), lambda _message: None,
    )

    assert len(result) == len(segments) == 1
    assert result[0]["start"] == 0.0
    assert result[0]["end"] == 4.0
    assert result[0]["text"] == segments[0]["text"]
    assert result[0]["story_role"] == "unknown"
    assert result[0]["story_role_evidence"] == "insufficient_evidence"
    assert items[0]["semantic_scores"] == [0.75]
    assert items[0]["selection_score"] == pytest.approx(0.584)


def test_semantic_cache_candidate_validation_rejects_corrupt_and_nonfinite_values() -> None:
    import math

    assert semantic._validate_cached_candidates({}) is None
    assert semantic._validate_cached_candidates([{"offset": "not-a-number", "scores": []}]) is None
    assert semantic._validate_cached_candidates([{"offset": 1, "scores": [math.inf]}]) is None
    assert semantic._validate_cached_candidates([{"offset": 1, "scores": "bad"}]) is None
    assert semantic._validate_cached_candidates([{"offset": 1, "scores": []}] * 65) is None
    assert semantic._validate_cached_candidates([{"offset": -2, "scores": [0.2, 0.8]}]) == [
        {"offset": 0.0, "scores": [0.2, 0.8]},
    ]
    assert semantic._validate_cached_candidates([
        {"offset": 1, "scores": [0.5], "visual_quality": 0.84},
    ]) == [{"offset": 1.0, "scores": [0.5], "visual_quality": 0.84}]
    assert semantic._validate_cached_candidates([
        {"offset": 1, "scores": [0.5], "visual_quality": float("inf")},
    ]) is None


def test_semantic_cache_loads_only_valid_entries_and_saves_recent_records(monkeypatch) -> None:
    from collections import OrderedDict

    class Store:
        path = Path("/tmp/semantic-cache.json")

        def __init__(self):
            self.saved = []

        def load(self):
            return {"version": semantic._SEMANTIC_CACHE_VERSION, "entries": [
                {"key": ["source", 1, 2, "model", "sig", "text", 0.0, 4.0],
                 "scene_candidates": [{"offset": 1.0, "scores": [0.8]}]},
                {"key": ["invalid"], "scene_candidates": []},
            ]}

        def save(self, payload):
            self.saved.append(payload)
            return len(payload.get("entries", [])) <= 1

    store = Store()
    monkeypatch.setattr(semantic, "_SEMANTIC_CACHE_STORE", store)
    monkeypatch.setattr(semantic, "_SEMANTIC_CACHE", OrderedDict())
    monkeypatch.setattr(semantic, "_SEMANTIC_CACHE_LOADED", False)
    assert semantic._semantic_cache_path() == store.path
    semantic._load_semantic_cache()
    assert len(semantic._SEMANTIC_CACHE) == 1
    semantic._load_semantic_cache()
    assert len(semantic._SEMANTIC_CACHE) == 1
    semantic._SEMANTIC_CACHE[tuple(["another", 1, 2, "model", "sig", "text", 0.0, 4.0])] = {
        "scene_candidates": [{"offset": 2.0, "scores": [0.4]}],
    }
    semantic._save_semantic_cache()
    assert store.saved
    assert len(store.saved[-1]["entries"]) == 1


def test_model_cache_signature_tracks_relevant_model_files(tmp_path: Path) -> None:
    config = tmp_path / "config.json"
    config.write_text("{}", encoding="utf-8")
    first = semantic._model_cache_signature(tmp_path)
    weights = tmp_path / "model.safetensors"
    weights.write_bytes(b"weights-v1")
    second = semantic._model_cache_signature(tmp_path)
    assert first != second
    weights.write_bytes(b"weights-v2-longer")
    assert second != semantic._model_cache_signature(tmp_path)


def test_extract_frame_decodes_rgb_image_and_handles_failures(tmp_path: Path, monkeypatch) -> None:
    import io
    import subprocess
    from types import SimpleNamespace
    from PIL import Image

    buffer = io.BytesIO()
    Image.new("RGBA", (16, 12), (255, 10, 20, 255)).save(buffer, format="PNG")
    monkeypatch.setattr(semantic.subprocess, "run", lambda *_a, **_k: SimpleNamespace(returncode=0, stdout=buffer.getvalue(), stderr=b""))
    image = semantic._extract_frame(tmp_path / "clip.mp4", -1.0, "ffmpeg")
    assert image.mode == "RGB"
    assert image.size == (16, 12)

    monkeypatch.setattr(semantic.subprocess, "run", lambda *_a, **_k: SimpleNamespace(returncode=1, stdout=b"", stderr=b"decoder failed"))
    with pytest.raises(RuntimeError, match="No se pudo extraer un fotograma"):
        semantic._extract_frame(tmp_path / "clip.mp4", 1.0, "ffmpeg")

    monkeypatch.setattr(semantic.subprocess, "run", lambda *_a, **_k: (_ for _ in ()).throw(subprocess.TimeoutExpired("ffmpeg", 15)))
    with pytest.raises(RuntimeError, match="tardó demasiado"):
        semantic._extract_frame(tmp_path / "clip.mp4", 1.0, "ffmpeg")


def test_model_loader_validates_local_directory_and_cuda_availability(tmp_path: Path, monkeypatch) -> None:
    import sys
    import types

    with pytest.raises(RuntimeError, match="selecciona una carpeta local"):
        semantic._load_model("")
    model_dir = tmp_path / "model"
    model_dir.mkdir()
    with pytest.raises(RuntimeError, match="config.json"):
        semantic._load_model(str(model_dir))
    (model_dir / "config.json").write_text("{}", encoding="utf-8")

    class Model:
        def to(self, device):
            self.device = device
            return self

        def eval(self):
            self.evaluated = True
            return self

    model = Model()
    class ModelFactory:
        @staticmethod
        def from_pretrained(_path, local_files_only=False):
            assert local_files_only is True
            return model

    torch = types.SimpleNamespace(cuda=types.SimpleNamespace(is_available=lambda: False))
    transformers = types.SimpleNamespace(CLIPModel=ModelFactory, CLIPProcessor=ModelFactory)
    monkeypatch.setitem(sys.modules, "torch", torch)
    monkeypatch.setitem(sys.modules, "transformers", transformers)
    monkeypatch.setenv("RILUMA_CLIP_DEVICE", "cuda")
    with pytest.raises(RuntimeError, match="GPU CUDA"):
        semantic._load_model(str(model_dir))
    monkeypatch.setenv("RILUMA_CLIP_DEVICE", "cpu")
    loaded_torch, loaded_model, processor, device = semantic._load_model(str(model_dir))
    assert loaded_torch is torch
    assert loaded_model is model
    assert processor is model
    assert device == "cpu"
    assert model.evaluated is True


def test_model_loader_uses_mps_when_available_and_auto_selected(tmp_path: Path, monkeypatch) -> None:
    import sys
    import types

    model_dir = tmp_path / "model"
    model_dir.mkdir()
    (model_dir / "config.json").write_text("{}", encoding="utf-8")

    class Model:
        def to(self, device):
            self.device = device
            return self

        def eval(self):
            return self

    class ModelFactory:
        @staticmethod
        def from_pretrained(_path, local_files_only=False):
            return Model()

    torch = types.SimpleNamespace(
        cuda=types.SimpleNamespace(is_available=lambda: False),
        backends=types.SimpleNamespace(mps=types.SimpleNamespace(is_available=lambda: True)),
    )
    transformers = types.SimpleNamespace(CLIPModel=ModelFactory, CLIPProcessor=ModelFactory)
    monkeypatch.setitem(sys.modules, "torch", torch)
    monkeypatch.setitem(sys.modules, "transformers", transformers)
    monkeypatch.setenv("RILUMA_CLIP_DEVICE", "auto")

    _loaded_torch, model, _processor, device = semantic._load_model(str(model_dir))

    assert device == "mps"
    assert model.device == "mps"


def test_model_loader_rejects_mps_when_unavailable(tmp_path: Path, monkeypatch) -> None:
    import sys
    import types

    model_dir = tmp_path / "model"
    model_dir.mkdir()
    (model_dir / "config.json").write_text("{}", encoding="utf-8")

    class ModelFactory:
        @staticmethod
        def from_pretrained(_path, local_files_only=False):
            return object()

    torch = types.SimpleNamespace(
        cuda=types.SimpleNamespace(is_available=lambda: False),
        backends=types.SimpleNamespace(mps=types.SimpleNamespace(is_available=lambda: False)),
    )
    transformers = types.SimpleNamespace(CLIPModel=ModelFactory, CLIPProcessor=ModelFactory)
    monkeypatch.setitem(sys.modules, "torch", torch)
    monkeypatch.setitem(sys.modules, "transformers", transformers)
    monkeypatch.setenv("RILUMA_CLIP_DEVICE", "mps")

    with pytest.raises(RuntimeError, match=r"Apple Metal \(MPS\)"):
        semantic._load_model(str(model_dir))


def test_scene_offset_detection_handles_short_media_process_error_and_limit(tmp_path: Path, monkeypatch) -> None:
    import subprocess
    from types import SimpleNamespace

    assert semantic._detect_scene_offsets(tmp_path / "clip.mp4", 0, 0.5, "ffmpeg") == []
    monkeypatch.setattr(semantic.subprocess, "run", lambda *_a, **_k: (_ for _ in ()).throw(subprocess.TimeoutExpired("ffmpeg", 8)))
    assert semantic._detect_scene_offsets(tmp_path / "clip.mp4", 0, 3.0, "ffmpeg") == []
    stderr = " ".join(f"pts_time:{value:.2f}" for value in range(1, 10))
    monkeypatch.setattr(semantic.subprocess, "run", lambda *_a, **_k: SimpleNamespace(stderr=stderr.encode(), returncode=0))
    points = semantic._detect_scene_offsets(tmp_path / "clip.mp4", 0, 10.0, "ffmpeg", max_points=3)
    assert len(points) <= 3


def test_candidate_offsets_short_duration_and_prioritized_sampling(monkeypatch, tmp_path: Path) -> None:
    assert semantic._candidate_offsets(tmp_path / "clip.mp4", 0.0, 0.5, "ffmpeg") == [0.1, 0.25, 0.4]
    monkeypatch.setattr(semantic, "_detect_scene_offsets", lambda *_a: [1.0, 3.0, 5.0, 7.0])
    candidates = semantic._candidate_offsets(tmp_path / "clip.mp4", 0, 8, "ffmpeg", max_candidates=4)
    assert len(candidates) <= 4
    assert candidates == sorted(candidates)


def test_source_record_preparation_handles_cached_and_missing_sources(tmp_path: Path, monkeypatch) -> None:
    from collections import OrderedDict

    first = tmp_path / "first.mp4"
    second = tmp_path / "second.mp4"
    first.write_bytes(b"first")
    second.write_bytes(b"second")
    key = semantic._source_cache_details(
        {"path": first, "duration": 4}, str(tmp_path / "model"), "sig", "text",
    )[1]
    monkeypatch.setattr(semantic, "_SEMANTIC_CACHE", OrderedDict({
        key: {"scene_candidates": [{"offset": 1.0, "scores": [0.5]}]},
    }))
    logs = []
    records, pending = semantic._prepare_source_records([
        {"path": first, "duration": 4}, {"path": second, "duration": 4},
    ], tmp_path / "model", "sig", "text", logs.append, None)
    assert records[0]["scene_candidates"][0]["offset"] == 1.0
    assert len(pending) == 1
    assert "2/2 fuentes" in logs[-1]

    with pytest.raises(RuntimeError, match="No se pudo leer el video"):
        semantic._prepare_source_records([{"path": tmp_path / "missing.mp4"}], tmp_path, "sig", "text", lambda _m: None, None)


def test_semantic_worker_configuration_and_cancellation(monkeypatch) -> None:
    import threading

    assert semantic._analysis_worker_count(default=3, maximum=4) == 3
    monkeypatch.setenv("RILUMA_ANALYSIS_WORKERS", "99")
    assert semantic._analysis_worker_count() == 4
    monkeypatch.setenv("RILUMA_ANALYSIS_WORKERS", "not-an-int")
    assert semantic._analysis_worker_count(default=2, maximum=4) == 2
    event = threading.Event()
    event.set()
    with pytest.raises(RuntimeError, match="cancelado"):
        semantic._raise_if_cancelled(event)


def test_source_candidate_analysis_runs_parallel_and_skips_empty_queue(monkeypatch, tmp_path: Path) -> None:
    import threading

    assert semantic._find_source_candidates([], [], "ffmpeg", None, lambda _m: None) == []
    source = tmp_path / "clip.mp4"
    source.write_bytes(b"video")
    monkeypatch.setattr(semantic, "_candidate_offsets", lambda *_args: [1.0, 2.0])
    records = [{"path": source, "source_offset": 3.0}]
    logs = []
    missing = semantic._find_source_candidates([(0, source, 3.0, 4.0)], records, "ffmpeg", None, logs.append)
    assert missing == [(0, 0, source, 4.0), (0, 1, source, 5.0)]
    assert [entry["offset"] for entry in records[0]["scene_candidates"]] == [1.0, 2.0]
    assert "1/1 fuentes nuevas" in logs[-1]
    event = threading.Event()
    event.set()
    with pytest.raises(RuntimeError, match="cancelado"):
        semantic._find_source_candidates([(0, source, 0.0, 4.0)], records, "ffmpeg", event, lambda _m: None)


def test_cached_scene_candidates_are_copied_and_lru_is_updated(monkeypatch) -> None:
    from collections import OrderedDict

    key = tuple(["clip", 1, 2, "model", "sig", "text", 0.0, 4.0])
    monkeypatch.setattr(semantic, "_SEMANTIC_CACHE", OrderedDict({key: {
        "scene_candidates": [{"offset": 1.0, "scores": [0.9]}],
    }}))
    first = semantic._cached_scene_candidates(key)
    first[0]["offset"] = 4.0
    assert semantic._cached_scene_candidates(key)[0]["offset"] == 1.0
    assert next(reversed(semantic._SEMANTIC_CACHE)) == key
    assert semantic._cached_scene_candidates(("missing",)) is None


def test_auto_director_semantic_failure_falls_back_to_technical_ranking(monkeypatch, tmp_path: Path) -> None:
    import montage_planner
    import semantic_montage

    candidates = [
        {"path": tmp_path / "low.mp4", "score": 0.2, "duration": 8.0},
        {"path": tmp_path / "high.mp4", "score": 0.9, "duration": 8.0},
    ]
    monkeypatch.setattr(
        semantic_montage, "score_sources",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(RuntimeError("CLIP no disponible")),
    )
    logs: list[str] = []

    ranked, segments, semantic_mode = montage_planner._rank_source_candidates(
        candidates, 8.0, 4.0, [{"word": "producto", "start": 0.0, "end": 1.0}],
        "", "missing-model", logs.append, None, semantic_fallback=True,
    )

    assert ranked[0]["path"].name == "high.mp4"
    assert segments == []
    assert semantic_mode is False
    assert any("falló el análisis CLIP" in message for message in logs)


def test_explicit_semantic_mode_does_not_silently_fallback(monkeypatch, tmp_path: Path) -> None:
    import montage_planner
    import semantic_montage

    monkeypatch.setattr(
        semantic_montage, "score_sources",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(RuntimeError("CLIP no disponible")),
    )
    with pytest.raises(RuntimeError, match="CLIP no disponible"):
        montage_planner._rank_source_candidates(
            [{"path": tmp_path / "clip.mp4", "score": 0.5, "duration": 8.0}],
            8.0, 4.0, [{"word": "producto", "start": 0.0, "end": 1.0}],
            "", "missing-model", lambda _message: None, None,
        )


def test_frame_visual_quality_prefers_well_exposed_detailed_frame() -> None:
    from PIL import Image, ImageDraw, ImageFilter

    dark = Image.new("RGB", (224, 224), (0, 0, 0))
    patterned = Image.new("RGB", (224, 224), (118, 118, 118))
    draw = ImageDraw.Draw(patterned)
    for x in range(0, 224, 12):
        draw.rectangle((x, 0, x + 5, 223), fill=(220, 220, 220))
    sharp_score = semantic._frame_visual_quality(patterned)
    blurred_score = semantic._frame_visual_quality(patterned.filter(ImageFilter.GaussianBlur(5)))

    assert 0.0 <= semantic._frame_visual_quality(dark) <= 1.0
    assert sharp_score > semantic._frame_visual_quality(dark)
    assert sharp_score > blurred_score


def test_frame_visual_quality_ignores_black_letterbox_bars() -> None:
    from PIL import Image, ImageDraw

    content = Image.new("RGB", (128, 224), (118, 118, 118))
    draw = ImageDraw.Draw(content)
    for x in range(0, 128, 10):
        draw.rectangle((x, 0, x + 4, 223), fill=(220, 220, 220))
    padded = Image.new("RGB", (224, 224), (0, 0, 0))
    padded.paste(content, (48, 0))

    content_score = semantic._frame_visual_quality(content)
    padded_score = semantic._frame_visual_quality(padded)

    assert padded_score == pytest.approx(content_score, abs=0.025)


def test_visual_quality_scores_are_attached_to_matching_candidates() -> None:
    records = [{"scene_candidates": [{"offset": 1.0}, {"offset": 2.0}]}]
    semantic._apply_visual_quality_scores(records, {(0, 1): 0.87, (8, 0): 0.99, (0, 0): float("nan")})

    assert "visual_quality" not in records[0]["scene_candidates"][0]
    assert records[0]["scene_candidates"][1]["visual_quality"] == pytest.approx(0.87)


def test_transcript_segmentation_aligns_scene_boundary_to_sentence_end() -> None:
    words = [
        {"word": "Presenta", "start": 0.2, "end": 0.6},
        {"word": "el", "start": 1.0, "end": 1.1},
        {"word": "producto.", "start": 3.8, "end": 4.2},
        {"word": "Ahora", "start": 4.3, "end": 4.6},
        {"word": "observa", "start": 4.7, "end": 5.2},
        {"word": "el", "start": 7.0, "end": 7.2},
        {"word": "resultado.", "start": 7.4, "end": 7.8},
    ]

    segments = semantic.transcript_segments(words, target_duration=8.0, segment_seconds=4.0)

    assert len(segments) == 2
    assert segments[0]["end"] == pytest.approx(4.2)
    assert segments[1]["start"] == pytest.approx(4.2)
    assert "producto." in segments[0]["text"]
    assert "Ahora" in segments[1]["text"]


def test_transcript_segmentation_aligns_to_pause_when_no_sentence_end_is_near() -> None:
    words = [
        {"word": "Primera", "start": 0.2, "end": 0.6},
        {"word": "parte", "start": 3.5, "end": 3.8},
        {"word": "segunda", "start": 4.2, "end": 4.6},
        {"word": "parte", "start": 7.2, "end": 7.6},
    ]

    segments = semantic.transcript_segments(words, target_duration=8.0, segment_seconds=4.0)

    assert len(segments) == 2
    assert segments[0]["end"] == pytest.approx(4.0)
    assert segments[1]["start"] == pytest.approx(4.0)


def test_transcript_segmentation_keeps_ideal_boundary_when_no_natural_event_is_near() -> None:
    words = [
        {"word": "flujo", "start": 0.1, "end": 0.3},
        {"word": "continuo", "start": 3.8, "end": 3.95},
        {"word": "sin", "start": 4.05, "end": 4.2},
        {"word": "pausas", "start": 7.7, "end": 7.8},
    ]

    segments = semantic.transcript_segments(words, target_duration=8.0, segment_seconds=4.0)

    assert len(segments) == 2
    assert segments[0]["end"] == pytest.approx(4.0)
