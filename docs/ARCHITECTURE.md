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
