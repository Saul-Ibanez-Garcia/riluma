from __future__ import annotations

import json
from pathlib import Path

import delivery_pack


def test_create_delivery_bundle_writes_qc_publication_and_asset_inventory(
    tmp_path: Path, monkeypatch,
) -> None:
    output = tmp_path / "export.mp4"
    narration = tmp_path / "narration.wav"
    source = tmp_path / "source.mp4"
    output.write_bytes(b"mp4-test")
    narration.write_bytes(b"wav-test")
    source.write_bytes(b"source-test")
    payload = {
        "format": {"duration": "12.0", "size": "8", "format_name": "mov,mp4"},
        "streams": [
            {"codec_type": "video", "codec_name": "h264", "width": 720, "height": 1280, "avg_frame_rate": "30/1"},
            {"codec_type": "audio", "codec_name": "aac", "sample_rate": "48000", "channels": 2},
        ],
    }
    monkeypatch.setattr(delivery_pack, "_probe_output", lambda *_args: (payload, ""))

    def make_thumbnail(_ffmpeg, _video, destination, _duration):
        destination.write_bytes(b"jpg-test")
        return True, ""

    monkeypatch.setattr(delivery_pack, "_make_thumbnail", make_thumbnail)
    result = delivery_pack.create_delivery_bundle(
        output, narration,
        {"subtitle_mode": "Texto manual", "manual_subtitle_text": "Una historia verdadera.", "width": 720, "height": 1280},
        video_sources=[source],
        platform="Instagram Reels",
    )

    package_dir = Path(result["directory"])
    quality = json.loads(Path(result["qc_report"]).read_text(encoding="utf-8"))
    publication = json.loads(Path(result["publication_data"]).read_text(encoding="utf-8"))
    inventory = json.loads(Path(result["source_inventory"]).read_text(encoding="utf-8"))

    assert result["quality_status"] == "passed"
    assert quality["quality_status"] == "passed"
    assert quality["output"]["is_vertical"] is True
    assert publication["platform_target"] == "Instagram Reels"
    assert publication["human_review_required"] is True
    assert publication["ready_to_publish"] is False
    assert len(inventory["assets"]) == 2
    assert (package_dir / "LEEME.txt").is_file()
    assert (package_dir / "miniatura.jpg").is_file()


def test_create_delivery_bundle_reports_missing_export_as_failed(tmp_path: Path, monkeypatch) -> None:
    narration = tmp_path / "narration.wav"
    narration.touch()
    monkeypatch.setattr(delivery_pack.shutil, "which", lambda _name: None)

    result = delivery_pack.create_delivery_bundle(
        tmp_path / "missing.mp4", narration, {"subtitle_mode": "Texto manual", "manual_subtitle_text": "Texto"},
        ffmpeg_path="ffmpeg", ffprobe_path="ffprobe",
    )

    report = json.loads(Path(result["qc_report"]).read_text(encoding="utf-8"))
    assert result["quality_status"] == "failed"
    assert report["errors"] == ["El archivo MP4 de salida no existe o está vacío."]
