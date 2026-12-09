# Distribución de Riluma en macOS

## Compatibilidad declarada

- macOS 14 o posterior.
- Apple Silicon (`arm64`): build completo con el stack opcional PyTorch/Transformers. PyTorch se instala desde PyPI; en equipos y versiones compatibles usa Apple Metal (MPS), y en caso contrario ejecuta los modelos en CPU.
- Intel (`x86_64`): build compatible con `--no-ai`. Se mantienen la interfaz, el montaje convencional, FFmpeg, PyAV y Faster-Whisper en CPU; se omiten las funciones que requieren PyTorch/CLIP/YOLOS.
- Python 3.10 o posterior; se recomienda Python 3.12.

Los paquetes de PyTorch y los aceleradores disponibles varían por arquitectura y versión de macOS. MPS requiere Apple Silicon y una combinación compatible de macOS/PyTorch; su disponibilidad se detecta en tiempo de ejecución. CTranslate2 publica wheels macOS para Intel y Apple Silicon, pero Riluma mantiene Faster-Whisper en CPU en esta configuración.

## Requisitos para compilar

1. Un Mac con Xcode Command Line Tools (`xcode-select --install`).
2. Homebrew instalado.
3. Python 3.10+ (se recomienda 3.12).
4. FFmpeg y FFprobe: `brew install ffmpeg`.
5. Conexión a Internet y varios GB de espacio para dependencias y modelos si se construye el paquete IA para Apple Silicon.

## Compilar Apple Silicon

Desde la raíz del repositorio:

```bash
bash packaging/macos/build_macos.sh
```

El script crea:

- `dist/Riluma.app`
- `dist/Riluma-0.1.0-macos-arm64.zip`

La build completa descarga las dependencias y modelos de IA fijados por Riluma. Para compilar una variante ligera en Apple Silicon:

```bash
bash packaging/macos/build_macos.sh --no-ai
```

## Compilar Intel

En Intel, PyTorch actual puede no ofrecer wheels compatibles para la versión fijada por Riluma. Por eso la receta requiere declarar el modo sin IA opcional:

```bash
bash packaging/macos/build_macos.sh --no-ai
```

## Ejecución y FFmpeg desde Finder

El bundle localiza FFmpeg y FFprobe en los prefijos habituales de Homebrew (`/opt/homebrew/bin` para Apple Silicon y `/usr/local/bin` para Intel), además de MacPorts y `PATH`. No copia FFmpeg al bundle; el usuario debe instalarlo con Homebrew. Esto evita incluir una compilación GPL de terceros sin su correspondiente paquete de fuentes y avisos.

## Firma y notarización

El script genera una app local sin firma Developer ID ni notarización. Para distribuirla ampliamente fuera de tu propio equipo, el responsable de la publicación debe:

1. Firmar todos los ejecutables y bibliotecas con un certificado Developer ID válido.
2. Habilitar Hardened Runtime y revisar los entitlements necesarios para PyInstaller/Qt.
3. Enviar el bundle o su ZIP a Apple mediante `xcrun notarytool`.
4. Esperar la aceptación, adjuntar el ticket con `xcrun stapler` cuando corresponda y volver a probar la descarga en un Mac limpio.

Apple exige una firma Developer ID válida, Hardened Runtime y un timestamp seguro para la notarización. Consulta la [guía oficial de notarización](https://developer.apple.com/documentation/security/notarizing-macos-software-before-distribution) y [Developer ID](https://developer.apple.com/developer-id/).

## Validación

En el Mac de compilación:

```bash
python -m compileall -q src tests tools
PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 python -m pytest -q
plutil -lint dist/Riluma.app/Contents/Info.plist
file dist/Riluma.app/Contents/MacOS/Riluma
open dist/Riluma.app
```

Las pruebas en CI cubren macOS arm64 e Intel. La creación y ejecución real de las aplicaciones finales debe probarse también manualmente en las versiones de macOS que se pretendan soportar.
