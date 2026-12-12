# Registro de entregas de Riluma

Registro acumulativo de entregas fusionadas en `main`. El trabajo en revisión se registra en [WORK_STATE.json](WORK_STATE.json).

## 2026-12-12 — PR #35: Comparación antes/después de color
- **Estado:** fusionada.
- **Commit de implementación:** `0812b0336337a9854a35dd16f01d7098e32e3c75`.
- **Commit de fusión:** `affcc995b2124bcfe6fbaf65c6c7031c0e7547bc`.
- **Cambios:** vista original temporal, documento de comparación inmutable y pruebas de no mutación.
- **CI:** ejecución 48926053726 figuraba como `queued` en la última consulta; no se registra como aprobada.
- **Siguiente foco:** modelo de efectos no destructivos por clip.

## 2026-12-12 — PR #36: Hoja de ruta y continuidad persistente
- **Estado:** fusionada en `main`.
- **Commit de fusión:** `de0ba3aeb2e7aa425aa47ed327002daab903d589`.
- **Cambios:** hoja de ruta priorizada, estado persistente, protocolo de inicio/cierre, instrucciones persistentes y validador de continuidad en CI.
- **CI:** ejecución asociada a la fusión `48927923879` figuraba como `queued` en la última consulta.


## 2026-12-12 — PR #37: Motor base no destructivo de efectos
- **Estado:** fusionada en `main`.
- **Commit de implementación:** `8c834d369bb055c08813a6ffdbadbf4937b7f073`.
- **Commit de fusión:** `40b62b86bcd1835e323c08815ab99364c8d41977`.
- **Cambios:** modelo `TimelineEffect`, pila por clip, operaciones reversibles y diez filtros conectados al renderer FFmpeg.
- **CI:** ejecución `48928516217` seguía `queued` en la última consulta; no se registra como aprobada.
- **Siguiente foco:** panel de efectos en el inspector (PR #38).


## 2026-12-12 — PR #38: Panel de efectos en el inspector
- **Estado:** fusionada en `main`.
- **Commit de implementación:** `7dc26abcdb725e383b4a6db874f3bdd9b94a663e`.
- **Commit de fusión:** `e099510d6b58387d4094cadf4e2441829db4667c`.
- **Cambios:** biblioteca visual de diez efectos; pila por clip; edición de parámetros, activación, reordenación, duplicación y eliminación; routing del monitor al renderer FFmpeg cuando hay procesamiento.
- **CI:** la ejecución principal `48930122999` estaba `in_progress` al reconciliar esta entrega; no se registra como aprobada.
- **Siguiente foco:** presets visuales no destructivos (PR #39).


## 2026-12-12 — PR #39: Presets visuales no destructivos
- **Estado:** fusionada en `main`.
- **Commit de implementación:** `c6b7496872af1ad52cf78c7ef283dafb89293bc3`.
- **Commit de fusión:** `398fe0579e9ee18a545f763891b2696750363e0f`.
- **Cambios:** cinco presets visuales; reemplazo atómico de color y pila de efectos; undo/redo y aplicación desde la herramienta Efectos.
- **CI:** ejecución `48930876100` figuraba `in_progress` en la última consulta; no se registra como aprobada.
- **Siguiente foco:** compositor multi-rama para glow y máscaras geométricas (PR #40).

