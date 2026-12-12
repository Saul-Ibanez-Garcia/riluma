# Arquitectura de Riluma

## Capas principales

El código de negocio y los casos de uso están separados de la interfaz Qt y de los adaptadores multimedia.

```text
src/
├── riluma_backend/
│   ├── domain/          # Modelos y reglas del dominio
│   ├── application/     # Casos de uso, puertos y orquestación
│   └── infrastructure/  # Repositorios, caché, adaptadores y composición
├── riluma_desktop/      # Aplicación de escritorio Qt Widgets
└── *.py                 # Fachadas y motores multimedia de compatibilidad
```

## Dominio

`riluma_backend/domain/` mantiene modelos de proyecto, escenas y trabajos independientes de Qt, FFmpeg y almacenamiento.

## Aplicación

`riluma_backend/application/` contiene los casos de uso, los contratos de los puertos y la coordinación de trabajos. El orquestador administra progreso, cancelación cooperativa, reintentos y recuperación de tareas persistidas.

## Infraestructura

`riluma_backend/infrastructure/` contiene adaptadores para los motores existentes, composición de servicios, persistencia JSON, migraciones de proyectos y límites de recursos.

## Presentación

`riluma_desktop/` implementa la interfaz con Qt Widgets. La interfaz invoca servicios de aplicación; el dominio no debe importar módulos de Qt.

## Compatibilidad de módulos

Algunos módulos de `src/` exponen fachadas que mantienen contratos internos entre servicios. Antes de modificarlos, añade pruebas que cubran a sus consumidores y verifica los cambios de empaquetado.

## Flujo de generación

1. La aplicación valida las fuentes y las opciones del proyecto.
2. Los servicios analizan material visual y sonoro, y preparan información de escenas y transcripción.
3. El planificador crea una propuesta de montaje y continuidad.
4. El pipeline construye segmentos, transiciones, subtítulos y mezcla de audio.
5. FFmpeg produce el archivo final y las verificaciones comprueban su integridad.

Los detalles exactos del flujo pueden variar por las opciones de generación y los modelos disponibles. Consulta las pruebas de cada servicio como referencia ejecutable.


## Continuidad audiovisual guiada por acción

El seguimiento local de sujetos produce perfiles temporales prudentes por toma: tipo de movimiento, dirección, confianza de la trayectoria y compatibilidad básica con los verbos de la narración. El Action & Story Director compara los perfiles de planos adyacentes y diferencia:

- continuidad de la acción y de la dirección;
- acción que empieza o se resuelve;
- inversión de dirección;
- cambio de sujeto;
- falta de evidencia o posible contradicción entre tracking y narración.

El Transition Engine usa esa comparación después de obtener las trayectorias YOLOS. Cuando una acción medida continúa o se resuelve, puede sustituir efectos muy llamativos por un corte limpio sin alterar la duración de solapamiento reservada por el planificador. Una inversión de dirección se conserva como posible decisión narrativa, moderando solo los efectos agresivos. Una discrepancia entre la acción detectada y la narración se marca para revisión humana y no reescribe el contenido.

Las señales requieren confianza mínima y cobertura temporal suficiente. Si YOLOS, Torch, Transformers o FFmpeg no están disponibles, el planificador mantiene su selección y transiciones habituales. Los cambios son parte de la propuesta de montaje y siguen siendo editables; no se infiere identidad persistente de una persona entre archivos distintos.


## Análisis de continuidad de secuencia completa

El seguimiento YOLOS puede calcular una firma cromática HSV compacta del recorte del sujeto, agregada a partir de varias muestras dentro de cada toma. El Action & Story Director puede comparar esas firmas entre planos del mismo montaje para crear candidatos de recurrencia visual. La asociación exige categoría coincidente, confianza mínima, similitud elevada y margen frente a candidatos alternativos; cuando el resultado es ambiguo, no fuerza un enlace.

Estas firmas son descriptores visuales de baja resolución, no reconocimiento facial ni identificación biométrica. Los identificadores de secuencia son efímeros, locales a una exportación y no persisten entre proyectos o videos. No se exportan en el informe de calidad: solo se guardan métricas agregadas de cobertura y recurrencia.

El análisis de secuencia también relaciona las acciones observadas en reapariciones de un sujeto, detecta cambios de escala entre plano abierto, medio, cerrado y detalle, y avisa de repeticiones prolongadas de la misma escala o de un espacio de mirada que contradice la dirección medida. La guía de perspectiva es una recomendación revisable; no reordena escenas ni inventa ángulos, posiciones de cámara o identidades que los datos disponibles no permiten medir.


## Cinematic Coverage Director

El Cinematic Coverage Director evalúa la cobertura de la secuencia usando las escalas de plano medidas por Intelligent Composition: abierto, medio, cerrado y detalle. Resume la distribución de escalas y sus transiciones, identifica desajustes heurísticos entre escala y función narrativa, y detecta repeticiones prolongadas de escala para un candidato visual recurrente.

Cuando el plan semántico ha conservado alternativas de AutoRepair, el director puede seleccionar un conjunto pequeño de candidatos para análisis adicional. Las alternativas se procesan con el mismo tracker YOLOS local que las tomas seleccionadas. Una propuesta solo se emite cuando hay categoría genérica coincidente, escala distinta, confianza de tracking suficiente, similitud cromática suficiente y puntuación semántica por encima del umbral configurado. Si no hay tracking fiable, la alternativa no se presenta como cobertura confirmada.

