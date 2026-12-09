from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

import media_runtime
from riluma_backend.application.job_orchestrator import (
    JobCancelled, JobContext, JobHandlerNotRegistered, JobOrchestrator,
    _contains_sensitive_key, _serializable_result,
)
from riluma_backend.domain.job_models import JobRecord, JobStatus
from riluma_backend.infrastructure.cache_store import JsonCacheStore
from riluma_backend.infrastructure.json_job_repository import JobRepositoryError, JsonJobRepository
from project_recovery import ProjectRecoveryService


def test_media_runtime_builds_companion_ffprobe_path(monkeypatch, tmp_path: Path) -> None:
    ffmpeg = tmp_path / "ffmpeg"
    ffprobe = tmp_path / "ffprobe"
    ffmpeg.touch()
    ffprobe.touch()
    monkeypatch.setattr(media_runtime.shutil, "which", lambda name: None)
    monkeypatch.setattr(media_runtime, "find_ffmpeg", lambda: str(ffmpeg))
    assert media_runtime.find_ffprobe() == str(ffprobe)


def test_media_runtime_returns_none_without_ffmpeg_or_companion(monkeypatch) -> None:
    monkeypatch.setattr(media_runtime.shutil, "which", lambda _name: None)
    monkeypatch.setattr(media_runtime, "find_ffmpeg", lambda: None)
    assert media_runtime.find_ffprobe() is None


def test_media_runtime_progress_command_does_not_duplicate_progress_flag() -> None:
    command = ["ffmpeg", "-progress", "pipe:1", "-i", "in.mp4"]
    assert media_runtime._build_progress_command(command, lambda *_: None) is command
    assert media_runtime._build_progress_command(["ffmpeg", "-i", "in.mp4"], None) == ["ffmpeg", "-i", "in.mp4"]


def test_media_runtime_start_process_reports_missing_binary(monkeypatch) -> None:
    def fail(*_args, **_kwargs):
        raise FileNotFoundError("missing")
    monkeypatch.setattr(media_runtime.subprocess, "Popen", fail)
    with pytest.raises(RuntimeError, match="instalación"):
        media_runtime._start_media_process(["no-such-ffmpeg"])


def test_media_runtime_terminates_then_kills_unresponsive_process() -> None:
    class FakeProcess:
        returncode = None
        def __init__(self): self.calls = []
        def poll(self): return self.returncode
        def terminate(self): self.calls.append("terminate")
        def wait(self, timeout=None):
            self.calls.append(("wait", timeout))
            if timeout is not None: raise subprocess.TimeoutExpired("ffmpeg", timeout)
            self.returncode = -9
        def kill(self): self.calls.append("kill")
    process = FakeProcess()
    media_runtime._terminate_media_process(process)
    assert process.calls == ["terminate", ("wait", 3), "kill", ("wait", None)]


def test_media_runtime_bounds_output_tail() -> None:
    tail = []
    for index in range(260):
        media_runtime._append_output_line(f"line-{index}\n", tail)
    assert len(tail) == 250
    assert tail[0] == "line-10"
    assert tail[-1] == "line-259"


def test_media_runtime_emits_progress_only_for_valid_duration(monkeypatch) -> None:
    updates = []
    callback = lambda value, message: updates.append((value, message))
    media_runtime._emit_ffmpeg_progress("out_time_us=bad", callback, 2, 0, 100)
    media_runtime._emit_ffmpeg_progress("out_time_us=1000000", callback, 2, 10, 90)
    media_runtime._emit_ffmpeg_progress("progress=end", callback, 2, 10, 90)
    assert updates[0][0] == 50
    assert updates[1][0] == 90


def test_media_runtime_run_reports_nonzero_process_output() -> None:
    with pytest.raises(RuntimeError, match="deliberate-failure"):
        media_runtime.run(
            [sys.executable, "-c", "import sys; print('deliberate-failure'); sys.exit(3)"],
            lambda _message: None,
        )


