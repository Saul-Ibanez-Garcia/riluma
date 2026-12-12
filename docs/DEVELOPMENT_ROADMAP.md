# Hoja de ruta de desarrollo de Riluma

> Plan de producto y orden de ejecución. El estado técnico vive en [EDITOR_ROADMAP.md](EDITOR_ROADMAP.md); el punto exacto de continuación vive en [WORK_STATE.json](WORK_STATE.json).

## Visión
Convertir Riluma en un editor de vídeo de escritorio completo, no destructivo y asistido por IA, con una experiencia comparable a editores modernos como CapCut, manteniendo identidad propia, procesamiento local prioritario y control del usuario.

La paridad no se mide por cantidad de botones. Una función está terminada cuando funciona en el modelo del proyecto, se previsualiza, se exporta de forma coherente, se puede deshacer/rehacer y tiene pruebas.

## Estado de partida
Esta hoja parte de `main` en `affcc995b2124bcfe6fbaf65c6c7031c0e7547bc`. La PR #35 está fusionada: añadió comparación temporal antes/después de la corrección de color.

**Ya existe:** editor oscuro con biblioteca, monitor, inspector y timeline multipista; edición no destructiva; selección múltiple, grupos, ripple, slip/roll y snapping básico; miniaturas, formas de onda y preview incremental; transformaciones, keyframes y curvas de velocidad; títulos/subtítulos editables; disolución cruzada; mezcla/procesamiento de audio; corrección básica de color y comparación antes/después; autosave, recuperación, undo/redo y exportación MP4 multipista. Hay motores de IA para transcripción, análisis semántico, tracking, composición y dirección editorial. Lo pendiente es completar e integrar los flujos en el editor, no duplicar esos motores.

## Principios de aceptación
1. Un solo documento de proyecto para edición manual, IA, texto, audio, efectos y exportación.
2. Edición no destructiva: nunca modificar el medio original.
3. Paridad de render: monitor y exportación representan la misma composición.
4. Cada operación del usuario es reversible con undo/redo.
5. Tareas pesadas fuera del hilo gráfico, cancelables y con progreso real.
6. Las propuestas de IA muestran qué cambiarán y requieren aprobación.
7. Local-first: ningún medio sale del equipo sin autorización explícita.
8. Compatibilidad hacia atrás y migraciones probadas.
9. "Hecho" requiere implementación, pruebas y CI observada; queued no significa aprobado.

## Prioridades
- **P0:** próximo trabajo o bloquea el flujo básico.
- **P1:** importante para completar el editor creativo.
- **P2:** capacidad avanzada o mejora posterior.
- **Hecho:** ya está en `main`.

## Fase 0 — Continuidad y calidad de entrega
**Estado:** en implementación en esta entrega.
- [x] Hoja de ruta única de producto.
- [x] Estado persistente legible por máquina.
- [x] Protocolo de inicio/cierre por conversación y entrega.
- [x] Instrucciones persistentes para agentes.
- [x] Validación automática del estado en CI.
- [ ] Fusionar esta entrega y sincronizar el SHA en el siguiente inicio.

**Salida:** una nueva sesión identifica último commit, entrega, PR abiertas, validación pendiente y próxima tarea sin recordar un chat anterior.

## Fase 1 — Herramientas creativas esenciales

### 1.1 Motor no destructivo de efectos y filtros — P0, siguiente tarea
- Modelo tipado con ID estable, tipo, parámetros validados, orden y activación.
- Pila por clip, preparada para extenderse a pista/composición.
- Añadir, configurar, reordenar, duplicar, activar/desactivar y eliminar.
- Persistencia, migraciones, undo/redo y compatibilidad con proyectos antiguos.
- Primeros efectos: desenfoque, nitidez, viñeta, grano, glow y filtros básicos.
- Misma pila en preview y exportación FFmpeg.
- Efectos pesados en workers y preview cancelable.

**Aceptación:** clips pueden tener pilas distintas; orden afecta al resultado; parámetros persisten; undo/redo restaura; preview y export coinciden; el original no cambia; pruebas de modelo, UI y filtergraph.

### 1.2 Biblioteca de transiciones — P1
- Barridos, deslizamientos, zoom, cortinillas y transiciones con máscaras.
- Duración, dirección, suavizado y parámetros configurables.
- Reglas seguras con recorte, movimiento y operaciones ripple.

**Aceptación:** transición seleccionable en timeline, persistente, reversible y coherente en preview/export.

### 1.3 Texto y recursos gráficos — P1
- Edición visual desde el monitor.
- Plantillas de títulos, lower thirds, rótulos y llamadas.
- Animaciones de entrada/salida y presets.
- Stickers, formas y recursos con procedencia/licencia documentadas.

