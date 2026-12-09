from __future__ import annotations

import pytest

import torch_runtime


@pytest.mark.parametrize(
    ("cpu_count", "expected"),
    [(1, 1), (2, 1), (4, 2), (8, 4), (64, 4)],
)
def test_torch_thread_budget_scales_with_cpu_affinity(monkeypatch, cpu_count, expected) -> None:
    monkeypatch.delenv("RILUMA_TORCH_THREADS", raising=False)
    monkeypatch.setattr(torch_runtime.os, "sched_getaffinity", lambda _pid: set(range(cpu_count)), raising=False)
    assert torch_runtime.resolve_torch_cpu_threads() == expected


def test_torch_thread_budget_uses_cpu_count_fallback(monkeypatch) -> None:
    monkeypatch.delenv("RILUMA_TORCH_THREADS", raising=False)

    def unsupported(_pid):
        raise OSError("affinity unavailable")

    monkeypatch.setattr(torch_runtime.os, "sched_getaffinity", unsupported, raising=False)
    monkeypatch.setattr(torch_runtime.os, "cpu_count", lambda: 8)
    assert torch_runtime.resolve_torch_cpu_threads() == 4


@pytest.mark.parametrize("value", ["0", "33", "many", "2.5"])
def test_torch_thread_budget_rejects_invalid_override(monkeypatch, value) -> None:
    monkeypatch.setenv("RILUMA_TORCH_THREADS", value)
    with pytest.raises(RuntimeError, match="RILUMA_TORCH_THREADS"):
        torch_runtime.resolve_torch_cpu_threads()


def test_torch_thread_budget_accepts_explicit_override(monkeypatch) -> None:
    monkeypatch.setenv("RILUMA_TORCH_THREADS", "3")
    assert torch_runtime.resolve_torch_cpu_threads() == 3


def test_configure_torch_runtime_applies_thread_limits_once(monkeypatch) -> None:
    monkeypatch.setenv("RILUMA_TORCH_THREADS", "2")

    class FakeTorch:
        def __init__(self):
            self.threads = 8
            self.intra_calls = []
            self.inter_calls = []

        def set_num_threads(self, value):
            self.intra_calls.append(value)
            self.threads = value

        def get_num_threads(self):
            return self.threads

        def set_num_interop_threads(self, value):
            self.inter_calls.append(value)

    fake_torch = FakeTorch()
    assert torch_runtime.configure_torch_cpu_runtime(fake_torch) == 2
    assert torch_runtime.configure_torch_cpu_runtime(fake_torch) == 2
    assert fake_torch.intra_calls == [2]
    assert fake_torch.inter_calls == [1]


def test_configure_torch_runtime_tolerates_late_interop_configuration(monkeypatch) -> None:
    monkeypatch.setenv("RILUMA_TORCH_THREADS", "1")

    class FakeTorch:
        def set_num_threads(self, _value):
            pass

        def get_num_threads(self):
            return 1

        def set_num_interop_threads(self, _value):
            raise RuntimeError("parallel work already started")

    assert torch_runtime.configure_torch_cpu_runtime(FakeTorch()) == 1
