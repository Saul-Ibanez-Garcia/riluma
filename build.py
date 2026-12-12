#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Compila Riluma Desktop con AutoDirector y CLIP activados por defecto.

Uso habitual (incluye Torch CPU, Transformers y pesos CLIP verificados):
    python build.py
    python build.py --ffmpeg-dir C:\\ffmpeg\\bin
    python build.py --run-tests

Versión ligera, sin coincidencia semántica CLIP:
    python build.py --no-ai

El primer uso crea .build_env y .build_assets. El modelo CLIP se descarga una
sola vez y se incorpora a la distribución para que AutoDirector funcione sin
pasos manuales en el equipo de destino.
"""
from __future__ import annotations

import argparse
import os
import shutil
import shlex
import subprocess
import sys
import venv
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DEFAULT_NAME = "Riluma"
CLIP_MODEL_RELATIVE = Path("models") / "clip-vit-base-patch32"
SUBJECT_MODEL_RELATIVE = Path("models") / "yolos-tiny"

# QtNetwork no se utiliza en la interfaz de Riluma. Su hook de PyInstaller
# intenta cargar bibliotecas GSSAPI opcionales que no forman parte del runtime
# Freedesktop mínimo. QtCore, QtGui y QtWidgets se detectan por sus imports reales.
PYINSTALLER_EXCLUDED_MODULES = ("PySide6.QtNetwork",)
WHISPER_MODEL_RELATIVE = Path("models") / "whisper-medium"
DESKTOP_ASSETS = ROOT / "src" / "riluma_desktop" / "assets"
APP_ICON_PNG = DESKTOP_ASSETS / "riluma_icon.png"
APP_ICON_SVG = DESKTOP_ASSETS / "riluma_icon.svg"
DEFAULT_WINDOWS_ICON = DESKTOP_ASSETS / "riluma_icon.ico"
AI_REQUIREMENTS = ROOT / "requirements-ai.txt"
CLIP_INSTALLER = ROOT / "tools" / "install_clip_model.py"
SUBJECT_MODEL_INSTALLER = ROOT / "tools" / "install_subject_model.py"
WHISPER_MODEL_INSTALLER = ROOT / "tools" / "install_whisper_model.py"
PYTORCH_CPU_INDEX = "https://download.pytorch.org/whl/cpu"
PYPI_INDEX = "https://pypi.org/simple"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Construye Riluma Desktop. AutoDirector con IA local y modelo CLIP "
            "se incluyen automáticamente por defecto."
        )
    )
    parser.add_argument("--name", default=DEFAULT_NAME, help="Nombre del ejecutable (predeterminado: Riluma).")
    parser.add_argument("--onefile", action="store_true", help="Genera un único ejecutable; el arranque será más lento y el archivo será muy grande.")
    parser.add_argument("--no-ai", action="store_true", help="Compila una edición ligera sin Torch/Transformers ni modelo CLIP. AutoDirector usará el montaje automático convencional.")
    parser.add_argument("--include-ai", action="store_true", help="Compatibilidad: la IA ya se incluye por defecto; esta opción no es necesaria.")
    parser.add_argument("--model-dir", type=Path, help="Carpeta CLIP existente que se verificará y empaquetará. Por defecto se usa .build_assets/models/clip-vit-base-patch32.")
    parser.add_argument("--subject-model-dir", type=Path, help="Carpeta YOLOS-tiny existente para seguimiento de personas/objetos. Por defecto se usa .build_assets/models/yolos-tiny.")
    parser.add_argument("--whisper-model-dir", type=Path, help="Carpeta local de Whisper Medium en formato CTranslate2. Por defecto se prepara en .build_assets/models/whisper-medium.")
    parser.add_argument("--ffmpeg-dir", type=Path, help="Carpeta que contiene ffmpeg y ffprobe para incorporarlos a la distribución.")
    parser.add_argument("--icon", type=Path, help="Icono nativo personalizado; por defecto Windows utiliza el icono Riluma incluido.")
    parser.add_argument("--venv-dir", type=Path, default=ROOT / ".build_env", help="Entorno virtual usado para compilar.")
    parser.add_argument("--skip-install", action="store_true", help="No instala dependencias; el Python actual debe tener todas las dependencias de compilación.")
    parser.add_argument("--run-tests", action="store_true", help="Ejecuta la suite de pruebas antes de compilar.")
    parser.add_argument("--keep-build", action="store_true", help="Conserva los directorios temporales de PyInstaller.")
    return parser.parse_args()


def run(command: list[str], *, cwd: Path = ROOT) -> None:
    print("\n> " + shlex.join(command), flush=True)
    subprocess.run(command, cwd=cwd, check=True)


def venv_python(venv_dir: Path) -> Path:
    if os.name == "nt":
        return venv_dir / "Scripts" / "python.exe"
    return venv_dir / "bin" / "python"


def _install_ai_dependencies(python_path: Path) -> None:
    """Instala Torch CPU desde PyTorch y el resto del stack desde PyPI.

    Se separan los índices para impedir que pip mezcle un wheel CUDA/PyPI con
    los wheels CPU oficiales. Se deja que pip elija la versión más reciente
    compatible con el Python y la plataforma del equipo (incluido Python 3.14).
    """
    if not AI_REQUIREMENTS.is_file():
        raise SystemExit(f"ERROR: no se encuentra el archivo de dependencias de IA: {AI_REQUIREMENTS}")
    if sys.platform == "darwin":
        print("\nInstalando PyTorch para macOS desde PyPI…", flush=True)
        print("En Apple Silicon se habilitará MPS cuando el equipo y macOS sean compatibles.", flush=True)
        run([
            str(python_path), "-m", "pip", "install", "--no-cache-dir", "--upgrade",
            "--only-binary=:all:", "--index-url", PYPI_INDEX,
            "torch>=2.9,<3",
        ])
    else:
        print("\nInstalando PyTorch CPU desde el índice oficial…", flush=True)
        print("Pip elegirá la versión CPU más reciente compatible con este Python.", flush=True)
        run([
            str(python_path), "-m", "pip", "install", "--no-cache-dir", "--upgrade",
            "--only-binary=:all:", "--index-url", PYTORCH_CPU_INDEX,
            "torch>=2.9,<3",
        ])
    _verify_cpu_torch(python_path)

    print("\nInstalando Transformers y dependencias de AutoDirector desde PyPI…", flush=True)
    run([
        str(python_path), "-m", "pip", "install", "--no-cache-dir",
        "--index-url", PYPI_INDEX,
        "-r", str(AI_REQUIREMENTS),
    ])
    _verify_cpu_torch(python_path)


def _verify_cpu_torch(python_path: Path) -> None:
    """Detiene la compilación si Torch no es CPU o no cumple el mínimo."""
    check = (
        "import sys, torch; "
        "from packaging.version import Version; "
        "version=Version(torch.__version__.split('+', 1)[0]); "
        "is_cpu=(torch.version.cuda is None and getattr(torch.version, 'hip', None) is None); "
        "mps=(hasattr(torch.backends, 'mps') and torch.backends.mps.is_available()); "
        "print('PyTorch:', torch.__version__, '| CUDA/HIP:', not is_cpu, '| MPS:', mps); "
        "sys.exit(0 if is_cpu and version >= Version('2.9') else 1)"
    )
    try:
        run([str(python_path), "-c", check])
    except subprocess.CalledProcessError as exc:
        raise SystemExit(
            "ERROR: Riluma necesita PyTorch 2.9 o superior sin runtime CUDA/HIP. "
            "En macOS se utiliza CPU y, cuando está disponible, Apple Metal (MPS). "
            "En Intel Mac puede ser necesario compilar con --no-ai si no existe un wheel compatible. "
            "Elimina .build_env y vuelve a ejecutar la compilación."
        ) from exc


def prepare_build_python(args: argparse.Namespace) -> Path:
    if args.skip_install:
        python_path = Path(sys.executable)
        required = ["PyInstaller", "PySide6"]
        if not args.no_ai:
            required.extend(["torch", "transformers", "safetensors", "huggingface_hub", "tokenizers"])
        check = (
            "import importlib.util, sys; "
            f"required={required!r}; "
            "missing=[name for name in required if importlib.util.find_spec(name) is None]; "
            "print('Dependencias faltantes:', ', '.join(missing) if missing else 'ninguna'); "
            "sys.exit(bool(missing))"
        )
        try:
            run([str(python_path), "-c", check])
        except subprocess.CalledProcessError as exc:
            raise SystemExit(
                "ERROR: --skip-install requiere PyInstaller, PySide6 y, salvo --no-ai, "
                "Torch/Transformers ya instalados en el Python actual."
            ) from exc
        if not args.no_ai:
            _verify_cpu_torch(python_path)
        return python_path

    env_dir = args.venv_dir.expanduser().resolve()
    python_path = venv_python(env_dir)
    if not python_path.is_file():
        print(f"Creando entorno de compilación: {env_dir}", flush=True)
        venv.EnvBuilder(with_pip=True, clear=False).create(env_dir)

    extras = "desktop,dev" if args.run_tests else "desktop"
    run([str(python_path), "-m", "pip", "install", "--no-cache-dir", "--upgrade", "pip", "setuptools", "wheel"])
    run([str(python_path), "-m", "pip", "install", "--no-cache-dir", f".[{extras}]"])
    if not args.no_ai:
        _install_ai_dependencies(python_path)
    run([str(python_path), "-m", "pip", "install", "--no-cache-dir", "pyinstaller>=6.10,<7"])
    return python_path


def validate_options(args: argparse.Namespace) -> tuple[Path, Path] | None:
    name = args.name.strip()
    if name in {".", ".."} or not name or any(char in name for char in '<>:/\\|?*"'):
        raise SystemExit("ERROR: --name debe ser un nombre de archivo válido, sin rutas.")
    for required_icon in (APP_ICON_PNG, APP_ICON_SVG):
        if not required_icon.is_file():
            raise SystemExit(f"ERROR: falta un recurso de icono de Riluma: {required_icon}")
    if os.name == "nt" and not DEFAULT_WINDOWS_ICON.is_file():
        raise SystemExit(f"ERROR: falta el icono ICO de Windows: {DEFAULT_WINDOWS_ICON}")
    if args.icon:
        icon = args.icon.expanduser().resolve()
        if not icon.is_file():
            raise SystemExit(f"ERROR: no se encuentra el icono: {icon}")
        if os.name == "nt" and icon.suffix.lower() != ".ico":
            raise SystemExit("ERROR: en Windows --icon debe apuntar a un archivo .ico.")
        if sys.platform == "darwin" and icon.suffix.lower() != ".icns":
            raise SystemExit("ERROR: en macOS --icon debe apuntar a un archivo .icns.")
        args.icon = icon
    if not args.ffmpeg_dir:
        if not sys.platform.startswith("linux"):
            print("Aviso: no se incluirá FFmpeg en esta compilación; comprueba la disponibilidad en el sistema destino.")
        return None

    folder = args.ffmpeg_dir.expanduser().resolve()
    suffix = ".exe" if os.name == "nt" else ""
    ffmpeg = folder / f"ffmpeg{suffix}"
    ffprobe = folder / f"ffprobe{suffix}"
    missing = [str(path) for path in (ffmpeg, ffprobe) if not path.is_file()]
    if missing:
        raise SystemExit("ERROR: --ffmpeg-dir debe contener ffmpeg y ffprobe. Faltan: " + ", ".join(missing))
    return ffmpeg, ffprobe


def prepare_clip_model(python_path: Path, args: argparse.Namespace) -> Path | None:
    """Descarga/verifica CLIP durante la compilación y devuelve la carpeta que se empaqueta."""
    if args.no_ai:
        print("IA semántica desactivada explícitamente (--no-ai).", flush=True)
        return None
    model_dir = (
        args.model_dir.expanduser().resolve()
        if args.model_dir
        else (ROOT / ".build_assets" / CLIP_MODEL_RELATIVE).resolve()
    )
    model_dir.parent.mkdir(parents=True, exist_ok=True)
    print("\nPreparando modelo CLIP para incluirlo dentro de Riluma…", flush=True)
    print(f"Destino: {model_dir}", flush=True)
    try:
        run([str(python_path), str(CLIP_INSTALLER), str(model_dir)])
    except subprocess.CalledProcessError as exc:
        raise SystemExit(
            "ERROR: no se pudo preparar el modelo CLIP. La compilación no continuará "
            "porque solicitaste la edición inteligente automática. Comprueba Internet, "
            "espacio libre y vuelve a ejecutar el script. Para compilar sin CLIP usa --no-ai."
        ) from exc
    if not (model_dir / "config.json").is_file() or not (model_dir / "model.safetensors").is_file():
        raise SystemExit(f"ERROR: el modelo CLIP no pasó la verificación o está incompleto: {model_dir}")
    return model_dir


def prepare_subject_model(python_path: Path, args: argparse.Namespace) -> Path | None:
    """Descarga/verifica YOLOS-tiny y devuelve la carpeta que se empaqueta."""
    if args.no_ai:
        return None
    model_dir = (
        args.subject_model_dir.expanduser().resolve()
        if args.subject_model_dir
        else (ROOT / ".build_assets" / SUBJECT_MODEL_RELATIVE).resolve()
    )
    model_dir.parent.mkdir(parents=True, exist_ok=True)
    print("\nPreparando detector YOLOS-tiny para seguimiento de personas/objetos…", flush=True)
    print(f"Destino: {model_dir}", flush=True)
    try:
        run([str(python_path), str(SUBJECT_MODEL_INSTALLER), str(model_dir)])
    except subprocess.CalledProcessError as exc:
        raise SystemExit(
            "ERROR: no se pudo preparar YOLOS-tiny. La compilación no continuará "
            "porque se solicitó AutoDirector completo. Comprueba Internet y espacio libre; "
            "usa --no-ai solo si deseas desactivar toda la IA."
        ) from exc
    if not all((model_dir / name).is_file() for name in ("config.json", "preprocessor_config.json", "model.safetensors")):
        raise SystemExit(f"ERROR: el modelo YOLOS no pasó la verificación o está incompleto: {model_dir}")
    return model_dir



def prepare_whisper_model(python_path: Path, args: argparse.Namespace) -> Path:
    """Prepara Whisper Medium local para que la transcripción predeterminada funcione sin red."""
    model_dir = (
        args.whisper_model_dir.expanduser().resolve()
        if args.whisper_model_dir
        else (ROOT / ".build_assets" / WHISPER_MODEL_RELATIVE).resolve()
    )
    model_dir.parent.mkdir(parents=True, exist_ok=True)
    print("\nPreparando Whisper Medium para incluirlo en la distribución…", flush=True)
    print(f"Destino: {model_dir}", flush=True)
    try:
        run([str(python_path), str(WHISPER_MODEL_INSTALLER), str(model_dir)])
    except subprocess.CalledProcessError as exc:
        raise SystemExit(
            "ERROR: no se pudo preparar Whisper Medium. La distribución Linux debe "
            "incluir el modelo predeterminado para funcionar sin descargas en el primer uso. "
            "Comprueba Internet y espacio libre y vuelve a ejecutar la compilación."
        ) from exc
    required = ("config.json", "model.bin", "tokenizer.json", "vocabulary.txt")
    missing = [name for name in required if not (model_dir / name).is_file()]
    if missing:
        raise SystemExit(
            "ERROR: Whisper Medium está incompleto; faltan: " + ", ".join(missing)
        )
    return model_dir


def resolve_distribution_paths(args: argparse.Namespace, dist_root: Path) -> tuple[Path, Path, Path]:
    """Devuelve bundle, ejecutable y carpeta para recursos según el sistema."""
    if sys.platform == "darwin":
        bundle = dist_root / f"{args.name}.app"
        resources = bundle / "Contents" / "Resources"
        executable = bundle / "Contents" / "MacOS" / args.name
        return bundle, executable, resources

    output = dist_root if args.onefile else dist_root / args.name
    executable = (
        dist_root / f"{args.name}.exe" if args.onefile and os.name == "nt"
        else dist_root / args.name if args.onefile
        else output / (f"{args.name}.exe" if os.name == "nt" else args.name)
    )
    return output, executable, output


def main() -> int:
    if sys.platform.startswith("linux") and os.environ.get("RILUMA_LINUX_PACKAGE_BUILD") != "1":
        raise SystemExit(
            "La compilación Linux independiente fue retirada. Usa "
            "packaging/linux/build-flatpak.sh o packaging/linux/build-appimage.sh, según el formato deseado."
        )
    args = parse_args()
    if sys.platform == "darwin" and args.onefile:
        raise SystemExit(
            "ERROR: en macOS se utiliza el bundle .app en modo onedir. "
            "PyInstaller desaconseja combinar --onefile y --windowed para aplicaciones macOS."
        )
    if args.no_ai and (args.model_dir or args.subject_model_dir):
        raise SystemExit("ERROR: --model-dir y --subject-model-dir no se pueden combinar con --no-ai.")
    if args.include_ai and args.no_ai:
        raise SystemExit("ERROR: --include-ai y --no-ai son opciones incompatibles.")
    if args.include_ai:
        print("Nota: --include-ai ya no es necesario; la IA está activada por defecto.", flush=True)
    bundled_media_tools = validate_options(args)
    if sys.platform.startswith("linux") and not bundled_media_tools:
        raise SystemExit(
            "ERROR: las distribuciones Linux oficiales deben incluir ffmpeg y ffprobe. "
            "Usa packaging/linux/build-flatpak.sh o packaging/linux/build-appimage.sh; no se permite generarlas con herramientas externas al paquete."
        )
    python_path = prepare_build_python(args)
    model_dir = prepare_clip_model(python_path, args)
    subject_model_dir = prepare_subject_model(python_path, args)
    whisper_model_dir = (
        prepare_whisper_model(python_path, args)
        if sys.platform.startswith("linux") else None
    )

    if model_dir:
        check = (
            "import PyInstaller, PySide6, torch, transformers, safetensors, huggingface_hub; "
            "from transformers import CLIPModel, CLIPProcessor, YolosForObjectDetection, YolosImageProcessor; "
            "print('PyInstaller', PyInstaller.__version__, '| PySide6', PySide6.__version__, "
            "'| Torch', torch.__version__, '| Transformers', transformers.__version__, "
            "'| CLIP: listo | YOLOS: listo')"
        )
    else:
        check = "import PyInstaller, PySide6; print('PyInstaller', PyInstaller.__version__, '| PySide6', PySide6.__version__)"
    run([str(python_path), "-c", check])

    if args.run_tests:
        run([str(python_path), "-m", "pytest", "-q"])

    build_root = ROOT / "build" / "pyinstaller"
    dist_root = ROOT / "dist"
    spec_root = ROOT / "build" / "spec"
    if not args.keep_build:
        shutil.rmtree(build_root, ignore_errors=True)
        shutil.rmtree(spec_root, ignore_errors=True)
    dist_root.mkdir(parents=True, exist_ok=True)
    spec_root.mkdir(parents=True, exist_ok=True)

    entrypoint = ROOT / "build" / "riluma_entrypoint.py"
    entrypoint.parent.mkdir(parents=True, exist_ok=True)
    entrypoint.write_text(
        "from riluma_desktop.main import main\n"
        "raise SystemExit(main())\n",
        encoding="utf-8",
    )

    mode = "--onefile" if args.onefile else "--onedir"
    command = [
        str(python_path), "-m", "PyInstaller",
        "--noconfirm", "--clean", "--windowed", mode,
        "--name", args.name,
        "--distpath", str(dist_root),
        "--workpath", str(build_root),
        "--specpath", str(spec_root),
        "--paths", str(ROOT / "src"),
        "--add-data", f"{ROOT / 'LICENSE'}{os.pathsep}.",
        "--add-data", f"{ROOT / 'THIRD_PARTY_NOTICES.md'}{os.pathsep}.",
        "--add-data", f"{ROOT / 'LICENSES'}{os.pathsep}LICENSES",
        "--add-data", f"{DESKTOP_ASSETS}{os.pathsep}riluma_desktop/assets",
        # Recoger todo PySide6 fuerza módulos no usados (incluido QtNetwork).
        # PyInstaller recoge los módulos Qt realmente importados y ejecuta sus hooks.
        "--collect-all", "shiboken6",
        "--collect-all", "faster_whisper",
        "--collect-all", "ctranslate2",
        "--collect-all", "av",
        "--collect-all", "PIL",
        "--copy-metadata", "faster-whisper",
        "--copy-metadata", "ctranslate2",
        "--copy-metadata", "av",
        "--copy-metadata", "Pillow",
        "--copy-metadata", "PySide6_Essentials",
        "--copy-metadata", "PySide6_Addons",
        "--copy-metadata", "shiboken6",
        "--hidden-import", "generation_service",
        "--hidden-import", "auto_director",
        "--hidden-import", "logging_setup",
        "--hidden-import", "media_runtime",
        "--hidden-import", "quality_director",
        "--hidden-import", "editorial_autorepair",
        "--hidden-import", "editorial_scene_repair",
        "--hidden-import", "editorial_improvement_loop",
        "--hidden-import", "reel_evaluator",
        "--hidden-import", "reel_constants",
        "--hidden-import", "riluma_desktop.main",
        "--hidden-import", "riluma_desktop.editor_window",
        "--hidden-import", "riluma_desktop.audio_separation_worker",
        "--hidden-import", "riluma_backend.infrastructure.audio_stem_separation",
        "--hidden-import", "riluma_desktop.media_helpers",
        "--hidden-import", "PySide6.QtMultimedia",
        "--hidden-import", "PySide6.QtMultimediaWidgets",
        "--hidden-import", "subject_tracking",
        "--hidden-import", "action_story_director",
        "--hidden-import", "intelligent_composition",
        "--hidden-import", "transformers.models.yolos.modeling_yolos",
        "--hidden-import", "transformers.models.yolos.image_processing_yolos",
    ]
    if sys.platform == "darwin":
        command.extend(["--osx-bundle-identifier", "io.riluma.Riluma"])

    for excluded_module in PYINSTALLER_EXCLUDED_MODULES:
        command.extend(["--exclude-module", excluded_module])

    if whisper_model_dir is not None:
        command.extend([
            "--add-data",
            f"{whisper_model_dir}{os.pathsep}models/whisper-medium",
        ])

    if model_dir:
        print("Empaquetando PyTorch/Transformers y los modelos CLIP/YOLOS verificados…", flush=True)
        for package in ("torch", "transformers", "tokenizers", "safetensors", "huggingface_hub"):
            command.extend(["--collect-all", package])
        for package in ("torch", "transformers", "tokenizers", "safetensors", "huggingface-hub"):
            command.extend(["--copy-metadata", package])
        command.extend(["--add-data", f"{model_dir}{os.pathsep}models/clip-vit-base-patch32"])
        if subject_model_dir is None:
            raise SystemExit("ERROR: la compilación IA debe incluir también el detector YOLOS-tiny.")
        command.extend(["--add-data", f"{subject_model_dir}{os.pathsep}models/yolos-tiny"])

    build_icon = args.icon
    if build_icon is None and os.name == "nt":
        build_icon = DEFAULT_WINDOWS_ICON
    if build_icon is not None:
        command.extend(["--icon", str(build_icon)])
    if bundled_media_tools:
        for binary in bundled_media_tools:
            command.extend(["--add-binary", f"{binary}{os.pathsep}bin"])

    command.append(str(entrypoint))
    run(command)

    output, executable, distribution_root = resolve_distribution_paths(args, dist_root)
    if not executable.exists():
        raise SystemExit(f"ERROR: PyInstaller terminó pero no se encontró el ejecutable esperado: {executable}")
    if sys.platform == "darwin":
        distribution_root.mkdir(parents=True, exist_ok=True)
    shutil.copy2(ROOT / "BUILD_README.txt", distribution_root / "BUILD_README.txt")
    shutil.copy2(ROOT / "LICENSE", distribution_root / "LICENSE")
    shutil.copy2(ROOT / "THIRD_PARTY_NOTICES.md", distribution_root / "THIRD_PARTY_NOTICES.md")
    shutil.copytree(ROOT / "LICENSES", distribution_root / "LICENSES", dirs_exist_ok=True)
    if bundled_media_tools and sys.platform.startswith("linux"):
        shutil.copy2(
            ROOT / "packaging" / "linux" / "FFMPEG-BUILD-NOTICE.md",
            distribution_root / "FFMPEG-BUILD-NOTICE.md",
        )
    shutil.copy2(APP_ICON_PNG, distribution_root / f"{args.name}.png")
    shutil.copy2(APP_ICON_SVG, distribution_root / f"{args.name}.svg")
    if os.name == "nt":
        shutil.copy2(build_icon or DEFAULT_WINDOWS_ICON, distribution_root / f"{args.name}.ico")
    if sys.platform == "darwin" and build_icon is not None:
        shutil.copy2(build_icon, distribution_root / f"{args.name}.icns")

    print("\nCOMPILACIÓN TERMINADA")
    print(f"Ejecutable: {executable}")
    print(f"Distribución: {output if not args.onefile else dist_root}")
    if model_dir:
        print("AUTODIRECTOR: ACTIVADO. Torch CPU, Transformers, CLIP y YOLOS-tiny están incluidos.")
        print("CLIP elegirá escenas y YOLOS seguirá personas/objetos localmente; no se descargan durante la generación.")
    else:
        print("AUTODIRECTOR: IA semántica desactivada. Se usará el montaje automático convencional.")
    if bundled_media_tools:
        print("FFmpeg/FFprobe: incluidos en la carpeta interna bin del ejecutable.")
    elif sys.platform == "darwin":
        print("FFmpeg/FFprobe: deben estar instalados con Homebrew o disponibles en PATH.")
    else:
        print("FFmpeg/FFprobe: deben estar disponibles en el sistema.")
    if whisper_model_dir is not None:
        print("Whisper: Faster-Whisper y Whisper Medium están incluidos; el modelo predeterminado funciona sin descarga inicial.")
    else:
        print("Whisper: Faster-Whisper está incluido; los pesos se descargan según la configuración del usuario.")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except subprocess.CalledProcessError as exc:
        print(f"\nERROR: falló un comando de compilación (código {exc.returncode}).", file=sys.stderr)
        raise SystemExit(exc.returncode or 1)
    except KeyboardInterrupt:
        print("\nCompilación cancelada por el usuario.", file=sys.stderr)
        raise SystemExit(130)
