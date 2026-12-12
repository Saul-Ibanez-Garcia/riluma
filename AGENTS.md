# Riluma — instrucciones persistentes para agentes

## Regla principal: retomar, no reiniciar
Antes de cambiar código:
1. Lee este archivo y `docs/WORK_CONTINUITY.md`.
2. Lee `docs/WORK_STATE.json` y `docs/DEVELOPMENT_ROADMAP.md`.
3. Lee `docs/EDITOR_ROADMAP.md` y `docs/ARCHITECTURE.md`.
4. Consulta el SHA actual de `main`, commits, PR abiertas y CI.
5. Compara `main` con `baseline.main_sha` y reconcilia las diferencias.
6. Retoma primero `active_delivery`; después `current_focus` y `next_actions`.

No pidas al usuario información ya registrada. No abras otra rama para una tarea que esté en una PR activa.

## Implementación
- Respeta edición no destructiva, local-first y paridad preview/render.
- Reutiliza motores existentes; no dupliques algoritmos sin justificación.
- No añadas controles sin comportamiento real.
- Añade pruebas y documentación con el código.
- Mantén PRs enfocadas y revisables.
- No afirmes que una prueba pasó si no se observó.

## Entrega
- Ejecuta compilación, validador y pruebas.
- Actualiza `docs/WORK_STATE.json` con rama, PR, SHA, CI observado, bloqueos y tarea siguiente.
- Añade a `docs/DELIVERY_LOG.md` solo cuando esté fusionado.
- Actualiza roadmaps y deja una PR con resumen, pruebas y limitaciones.
- No marques una función como terminada antes de que esté fusionada.

Protocolo: [docs/WORK_CONTINUITY.md](docs/WORK_CONTINUITY.md).
