# Instalación y ejecución

## Requisitos mínimos del código fuente

- Python 3.10 o posterior.
- FFmpeg y FFprobe en `PATH`.
- Conexión a Internet para instalar dependencias y descargar modelos que no estén en caché.
- Espacio libre adicional para modelos y archivos temporales.

## Entorno de desarrollo

```bash
python -m venv .venv
source .venv/bin/activate  # Linux y macOS
python -m pip install --upgrade pip
python -m pip install -e ".[desktop,dev]"
```

En Windows PowerShell, activa el entorno con:

```powershell
.\.venv\Scripts\Activate.ps1
```

## Compilar para Windows

Desde la raíz del repositorio, ejecuta el script de compilación:

```powershell
.\packaging\windows\compilar_windows.bat
```

El script resuelve la raíz del repositorio a partir de su propia ubicación, por lo que también puede invocarse desde otra carpeta. Admite las mismas opciones que `build.py`, por ejemplo:

```powershell
.\packaging\windows\compilar_windows.bat --run-tests
```

## macOS

Riluma puede ejecutarse desde el código fuente en macOS 14 o posterior, tanto en Apple Silicon como en Intel. Se recomienda Python 3.12, instalado desde python.org o Homebrew.

Instala las herramientas multimedia y las Command Line Tools de Apple:

```bash
xcode-select --install
brew install ffmpeg
```

Crea el entorno e instala la aplicación siguiendo los pasos de la sección de entorno de desarrollo. Para iniciarla:

```bash
riluma-desktop
```

En Apple Silicon se puede aprovechar Apple Metal (MPS) para CLIP y YOLOS cuando la versión de macOS y PyTorch lo permiten. En caso contrario, el procesamiento continúa en CPU. Faster-Whisper/CTranslate2 se ejecuta en CPU de forma predeterminada en esta configuración.

En Mac Intel, compila la edición compatible sin el stack opcional PyTorch/CLIP/YOLOS:

```bash
python -m pip install -e ".[desktop,dev]"
python -m pip install "pyinstaller>=6.10,<7"
python build.py --no-ai
```

## Compilar un bundle macOS

Desde un Mac, ejecuta:

```bash
bash packaging/macos/build_macos.sh
```

El script crea `dist/Riluma.app` y un ZIP específico para la arquitectura del equipo. En Apple Silicon la IA local se incluye por defecto. En Intel debes pasar `--no-ai`:

```bash
bash packaging/macos/build_macos.sh --no-ai
```

La compilación es nativa: para distribuir arm64 e Intel deben generarse y probarse paquetes separados. La receta produce una aplicación sin firma Developer ID ni notarización. Antes de distribuirla ampliamente, el propietario debe firmarla y notarizarla siguiendo la documentación de Apple.

Consulta [`PACKAGING_MACOS.md`](PACKAGING_MACOS.md) para conocer los requisitos, las limitaciones y los pasos de validación.

## IA local

Para un entorno CPU con wheels oficiales de PyTorch:

```bash
python -m pip install --index-url https://download.pytorch.org/whl/cpu "torch>=2.9,<3"
python -m pip install -r requirements-ai.txt
```

La selección de wheels de GPU depende del sistema y de los controladores instalados. Sigue la guía oficial de PyTorch si deseas usar CUDA u otra aceleración.

Los instaladores de modelos del directorio `tools/` descargan revisiones fijadas y verifican hashes de los pesos principales. La descarga inicial requiere conexión a Internet. Las ubicaciones y la disponibilidad de modelos pueden configurarse desde la aplicación o las variables de entorno que aparecen en el código de cada servicio.

## Ejecutar

```bash
riluma-desktop
```

Alternativa:

```bash
python -m riluma_desktop
```

## Ejecutar pruebas

```bash
python -m pytest -q
python -m compileall -q src tests tools
```

Las pruebas unitarias no requieren descargar modelos. Las pruebas de integración con medios reales pueden requerir herramientas externas y recursos de prueba adicionales.
