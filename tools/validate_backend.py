#!/usr/bin/env python3
"""Validación estática de la distribución backend-only de Riluma."""
from __future__ import annotations

import argparse
import ast
import compileall
import importlib
import os
import struct
import sys
import tempfile
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE_ROOT = ROOT / "src"
FORBIDDEN_IMPORT_ROOTS = {"PySide6", "PyQt5", "PyQt6", "PySide2"}
FORBIDDEN_PATH_PARTS = {"qml", "branding"}
OPTIONAL_UI_DIRS = {"riluma_desktop"}


def find_forbidden_ui_references() -> list[str]:
    problems: list[str] = []
    for source in SOURCE_ROOT.rglob("*.py"):
        if OPTIONAL_UI_DIRS.intersection(source.relative_to(SOURCE_ROOT).parts):
            continue  # La UI opcional vive fuera del backend y requiere el extra [desktop].
        try:
            tree = ast.parse(source.read_text(encoding="utf-8"), filename=str(source))
        except (OSError, SyntaxError) as exc:
            problems.append(f"No se pudo analizar {source.relative_to(ROOT)}: {exc}")
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name.split(".", 1)[0] in FORBIDDEN_IMPORT_ROOTS:
                        problems.append(f"Import de interfaz en {source.relative_to(ROOT)}: {alias.name}")
            elif isinstance(node, ast.ImportFrom):
                module = node.module or ""
                if module.split(".", 1)[0] in FORBIDDEN_IMPORT_ROOTS:
                    problems.append(f"Import de interfaz en {source.relative_to(ROOT)}: {module}")
    for path in ROOT.rglob("*"):
        if not path.is_file():
            continue
        rel_parts = set(path.relative_to(ROOT).parts)
        if rel_parts & FORBIDDEN_PATH_PARTS:
            problems.append(f"Recurso de interfaz presente: {path.relative_to(ROOT)}")
        suffix = path.suffix.lower()
        relative_parts = path.relative_to(ROOT).parts
        is_packaging_launcher = (
            suffix == ".desktop"
            and len(relative_parts) >= 3
            and relative_parts[0] == "packaging"
            and relative_parts[1] == "linux"
        )
        if suffix == ".qml" or (suffix == ".desktop" and not is_packaging_launcher):
            problems.append(f"Archivo de interfaz presente: {path.relative_to(ROOT)}")
    return problems


def run_pyav_self_test() -> None:
    import av

    descriptor, temporary_name = tempfile.mkstemp(suffix=".wav", prefix="riluma-pyav-check-")
    os.close(descriptor)
    temporary_path = Path(temporary_name)
    try:
        with wave.open(str(temporary_path), "wb") as wav_file:
            wav_file.setnchannels(1)
            wav_file.setsampwidth(2)
            wav_file.setframerate(8000)
            wav_file.writeframes(struct.pack("<h", 0) * 800)
        with av.open(str(temporary_path), mode="r", metadata_errors="ignore") as container:
            if not any(getattr(stream, "type", None) == "audio" for stream in container.streams):
                raise RuntimeError("PyAV abrió el WAV de prueba, pero no encontró una pista de audio.")
        print(f"PYAV_SELF_TEST_OK: av {getattr(av, '__version__', 'desconocido')}")
    finally:
        temporary_path.unlink(missing_ok=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pyav-self-test", action="store_true", help="Ejecuta además una prueba real de PyAV.")
    args = parser.parse_args()

    if not compileall.compile_dir(str(SOURCE_ROOT), quiet=1, force=True):
        print("BACKEND_VALIDATION_FAIL: error de sintaxis Python.", file=sys.stderr)
        return 1

    problems = find_forbidden_ui_references()
    if problems:
        for problem in problems:
            print(problem, file=sys.stderr)
        print("BACKEND_VALIDATION_FAIL: aún hay referencias o recursos de interfaz.", file=sys.stderr)
        return 2

    required_modules = (
        "reel_core.py",
        "reel_render_pipeline.py",
        "editorial_autorepair.py",
        "editorial_improvement_loop.py",
        "transcription.py",
        "project_service.py",
        "generation_service.py",
        "scene_director.py",
        "subject_tracking.py",
        "action_story_director.py",
        "intelligent_composition.py",
        "reel_evaluator.py",
        "riluma_backend/domain/models.py",
        "riluma_backend/domain/scene_models.py",
        "riluma_backend/application/ports.py",
        "riluma_backend/infrastructure/cache_store.py",
        "riluma_backend/infrastructure/project_migrations.py",
        "riluma_backend/infrastructure/composition.py",
    )
    missing = [name for name in required_modules if not (SOURCE_ROOT / name).is_file()]
    if missing:
        print("Módulos esenciales ausentes: " + ", ".join(missing), file=sys.stderr)
        return 3

    for tool_name in (
        "benchmark_models.py", "benchmark_backend_load.py", "benchmark_motion_tracking.py",
        "migrate_projects.py",
    ):
        if not (ROOT / "tools" / tool_name).is_file():
            print(f"Falta la herramienta tools/{tool_name}.", file=sys.stderr)
            return 3

    module_names = []
    for source in SOURCE_ROOT.rglob("*.py"):
        relative = source.relative_to(SOURCE_ROOT)
        if OPTIONAL_UI_DIRS.intersection(relative.parts):
            continue
        parts = list(relative.parts)
        if parts[-1] == "__init__.py":
            parts = parts[:-1]
        else:
            parts[-1] = source.stem
        if parts:
            module_names.append(".".join(parts))
    module_names = sorted(set(module_names), key=lambda item: (item.count("."), item))
    sys.path.insert(0, str(SOURCE_ROOT))
    import_errors: list[str] = []
    for module_name in module_names:
        try:
            importlib.import_module(module_name)
        except Exception as exc:
            import_errors.append(f"{module_name}: {type(exc).__name__}: {exc}")
    if import_errors:
        for error in import_errors:
            print(f"Error de importación: {error}", file=sys.stderr)
        print("BACKEND_VALIDATION_FAIL: hay módulos que no se pueden importar.", file=sys.stderr)
        return 5

    print(
        f"BACKEND_VALIDATION_OK: {len(module_names)} módulos compilados e importados; "
        "sin dependencias Qt en el backend (UI de escritorio opcional en riluma_desktop)."
    )
    if args.pyav_self_test:
        try:
            run_pyav_self_test()
        except Exception as exc:
            print(f"PYAV_SELF_TEST_FAIL: {type(exc).__name__}: {exc}", file=sys.stderr)
            return 4
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
