from __future__ import annotations

import json
import threading
import time
from pathlib import Path

import pytest

from riluma_backend.application.job_orchestrator import (
    JobCancelled, JobHandlerNotRegistered, JobOrchestrator,
)
from riluma_backend.domain.job_models import JobRecord, JobStatus
from riluma_backend.infrastructure.json_job_repository import (
    JobRepositoryError, JsonJobRepository,
)


def make_job(job_id: str, status: JobStatus = JobStatus.PENDING) -> JobRecord:
    return JobRecord(
        job_id=job_id, kind="unit", payload={"value": job_id}, status=status,
        created_at="2026-01-01T00:00:00Z", updated_at="2026-01-01T00:00:00Z",
    )


def test_job_record_round_trip_and_status_terminality() -> None:
    original = make_job("job-1", JobStatus.SUCCEEDED)
    restored = JobRecord.from_dict(original.to_dict())
    assert restored == original
    assert restored.status.terminal
    assert not JobStatus.RUNNING.terminal


def test_job_record_rejects_invalid_identity_priority_and_progress() -> None:
    with pytest.raises(ValueError, match="identificador"):
        JobRecord(job_id="", kind="task", payload={})
    with pytest.raises(ValueError, match="prioridad"):
        JobRecord(job_id="x", kind="task", payload={}, priority=True)
    with pytest.raises(ValueError, match="progreso"):
        JobRecord(job_id="x", kind="task", payload={}, progress=101)


def test_json_job_repository_persists_and_loads_records(tmp_path: Path) -> None:
    repository = JsonJobRepository(tmp_path / "jobs.json")
    record = make_job("job-a")
    repository.save(record)
    assert repository.load_all() == (record,)
    assert json.loads((tmp_path / "jobs.json").read_text())["schema_version"] == 1


def test_json_job_repository_refuses_corrupt_store(tmp_path: Path) -> None:
    target = tmp_path / "jobs.json"
    target.write_text("{invalid", encoding="utf-8")
    with pytest.raises(JobRepositoryError, match="No se pudo leer"):
        JsonJobRepository(target).load_all()


def test_job_orchestrator_executes_job_and_persists_progress(tmp_path: Path) -> None:
    events = []
    repository = JsonJobRepository(tmp_path / "jobs.json")
    jobs = JobOrchestrator(repository, max_workers=1, listener=events.append)
    jobs.register_handler("sum", lambda payload, context: (context.report_progress(60, "Calculando"), sum(payload["values"]))[1])

    submitted = jobs.submit("sum", {"values": [2, 3]})
    completed = jobs.wait(submitted.job_id, timeout=2)
    jobs.shutdown()

    assert completed is not None
    assert completed.status == JobStatus.SUCCEEDED
    assert completed.result == 5
    assert completed.progress == 100
    assert any(event.event == "progress" for event in events)
    assert JsonJobRepository(tmp_path / "jobs.json").load_all()[0].result == 5


def test_job_orchestrator_respects_priority_before_start(tmp_path: Path) -> None:
    order = []
    jobs = JobOrchestrator(JsonJobRepository(tmp_path / "jobs.json"), max_workers=1, auto_start=False)
    jobs.register_handler("ordered", lambda payload, _context: order.append(payload["name"]))
    low = jobs.submit("ordered", {"name": "low"}, priority=0)
    high = jobs.submit("ordered", {"name": "high"}, priority=10)

    jobs.start()
    assert jobs.wait(high.job_id, timeout=2).status == JobStatus.SUCCEEDED
    assert jobs.wait(low.job_id, timeout=2).status == JobStatus.SUCCEEDED
    jobs.shutdown()
    assert order == ["high", "low"]


def test_job_orchestrator_cancels_pending_work(tmp_path: Path) -> None:
    jobs = JobOrchestrator(JsonJobRepository(tmp_path / "jobs.json"), auto_start=False)
    calls = []
    jobs.register_handler("task", lambda payload, _context: calls.append(payload))
    record = jobs.submit("task", {"item": 1})

    assert jobs.cancel(record.job_id)
    assert jobs.get(record.job_id).status == JobStatus.CANCELLED
    jobs.start()
    time.sleep(0.05)
    jobs.shutdown()
    assert calls == []


