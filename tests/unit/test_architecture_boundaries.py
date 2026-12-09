from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LAYERS = ROOT / "src" / "riluma_backend"
FORBIDDEN_APPLICATION_ROOTS = {
    "media_runtime", "transcription", "semantic_montage",
    "reel_core", "subprocess", "torch", "transformers", "av",
}


def imported_roots(source: Path) -> set[str]:
    tree = ast.parse(source.read_text(encoding="utf-8"), filename=str(source))
    roots: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            roots.update(alias.name.split(".", 1)[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            roots.add(node.module.split(".", 1)[0])
    return roots


def test_domain_has_no_infrastructure_or_framework_imports() -> None:
    domain_files = list((LAYERS / "domain").rglob("*.py"))
    assert domain_files
    for source in domain_files:
        assert not (imported_roots(source) & FORBIDDEN_APPLICATION_ROOTS), source


def test_application_depends_on_domain_and_ports_not_legacy_engines() -> None:
    application_files = list((LAYERS / "application").rglob("*.py"))
    assert application_files
    for source in application_files:
        assert not (imported_roots(source) & FORBIDDEN_APPLICATION_ROOTS), source


def test_infrastructure_is_the_only_layer_that_imports_legacy_engines() -> None:
    infrastructure = LAYERS / "infrastructure" / "adapters.py"
    imports = imported_roots(infrastructure)
    assert {"media_runtime", "transcription", "semantic_montage", "reel_core"}.issubset(imports)


def test_importing_domain_does_not_load_infrastructure_adapters() -> None:
    import os
    import subprocess
    import sys

    environment = dict(os.environ)
    environment["PYTHONPATH"] = str(ROOT / "src")
    result = subprocess.run(
        [sys.executable, "-c",
         "import sys; import riluma_backend.domain.models; "
         "assert 'riluma_backend.infrastructure.adapters' not in sys.modules"],
        capture_output=True, text=True, env=environment, timeout=10,
    )
    assert result.returncode == 0, result.stderr
