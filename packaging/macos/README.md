# Empaquetado de Riluma para macOS

El punto de entrada es [`build_macos.sh`](build_macos.sh). Genera un bundle `Riluma.app` y un ZIP para la arquitectura nativa del equipo.

- Apple Silicon (`arm64`): IA local activada por defecto; PyTorch se instala desde PyPI y utiliza MPS cuando está disponible.
- Intel (`x86_64`): ejecuta `bash packaging/macos/build_macos.sh --no-ai` para generar el bundle compatible sin PyTorch/CLIP/YOLOS.
- No se construye un binario universal. Deben producirse dos builds nativos separados.

Consulta [`../../docs/PACKAGING_MACOS.md`](../../docs/PACKAGING_MACOS.md) para los requisitos del sistema, uso, pruebas y firma/notarización.
