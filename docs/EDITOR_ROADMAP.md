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

- [x] Interfaz de escritorio con biblioteca de medios, monitor y línea de tiempo inferior.
- [x] Previsualización de clips de vídeo e imágenes y reproducción mediante Qt Multimedia.
- [x] Pistas de vídeo/audio, selección, arrastre, recorte desde los bordes, división, zoom y atajos básicos.
- [x] Abrir y guardar el documento de línea de tiempo dentro del proyecto Riluma.
- [x] Miniaturas de vídeo en los bloques de la línea de tiempo y formas de onda de audio para pistas de audio y audio integrado en vídeo, con extracción asíncrona y caché local.
- [x] Previsualización local de toda la composición (vídeo, superposiciones y audio sincronizado) en un proxy ligero.
- [x] Búsqueda desde la línea de tiempo durante la reproducción del montaje compuesto.
- [x] Invalidación del proxy al mover, recortar, dividir, borrar o deshacer cambios.
- [x] Caché incremental por bloques: una edición solo recompone los segmentos afectados y concatena los bloques sin volver a codificarlos.
- [x] Previsualización en vivo del clip fuente mediante elementos gráficos Qt: posición, escala, rotación y opacidad se aplican en memoria durante el arrastre y la reproducción de keyframes.
- [x] Composición multipista en vivo durante la reproducción: vídeos e imágenes como capas independientes, sincronización por cabezal, transformaciones/keyframes y audio por clip/pista sin regenerar el proxy de vídeo.
- [x] Decodificadores Qt de vídeo/audio de creación diferida y programación por intervalos: solo se inicializan los medios al entrar en el clip y el reloj procesa las capas activas.
- [x] Inspector lateral de propiedades para clips visuales y restablecimiento de transformaciones.
- [x] Manipuladores sobre el monitor para arrastrar, escalar desde las esquinas y rotar clips; la vista del clip fuente responde en vivo y cada gesto se registra como una operación única en el historial.
- [x] Ajuste magnético configurable al mover clips y recortar sus extremos, con guías visuales y referencias al inicio/final de otros clips o al cabezal.
- [x] Marcadores temporales nombrados: añadir desde el cabezal, saltar a ellos, renombrar/eliminar y deshacer/rehacer; se guardan dentro del documento de timeline.
- [x] Autosave atómico periódico y checkpoint final al cerrar; detecta cambios pendientes frente al último guardado.
- [x] Recuperación de sesión al iniciar con confirmación, restaurando timeline, marcadores, cabezal, selección, zoom y desplazamiento.
- [ ] Snapping avanzado por fotograma y marcadores de rango.

### Etapa 3 — Render del editor

