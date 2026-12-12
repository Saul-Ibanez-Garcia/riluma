<p align="center">
  <img src="src/riluma_desktop/assets/riluma_icon.svg" alt="Riluma" width="96" height="96">
</p>

<h1 align="center">Riluma</h1>

<p align="center"><strong>Editor de vídeo con inteligencia artificial.</strong><br>
Edita en una línea de tiempo multipista y utiliza IA local para analizar y mejorar tus montajes.</p>

<p align="center">
  <a href="https://github.com/Saul-Ibanez-Garcia/riluma/releases"><strong>Versiones</strong></a> ·
  <a href="docs/INSTALLATION.md">Instalación</a> ·
  <a href="docs/ARCHITECTURE.md">Arquitectura</a> ·
  <a href="docs/DEVELOPMENT_ROADMAP.md">Hoja de ruta</a> ·
  <a href="docs/WORK_CONTINUITY.md">Continuidad</a> ·
  <a href="docs/EDITOR_ROADMAP.md">Editor de vídeo con IA</a> ·
  <a href="CONTRIBUTING.md">Contribuir</a> ·
  <a href="https://github.com/Saul-Ibanez-Garcia/riluma/issues">Reportar un problema</a>
</p>

<p align="center">
  <a href="https://github.com/Saul-Ibanez-Garcia/riluma/actions/workflows/ci.yml"><img src="https://github.com/Saul-Ibanez-Garcia/riluma/actions/workflows/ci.yml/badge.svg" alt="CI"></a>
  <img src="https://img.shields.io/badge/versi%C3%B3n-0.1.0-2563eb" alt="Versión 0.1.0">
  <img src="https://img.shields.io/badge/Python-3.10%2B-3776ab" alt="Python 3.10 o posterior">
  <img src="https://img.shields.io/badge/licencia-GPL--3.0--or--later-2ea44f" alt="Licencia GPL-3.0-or-later">
  <img src="https://img.shields.io/badge/Linux-%C2%B7%20macOS-%C2%B7%20Windows-24292f" alt="Linux, macOS y Windows">
</p>

Riluma es una aplicación de escritorio de código abierto para editar vídeo con una línea de tiempo multipista no destructiva. Combina edición manual, previsualización multimedia y herramientas de inteligencia artificial local para analizar escenas, organizar tomas, trabajar con audio y subtítulos y preparar exportaciones.

El proyecto prioriza el procesamiento local: una vez instaladas las dependencias y descargados los modelos necesarios, las tareas de análisis e inferencia descritas por el código se ejecutan en el equipo del usuario. La instalación inicial sí necesita conexión para obtener paquetes, herramientas y modelos.

> **Estado del proyecto:** Riluma 0.1.0 es una versión beta inicial. Las funciones, los paquetes y la compatibilidad con hardware siguen en desarrollo. La presencia de recetas de empaquetado no significa que todas las distribuciones binarias estén certificadas para su publicación.

## Funciones principales

| Área | Qué hace Riluma |
|---|---|
| **Análisis audiovisual** | Examina el material de entrada y obtiene información visual y sonora para preparar el montaje. |
| **Dirección del montaje** | Planifica la secuencia de escenas y selecciona tomas mediante señales semánticas y de calidad visual. |
| **Seguimiento y encuadre** | Utiliza análisis local de sujetos y movimiento para apoyar la composición de las escenas. |
| **Voz y subtítulos** | Transcribe audio y genera subtítulos sincronizados con el video. |
| **Dirección de audio** | Coordina narración, música, continuidad y mezcla de audio. |
| **Composición vertical** | Prepara videos en formato 9:16 para Reels y Shorts, y exporta mediante FFmpeg. |
| **IA local** | Integra modelos descargados al equipo para tareas de transcripción, análisis semántico y detección. |

Las funciones disponibles dependen de las dependencias instaladas, los modelos descargados, el sistema operativo y el hardware.

## Instalar y ejecutar desde el código fuente

### Requisitos

