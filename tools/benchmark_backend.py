#!/usr/bin/env python3
"""Caracteriza el coste de persistencia con escrituras concurrentes, sin umbrales frágiles."""
from __future__ import annotations

import argparse
import json
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from riluma_backend.domain.models import ProjectSnapshot
from riluma_backend.infrastructure.json_project_repository import JsonProjectRepository


def run_benchmark(job_count: int, worker_count: int) -> dict[str, float | int]:
    repository = JsonProjectRepository()
    payload = ProjectSnapshot(
        "Benchmark", {"clips": [f"clip-{index:04d}.mp4" for index in range(200)]},
        {"subtitle_style": "Karaoke", "music_volume": 0.12},
        {"fixture": "synthetic"},
    ).to_payload()
    with tempfile.TemporaryDirectory(prefix="riluma-benchmark-") as directory:
        root = Path(directory)
        started = time.perf_counter()

        def save(index: int) -> None:
            repository.save(root / f"project-{index:05d}.json", payload)

        with ThreadPoolExecutor(max_workers=worker_count) as executor:
            list(executor.map(save, range(job_count)))
        elapsed = max(0.000001, time.perf_counter() - started)
        files = list(root.glob("project-*.json"))
        return {
            "jobs": job_count,
            "workers": worker_count,
            "files_written": len(files),
            "elapsed_seconds": round(elapsed, 6),
            "operations_per_second": round(len(files) / elapsed, 2),
        }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--jobs", type=int, default=100)
    parser.add_argument("--workers", type=int, default=4)
    args = parser.parse_args()
    if args.jobs < 1 or args.workers < 1:
        parser.error("--jobs y --workers deben ser al menos uno")
    print(json.dumps(run_benchmark(args.jobs, args.workers), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
