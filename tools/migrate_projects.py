#!/usr/bin/env python3
"""Inspecciona o migra documentos de proyecto Riluma con copia de seguridad."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE_ROOT = ROOT / "src"
sys.path.insert(0, str(SOURCE_ROOT))

from riluma_backend.infrastructure.json_project_repository import (  # noqa: E402
    JsonProjectRepository, ProjectStorageError, PROJECT_SCHEMA_VERSION,
)


def find_project_files(root: Path, patterns: tuple[str, ...]) -> list[Path]:
    found: set[Path] = set()
    for pattern in patterns:
        found.update(path for path in root.rglob(pattern) if path.is_file())
    return sorted(found)


def inspect_file(repository: JsonProjectRepository, path: Path) -> dict[str, object]:
    try:
        import json as json_module
        raw = json_module.loads(path.read_text(encoding="utf-8"))
        version = raw.get("schema_version") if isinstance(raw, dict) else None
        migrated = repository.load(path)
        return {
            "path": str(path), "status": "current" if version == PROJECT_SCHEMA_VERSION else "migration_available",
            "from_version": version, "to_version": migrated.get("schema_version"),
            "project_name": migrated.get("project_name", ""),
        }
    except (OSError, UnicodeError, json.JSONDecodeError, ProjectStorageError, TypeError) as exc:
        return {"path": str(path), "status": "invalid", "error": f"{type(exc).__name__}: {exc}"}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path, help="Carpeta que contiene proyectos Riluma")
    parser.add_argument("--apply", action="store_true", help="Aplica las migraciones (por defecto solo inspecciona)")
    parser.add_argument("--no-backup", action="store_true", help="No crea .vN.bak (no recomendado)")
    parser.add_argument(
        "--patterns", nargs="+", default=("Proyecto.riluma.json", "session_autosave.json"),
        help="Patrones de archivo a buscar recursivamente",
    )
    args = parser.parse_args()

    root = args.root.expanduser().resolve(strict=False)
    if not root.is_dir():
        parser.error(f"La carpeta no existe: {root}")

    repository = JsonProjectRepository()
    report: list[dict[str, object]] = []
    failures = 0
    for path in find_project_files(root, tuple(args.patterns)):
        result = inspect_file(repository, path)
        if result["status"] == "invalid":
            failures += 1
        elif args.apply and result["status"] == "migration_available":
            try:
                migration = repository.migrate_file(path, create_backup=not args.no_backup)
                result.update({
                    "status": "migrated", "backup": str(migration.backup_path or ""),
                })
            except ProjectStorageError as exc:
                result.update({"status": "failed", "error": str(exc)})
                failures += 1
        report.append(result)

    print(json.dumps({
        "root": str(root), "apply": args.apply,
        "current_schema_version": PROJECT_SCHEMA_VERSION,
        "documents_found": len(report), "failures": failures,
        "documents": report,
    }, ensure_ascii=False, indent=2))
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
