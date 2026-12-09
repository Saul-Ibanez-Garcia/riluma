from pathlib import Path

from subtitle_sidecar import detach_matching_srt_sidecar


def test_sidecar_is_not_moved_when_subtitles_are_disabled(tmp_path: Path):
    video = tmp_path / "reel.mp4"
    video.touch()
    sidecar = tmp_path / "reel.srt"
    sidecar.write_text("subtitle", encoding="utf-8")
    assert detach_matching_srt_sidecar(video, subtitles_enabled=False) is None
    assert sidecar.exists()


def test_sidecar_is_not_moved_for_non_mp4_or_missing_file(tmp_path: Path):
    assert detach_matching_srt_sidecar(tmp_path / "reel.mov") is None
    video = tmp_path / "reel.mp4"
    video.touch()
    assert detach_matching_srt_sidecar(video) is None


def test_sidecar_moves_to_editable_name_without_changing_contents(tmp_path: Path):
    video = tmp_path / "reel.mp4"
    video.touch()
    sidecar = tmp_path / "reel.srt"
    sidecar.write_text("1\n00:00:00,000 --> 00:00:01,000\nHola\n", encoding="utf-8")
    previous, moved = detach_matching_srt_sidecar(video)
    assert previous == str(sidecar)
    assert Path(moved).name == "reel_transcripcion_editada.srt"
    assert Path(moved).read_text(encoding="utf-8").endswith("Hola\n")
    assert not sidecar.exists()


def test_sidecar_uses_next_available_name(tmp_path: Path):
    video = tmp_path / "reel.mp4"
    video.touch()
    sidecar = tmp_path / "reel.srt"
    sidecar.write_text("original", encoding="utf-8")
    (tmp_path / "reel_transcripcion_editada.srt").write_text("older", encoding="utf-8")
    previous, moved = detach_matching_srt_sidecar(video)
    assert Path(moved).name == "reel_transcripcion_editada_2.srt"
    assert Path(moved).read_text(encoding="utf-8") == "original"
