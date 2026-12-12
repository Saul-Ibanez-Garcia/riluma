# Protocolo de continuidad

La fuente de verdad del proyecto está en GitHub, no en el historial de una conversación.

## Archivos de contexto
| Archivo | Función |
|---|---|
| `AGENTS.md` | Instrucciones persistentes para agentes. |
| `docs/WORK_STATE.json` | SHA, última entrega, tarea activa, siguientes pasos y CI. |
| `docs/DEVELOPMENT_ROADMAP.md` | Plan y prioridades del producto. |
| `docs/DELIVERY_LOG.md` | Historial de entregas fusionadas. |
| `docs/EDITOR_ROADMAP.md` | Estado técnico detallado. |
| `docs/ARCHITECTURE.md` | Límites de arquitectura y flujo de render. |

## Inicio obligatorio de cada conversación
1. Identificar `Saul-Ibanez-Garcia/riluma` y consultar el SHA real de `main`.
2. Leer `AGENTS.md`, `WORK_STATE.json`, `DEVELOPMENT_ROADMAP.md`, `DELIVERY_LOG.md`, `EDITOR_ROADMAP.md` y `ARCHITECTURE.md`.
3. Comparar el SHA actual de `main` con `baseline.main_sha`. Si cambió, revisar commits/PR fusionadas desde ese punto y reconciliar estado.
4. Consultar PR abiertas, rama/head SHA y CI. No duplicar trabajos activos.
5. Retomar primero `active_delivery`; después `current_focus` y `next_actions`.
6. Inspeccionar código y pruebas de los módulos afectados; no asumir que una función falta sin comprobarlo.

## Cierre obligatorio de cada entrega
1. Trabajar en una rama enfocada desde el último `main` verificado.
2. Implementar modelo, caso de uso, persistencia, UI, preview, render y pruebas que correspondan.
3. Ejecutar:
   ```bash
   python -m compileall -q src tests tools
   python tools/validate_work_state.py
   python -m pytest -q
   ```
4. En cambios de render, añadir/ejecutar pruebas FFmpeg/FFprobe cuando sea posible; declarar lo no ejecutado.
5. Actualizar `WORK_STATE.json` con rama, PR, commit, estado observado de CI, bloqueos y siguiente tarea.
6. Añadir a `DELIVERY_LOG.md` solo cuando esté fusionada en `main`.
7. Actualizar roadmaps y dejar una PR con resumen, pruebas reales y limitaciones.

## Definición de terminado
Una función no se declara terminada hasta que está fusionada en `main`, los criterios están cubiertos, las pruebas se han ejecutado y el estado de CI se observó. `queued` e `in_progress` no son aprobados.

## Cómo retomar desde un chat nuevo
Mensaje recomendado: **«Continúa Riluma desde GitHub y sigue el protocolo de continuidad.»** La nueva conversación debe consultar GitHub y leer estos archivos; no debe depender del recuerdo del chat anterior ni pedir que se repita la tarea pendiente.

## Límite
GitHub conserva el contexto del proyecto y el protocolo, pero no transfiere automáticamente el historial privado de un chat a otro. La continuidad se consigue actualizando el estado persistente al cerrar cada entrega y leyéndolo al comenzar la siguiente.
