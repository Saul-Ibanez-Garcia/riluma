# FFmpeg incluido en las distribuciones Linux de Riluma

La compilación incorpora `ffmpeg` y `ffprobe` desde el artefacto estático GPL
publicado por FFmpeg-Builds. La descarga usa un release versionado e inmutable
y valida el archivo contra `checksums.sha256` publicado dentro de ese mismo
release. No se usa el alias mutable `latest`.

- Release: `autobuild-2026-12-02-15-56`
- Fecha del release: 2026-12-02 15:56 UTC
- Commit del build: `451e14d`
- Versión FFmpeg: `N-129461-ga2c031c450`
- Variante: `linux64-gpl` (x86_64, estática)
- Asset: `ffmpeg-N-129461-ga2c031c450-linux64-gpl.tar.xz`
- Manifiesto SHA-256: `checksums.sha256` del mismo release
- URL del asset: `https://github.com/FFmpeg-Builds/FFmpeg-Builds/releases/download/autobuild-2026-12-02-15-56/ffmpeg-N-129461-ga2c031c450-linux64-gpl.tar.xz`
- URL del manifiesto: `https://github.com/FFmpeg-Builds/FFmpeg-Builds/releases/download/autobuild-2026-12-02-15-56/checksums.sha256`

El script extrae del manifiesto el hash del asset versionado, exige que sea un
SHA-256 de 64 caracteres hexadecimales y verifica el archivo descargado antes
de permitir que Flatpak o AppImage lo empaqueten. El archivo se guarda en la
caché local con el nombre estable `ffmpeg-master-latest-linux64-gpl.tar.xz`
para conservar compatibilidad con ambos constructores.

**Licencia:** esta variante GPL no debe redistribuirse sin revisar y satisfacer
las obligaciones de licencia aplicables. La publicación oficial de Riluma debe
adjuntar los avisos y el código fuente correspondiente a esa compilación,
incluidas las recetas y versiones de sus bibliotecas externas. Este aviso
registra el binario que prepara el script; no sustituye el paquete de fuentes
correspondientes que deberá acompañar una publicación pública.

Fuentes:

- FFmpeg: <https://ffmpeg.org/download.html>
- FFmpeg-Builds: <https://github.com/FFmpeg-Builds/FFmpeg-Builds>
- Release fijado: <https://github.com/FFmpeg-Builds/FFmpeg-Builds/releases/tag/autobuild-2026-12-02-15-56>