Las propuestas incluyen escala actual y propuesta, puntuación semántica, similitud visual, calidad auxiliar y explicación editorial. Permanecen asociadas al clip como opciones de revisión; nunca sustituyen ni reordenan el montaje, no cambian los tiempos y no alteran automáticamente los efectos. La evaluación de calidad conserva métricas agregadas y resúmenes de recomendaciones, no rutas de las alternativas.

Las preferencias de escala según función narrativa son heurísticas de revisión, no reglas estéticas obligatorias. La cobertura cinematográfica no se reduce a variar escalas: el criterio humano sigue siendo necesario para valorar intención, ritmo, eje, raccord, actuación y motivación del corte. El análisis utiliza el tracking y las señales semánticas locales ya disponibles; no requiere nuevos proveedores ni transfiere medios.


## Cinematic Coverage Review en escritorio

Cuando el render produce alternativas de cobertura verificadas, la aplicación Qt pausa el pipeline después del análisis y antes de renderizar los segmentos. El diálogo compara el fotograma central del plano seleccionado con el de la alternativa, muestra la escala y las métricas de coincidencia, y permite elegir una alternativa por escena. La opción inicial siempre conserva el plano actual; cerrar el diálogo o continuar sin cambios descarta las propuestas.

La extracción de miniaturas se ejecuta en trabajadores `QThread` con timeout acotado. El hilo de render solicita la decisión mediante una señal Qt y espera un evento; la interfaz no bloquea su propio event loop. El callback de revisión es temporal y se elimina de los ajustes antes de generar el informe y el paquete de entrega.

Al aprobar una alternativa, el plan sustituye únicamente la ruta y el punto de entrada de ese fragmento; mantiene la duración original y las posiciones de corte. La aplicación vuelve a validar la existencia de la fuente, los límites de recorte y los solapamientos con otros usos de ese mismo archivo. También actualiza el encuadre y las trayectorias del sujeto con el tracking de la alternativa. Una selección inválida se rechaza y conserva el original. Las decisiones aceptadas, rechazadas o descartadas se resumen en el informe de calidad sin almacenar rutas ni payloads privados de comparación.



## Núcleo de edición no destructiva

`riluma_backend.domain.timeline_models` define los documentos de montaje, la biblioteca de medios, las pistas y los clips sin depender de Qt ni de FFmpeg. Cada clip referencia un medio fuente mediante identificadores estables y conserva por separado sus tiempos de entrada/salida de origen y su posición en el proyecto. La duración del clip se deriva de esos valores y de la velocidad de reproducción.

`riluma_backend.application.timeline_editor` ofrece operaciones reversibles para insertar, dividir, recortar, mover, acelerar y eliminar clips. Los cambios crean nuevos documentos inmutables y se registran en un historial limitado con undo/redo. Las pistas bloqueadas y las referencias inválidas impiden operaciones; las fuentes originales permanecen intactas.

El documento de línea de tiempo se guarda como un bloque versionado dentro del proyecto Riluma existente. Sus rutas de medios se serializan relativas al proyecto cuando es posible y se resuelven al cargarlo. Los proyectos anteriores que no contienen una línea de tiempo reciben una estructura vacía compatible, sin modificar sus archivos fuente durante la carga.

Este núcleo es la base de la interfaz multipista, el monitor de previsualización y el render por composición. La interfaz todavía no expone todas estas operaciones: su integración visual se desarrolla en la siguiente etapa descrita en [EDITOR_ROADMAP.md](EDITOR_ROADMAP.md).


## Efectos de composición por clip

La pila `TimelineEffect` distingue operaciones lineales y operaciones que necesitan varias ramas. Los filtros lineales se encadenan en el orden guardado. `glow` duplica temporalmente la imagen con `split`: una rama conserva la fuente y la segunda recorta las altas luces, aplica desenfoque gaussiano y se combina mediante el modo de mezcla persistido (`screen`, `lighten`, `addition`, `softlight`, `overlay` o `multiply`). Las máscaras elíptica y rectangular convierten el flujo a `yuva420p` y modifican el canal alfa mediante `geq`; sus valores base son centro normalizado, tamaño, feather e inversión. Cada máscara puede guardar fotogramas `EffectKeyframe` en segundos locales del clip. Los parámetros presentes en cada fotograma se interpolan de acuerdo con la curva del fotograma izquierdo (`linear`, `ease_in`, `ease_out` o `ease_in_out`), y el renderer los traduce a expresiones temporales de FFmpeg. Los datos nuevos se serializan dentro de `TimelineEffect`; los proyectos anteriores reciben `screen` y una lista de fotogramas vacía. La misma función construye el filtergraph para exportación y previsualización renderizada, sin modificar los medios fuente. Las operaciones de dividir, recortar, roll y cambio de velocidad remapean o limitan los keyframes de máscara junto con los del clip para evitar fotogramas fuera de duración y preservar el estado animado en los nuevos límites. Los recursos de máscaras reutilizables a nivel de proyecto se incorporarán en una subentrega posterior.
