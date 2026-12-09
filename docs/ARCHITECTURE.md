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
