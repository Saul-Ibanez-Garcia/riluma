# Hoja de ruta de desarrollo de Riluma

> Plan de producto y orden de ejecución. El estado técnico vive en [EDITOR_ROADMAP.md](EDITOR_ROADMAP.md); el punto exacto de continuación vive en [WORK_STATE.json](WORK_STATE.json).

## Visión
Convertir Riluma en un editor de vídeo de escritorio completo, no destructivo y asistido por IA, con una experiencia comparable a editores modernos como CapCut, manteniendo identidad propia, procesamiento local prioritario y control del usuario.

La paridad no se mide por cantidad de botones. Una función está terminada cuando funciona en el modelo del proyecto, se previsualiza, se exporta de forma coherente, se puede deshacer/rehacer y tiene pruebas.

## Estado de partida
Esta hoja se actualiza desde `main` en cada entrega. Las PR #35 y #36 están fusionadas: comparación antes/después de color y continuidad persistente del desarrollo.

**Ya existe:** editor oscuro con biblioteca, monitor, inspector y timeline multipista; edición no destructiva; selección múltiple, grupos, ripple, slip/roll y snapping básico; miniaturas, formas de onda y preview incremental; transformaciones, keyframes y curvas de velocidad; títulos/subtítulos editables; disolución cruzada; mezcla/procesamiento de audio; corrección de color y comparación antes/después; motor de diez efectos por clip y panel funcional en el inspector (PR #37 y #38); autosave, recuperación, undo/redo y exportación MP4 multipista. Hay motores de IA para transcripción, análisis semántico, tracking, composición y dirección editorial. Lo pendiente es completar e integrar los flujos en el editor, no duplicar esos motores.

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
**Estado:** integrado en `main`.
- [x] Hoja de ruta única de producto.
- [x] Estado persistente legible por máquina.
- [x] Protocolo de inicio/cierre por conversación y entrega.
- [x] Instrucciones persistentes para agentes.
- [x] Validación automática del estado en CI.
- [x] Fusión de PR #36 y reconciliación del SHA en el siguiente inicio.

**Salida:** una nueva sesión identifica último commit, entrega, PR abiertas, validación pendiente y próxima tarea sin recordar un chat anterior.

## Fase 1 — Herramientas creativas esenciales

### 1.1 Motor no destructivo de efectos y filtros — P0
- [x] Modelo `TimelineEffect` tipado con ID estable, tipo, parámetros validados, orden y activación.
- [x] Pila serializable por clip y compatible con proyectos anteriores.
- [x] Operaciones reversibles para añadir, modificar, activar/desactivar, reordenar y eliminar.
- [x] Primeros efectos conectados a FFmpeg: desenfoque gaussiano, nitidez, viñeta, escala de grises, sepia, grano, tono, inversión y volteo horizontal/vertical.
- [x] Preview y exportación usan el mismo renderer y conservan el orden de la pila.
- [x] Panel funcional en el inspector con biblioteca, pila editable, parámetros y operaciones de duplicación (PR #38 fusionada en main).
- [x] Añadir presets visuales con reemplazo atómico de color y pila de efectos (PR #39 fusionada en main).
- [x] Compositor multi-rama por clip: glow con rama de altas luces desenfocada, mezcla screen y máscaras geométricas con alfa, feather e inversión (PR #40 fusionada).
- [ ] FX-006: keyframes locales para centro, tamaño, feather e inversión de máscaras; curvas de interpolación y modos de mezcla configurables para glow.
- [ ] FX-007: biblioteca de máscaras reutilizables persistidas como recursos del proyecto.

**Aceptación:** clips tienen pilas independientes; orden y parámetros se serializan; undo/redo restaura; el monitor renderizado y la exportación ejecutan la misma pila; la UI impide editar pistas bloqueadas o clips no visuales; el original no cambia; pruebas de modelo, editor, UI y filtergraph.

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
1. [x] Integrar el compositor multi-rama de glow y máscaras de la PR #40.
2. [ ] FX-006: animar parámetros de máscara con keyframes locales e interpolación; configurar modos de mezcla del glow.
3. [ ] FX-007: persistir máscaras reutilizables como recursos del proyecto.
3. Conectar subtítulos sincronizados por palabra a la timeline.
4. Ampliar transiciones y perfiles de exportación.
5. Mejorar proxies, caché y aceleración por hardware.

No se inicia otra fase por añadir controles visuales si la anterior no tiene persistencia, preview, render y pruebas.
