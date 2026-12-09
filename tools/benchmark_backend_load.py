#!/usr/bin/env python3
"""Mide carga sintética de persistencia y concurrencia; no carga modelos de IA."""
from __future__ import annotations

import argparse
import json
import tempfile
import time
import tracemalloc
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE_ROOT = ROOT / "src"
import sys
sys.path.insert(0, str(SOURCE_ROOT))

from riluma_backend.infrastructure.json_project_repository import JsonProjectRepository  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--operations", type=int, default=250)
    parser.add_argument("--workers", type=int, default=8)
    args = parser.parse_args()
    if args.operations < 1 or args.workers < 1:
        parser.error("--operations y --workers deben ser positivos.")

    repository = JsonProjectRepository()
    with tempfile.TemporaryDirectory(prefix="riluma-backend-bench-") as directory:
        target = Path(directory) / "load-test.riluma.json"
        payload = {
            "format": "riluma-project", "schema_version": 1,
            "project_name": "Benchmark", "paths": {"clips": [f"clip-{i}.mp4" for i in range(25)]},
            "options": {"shot_duration": 4.0}, "generation": {}, "clip_trims": {},
        }

        def save_and_load(index: int) -> int:
            candidate = dict(payload)
            candidate["project_name"] = f"Benchmark {index}"
            repository.save(target, candidate)
            return int(repository.load(target)["document_revision"])

        tracemalloc.start()
        started = time.perf_counter()
        with ThreadPoolExecutor(max_workers=args.workers) as executor:
            revisions = list(executor.map(save_and_load, range(args.operations)))
        elapsed = max(0.000001, time.perf_counter() - started)
        _current, peak_bytes = tracemalloc.get_traced_memory()
        tracemalloc.stop()
        final_document = repository.load(target)

    print(json.dumps({
        "benchmark": "json-project-concurrent-persistence",
        "operations": args.operations,
        "workers": args.workers,
        "elapsed_seconds": round(elapsed, 4),
        "operations_per_second": round(args.operations / elapsed, 2),
        "peak_traced_memory_bytes": peak_bytes,
        "final_revision": final_document["document_revision"],
        "observed_revision_max": max(revisions, default=0),
        "note": "Carga sintética de persistencia; no representa el rendimiento de inferencia de Whisper o CLIP.",
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