- [x] Exportación MP4 desde el documento de línea de tiempo, con múltiples pistas de vídeo y superposición.
- [x] Mezcla sincronizada de audio explícito y audio incrustado en los vídeos, con velocidad de reproducción.
- [x] Conservación de transparencia en imágenes superpuestas y relleno de espacios de tiempo con fondo negro.
- [x] Exportación en trabajador Qt, progreso y cancelación sin bloquear la interfaz.
- [x] Render a archivo temporal y publicación atómica del destino solo al terminar correctamente.
- [x] Inspector de posición X/Y, escala X/Y, rotación y opacidad con edición no destructiva por clip.
- [x] Aplicación coherente de transformaciones en previsualización y exportación FFmpeg.
- [x] Keyframes por clip para animar posición, escala, rotación y opacidad con interpolación lineal.
- [x] Curvas de interpolación por intervalo: lineal, acelerar, desacelerar y suave; el inspector permite configurar la curva de salida del keyframe.
- [x] Marcadores de keyframe en la línea de tiempo y controles para añadir, actualizar y eliminar puntos desde el inspector.
- [x] Conservación de animaciones al dividir, recortar, cambiar velocidad y generar proxies de previsualización.
- [x] Clips de texto para títulos y subtítulos: crear desde la regla de tiempo, editar contenido, duración, tipografía, tamaño, color, contorno y fondo persistidos en el proyecto.
- [x] Render FFmpeg de títulos/subtítulos por intervalo, posición y opacidad; composición de texto ordenada junto con las capas visuales.
- [x] Previsualización de títulos y subtítulos en el monitor multipista en vivo.
- [x] Disolución cruzada entre clips contiguos de vídeo/imagen, con duración editable, solapamiento no destructivo, undo/redo, indicador seleccionable en la timeline, previsualización en vivo, fundido de audio incrustado y exportación FFmpeg.
- [ ] Otros tipos de transición (cortinillas, barridos y animación de máscaras).
- [x] Volumen por clip y pista, fundidos de entrada/salida y automatización con puntos y curvas, sincronizados entre el monitor en vivo y el render FFmpeg.
- [x] Normalización de loudness por clip con objetivo LUFS configurable y limitador true-peak de seguridad en la mezcla final.
- [x] Reducción espectral de ruido por clip y mejora neuronal RNNoise opcional mediante un modelo local.
- [x] Ducking automático de música bajo pistas de narración con compresión sidechain FFmpeg y ataque/liberación reflejados en el monitor en vivo.
- [x] Separación local de voz/música con Demucs como extra opcional; el WAV de voz se incorpora como nueva pista sin modificar el original.
- [ ] Perfiles de exportación configurables y cola de trabajos.
- [x] Previsualización de baja resolución con preset ultrafast, CRF 30 y audio AAC de 96 kbps.
- [ ] Cola de exportación con múltiples trabajos y perfiles configurables.

### Etapa 4 — Copiloto de edición con IA

- Selección semántica de tomas y búsqueda por contenido.
- Detección de silencios, pausas, repeticiones y momentos destacados.
- Primer corte automático editable, basado en transcripción y análisis audiovisual.
- Sugerencias de ritmo, continuidad, cobertura, encuadre, música y subtítulos.
- Edición por instrucciones en lenguaje natural con vista previa del cambio y aprobación.

### Etapa 5 — Acabado profesional

