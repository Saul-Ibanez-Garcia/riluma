# Contribuir a Riluma

Gracias por tu interés en mejorar Riluma. Este proyecto está en beta; las contribuciones deben ser pequeñas, verificables y compatibles con la arquitectura existente.

## Antes de empezar

1. Abre una incidencia para describir el error o la propuesta, especialmente si cambia el comportamiento editorial.
2. Comprueba que no exista ya una incidencia o solicitud equivalente.
3. Para cambios grandes, acuerda primero el alcance y los contratos afectados.

## Entorno de desarrollo

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -e ".[desktop,dev]"
```

Instala por separado los modelos y las dependencias opcionales que necesite tu cambio. Evita descargar modelos o material audiovisual durante las pruebas unitarias.

## Reglas de implementación

- Respeta la separación entre dominio, aplicación e infraestructura.
- Mantén la lógica de negocio independiente de Qt y de los detalles de presentación.
- Prefiere funciones y clases con una responsabilidad clara.
- Conserva las API públicas y los formatos de proyecto; si necesitas romper compatibilidad, documenta una migración y añade pruebas.
- No incluyas credenciales, datos de usuarios, videos, audios, pesos de modelos ni binarios generados.
- No añadas dependencias sin justificar su necesidad, mantenimiento, licencia y tamaño.
- No transfieras material multimedia a servicios externos sin una decisión explícita y documentada del proyecto.

## Validación obligatoria

```bash
python -m compileall -q src tests tools
python -m pytest -q
```

Si modificas el renderizado, añade o ejecuta pruebas con FFmpeg/FFprobe y comprueba el archivo final con una herramienta de inspección multimedia. Describe qué pruebas requieren modelos o hardware no disponibles en CI.

## Continuidad entre entregas

Antes de iniciar una tarea, sigue [el protocolo](docs/WORK_CONTINUITY.md) y revisa `docs/WORK_STATE.json`. Cada PR actualiza estado, rama, PR, SHA y CI observado. Añade a `docs/DELIVERY_LOG.md` solo tras la fusión. Valida con:

```bash
python tools/validate_work_state.py
```

## Solicitudes de cambios

- Usa una rama con un nombre descriptivo.
- Mantén el cambio enfocado y evita reformatear módulos no relacionados.
- Añade pruebas que reproduzcan el error o cubran la nueva funcionalidad.
- Actualiza la documentación y el changelog cuando corresponda.
- Incluye el análisis de licencia y la procedencia de cualquier dependencia, modelo, fuente, icono o binario nuevo.
- Describe limitaciones conocidas y resultados reales de las pruebas; no marques una validación como realizada si no se ejecutó.

## Licencia de las contribuciones

Al enviar una contribución, aceptas que el código que aportas se distribuya bajo GPL-3.0-or-later, salvo que exista un acuerdo escrito diferente. Debes tener los derechos necesarios para realizar esa contribución y conservar los avisos de terceros.
