# Mezcla y procesamiento de audio

## Roles de pista y ducking

Selecciona un clip que pertenezca a la pista que quieres configurar y usa **Función de pista** en el inspector:

- **Voz / narración** identifica las pistas que activarán el sidechain.
- **Música** identifica las pistas que pueden reducir su nivel cuando haya voz.
- **Efectos** y **General** participan en la mezcla normal sin activar ducking.

Activa **Atenuar música cuando habla la voz** en las pistas de música. El umbral, la relación de compresión, el ataque, la liberación y la atenuación máxima se pueden ajustar desde el inspector. El render usa el compresor sidechain de FFmpeg; el ajuste de atenuación limita la mezcla comprimida con la señal original para controlar la profundidad máxima. El monitor en vivo utiliza los intervalos de los clips de voz con rampas de ataque y recuperación, por lo que sirve como referencia de montaje, no como medidor RMS de la señal vocal.

## Normalización y limpieza

La normalización es por clip. Activa **Normalizar volumen del clip** y elige un objetivo entre -24 y -9 LUFS. El render aplica loudness normalizado antes de sumar las pistas y utiliza un limitador de pico de seguridad al final de la mezcla.

**Reducción de ruido** controla la intensidad del filtro espectral FFmpeg `afftdn`. Valores altos pueden eliminar parte del sonido útil; conviene comparar con el original y empezar con ajustes moderados.

Para usar un modelo RNNoise, selecciona un archivo `.rnnn` compatible con el filtro `arnndn` de tu compilación de FFmpeg. Este paso también se realiza al exportar.

Estos filtros se procesan al generar la exportación final. El monitor de composición en vivo mantiene la reproducción ligera y refleja volumen, fundidos y ducking temporal; no ejecuta normalización LUFS, afftdn ni arnndn.

## Separación de voz con Demucs

Demucs genera una pista vocal separada de la mezcla y Riluma la añade como nuevo clip en una pista de narración. El medio original no se modifica.

La dependencia es opcional. En una instalación desde el código fuente se puede añadir con:

```bash
pip install -e ".[audio-separation]"
```

La primera ejecución puede descargar los pesos del modelo Demucs. El archivo de audio que seleccionas se procesa localmente; no se envía a un servicio externo. El resultado se guarda en la carpeta de stems de datos de la aplicación y se referencia como un medio más del proyecto.

## Formatos y compatibilidad

La separación vocal espera un medio de audio o vídeo que tenga una pista de audio. Los modelos RNNoise son opcionales y deben estar disponibles en el equipo. Los proyectos anteriores siguen utilizando los valores por defecto: sin normalización, sin reducción de ruido, rol de pista general y ducking desactivado.
