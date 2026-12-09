# Modelos locales y privacidad

Riluma utiliza modelos locales para tareas de transcripción, análisis semántico y seguimiento de sujetos. Las inferencias descritas por el código se ejecutan en el equipo del usuario después de instalar los modelos y dependencias.

## Modelos referenciados

| Modelo | Uso | Revisión fijada en el instalador | Situación de licencia conocida |
|---|---|---|---|
| `openai/clip-vit-base-patch32` | Relevancia semántica de escenas | `c7244be81152024ce0e99ac8d2e373a8953d9f9a` | La ficha consultada no muestra una licencia SPDX explícita. No redistribuir sus pesos en releases hasta aclarar los derechos de esa revisión. |
| `hustvl/yolos-tiny` | Detección de objetos/sujetos | `1a00cc14a139ff40bac9aa00c745915cb7b5b751` | La ficha del modelo declara Apache-2.0. |
| `Systran/faster-whisper-medium` | Transcripción | `4d9f76bb96174a5625e9ed85e89be563d98d528c` | La ficha del modelo declara MIT. |

Los instaladores fijan revisiones y validan hashes, pero la comprobación de integridad criptográfica no equivale a una autorización de redistribución.

## Conexiones de red

La instalación inicial puede contactar con PyPI, el índice oficial de PyTorch, Hugging Face y el origen de FFmpeg para obtener dependencias, modelos y herramientas. La disponibilidad de funciones sin conexión depende de que esos recursos ya estén instalados localmente.

No se debe describir la instalación como totalmente offline. Antes de introducir nuevos proveedores remotos o enviar medios fuera del equipo, se debe documentar el flujo, los datos transferidos y el consentimiento necesario.

## Datos del usuario

No incluyas en incidencias ni pull requests archivos multimedia privados, transcripciones, proyectos personales, rutas con nombres de usuario, tokens o claves. Usa recursos sintéticos o materiales con autorización de uso.
