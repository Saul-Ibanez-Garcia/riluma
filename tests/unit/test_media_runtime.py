from __future__ import annotations

import json
import sys
import threading
from pathlib import Path

import pytest

import media_runtime as runtime


def test_run_collects_subprocess_output_without_progress() -> None:
    logs: list[str] = []
    output = runtime.run(
        [sys.executable, "-c", "print('runtime-ok')"], logs.append,
    )
    assert "runtime-ok" in output
    assert any("Ejecutando:" in message for message in logs)


def test_run_reads_progress_and_maps_time_to_requested_range(monkeypatch) -> None:
    monkeypatch.setattr(runtime, "_build_progress_command", lambda command, _callback: command)
    updates: list[tuple[int, str]] = []
    output = runtime.run(
        [sys.executable, "-c", "print('out_time_us=500000'); print('progress=end')"],
        lambda _message: None,
        progress_callback=lambda value, message: updates.append((value, message)),
        progress_duration=1.0,
        progress_start=20,
        progress_end=80,
    )
    assert "out_time_us=500000" in output
    assert any(value == 50 for value, _message in updates)
    assert updates[-1][0] == 80


def test_run_progress_mode_is_cancellable_without_child_output(monkeypatch) -> None:
    monkeypatch.setattr(runtime, "_build_progress_command", lambda command, _callback: command)
    cancel = threading.Event()
    timer = threading.Timer(0.25, cancel.set)
    timer.start()
    try:
        with pytest.raises(runtime.GenerationCancelled):
            runtime.run(
                [sys.executable, "-c", "import time; time.sleep(10)"],
                lambda _message: None,
                cancel_event=cancel,
                progress_callback=lambda *_args: None,
            )
    finally:
        timer.cancel()


def test_media_duration_prefers_requested_stream_duration() -> None:
    data = {"format": {"duration": "10"}}
    streams = [
        {"codec_type": "video", "duration": "9.5"},
        {"codec_type": "audio", "duration": "8.0"},
    ]
    assert runtime._media_duration(data, streams, "audio") == 8.0
    assert runtime._media_duration(data, streams, None) == 10.0


def test_stream_duration_falls_back_to_duration_timestamp() -> None:
    assert runtime._stream_duration({
        "duration_ts": "48000", "time_base": "1/48000",
    }) == 1.0
    assert runtime._stream_duration({"duration": "N/A"}) is None


def test_loudness_parser_handles_numeric_and_infinite_values() -> None:
    parsed = runtime._parse_loudness_output(
        "Integrated loudness: I: -16.2 LUFS\nTrue peak: Peak: -1.1 dBFS"
    )
    assert parsed == {"integrated_lufs": -16.2, "true_peak_dbfs": -1.1}
    infinite = runtime._parse_loudness_output(
        "Integrated loudness: I: -inf LUFS\nTrue peak: Peak: -inf dBFS"
    )
    assert infinite == {"integrated_lufs": None, "true_peak_dbfs": None}


def test_probe_media_parses_streams_and_duration(monkeypatch, tmp_path: Path) -> None:
    media_path = tmp_path / "media.mp4"
    media_path.touch()
    payload = {
        "format": {"duration": "7.5"},
        "streams": [{"codec_type": "video", "duration": "7.0"}, {"codec_type": "audio"}],
    }

    class Completed:
        returncode = 0
        stdout = json.dumps(payload)
        stderr = ""

    monkeypatch.setattr(runtime, "find_ffprobe", lambda: "/usr/bin/ffprobe")
    monkeypatch.setattr(runtime.subprocess, "run", lambda *_args, **_kwargs: Completed())

    duration, stream_types = runtime.probe_media(media_path, "video")
    assert duration == 7.0
    assert stream_types == {"video", "audio"}


def test_macos_media_runtime_checks_homebrew_prefixes_before_path(monkeypatch, tmp_path: Path) -> None:
    homebrew_bin = tmp_path / "opt" / "homebrew" / "bin"
    homebrew_bin.mkdir(parents=True)
    ffmpeg = homebrew_bin / "ffmpeg"
    ffmpeg.write_text("tool", encoding="utf-8")
    ffmpeg.chmod(0o755)

    monkeypatch.setattr(runtime.sys, "platform", "darwin")
    monkeypatch.setattr(runtime, "MACOS_MEDIA_BIN_DIRS", (homebrew_bin,))
    monkeypatch.setattr(runtime.shutil, "which", lambda _name: None)

    assert runtime._find_system_media_tool("ffmpeg") == str(ffmpeg)