def test_job_orchestrator_cancels_running_work(tmp_path: Path) -> None:
    started = threading.Event()
    jobs = JobOrchestrator(JsonJobRepository(tmp_path / "jobs.json"), max_workers=1)

    def handler(_payload, context):
        started.set()
        while True:
            context.check_cancelled()
            time.sleep(0.005)

    jobs.register_handler("long", handler)
    record = jobs.submit("long", {})
    assert started.wait(timeout=2)
    assert jobs.cancel(record.job_id)
    assert jobs.wait(record.job_id, timeout=2).status == JobStatus.CANCELLED
    jobs.shutdown()


def test_job_orchestrator_recovers_interrupted_jobs(tmp_path: Path) -> None:
    repository = JsonJobRepository(tmp_path / "jobs.json")
    repository.save(make_job("interrupted", JobStatus.RUNNING))
    jobs = JobOrchestrator(repository, auto_start=False)
    restored = jobs.get("interrupted")
    assert restored.status == JobStatus.PENDING
    assert "interrumpió" in restored.message

    jobs.register_handler("unit", lambda payload, _context: payload["value"])
    jobs.start()
    assert jobs.wait("interrupted", timeout=2).status == JobStatus.SUCCEEDED
    jobs.shutdown()


def test_job_orchestrator_retries_failed_jobs_as_new_records(tmp_path: Path) -> None:
    jobs = JobOrchestrator(JsonJobRepository(tmp_path / "jobs.json"), max_workers=1)
    jobs.register_handler("sometimes", lambda payload, _context: (_ for _ in ()).throw(RuntimeError("boom")) if payload["fail"] else "ok")
    failed = jobs.submit("sometimes", {"fail": True})
    assert jobs.wait(failed.job_id, timeout=2).status == JobStatus.FAILED
    retried = jobs.retry(failed.job_id)
    assert retried.job_id != failed.job_id
    assert retried.status == JobStatus.PENDING
    jobs.shutdown(cancel_pending=True)


def test_job_orchestrator_rejects_unregistered_and_secret_payloads(tmp_path: Path) -> None:
    jobs = JobOrchestrator(JsonJobRepository(tmp_path / "jobs.json"), auto_start=False)
    with pytest.raises(JobHandlerNotRegistered):
        jobs.submit("unknown", {})
    jobs.register_handler("safe", lambda _payload, _context: None)
    with pytest.raises(ValueError, match="secretos"):
        jobs.submit("safe", {"provider": {"api_key": "must-not-persist"}})
    with pytest.raises(ValueError):
        jobs.submit("safe", {"invalid": float("nan")})
    jobs.shutdown()


def test_job_orchestrator_notifies_logs_without_persisting_credentials(tmp_path: Path) -> None:
    events = []
    jobs = JobOrchestrator(JsonJobRepository(tmp_path / "jobs.json"), listener=events.append)
    jobs.register_handler("logged", lambda _payload, context: (context.log("fase 1"), "ok")[1])
    record = jobs.submit("logged", {})
    completed = jobs.wait(record.job_id, timeout=2)
    jobs.shutdown()
    assert completed.status == JobStatus.SUCCEEDED
    assert any(event.event == "log" and event.detail == "fase 1" for event in events)


def test_runtime_registers_builtin_job_handlers(tmp_path: Path) -> None:
    from riluma_backend import build_backend_runtime

    runtime = build_backend_runtime(tmp_path / "runtime-jobs.json")
    expected = {
        "probe_media", "transcribe_narration", "analyze_semantic_montage",
        "render_project", "plan_scene_montage", "save_project", "load_project",
    }
    assert expected.issubset(runtime.jobs._handlers)
    runtime.shutdown()
