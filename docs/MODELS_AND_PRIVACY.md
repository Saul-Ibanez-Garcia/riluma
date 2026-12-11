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

## Umbral de coincidencia semántica CLIP

El planificador usa la similitud coseno de vectores CLIP normalizados para decidir si una toma constituye una coincidencia semántica suficiente. El valor inicial de `0.25` es un umbral operativo heurístico, no una probabilidad ni una garantía de pertinencia editorial.

Se puede ajustar antes de iniciar Riluma mediante la variable de entorno `RILUMA_CLIP_MIN_SIMILARITY`, con un valor finito entre `-1` y `1`. Un valor mayor exige coincidencias más estrictas. La configuración debe calibrarse con una colección representativa de narraciones y fotogramas etiquetados como pertinentes/no pertinentes; no se debe interpretar el valor predeterminado como validación empírica.

Cuando ninguna candidata supera el umbral, AutoDirector conserva la mejor opción solo como borrador, desactiva sus alternativas automáticas de reparación y marca la escena para revisión humana. La evaluación editorial informa cuántas escenas quedaron por debajo del mínimo. No se descartan ni se reemplazan silenciosamente materiales del usuario.


## Calibración local del umbral CLIP

Riluma incluye el comando `riluma-semantic-calibrate` (también disponible como `python -m semantic_calibration`). Requiere las dependencias opcionales de IA, un modelo CLIP que ya esté instalado localmente y FFmpeg. No descarga pesos ni envía videos o narraciones a servicios externos.

Crea un archivo JSON de manifiesto. Las rutas de `video_path` son relativas a la ubicación del manifiesto:

```json
{
  "schema_version": 1,
  "samples": [
    {
      "id": "bosque-01-relevante",
      "video_path": "media/bosque.mp4",
      "timestamp": 2.4,
      "narration": "Una persona camina por el bosque.",
      "relevant": true
    },
    {
      "id": "bosque-01-no-relevante",
      "video_path": "media/bosque.mp4",
      "timestamp": 7.2,
      "narration": "Un gráfico muestra datos financieros.",
      "relevant": false
    }
  ]
}
```

Etiqueta `relevant=true` solo cuando el fotograma representa suficientemente la idea narrada; usa `false` para coincidencias que no resultan pertinentes. Cada video debe aportar ejemplos positivos y negativos cuando sea posible. Si un mismo original aparece en varias copias con rutas distintas, asigna el mismo `group_id` opcional para mantenerlas en una sola partición.

Ejecuta:

```bash
riluma-semantic-calibrate calibration.json \\
  --model-path "/ruta/a/tu/modelo-clip" \\
  --output semantic-calibration-report.json \\
  --minimum-per-class 10 \\
  --validation-fraction 0.20
```

El proceso extrae fotogramas y calcula la misma combinación CLIP global/regional del montador. Separa videos completos en entrenamiento y validación, optimiza la exactitud balanceada sobre entrenamiento y reporta por separado precisión, sensibilidad, especificidad, F1 y exactitud balanceada en validación. Requiere al menos 10 ejemplos de cada clase en entrenamiento y 2 de cada clase en validación; si no puede separar grupos sin fuga de información, se detiene en lugar de dividir fotogramas del mismo video.

El umbral recomendado se imprime como `RILUMA_CLIP_MIN_SIMILARITY=...`. El proceso no cambia automáticamente la configuración predeterminada: valida el resultado con otros videos, cámaras, idiomas y estilos antes de adoptarlo. Las métricas de validación siguen siendo una estimación dependiente del tamaño y la representatividad del conjunto.

## Progresión narrativa

El análisis retórico anota señales de gancho, contexto, desarrollo, remate, cierre y llamada a la acción. Separa indicios lingüísticos de inferencias basadas solo en posición y puede señalar cambios de orden sospechosos. No interpreta por sí mismo la verdad de la historia ni asume que todos los videos tengan que ser lineales. Las etiquetas solo guían desempates cuando CLIP ofrece opciones semánticamente próximas; nunca desplazan una coincidencia CLIP claramente superior ni reescriben automáticamente la narración.
