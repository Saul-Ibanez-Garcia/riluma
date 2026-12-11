from __future__ import annotations

import pytest

import subject_tracking as tracking


def _detection(label: str, x: float, y: float = 0.5, *, score: float = 0.9,
               width: float = 0.2, height: float = 0.4) -> dict:
    return {
        "label": label,
        "score": score,
        "center": [x, y],
        "box": [x - width / 2, y - height / 2, x + width / 2, y + height / 2],
        "area": width * height,
    }


def test_narration_hints_map_common_spanish_words_to_coco_labels() -> None:
    labels = tracking._narration_label_hints("La persona conduce un automóvil junto a un perro")
    assert labels == {"person", "car", "dog"}


def test_iou_is_one_for_same_box_and_zero_for_disjoint_boxes() -> None:
    box = [0.1, 0.1, 0.5, 0.7]
    assert tracking._box_iou(box, box) == pytest.approx(1.0)
    assert tracking._box_iou(box, [0.6, 0.1, 0.9, 0.7]) == 0.0


def test_crop_anchor_conversion_maps_center_and_edges_to_frame_points() -> None:
    center = tracking._crop_anchor_to_image_point((1920, 1080), (0.5, 0.5))
    left = tracking._crop_anchor_to_image_point((1920, 1080), (0.0, 0.5))
    right = tracking._crop_anchor_to_image_point((1920, 1080), (1.0, 0.5))
    assert center == pytest.approx((0.5, 0.5))
    assert left[0] < center[0] < right[0]


def test_object_track_follows_same_person_across_three_frames() -> None:
    frames = [
        [_detection("person", 0.25)],
        [_detection("person", 0.48)],
        [_detection("person", 0.72)],
    ]
    result = tracking._track_detections(frames, [(1920, 1080)] * 3)
    assert result is not None
    assert result["label"] == "person"
    assert result["start"][0] < result["end"][0]
    assert result["source"] == "yolos_temporal_tracking"
    assert len(result["keyframes"]) == 3


def test_track_detections_returns_averaged_non_biometric_appearance_signature() -> None:
    signature_a = [1.0] + [0.0] * 7 + [0.0, 1.0, 0.0, 0.0] + [0.0, 0.0, 1.0, 0.0]
    signature_b = [0.9, 0.1] + [0.0] * 6 + [0.0, 1.0, 0.0, 0.0] + [0.0, 0.0, 1.0, 0.0]
    frames = [
        [{**_detection("person", 0.3 + index * 0.05), "appearance": signature}]
        for index, signature in enumerate((signature_a, signature_b, signature_a))
    ]

    result = tracking._track_detections(frames, [(1920, 1080)] * 3)

    assert result is not None
    assert len(result["appearance_signature"]) == 16
    assert result["appearance_confidence"] >= 0.8
    assert result["appearance_signature"][0] == pytest.approx(0.96667, abs=0.001)


def test_semantic_text_selects_matching_object_class_when_present() -> None:
    frames = [
        [_detection("person", 0.52, score=0.95), _detection("car", 0.78, score=0.78)],
        [_detection("person", 0.53, score=0.94), _detection("car", 0.79, score=0.79)],
        [_detection("person", 0.54, score=0.93), _detection("car", 0.80, score=0.80)],
    ]
    result = tracking._track_detections(frames, [(1920, 1080)] * 3, semantic_text="El automóvil acelera")
    assert result is not None
    assert result["label"] == "car"


def test_object_tracking_does_not_jump_to_different_class_far_away() -> None:
    frames = [
        [_detection("person", 0.25)],
        [_detection("dog", 0.88)],
        [_detection("dog", 0.90)],
    ]
    result = tracking._track_detections(frames, [(1920, 1080)] * 3)
    assert result is not None
    assert result["label"] == "person"
    assert result["start"][0] == pytest.approx(result["end"][0])