def test_macos_media_runtime_falls_back_to_path(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setattr(runtime.sys, "platform", "darwin")
    monkeypatch.setattr(runtime, "MACOS_MEDIA_BIN_DIRS", (tmp_path / "missing",))
    monkeypatch.setattr(runtime.shutil, "which", lambda name: f"/custom/bin/{name}")

    assert runtime._find_system_media_tool("ffprobe") == "/custom/bin/ffprobe"


def test_strict_distribution_mode_never_falls_back_to_system_path(monkeypatch):
    monkeypatch.setenv("RILUMA_REQUIRE_BUNDLED_MEDIA", "1")
    monkeypatch.setattr(runtime, "_find_bundled_media_tool", lambda _name: None)
    monkeypatch.setattr(runtime.shutil, "which", lambda _name: "/usr/bin/ffmpeg")

    assert runtime.find_ffmpeg() is None
    assert runtime.find_ffprobe() is None


def test_strict_distribution_mode_uses_only_bundled_media_tools(monkeypatch, tmp_path: Path):
    bundled_bin = tmp_path / "_internal" / "bin"
    bundled_bin.mkdir(parents=True)
    (bundled_bin / "ffmpeg").write_text("binary", encoding="utf-8")
    (bundled_bin / "ffprobe").write_text("binary", encoding="utf-8")
    monkeypatch.setenv("RILUMA_REQUIRE_BUNDLED_MEDIA", "1")
    monkeypatch.setattr(runtime.sys, "_MEIPASS", str(tmp_path / "_internal"), raising=False)

    assert runtime.find_ffmpeg() == str(bundled_bin / "ffmpeg")
    assert runtime.find_ffprobe() == str(bundled_bin / "ffprobe")


def test_media_runtime_output_queue_discards_oldest_when_full() -> None:
    import queue

    output_queue = queue.Queue(maxsize=2)
    runtime._enqueue_latest_output(output_queue, "older-1")
    runtime._enqueue_latest_output(output_queue, "older-2")
    runtime._enqueue_latest_output(output_queue, "newest")

    assert output_queue.get_nowait() == "older-2"
    assert output_queue.get_nowait() == "newest"


def test_media_runtime_output_line_length_is_bounded() -> None:
    output_tail: list[str] = []

    cleaned = runtime._append_output_line("x" * 20_000, output_tail)

    assert len(cleaned) == runtime.MEDIA_OUTPUT_MAX_LINE_CHARS
    assert output_tail == [cleaned]


def test_run_without_progress_keeps_only_recent_subprocess_output() -> None:
    command = [
        sys.executable,
        "-c",
        "for index in range(1200): print(f'output-{index}')",
    ]

    output = runtime.run(command, lambda _message: None)

    assert "output-1199" in output
    assert "output-0" not in output
    assert len(output.splitlines()) <= runtime.MEDIA_OUTPUT_TAIL_MAX_LINES


def test_run_with_progress_survives_a_large_output_burst(monkeypatch) -> None:
    monkeypatch.setattr(runtime, "_build_progress_command", lambda command, _callback: command)
    updates: list[tuple[int, str]] = []
    command = [
        sys.executable,
        "-c",
        "for index in range(5000): print(f'out_time_us={index * 1000000}')\nprint('progress=end')",
    ]

    output = runtime.run(
        command,
        lambda _message: None,
        progress_callback=lambda value, message: updates.append((value, message)),
        progress_duration=5000,
        progress_start=0,
        progress_end=100,
    )

    assert "progress=end" in output
    assert updates
    assert updates[-1][0] == 100
    assert len(output.splitlines()) <= runtime.MEDIA_OUTPUT_TAIL_MAX_LINES


def test_run_enforces_timeout_and_terminates_child() -> None:
    with pytest.raises(__import__("subprocess").TimeoutExpired):
        runtime.run(
            [sys.executable, "-c", "import time; time.sleep(5)"],
            lambda _message: None,
            timeout=0.15,
        )


def test_run_rejects_invalid_timeout() -> None:
    for invalid_timeout in (0, -1, float("inf"), float("nan"), "invalid"):
        with pytest.raises(ValueError, match="timeout"):
            runtime.run(
                [sys.executable, "-c", "print('unused')"],
                lambda _message: None,
                timeout=invalid_timeout,
            )


def test_measure_audio_loudness_uses_bounded_runtime_output(monkeypatch, tmp_path: Path) -> None:
    target = tmp_path / "long-audio.wav"
    target.touch()
    monkeypatch.setattr(runtime, "find_ffmpeg", lambda: "ffmpeg")
    captured = {}

    def bounded_run(command, log, **kwargs):
        captured["command"] = command
        captured["timeout"] = kwargs.get("timeout")
        return "Integrated loudness: I: -15.5 LUFS\\nTrue peak: Peak: -1.2 dBFS"

    monkeypatch.setattr(runtime, "run", bounded_run)
    assert runtime.measure_audio_loudness(target, timeout=37) == {
        "integrated_lufs": -15.5,
        "true_peak_dbfs": -1.2,
    }
    assert captured["timeout"] == 37
    assert "ebur128=peak=true" in captured["command"]
