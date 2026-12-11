# Evolución de Riluma hacia un editor de vídeo con IA

## Objetivo de producto

Riluma evolucionará de un generador de vídeos cortos a un editor de escritorio no destructivo. La edición manual y la asistencia de IA compartirán el mismo documento de proyecto y el mismo motor de renderizado. La IA analizará, propondrá y explicará cambios; el usuario conservará el control de su aplicación.

## Principios

- **Edición no destructiva:** los clips son referencias a medios fuente con límites de entrada/salida. Ninguna operación edita ni sobrescribe el archivo original.
- **Un solo proyecto:** edición manual, generación automática, subtítulos, audio y herramientas de IA modifican el mismo documento de línea de tiempo.
- **Decisiones revisables:** las propuestas de IA se presentan como cambios editables y requieren aprobación explícita antes de aplicarse.
- **Local-first:** el análisis y el render usan recursos locales cuando están disponibles. Ningún medio se envía a un proveedor externo sin autorización.
- **Render coherente:** la exportación se genera a partir del documento de línea de tiempo, no de una segunda representación que pueda divergir.
- **Recuperación:** guardado, autosave, undo/redo y validación de referencias forman parte del editor, no son añadidos posteriores.

## Etapas de desarrollo

### Etapa 1 — Núcleo de línea de tiempo

- Biblioteca de medios con identificadores estables.
- Pistas de vídeo, audio, superposición y subtítulos.
- Clips con tiempos de fuente, posición en proyecto y velocidad de reproducción.
- Operaciones reversibles: insertar, dividir, recortar, mover, cambiar velocidad y eliminar.
- Persistencia versionada de la línea de tiempo dentro del proyecto existente.

### Etapa 2 — Espacio de trabajo de edición

- Visor de previsualización con reproducción, pausa, búsqueda y monitor de tiempo.
- Panel de recursos con miniaturas, duración, forma de onda y metadatos.
- Línea de tiempo multipista con zoom, selección, arrastre, snapping y marcadores.
- Herramientas de edición y atajos de teclado.
- Guardado automático y restauración de sesión.

### Etapa 3 — Render del editor

- Render por composición de pistas y clips, con audio sincronizado.
- Transiciones, transformaciones, recorte, posición, escala y opacidad.
- Subtítulos, títulos y gráficos en pistas editables.
- Cola de exportación, perfiles, previsualización de baja resolución y cancelación segura.

### Etapa 4 — Copiloto de edición con IA

- Selección semántica de tomas y búsqueda por contenido.
- Detección de silencios, pausas, repeticiones y momentos destacados.
- Primer corte automático editable, basado en transcripción y análisis audiovisual.
- Sugerencias de ritmo, continuidad, cobertura, encuadre, música y subtítulos.
- Edición por instrucciones en lenguaje natural con vista previa del cambio y aprobación.

### Etapa 5 — Acabado profesional

- Keyframes, rampas de velocidad, mezcla de audio y automatización.
- Corrección de color y efectos configurables.
- Proxies, caché de fotogramas y optimización para GPU.
- Gestión de fuentes offline, relink y paquetes portables de proyecto.

## Criterios de aceptación del núcleo

- Los medios fuente permanecen intactos después de cualquier operación.
- Las operaciones inválidas no cambian el documento ni el historial.
- Los tiempos de origen y proyecto se conservan con precisión subfotograma.
- Undo/redo restaura el estado completo y descarta correctamente la rama redo.
- Un proyecto antiguo sigue abriendo sin exigir una migración manual.
- La interfaz, los motores IA y el backend dependen del modelo de dominio, no al revés.