def test_clip_effect_uses_yolos_track_when_confidence_is_sufficient() -> None:
    import transition_engine as engine

    descriptor = {
        "focus_x": 0.5, "focus_y": 0.5, "motion_strength": 0.1, "motion_energy": 0.05,
        "start": {"focus_x": 0.4, "focus_y": 0.5},
        "end": {"focus_x": 0.6, "focus_y": 0.5},
    }
    tracks = [{
        "start": (0.15, 0.5), "middle": (0.5, 0.5), "end": (0.85, 0.5),
        "label": "person", "confidence": 0.81, "track_id": "subject-1",
        "composition": {"shot_scale": "medium", "lead_room": "right", "headroom": 0.12},
        "action_story": {"action": "moving_horizontally", "direction": "right", "confidence": 0.8},
        "keyframes": [
            {"time": 0.0, "x": 0.15, "y": 0.5},
            {"time": 1.0, "x": 0.48, "y": 0.5},
            {"time": 2.0, "x": 0.85, "y": 0.5},
        ],
    }]
    result = engine._build_clip_effects([{"semantic_focus": {"x": 0.5, "y": 0.5}}],
                                        [descriptor], [], tracks)[0]
    assert result["focus_x"] == pytest.approx(0.15)
    assert result["focus_x_end"] == pytest.approx(0.85)
    assert result["focus_source"] == "yolos:person"
    assert result["tracked_subject"] == "person"
    assert result["subject_track_id"] == "subject-1"
    assert result["composition"]["lead_room"] == "right"
    assert result["action_story"]["direction"] == "right"
    assert len(result["focus_keyframes"]) == 3


def test_low_confidence_yolos_track_keeps_clip_focus() -> None:
    import transition_engine as engine

    descriptor = {
        "focus_x": 0.5, "focus_y": 0.5, "motion_strength": 0.0, "motion_energy": 0.0,
        "start": {"focus_x": 0.4, "focus_y": 0.5},
        "end": {"focus_x": 0.6, "focus_y": 0.5},
    }
    result = engine._build_clip_effects(
        [{"semantic_focus": {"x": 0.5, "y": 0.5}}], [descriptor], [],
        [{"start": (0.1, 0.5), "end": (0.9, 0.5), "label": "person", "confidence": 0.1}],
    )[0]
    assert result["focus_source"] == "clip_region"
    assert result["tracked_subject"] is None
    assert result["focus_x"] != pytest.approx(0.1)


def test_model_directory_verifier_requires_weights_and_processor_config(tmp_path) -> None:
    (tmp_path / "config.json").write_text("{}", encoding="utf-8")
    assert tracking.is_subject_model_directory(tmp_path) is False
    (tmp_path / "preprocessor_config.json").write_text("{}", encoding="utf-8")
    (tmp_path / "model.safetensors").write_bytes(b"weights")
    assert tracking.is_subject_model_directory(tmp_path) is True


def test_track_montage_subjects_extracts_dense_samples_and_uses_detector(tmp_path, monkeypatch) -> None:
    from PIL import Image
    import subject_tracking as module

    source = tmp_path / "clip.mp4"
    source.write_bytes(b"source")
    model_dir = tmp_path / "yolos"
    model_dir.mkdir()
    monkeypatch.setattr(module, "find_local_subject_model", lambda _path=None: model_dir)
    monkeypatch.setattr(module, "_module_available", lambda _name: True)
    monkeypatch.setattr(module, "_extract_frame", lambda _path, _time, _ffmpeg: Image.new("RGB", (1920, 1080)))
    captured = {}

    def detector(images, _directory, _cancel):
        captured["count"] = len(images)
        count = len(images)
        return [[_detection("person", 0.20 + 0.60 * index / max(1, count - 1))]
                for index in range(count)]

    logs = []
    result = module.track_montage_subjects(
        [{"path": source, "start": 2.0, "take": 4.0}], logs.append,
        model_dir=model_dir, ffmpeg="ffmpeg", detector_fn=detector,
    )

    assert captured["count"] >= 5
    assert result[0] is not None
    assert result[0]["label"] == "person"
    assert result[0]["sample_count"] == captured["count"]
    assert len(result[0]["keyframes"]) == captured["count"]
    assert result[0]["start"][0] < result[0]["end"][0]
    assert any("Seguimiento temporal" in line for line in logs)


def test_track_montage_subjects_falls_back_without_local_model(tmp_path, monkeypatch) -> None:
    import subject_tracking as module

    source = tmp_path / "clip.mp4"
    source.write_bytes(b"source")
    monkeypatch.setattr(module, "find_local_subject_model", lambda _path=None: None)
    logs = []
    result = module.track_montage_subjects([{"path": source, "start": 0, "take": 3}], logs.append)
    assert result == [None]
    assert any("no se encontró YOLOS local" in line for line in logs)