- Python 3.10 o posterior.
- FFmpeg y FFprobe disponibles en `PATH`.
- Conexión a Internet para instalar dependencias y descargar modelos que no estén disponibles localmente.
- Espacio libre para las dependencias, los modelos y los archivos temporales. Algunos modelos pueden ocupar varios GB.

### 1. Obtener el código

```bash
git clone https://github.com/Saul-Ibanez-Garcia/riluma.git
cd riluma
```

### 2. Crear un entorno virtual

```bash
python -m venv .venv
```

Linux and macOS:

```bash
source .venv/bin/activate
```

Windows PowerShell:

```powershell
.\.venv\Scripts\Activate.ps1
```

### 3. Instalar Riluma y las herramientas de desarrollo

```bash
python -m pip install --upgrade pip
python -m pip install -e ".[desktop,dev]"
```

### 4. Instalar el stack opcional de IA local

Para una instalación de PyTorch basada en CPU:

```bash
python -m pip install --index-url https://download.pytorch.org/whl/cpu "torch>=2.9,<3"
python -m pip install -r requirements-ai.txt
```

Para usar GPU, instala primero la variante de PyTorch compatible con tu sistema, controladores y hardware. Consulta la [guía oficial de instalación de PyTorch](https://pytorch.org/get-started/locally/).

### 5. Instalar y comprobar FFmpeg

Instala FFmpeg y FFprobe mediante el gestor de paquetes de tu sistema o una distribución apropiada para tu plataforma. Comprueba que ambos estén disponibles:

```bash
ffmpeg -version
ffprobe -version
```

### 6. Iniciar Riluma

```bash
riluma-desktop
```

También puedes iniciar el módulo de escritorio directamente:

```bash
python -m riluma_desktop
```

Consulta la guía completa de [instalación](docs/INSTALLATION.md) para opciones adicionales.

## Compilar para escritorio

| Plataforma | Receta disponible | Estado y notas |
|---|---|---|
| **Windows** | `packaging/windows/compilar_windows.bat` | Script de compilación incluido. La compilación final debe probarse en un entorno Windows limpio. |
| **Linux x86_64** | `packaging/linux/build-appimage.sh` y `packaging/linux/build-flatpak.sh` | Recetas experimentales disponibles. No equivalen a una publicación certificada en Flathub. |
| **macOS Apple Silicon (arm64)** | `packaging/macos/build_macos.sh` | Genera `Riluma.app` y un ZIP nativo para Apple Silicon. Incluye IA local; MPS se usa cuando el sistema lo admite. |
| **macOS Intel (x86_64)** | `packaging/macos/build_macos.sh --no-ai` | Genera `Riluma.app` para Intel en modo compatible sin el stack CLIP/YOLOS basado en PyTorch. |

Para Windows, ejecuta desde la raíz del repositorio:

```powershell
.\packaging\windows\compilar_windows.bat
```

Puedes pasar opciones del compilador, por ejemplo `--run-tests` o `--no-ai`:

```powershell
.\packaging\windows\compilar_windows.bat --run-tests
```

En Linux, revisa primero [`docs/PACKAGING_LINUX.md`](docs/PACKAGING_LINUX.md) y los avisos legales de FFmpeg antes de generar o redistribuir paquetes.

En macOS, revisa [`docs/PACKAGING_MACOS.md`](docs/PACKAGING_MACOS.md). La receta requiere macOS 14 o posterior, Xcode Command Line Tools, Homebrew, Python 3.12 recomendado y FFmpeg instalado con `brew install ffmpeg`. Los builds se generan para la arquitectura nativa del Mac; no se crean binarios universales mezclando dependencias arm64 e Intel.

## Ejecutar las pruebas

Con las dependencias de desarrollo instaladas:

```bash
python -m compileall -q src tests tools
python -m pytest -q
```

Algunas pruebas de integración pueden necesitar FFmpeg/FFprobe y archivos audiovisuales de prueba. No subas al repositorio videos, audios, transcripciones, proyectos personales ni modelos descargados para tus pruebas locales.

## Estructura del proyecto

```text
riluma/
├── .github/                 # Integración continua y plantillas de colaboración
├── docs/                    # Instalación, arquitectura, privacidad y distribución
├── packaging/
│   ├── linux/               # Recetas AppImage y Flatpak
│   ├── macos/               # App bundle .app y ZIP para macOS
│   └── windows/             # Compilación para Windows
├── src/
│   ├── riluma_backend/      # Dominio, casos de uso e infraestructura
│   ├── riluma_desktop/      # Aplicación de escritorio Qt Widgets
│   └── *.py                 # Servicios y motores audiovisuales
├── tests/                   # Pruebas unitarias e integración
├── tools/                   # Instaladores de modelos y utilidades
├── LICENSE                  # GPL-3.0-or-later
└── THIRD_PARTY_NOTICES.md   # Inventario inicial de componentes externos
```

## Guías y ayuda

| Quieres… | Consulta |
|---|---|
| Instalar, configurar y ejecutar Riluma | [Instalación](docs/INSTALLATION.md) |
| Entender las capas y los módulos | [Arquitectura](docs/ARCHITECTURE.md) |
| Revisar modelos, descargas y privacidad | [Modelos locales y privacidad](docs/MODELS_AND_PRIVACY.md) |
| Compilar paquetes Linux | [Distribución Linux](docs/PACKAGING_LINUX.md) |
| Compilar la aplicación macOS | [Distribución macOS](docs/PACKAGING_MACOS.md) |
| Publicar o actualizar el repositorio | [Publicación en GitHub](docs/GITHUB_PUBLICATION.md) |
| Conocer dependencias y licencias | [Avisos de terceros](THIRD_PARTY_NOTICES.md) |
| Preparar una contribución | [CONTRIBUTING.md](CONTRIBUTING.md) |
| Reportar una vulnerabilidad | [SECURITY.md](SECURITY.md) |

## Privacidad y modelos

Riluma no requiere un servidor propio para ejecutar el análisis y el montaje descritos por el proyecto. Sin embargo, la primera instalación puede contactar con PyPI, el índice de PyTorch, Hugging Face y los orígenes de herramientas externas para descargar dependencias, modelos y utilidades. Por eso, no debe describirse como una instalación completamente offline desde el primer uso.

Los modelos mantienen sus propias licencias y condiciones. En particular, la ficha de la revisión CLIP actualmente referenciada no muestra una licencia SPDX explícita; sus pesos no deben redistribuirse hasta aclarar los derechos aplicables. Lee [`docs/MODELS_AND_PRIVACY.md`](docs/MODELS_AND_PRIVACY.md) y [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md) antes de preparar distribuciones.

## Contribuir

Las contribuciones son bienvenidas. Antes de abrir una incidencia o pull request:

1. Revisa [`CONTRIBUTING.md`](CONTRIBUTING.md) y las [incidencias abiertas](https://github.com/Saul-Ibanez-Garcia/riluma/issues).
2. Describe el problema o la mejora y el comportamiento que esperas.
3. Añade o actualiza pruebas para el cambio.
4. Ejecuta la compilación sintáctica y la suite de pruebas.
5. Documenta cualquier cambio de dependencias, modelos, binarios o recursos, incluyendo sus licencias.

Mantén la separación entre dominio, aplicación e infraestructura. La lógica de negocio debe permanecer independiente de Qt y de los detalles de presentación.

## Licencia

El código original de Riluma se publica bajo la **GNU General Public License v3.0 o posterior (GPL-3.0-or-later)**. Consulta el archivo [`LICENSE`](LICENSE).

Las dependencias, herramientas, binarios, modelos y recursos externos conservan sus propias licencias y avisos. La licencia de Riluma no sustituye ni amplía los permisos de esos componentes. Consulta [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md) y la carpeta [`LICENSES/`](LICENSES/).

---

<p align="center"><strong>Riluma</strong> · Código abierto · Procesamiento local prioritario</p>
