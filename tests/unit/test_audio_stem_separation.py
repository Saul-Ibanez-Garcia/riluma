from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from riluma_backend.infrastructure.audio_stem_separation import (
    AudioStemSeparationError,
    separate_vocals,
)


def test_demucs_service_creates_and_returns_local_vocal_stem(tmp_path: Path):
    source = tmp_path / "narration.mp4"
    source.write_bytes(b"original-media")
    output = tmp_path / "stems"
    calls = []

    def fake_runner(command, **kwargs):
        calls.append((command, kwargs))
        destination = (
            Path(command[command.index("-o") + 1])
            / command[command.index("-n") + 1]
            / source.stem
            / "vocals.wav"
        )
        destination.parent.mkdir(parents=True)
        destination.write_bytes(b"isolated-voice")
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    result = separate_vocals(
        source,
        output,
        command_prefix=("python", "-m", "demucs"),
        runner=fake_runner,
        timeout_seconds=120,
    )

    assert result == output / "htdemucs" / "narration" / "vocals.wav"
    assert result.read_bytes() == b"isolated-voice"
    assert source.read_bytes() == b"original-media"
    command, options = calls[0]
    assert "--two-stems=vocals" in command
    assert command[command.index("-n") + 1] == "htdemucs"
    assert options["timeout"] == 120
    assert options["check"] is False


def test_demucs_service_reports_missing_source_and_bad_model(tmp_path: Path):
    with pytest.raises(FileNotFoundError):
        separate_vocals(
            tmp_path / "missing.wav",
            tmp_path / "stems",
            command_prefix=("demucs",),
            runner=lambda *_args, **_kwargs: None,
        )

    source = tmp_path / "clip.wav"
    source.write_bytes(b"media")
    with pytest.raises(AudioStemSeparationError, match="modelo Demucs"):
        separate_vocals(
            source,
            tmp_path / "stems",
            model="../unsafe",
            command_prefix=("demucs",),
            runner=lambda *_args, **_kwargs: None,
        )


def test_demucs_service_surfaces_cli_failures_and_missing_output(tmp_path: Path):
    source = tmp_path / "clip.wav"
    source.write_bytes(b"media")

    with pytest.raises(AudioStemSeparationError, match="no pudo separar"):
        separate_vocals(
            source,
            tmp_path / "failed",
            command_prefix=("demucs",),
            runner=lambda *_args, **_kwargs: SimpleNamespace(
                returncode=1, stdout="", stderr="model error",
            ),
        )

    with pytest.raises(AudioStemSeparationError, match="sin generar"):
        separate_vocals(
            source,
            tmp_path / "empty",
            command_prefix=("demucs",),
            runner=lambda *_args, **_kwargs: SimpleNamespace(
                returncode=0, stdout="", stderr="",
            ),
        )