def test_sample_offsets_increase_with_duration_and_stay_bounded() -> None:
    short = tracking._sample_offsets(0.4)
    medium = tracking._sample_offsets(4.0)
    long = tracking._sample_offsets(90.0)
    assert len(short) == 3
    assert len(medium) >= 5
    assert len(long) == 17
    assert all(left < right for left, right in zip(medium, medium[1:]))
    assert medium[0] > 0 and medium[-1] < 4.0


def test_track_interpolates_a_brief_occlusion_without_freezing_focus() -> None:
    frames = [
        [_detection("person", 0.20)],
        [_detection("person", 0.35)],
        [],
        [_detection("person", 0.66)],
        [_detection("person", 0.80)],
    ]
    result = tracking._track_detections(
        frames, [(1920, 1080)] * len(frames),
        sample_fractions=[0.0, 0.25, 0.5, 0.75, 1.0], duration=4.0,
    )
    assert result is not None
    assert result["interpolated_count"] == 1
    assert result["detected_count"] == 4
    assert result["keyframes"][2]["time"] == pytest.approx(2.0)
    assert result["keyframes"][2]["x"] > result["keyframes"][1]["x"]
    assert result["keyframes"][2]["x"] < result["keyframes"][3]["x"]


def test_track_keeps_subject_when_one_sample_has_no_detection() -> None:
    frames = [
        [_detection("person", 0.22)],
        [],
        [_detection("person", 0.42)],
    ]
    result = tracking._track_detections(frames, [(1920, 1080)] * 3)
    assert result is not None
    assert result["interpolated_count"] == 1
    assert result["start"][0] < result["end"][0]


def test_tracking_processes_many_frames_in_bounded_batches(tmp_path, monkeypatch) -> None:
    from PIL import Image
    import subject_tracking as module

    model_dir = tmp_path / "yolos"
    model_dir.mkdir()
    monkeypatch.setattr(module, "find_local_subject_model", lambda _path=None: model_dir)
    monkeypatch.setattr(module, "_module_available", lambda _name: True)
    monkeypatch.setattr(module, "_extract_frame", lambda _path, _time, _ffmpeg: Image.new("RGB", (640, 360)))
    module._FRAME_CACHE.clear()
    batch_sizes = []

    def detector(images, _directory, _cancel):
        batch_sizes.append(len(images))
        return [[_detection("person", 0.3 + (index % 4) * 0.05)] for index in range(len(images))]

    plan = []
    for index in range(5):
        source = tmp_path / f"clip-{index}.mp4"
        source.write_bytes(f"clip-{index}".encode())
        plan.append({"path": source, "start": 0.0, "take": 4.0})
    result = module.track_montage_subjects(plan, lambda _message: None,
                                           model_dir=model_dir, ffmpeg="ffmpeg", detector_fn=detector)
    assert len(result) == 5
    assert batch_sizes and max(batch_sizes) <= 24
    assert sum(batch_sizes) == 35


def test_identity_association_keeps_same_label_subject_ids_through_crossing():
    def appearance(index):
        values = [0.0] * 16
        values[index] = 1.0
        return values

    def identified(x, appearance_index):
        item = _detection("person", x, width=0.14, height=0.36)
        item["appearance"] = appearance(appearance_index)
        return item

    frames = [
        [identified(0.22, 0), identified(0.78, 1)],
        [identified(0.39, 0), identified(0.61, 1)],
        [identified(0.55, 0), identified(0.45, 1)],
        [identified(0.72, 0), identified(0.28, 1)],
    ]
    associated = tracking._associate_detection_tracks(frames)
    first_ids = {tuple(item["appearance"]): item["track_id"] for item in associated[0]}
    for frame in associated:
        assert next(item for item in frame if item["appearance"] == appearance(0))["track_id"] == first_ids[tuple(appearance(0))]
        assert next(item for item in frame if item["appearance"] == appearance(1))["track_id"] == first_ids[tuple(appearance(1))]
    assert first_ids[tuple(appearance(0))] != first_ids[tuple(appearance(1))]