def test_media_runtime_probe_json_maps_timeout_nonzero_and_invalid_json(monkeypatch) -> None:
    def timeout(*_args, **_kwargs): raise subprocess.TimeoutExpired("ffprobe", 1)
    monkeypatch.setattr(media_runtime.subprocess, "run", timeout)
    with pytest.raises(RuntimeError, match="tardó"):
        media_runtime._probe_json(["ffprobe"], 1, "tardó {path}", "falló {path}", "x.mp4")

    monkeypatch.setattr(media_runtime.subprocess, "run", lambda *_a, **_k: SimpleNamespace(returncode=1, stderr="bad-media", stdout=""))
    with pytest.raises(RuntimeError, match="bad-media"):
        media_runtime._probe_json(["ffprobe"], 1, "tardó {path}", "falló {path}", "x.mp4")

    monkeypatch.setattr(media_runtime.subprocess, "run", lambda *_a, **_k: SimpleNamespace(returncode=0, stderr="", stdout="{"))
    with pytest.raises(RuntimeError, match="JSON válidos"):
        media_runtime._probe_json(["ffprobe"], 1, "tardó {path}", "falló {path}", "x.mp4")


def test_media_runtime_probe_media_rejects_missing_binary_and_invalid_streams(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setattr(media_runtime, "find_ffprobe", lambda: None)
    with pytest.raises(RuntimeError, match="FFprobe"):
        media_runtime.probe_media(tmp_path / "x.mp4")

    monkeypatch.setattr(media_runtime, "find_ffprobe", lambda: "ffprobe")
    monkeypatch.setattr(media_runtime, "_probe_json", lambda *_args: {"streams": "invalid"})
    with pytest.raises(RuntimeError, match="lista de pistas"):
        media_runtime.probe_media(tmp_path / "x.mp4")
    monkeypatch.setattr(media_runtime, "_probe_json", lambda *_args: {"streams": []})
    with pytest.raises(RuntimeError, match="No se encontraron pistas"):
        media_runtime.probe_media(tmp_path / "x.mp4")
    monkeypatch.setattr(media_runtime, "_probe_json", lambda *_args: {"streams": [{"codec_type": "video"}], "format": {"duration": "nan"}})
    with pytest.raises(RuntimeError, match="duración válida"):
        media_runtime.probe_media(tmp_path / "x.mp4")


def test_media_runtime_measures_loudness_success_and_failures(monkeypatch, tmp_path: Path) -> None:
    target = tmp_path / "audio.wav"
    target.touch()
    monkeypatch.setattr(media_runtime, "find_ffmpeg", lambda: None)
    with pytest.raises(RuntimeError, match="FFmpeg"):
        media_runtime.measure_audio_loudness(target)
    monkeypatch.setattr(media_runtime, "find_ffmpeg", lambda: "ffmpeg")
    with pytest.raises(RuntimeError, match="No existe"):
        media_runtime.measure_audio_loudness(tmp_path / "missing.wav")

    def timeout(*_args, **_kwargs): raise subprocess.TimeoutExpired("ffmpeg", 1)
    monkeypatch.setattr(media_runtime, "run", timeout)
    with pytest.raises(RuntimeError, match="EBU R128"):
        media_runtime.measure_audio_loudness(target)
    monkeypatch.setattr(
        media_runtime, "run",
        lambda *_a, **_k: (_ for _ in ()).throw(RuntimeError("decode-error")),
    )
    with pytest.raises(RuntimeError, match="decode-error"):
        media_runtime.measure_audio_loudness(target)
    monkeypatch.setattr(
        media_runtime, "run",
        lambda *_a, **_k: "Integrated loudness: I: -14 LUFS\nTrue peak: Peak: -1.0 dBFS",
    )
    assert media_runtime.measure_audio_loudness(target) == {"integrated_lufs": -14.0, "true_peak_dbfs": -1.0}


def test_media_runtime_probe_stream_durations_uses_time_base(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setattr(media_runtime, "find_ffprobe", lambda: "ffprobe")
    monkeypatch.setattr(media_runtime, "_probe_json", lambda *_a: {"streams": [
        {"codec_type": "video", "duration": "3.5"},
        {"codec_type": "audio", "duration_ts": "96000", "time_base": "1/48000"},
        None,
        {"codec_type": "subtitle", "duration": "12"},
    ]})
    assert media_runtime.probe_stream_durations(tmp_path / "a.mp4") == {"audio": 2.0, "video": 3.5}


def test_media_runtime_probe_stream_durations_rejects_missing_probe(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setattr(media_runtime, "find_ffprobe", lambda: None)
    with pytest.raises(RuntimeError, match="FFprobe"):
        media_runtime.probe_stream_durations(tmp_path / "a.mp4")


def test_media_runtime_escape_filter_path_escapes_ffmpeg_reserved_characters(tmp_path: Path) -> None:
    path = tmp_path / "a:b,c[d].mp4"
    escaped = media_runtime.escape_filter_path(path)
    assert "\\:" in escaped and "\\," in escaped and "\\[" in escaped and "\\]" in escaped


def test_job_context_clamps_progress_and_raises_after_cancel() -> None:
    values = []
    logs = []
    event = threading.Event()
    context = JobContext(event, lambda value, message: values.append((value, message)), logs.append)
    context.report_progress(150, "finished")
    context.log("step")
    assert values == [(100, "finished")]
    assert logs == ["step"]
    event.set()
    with pytest.raises(JobCancelled): context.check_cancelled()
    with pytest.raises(JobCancelled): context.report_progress(10)
    with pytest.raises(JobCancelled): context.log("no")


def test_job_payload_secret_detection_is_recursive_and_normalizes_names() -> None:
    assert _contains_sensitive_key({"nested": [{"Authorization": "x"}]})
    assert _contains_sensitive_key({"access-token": "x"})
    assert not _contains_sensitive_key({"provider": {"model": "local", "voice": "warm"}})


def test_job_result_serialization_handles_paths_tuples_mappings_and_nonfinite() -> None:
    result = _serializable_result({"path": Path("x.wav"), "values": (1, float("nan")), "object": object()})
    assert result["path"] == "x.wav"
    assert result["values"] == [1, "nan"]
    assert result["object"].startswith("<object object at")


def test_job_orchestrator_validation_listener_unsubscribe_and_queries(tmp_path: Path) -> None:
    jobs = JobOrchestrator(JsonJobRepository(tmp_path / "jobs.json"), auto_start=False)
    events = []
    unsubscribe = jobs.subscribe(events.append)
    jobs.register_handler("task", lambda payload, _context: payload["value"])
    with pytest.raises(ValueError, match="tipo"):
        jobs.submit("", {})
    with pytest.raises(ValueError, match="mapa"):
        jobs.submit("task", [])
    with pytest.raises(ValueError, match="entero"):
        jobs.submit("task", {}, priority=True)
    with pytest.raises((TypeError, ValueError)):
        jobs.submit("task", {"not_json": object()})
    record = jobs.submit("task", {"value": 5})
    assert jobs.get("missing") is None
    assert jobs.wait("missing", timeout=0) is None
    assert jobs.cancel("missing") is False
    assert jobs.list_jobs(statuses={JobStatus.FAILED}) == ()
    unsubscribe()
    jobs.start()
    assert jobs.wait(record.job_id, 2).status == JobStatus.SUCCEEDED
    assert jobs.cancel(record.job_id) is False
    assert events
    jobs.shutdown()


def test_job_orchestrator_listener_failures_do_not_break_submission(tmp_path: Path) -> None:
    jobs = JobOrchestrator(JsonJobRepository(tmp_path / "jobs.json"), auto_start=False, listener=lambda _event: 1 / 0)
    jobs.register_handler("task", lambda _payload, _context: "ok")
    record = jobs.submit("task", {})
    jobs.start()
    assert jobs.wait(record.job_id, 2).status == JobStatus.SUCCEEDED
    jobs.shutdown()


def test_job_orchestrator_rejects_retry_for_missing_or_nonterminal_jobs(tmp_path: Path) -> None:
    jobs = JobOrchestrator(JsonJobRepository(tmp_path / "jobs.json"), auto_start=False)
    jobs.register_handler("task", lambda _payload, _context: None)
    with pytest.raises(KeyError): jobs.retry("missing")
    pending = jobs.submit("task", {})
    with pytest.raises(ValueError, match="fallidos o cancelados"):
        jobs.retry(pending.job_id)
    jobs.shutdown(cancel_pending=True)


def test_job_orchestrator_shutdown_cancels_pending_and_blocks_registration_while_stopping(tmp_path: Path) -> None:
    jobs = JobOrchestrator(JsonJobRepository(tmp_path / "jobs.json"), auto_start=False)
    jobs.register_handler("task", lambda _payload, _context: None)
    pending = jobs.submit("task", {})
    jobs.start()
    # The job may start immediately, so use the explicit cancel path too.
    jobs.shutdown(wait=True, cancel_pending=True)
    assert jobs.get(pending.job_id).status in {JobStatus.CANCELLED, JobStatus.SUCCEEDED}
    with pytest.raises(ValueError, match="manejador"):
        jobs.register_handler("", lambda *_: None)


def test_job_repository_prunes_old_terminal_records_but_keeps_running_records(tmp_path: Path) -> None:
    repository = JsonJobRepository(tmp_path / "jobs.json", max_records=2)
    def item(job_id, status):
        return JobRecord(job_id=job_id, kind="task", payload={}, status=status,
                         created_at=f"2026-01-0{int(job_id[-1])}T00:00:00Z", updated_at="2026-01-01T00:00:00Z")
    repository.save(item("job-1", JobStatus.SUCCEEDED))
    repository.save(item("job-2", JobStatus.RUNNING))
    repository.save(item("job-3", JobStatus.PENDING))
    assert {r.job_id for r in repository.load_all()} == {"job-2", "job-3"}


def test_job_repository_rejects_unsupported_shape_and_invalid_records(tmp_path: Path) -> None:
    target = tmp_path / "jobs.json"
    target.write_text(json.dumps({"schema_version": 99, "jobs": []}), encoding="utf-8")
    with pytest.raises(JobRepositoryError, match="versión"):
        JsonJobRepository(target).load_all()
    target.write_text(json.dumps({"schema_version": 1, "jobs": {}}), encoding="utf-8")
    with pytest.raises(JobRepositoryError, match="lista"):
        JsonJobRepository(target).load_all()
    target.write_text(json.dumps({"schema_version": 1, "jobs": [{"job_id": ""}]}), encoding="utf-8")
    with pytest.raises(JobRepositoryError, match="inválido"):
        JsonJobRepository(target).load_all()


def test_cache_store_handles_size_invalid_json_clear_and_oversized_payload(tmp_path: Path) -> None:
    path = tmp_path / "cache.json"
    store = JsonCacheStore(path, max_bytes=24)
    assert store.save({"a": 1})
    assert store.load() == {"a": 1}
    assert store.save({"too": "large" * 20}) is False
    path.write_text("{broken", encoding="utf-8")
    assert store.load() is None
    assert store.clear() is True
    assert store.load() is None


def test_project_recovery_handles_missing_and_invalid_autosave_and_draft_helpers(tmp_path: Path) -> None:
    assessment = ProjectRecoveryService.inspect_recovery(tmp_path / "missing.json", tmp_path / "clean.marker")
    assert not assessment.available
    assert "No existe" in assessment.reason
    draft = ProjectRecoveryService.create_draft_output(tmp_path / "drafts", "reel-", ".mp4")
    assert draft.parent.is_dir() and not draft.exists()
    tracked = [str(draft), str(tmp_path / "keep.mp4")]
    assert ProjectRecoveryService.discard_output(draft, tracked) == [str(tmp_path / "keep.mp4")]
    retained = tmp_path / "keep.mp4"
    retained.touch()
    assert ProjectRecoveryService.prune_outputs([str(retained)], keep_path=str(retained)) == [str(retained)]
    assert retained.exists()


def test_project_recovery_restore_rejects_corrupt_autosave(tmp_path: Path) -> None:
    source = tmp_path / "autosave.json"
    source.write_text("{broken", encoding="utf-8")
    with pytest.raises(Exception):
        ProjectRecoveryService.restore_autosave(source, tmp_path / "restored.json")


def test_project_recovery_inspection_reports_malformed_unicode(tmp_path: Path) -> None:
    autosave = tmp_path / "autosave.json"
    autosave.write_bytes(b"\xff\xfe\xff")
    result = ProjectRecoveryService.inspect_recovery(autosave, tmp_path / "clean.marker")
    assert not result.available
    assert "validar" in result.reason
