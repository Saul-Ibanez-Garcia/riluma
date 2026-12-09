from pathlib import Path

try:
    import tomllib
except ModuleNotFoundError:  # Python 3.10: tomllib forma parte de la biblioteca estándar desde 3.11.
    import tomli as tomllib


def test_every_top_level_backend_module_is_declared_for_wheel_packaging() -> None:
    root = Path(__file__).resolve().parents[2]
    manifest = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))
    declared = set(manifest["tool"]["setuptools"]["py-modules"])
    source_modules = {
        path.stem for path in (root / "src").glob("*.py")
        if path.name != "__init__.py"
    }
    assert source_modules == declared