def test_track_detections_keeps_chosen_identity_when_another_person_becomes_larger():
    def item(x, score, size):
        detection = _detection("person", x, score=score, width=size, height=0.42)
        return detection

    frames = [
        [item(0.25, 0.96, 0.17), item(0.76, 0.75, 0.14)],
        [item(0.40, 0.93, 0.17), item(0.61, 0.90, 0.24)],
        [item(0.55, 0.89, 0.17), item(0.46, 0.99, 0.34)],
        [item(0.71, 0.86, 0.17), item(0.31, 0.99, 0.40)],
    ]
    result = tracking._track_detections(
        frames, [(1920, 1080)] * 4, semantic_focus=(0.22, 0.5), duration=3.0,
    )
    assert result is not None
    assert result["start"][0] < result["end"][0]
    assert result["identity_persistence"] >= 0.75


def test_appearance_similarity_is_bounded_and_handles_missing_signatures():
    first = [1.0] + [0.0] * 15
    second = [0.0, 1.0] + [0.0] * 14
    assert tracking._appearance_similarity(first, first) == pytest.approx(1.0)
    assert tracking._appearance_similarity(first, second) == pytest.approx(0.0)
    assert tracking._appearance_similarity(None, second) is None


def test_track_identity_survives_brief_occlusion_when_appearance_matches():
    def appearance(index):
        values = [0.0] * 16
        values[index] = 1.0
        return values

    frames = [
        [{**_detection("person", 0.30), "appearance": appearance(0)}],
        [],
        [{**_detection("person", 0.45), "appearance": appearance(0)}],
        [{**_detection("person", 0.58), "appearance": appearance(0)}],
    ]
    associated = tracking._associate_detection_tracks(frames)
    first_id = associated[0][0]["track_id"]
    assert associated[2][0]["track_id"] == first_id
    assert associated[3][0]["track_id"] == first_id


def test_persistent_subject_beats_one_frame_high_confidence_false_positive():
    frames = [
        [
            _detection("person", 0.70, score=0.82, width=0.16, height=0.44),
            _detection("person", 0.50, score=0.99, width=0.34, height=0.58),
        ],
        [_detection("person", 0.74, score=0.88, width=0.16, height=0.44)],
        [_detection("person", 0.78, score=0.89, width=0.16, height=0.44)],
        [_detection("person", 0.82, score=0.90, width=0.16, height=0.44)],
        [_detection("person", 0.86, score=0.90, width=0.16, height=0.44)],
        [_detection("person", 0.90, score=0.91, width=0.16, height=0.44)],
    ]
    result = tracking._track_detections(
        frames, [(1920, 1080)] * len(frames), semantic_focus=(0.5, 0.5), duration=5.0,
    )
    assert result is not None
    assert result["track_quality"] > 0.70
    assert result["identity_persistence"] == pytest.approx(1.0)
    assert result["track_temporal_coverage"] == pytest.approx(1.0)
    assert result["start"][0] < result["end"][0]


def test_motion_adaptive_sampling_uses_more_points_for_fast_clips():
    slow = tracking._sample_offsets(4.0, motion_strength=0.05)
    medium = tracking._sample_offsets(4.0, motion_strength=0.30)
    fast = tracking._sample_offsets(4.0, motion_strength=0.82)
    long = tracking._sample_offsets(90.0, motion_strength=0.82)
    assert len(slow) == 7
    assert len(medium) > len(slow)
    assert len(fast) > len(medium)
    assert len(long) == 17
    assert all(left < right for left, right in zip(fast, fast[1:]))


def test_tracking_result_reports_association_quality_and_coverage():
    frames = [
        [_detection("person", x)] for x in (0.2, 0.31, 0.44, 0.58, 0.72)
    ]
    result = tracking._track_detections(frames, [(1280, 720)] * len(frames), duration=4.0)
    assert result is not None
    assert 0.0 <= result["track_quality"] <= 1.0
    assert result["track_temporal_coverage"] == pytest.approx(1.0)
    assert result["track_selection_reason"] == "semantic_focus_plus_temporal_persistence"


def test_appearance_signature_is_compact_and_normalized():
    from PIL import Image
    image = Image.new("RGB", (100, 100), (180, 40, 35))
    signature = tracking._appearance_signature(image, [0.1, 0.1, 0.9, 0.9])
    assert len(signature) == 16
    assert all(0.0 <= value <= 1.0 for value in signature)
    assert sum(signature[:8]) == pytest.approx(1.0)
    assert sum(signature[8:12]) == pytest.approx(1.0)
    assert sum(signature[12:]) == pytest.approx(1.0)
