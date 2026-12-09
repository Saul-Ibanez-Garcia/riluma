# Distribución Linux

El repositorio contiene recetas de construcción para Flatpak y AppImage en Linux x86_64:

```bash
./packaging/linux/build-flatpak.sh
./packaging/linux/build-appimage.sh
```

Las recetas requieren conexión a Internet, herramientas de construcción y varios GB de espacio temporal. El proceso prepara modelos locales, dependencias de escritorio y FFmpeg/FFprobe. Consulta los propios scripts para el conjunto exacto de herramientas y las versiones fijadas.

## Límites actuales

- Los scripts de este árbol no constituyen una publicación certificada de Flathub.
- La arquitectura de los paquetes Linux preparada actualmente es x86_64.
- Deben probarse los artefactos resultantes en instalaciones limpias de las distribuciones objetivo.
- La descarga de herramientas y dependencias debe mantenerse fijada y verificada por hash.

## Requisitos legales para releases

La receta actual descarga una compilación estática de FFmpeg identificada como variante GPL desde FFmpeg-Builds. Antes de distribuir cualquier AppImage o Flatpak generado con esa variante, el release debe acompañar el código fuente correspondiente, las opciones de configuración y los avisos de todas las bibliotecas incluidas, según las obligaciones de las licencias aplicables. La nota `packaging/linux/FFMPEG-BUILD-NOTICE.md` registra el artefacto de FFmpeg fijado, pero no sustituye el paquete de fuentes correspondiente.

La receta también incorpora modelos. No se deben redistribuir pesos de modelos hasta que su licencia y condiciones de uso estén verificadas para esa revisión concreta. El estado conocido y las limitaciones están documentados en `MODELS_AND_PRIVACY.md` y `THIRD_PARTY_NOTICES.md`.