### 1.4 Subtítulos editoriales — P0/P1
- Conectar transcripción y alineación al proyecto abierto.
- Crear subtítulos desde un clip o secuencia completa.
- Edición por frase/palabra, tiempos, resaltado de palabra activa y estilos.
- Exportación SRT/VTT y subtítulos incrustados.
- Traducción/diarización como capacidades opcionales.

**Aceptación:** generar, corregir, mover y recortar subtítulos; conservar sincronía; generar fuera del hilo UI y permitir cancelar.

## Fase 2 — Color, acabado y entrega

### 2.1 Color profesional — P1
- Importación validada de LUT 3D `.cube`.
- Ruedas de color, curvas RGB y controles HSL.
- Scopes: waveform, vectorscope e histograma.
- Mantener comparación antes/después.
- Mismos ajustes en monitor y exportación.

### 2.2 Exportación profesional — P1
- Perfiles de resolución, aspecto, FPS, contenedor, códec, bitrate/CRF y audio.
- Cola de trabajos, reordenación, cancelación y reintento.
- Progreso real, destino y errores claros.
- Presets para redes y alta calidad.

**Aceptación:** varios trabajos sin bloquear el editor; cancelación no publica archivos parciales; perfiles reutilizables.

### 2.3 Rendimiento — P1/P2
- Proxies configurables, caché de fotogramas y decodificación eficiente.
- Métricas locales de CPU/memoria/GPU.
- Aceleración por hardware detectada y fallback software.
- Benchmarks repetibles para proyectos largos.

### 2.4 Proyecto portable y medios — P1
- Consolidar gestión offline/relink existente.
- Paquetes con proyecto, medios seleccionados, proxies y recursos.
- Detectar rutas rotas/duplicados sin sobrescribir originales.

## Fase 3 — Copiloto de edición con IA

### 3.1 Edición por transcripción — P0/P1
- Seleccionar/eliminar palabras, frases, pausas y repeticiones desde texto sincronizado.
- Convertir cambios a operaciones reales de timeline manteniendo vídeo/audio sincronizados.
- Mostrar resumen de cortes antes de aplicar.

### 3.2 Reencuadre y tracking — P1
- Integrar tracking existente con keyframes de posición/escala.
- Reencuadre 9:16, 1:1 y 16:9.
- Selección de sujeto, zonas seguras y suavizado de trayectoria.

### 3.3 Copiloto por instrucciones — P1
- Interpretar «recorta las pausas», «da más ritmo» o «sube la música aquí».
- Generar propuestas con clips, tiempos y parámetros afectados.
- Comparar antes/después y pedir aprobación.
- Aplicar como operación reversible.

### 3.4 Automatización editorial — P2
- Búsqueda semántica de tomas.
- Sugerencias de ritmo, continuidad, cobertura, orden y música.
- Detección prudente de saltos de eje/repeticiones con confianza.
- Primer montaje editable, nunca irreversible.

### 3.5 Herramientas visuales IA — P2
- Eliminación de fondo y máscaras asistidas.
- Tracking de objetos/personas y anclaje de gráficos.
- Eliminación de objetos solo con estabilidad temporal revisable.
- Documentar GPU, modelos, licencias, descargas y privacidad.

## Fase 4 — Experiencia de producto
- Búsqueda/organización de biblioteca, favoritos, colecciones y presets.
- Atajos configurables, menús contextuales y paneles redimensionables.
- Espacios de trabajo guardables, ayuda contextual y onboarding.
- Accesibilidad: teclado, etiquetas, contraste y escalado.

## Fase 5 — Estabilidad y distribución
- CI automatizada de Windows además de Linux/macOS.
- Pruebas de instalación limpia, reproducción, proyectos y exportación en Windows.
- Verificar empaquetado, dependencias multimedia y modelos por plataforma.
- Proyectos de prueba pequeños y redistribuibles.
- Auditoría de licencias de FFmpeg, modelos, LUT, fuentes y recursos.
- Versiones beta con notas y limitaciones conocidas.

## Orden inmediato
1. Fusionar y validar el mecanismo de continuidad.
2. Diseñar `EffectInstance` y la pila no destructiva por clip.
3. Integrar con preview, render FFmpeg, undo/redo y persistencia.
4. Crear el panel funcional de Efectos/Filtros.
5. Añadir presets y primeros efectos.
6. Continuar con subtítulos palabra por palabra y transiciones.

No se inicia otra fase por añadir controles visuales si la anterior no tiene persistencia, preview, render y pruebas.
