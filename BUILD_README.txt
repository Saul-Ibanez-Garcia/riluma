RILUMA — INFORMACIÓN DE LA DISTRIBUCIÓN

Riluma genera videos cortos para Instagram Reels, Facebook Reels y YouTube Shorts.

Antes del primer uso, revisa los requisitos del sistema y las notas de licencia
incluidas en THIRD_PARTY_NOTICES.md y en la carpeta LICENSES.

Los modelos locales incluidos o descargados pueden tener condiciones diferentes
a las del código de Riluma. Consulta las tarjetas de cada modelo antes de
redistribuir el paquete o sus pesos.

Para soporte técnico y actualizaciones, consulta la página oficial del proyecto
en GitHub.


NOTAS PARA macOS

- Requiere macOS 14 o posterior y FFmpeg/FFprobe instalados con Homebrew.
- Para compilar una app nativa, ejecuta bash packaging/macos/build_macos.sh.
- En Apple Silicon, la IA se incluye por defecto y MPS se activa cuando está disponible.
- En Intel, compila con bash packaging/macos/build_macos.sh --no-ai.
- Los bundles generados por la receta no están firmados ni notarizados. Consulta docs/PACKAGING_MACOS.md antes de distribuirlos.
