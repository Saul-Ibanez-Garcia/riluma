# Lista de comprobación para publicar

Esta lista debe completarse antes de etiquetar una versión estable o distribuir instaladores a usuarios finales.

## Código y calidad

- [ ] Suite de pruebas completa ejecutada en CI.
- [ ] Pruebas de renderizado real ejecutadas con FFmpeg/FFprobe.
- [ ] Instalación desde cero probada en cada sistema operativo anunciado.
- [ ] Versiones y hashes de dependencias y herramientas revisados.
- [ ] Secretos, archivos personales, cachés, binarios y modelos grandes excluidos.

## Licencias

- [x] Licencia elegida para el código original: GPL-3.0-or-later.
- [ ] Verificar que todos los archivos originales incluidos pueden publicarse por sus titulares bajo esta licencia.
- [ ] Revisar todas las dependencias transitivas de cada artefacto, no solo las dependencias directas.
- [ ] Aclarar y documentar la licencia de la revisión CLIP fijada antes de redistribuir sus pesos.
- [ ] Adjuntar fuentes correspondientes y avisos completos para la variante GPL de FFmpeg en cada paquete que la incluya.
- [ ] Verificar las licencias de Qt/PySide6 y conservar los avisos y mecanismos exigidos por la vía LGPL/GPL elegida.
- [ ] Revisar licencias de iconos, fuentes, imágenes, muestras audiovisuales y demás recursos incluidos.
- [ ] Generar inventario/SBOM del contenido real de AppImage, Flatpak y ejecutables Windows.

## Distribución y documentación

- [ ] Instalar y desinstalar los paquetes en sistemas limpios.
- [ ] Verificar que los avisos de licencia llegan dentro de cada paquete distribuido.
- [ ] Publicar hashes de artefactos y fuentes correspondientes.
- [ ] Revisar notas de versión, limitaciones conocidas y requisitos de hardware.
- [ ] Confirmar que los modelos incluidos son los mismos que se describen en el inventario de licencias.