- Keyframes, rampas de velocidad, mezcla de audio y automatización.
- [x] Corrección de color básica no destructiva por clip: exposición, contraste, saturación, temperatura, matiz, luces y sombras; controles en el inspector y filtros aplicados al render FFmpeg.
- [ ] Biblioteca de LUT y scopes de color.
- [x] Comparación temporal antes/después para revisar la corrección sin alterar el proyecto.
- [x] Pila no destructiva por clip con parámetros validados, serialización, orden, activación y undo/redo; primeros filtros conectados a FFmpeg y preview.
- [x] Panel de efectos en inspector: biblioteca, pila por clip, edición de parámetros, activación, orden, duplicación y eliminación (PR #38 fusionada en main).
- [x] Cinco presets visuales integrados con reemplazo atómico de corrección de color y pila de efectos, reversión con undo/redo y preview/export mediante el renderer compartido (PR #39 fusionada en main).
- [x] Compositor multi-rama por clip para glow real y máscaras geométricas con alfa, feather e inversión (PR #40 fusionada).
- [ ] FX-006: keyframes de máscara en tiempo local del clip, interpolación lineal/suavizada y modos de mezcla configurables para glow; conservar animación al dividir, recortar, hacer roll y retimar velocidad.
- [ ] FX-007: biblioteca de máscaras reutilizables con recursos persistentes del proyecto.
- Proxies, caché de fotogramas y optimización para GPU.
- Gestión de fuentes offline, relink y paquetes portables de proyecto.

## Criterios de aceptación del núcleo

- Los medios fuente permanecen intactos después de cualquier operación.
- Las operaciones inválidas no cambian el documento ni el historial.
- Los tiempos de origen y proyecto se conservan con precisión subfotograma.
- Undo/redo restaura el estado completo y descarta correctamente la rama redo.
- Un proyecto antiguo sigue abriendo sin exigir una migración manual.
- La interfaz, los motores IA y el backend dependen del modelo de dominio, no al revés.


## Estado de la interfaz CapCut-inspired

La ventana principal adopta una distribución clara con rail de herramientas, biblioteca de medios a la izquierda, monitor y línea de tiempo multipista en el centro e inspector de propiedades a la derecha. El inspector permite editar posición X/Y, escala X/Y, rotación y opacidad de los clips visuales. Qt Multimedia se incorpora como dependencia opcional del escritorio para reproducir fuentes locales. El monitor ofrece tres flujos: reproducción de un clip fuente, composición multipista en vivo y proxy incremental de respaldo. En el modo en vivo, cada clip visual tiene su propia capa gráfica y reproductor Qt; los clips de audio usan reproductores independientes. El cabezal maestro mantiene un índice de inicios ordenado y un conjunto de capas activas: al avanzar procesa únicamente clips que entran o salen del intervalo visible, y al buscar reconstruye el conjunto mediante búsqueda binaria. Los reproductores Qt de vídeo/audio se crean de forma diferida cuando el cabezal entra por primera vez en cada clip y se reutilizan durante la sesión; así se evita abrir decodificadores para todos los medios de una línea de tiempo extensa. La composición respeta pistas ocultas, clips deshabilitados, orden visual, imágenes, opacidad, posición, escala, rotación y keyframes; las actualizaciones del inspector y los gestos de transformación se reflejan sobre la escena sin regenerar vídeo. El audio de los clips de vídeo y de las pistas de audio se reproduce desde las fuentes locales, y respeta el silencio de pista. El proxy incremental continúa disponible como alternativa: se compone localmente a un máximo de 640 píxeles por lado y 15 FPS, en bloques con caché persistente. Los clips de texto ya se muestran en el monitor multipista y se exportan. La primera transición visual disponible es la disolución cruzada entre dos clips contiguos de vídeo/imagen; su duración se persiste en el documento y el monitor/exportador aplican el fundido alfa de forma coherente. Cortinillas y barridos, junto con otros efectos, aún necesitan su compositor específico; las máscaras elíptica y rectangular ya están disponibles en la pila por clip y admiten animación mediante keyframes locales. El audio permite ajustar volumen por clip/pista, configurar fundidos, automatizar niveles con curvas, normalizar loudness por objetivo LUFS y reducir ruido. FFmpeg aplica afftdn, loudnorm y un modelo RNNoise local opcional; el mix final usa un limitador de seguridad. Las pistas pueden declararse como voz o música: la música se atenúa automáticamente mediante sidechaincompress durante la narración y el monitor en vivo refleja el ducking con ataque y recuperación suaves. La separación vocal real usa Demucs local como extra opcional; genera una pista vocals.wav alineada con el clip sin modificar el medio original. Los proyectos con procesamiento o ducking usan preview completo para conservar la mezcla.

Las transformaciones y sus fotogramas clave se almacenan en cada clip y se incluyen en el historial. Los keyframes usan tiempo local del clip; cada punto puede definir la curva del intervalo que comienza en él (lineal, acelerar, desacelerar o suave); el inspector muestra el valor interpolado en la posición del cabezal y permite añadir, actualizar y eliminar puntos, además de seleccionar su curva de salida. La línea de tiempo dibuja marcadores temporales nombrados en la regla, permite saltar, renombrar o eliminar desde el menú contextual, y los almacena en el documento con historial reversible. El editor crea checkpoints automáticos atómicos cada 20 segundos con la composición y el estado de la interfaz (cabezal, selección, zoom y scroll); al iniciar valida si el último checkpoint contiene cambios posteriores al último cierre limpio y ofrece restaurarlo. Los medios se mantienen como rutas locales y no se copian ni se envían a servicios externos. La línea de tiempo ofrece ajuste magnético configurable: al arrastrar o recortar, muestra una guía y una silueta de previsualización, y alinea los extremos del clip con el cero del proyecto, el cabezal o los extremos de otros clips dentro de una tolerancia en píxeles. Los clips de vídeo muestran una tira de ocho fotogramas extraídos con PyAV y los clips de audio muestran una forma de onda; los vídeos con pista de audio muestran una onda compacta en la parte inferior de la miniatura. La generación se ejecuta en el pool de hilos de Qt, los PNG se guardan en la caché de usuario y las claves cambian al cambiar tamaño o fecha del archivo fuente. La timeline solo solicita recursos de medios realmente referenciados por sus clips y carga los pixmaps en el hilo gráfico. El render aplica posición, escala, rotación y opacidad por fotograma mediante expresiones FFmpeg, tanto al exportar como al generar la previsualización. Los proyectos anteriores que no contienen estas propiedades cargan valores neutros. El botón «Exportar» ya genera MP4 desde el documento multipista. La composición combina las pistas de vídeo y superposición en orden de capa, respeta las posiciones, recortes y velocidades de los clips, y mezcla audio de las pistas dedicadas y audio integrado disponible en los vídeos. El render se ejecuta fuera del hilo de interfaz, informa del progreso, permite cancelación y escribe primero a un archivo temporal. Los clips de texto en pistas de superposición y subtítulos ya se muestran en el monitor multipista y se exportan con FFmpeg; la edición inicial permite crear y modificar el contenido y mantiene estilos tipográficos en el documento. Las transiciones visuales y otros efectos aún no se procesan. El flujo anterior de generación inteligente continúa disponible desde «Generador IA».

### Espacio de trabajo contextual — primera entrega

- [x] Aplicar una interfaz oscura unificada a la barra superior, biblioteca, monitor, línea de tiempo, panel de herramientas e inspector.
- [x] Convertir el rail lateral en navegación real entre Multimedia, Audio, Texto, Subtítulos y Transiciones.
- [x] Añadir paneles contextuales de Texto y Subtítulos con acciones conectadas a la creación y edición de clips existentes.
- [x] Añadir panel de Transiciones para crear, ajustar y quitar la disolución cruzada disponible.
- [x] Dividir el inspector en pestañas Vídeo, Audio y Texto; seleccionar un clip cambia a la pestaña apropiada.
- [x] Mantener Efectos y Filtros desactivados hasta que exista un motor de procesamiento real.
- [ ] Sustituir los diálogos básicos de títulos por un editor visual en línea y plantillas tipográficas.
- [ ] Añadir generación automática de subtítulos y biblioteca de estilos.
- [ ] Implementar espacios de trabajo de Efectos y Filtros cuando estén disponibles sus motores de composición y color.

### Edición avanzada de clips — primera entrega

- [x] Selección múltiple con Ctrl + clic y rango con Mayús + clic.
- [x] Seleccionar un miembro de un grupo selecciona el grupo completo.
- [x] Mover una selección o grupo como unidad sin cambiar las pistas originales.
- [x] Copiar y pegar clips conservando los tiempos relativos, referencias a medios, recortes, velocidad, keyframes y procesamiento de audio.
- [x] Duplicar la selección al final del conjunto seleccionado.
- [x] Agrupar y desagrupar clips con metadatos persistentes y compatibilidad con proyectos antiguos.
- [x] Eliminar varios clips en una sola operación reversible.
- [x] Ripple Delete por pista, con comprobaciones para impedir huecos ambiguos o solapamientos destructivos.
- [x] Añadir comandos al menú Editar y atajos de teclado.
- [x] Inserción ripple de medios con apertura sincronizada del espacio en todas las pistas.
- [x] Sobrescritura por intervalos, conservando los fragmentos no afectados sin desplazar contenido posterior.
- [x] Ripple Delete global sincronizado, con recorte de clips que cruzan los intervalos y desplazamiento de marcadores.
- [ ] Copiar transiciones junto con grupos de clips.
- [x] Selección por marco con intersección multipista, selección aditiva y alternancia con Ctrl.
- [x] Arrastre vertical de clips y grupos entre pistas con desplazamiento relativo y validación de compatibilidad.
- [x] Curvas de velocidad por puntos (0.1x–16x) con interpolación lineal, acelerar, desacelerar y suave.
- [x] Mapeo reversible entre tiempo de fuente y tiempo de montaje, con sincronización de vídeo/audio en monitor y exportación.
- [x] Arrastre directo de keyframes de transformación y puntos de velocidad dentro de los clips.
- [x] Recorte Slip y Roll con conservación de la duración o del final del conjunto y validación de límites.
- [x] Conservación de curvas y automatizaciones al recortar, dividir y generar fragmentos de previsualización.


Consulta [Edición avanzada de la línea de tiempo](ADVANCED_TIMELINE_EDITING.md) para los atajos y las restricciones de estas operaciones.


### Corrección de color por clip — primera entrega

Cada clip de vídeo o imagen puede guardar exposición (-3 a +3 EV), contraste y saturación (0–200 %), temperatura y matiz (-100 a +100), y ajustes de luces y sombras. Los valores son no destructivos, se serializan dentro del clip, conservan compatibilidad con proyectos anteriores y participan en undo/redo. El inspector de Vídeo presenta los siete controles. FFmpeg aplica exposición, ecualización, balance de color y curvas tonales durante la exportación y al generar la previsualización del montaje. Cuando hay ajustes de color, el monitor utiliza la previsualización renderizada en lugar del compositor Qt en vivo, para que la imagen mostrada coincida con los filtros de exportación. La biblioteca de LUT y los scopes siguen pendientes. La pila base de efectos ya está implementada; la pestaña Efectos y su inspector se documentan en la sección siguiente.


### Motor base de efectos por clip — primera entrega

El modelo `TimelineEffect` guarda identificador, tipo, parámetros validados y estado habilitado. Cada clip visual conserva su pila ordenada; los proyectos anteriores cargan con una pila vacía. `TimelineEditor` permite añadir, actualizar, activar/desactivar, reordenar y eliminar efectos como operaciones reversibles. El renderer aplica la misma pila durante la previsualización y la exportación FFmpeg. Los tipos iniciales son desenfoque gaussiano, nitidez, viñeta, escala de grises, sepia, grano, giro de tono, inversión y volteo horizontal/vertical. La PR #38 añade una pestaña Efectos al inspector con una biblioteca de diez filtros y una pila por clip. Permite modificar parámetros, activar/desactivar, reordenar, duplicar y eliminar efectos. Los cambios son reversibles y el monitor utiliza el renderer FFmpeg cuando existe procesamiento visual, evitando discrepancias con la exportación. La PR #38 está fusionada en main. La PR #39 incorpora cinco presets visuales integrados (Natural, Cine cálido, Película suave, Monocromo e Intenso): cada receta valida todos los parámetros, reemplaza color y pila en una única operación undo/redo y devuelve el clip al flujo normal de preview y exportación. Los presets no añaden tipos de efecto nuevos. La PR #40 incorpora un compositor multi-rama por clip: el glow separa la fuente, extrae altas luces, desenfoca esa rama y la mezcla mediante screen; las máscaras elíptica y rectangular modifican el canal alfa con centro, tamaño, feather e inversión editables. La subentrega FX-006 añade fotogramas de máscara en tiempo local del clip, evaluación de curvas lineales y suavizadas, edición contextual en el inspector y modos screen, lighten, addition, softlight, overlay y multiply para glow. Los fotogramas se serializan dentro de TimelineEffect y pasan por el mismo filtergraph de preview y exportación. La biblioteca persistente de máscaras reutilizables queda como siguiente subentrega; CI de esta rama aún debe confirmar las pruebas.
