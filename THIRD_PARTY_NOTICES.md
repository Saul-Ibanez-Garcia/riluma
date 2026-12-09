# Avisos de componentes de terceros

Este documento es un inventario inicial de los componentes identificados en las dependencias declaradas y en las recetas de construcción de Riluma 0.1.0. No constituye un SBOM exhaustivo de un ejecutable ya construido: las dependencias transitivas y los binarios incluidos pueden cambiar con la resolución de versiones y el proceso de empaquetado.

Los componentes de terceros conservan sus titulares de derechos, avisos y licencias propios. Cuando una distribución binaria incluya una dependencia, deben conservarse también los avisos y textos que acompañen a la versión exacta redistribuida.

## Código y dependencias Python

| Componente | Uso en Riluma | Licencia conocida | Texto/Referencia |
|---|---|---|---|
| Faster-Whisper | Transcripción | MIT | [`LICENSES/MIT-SYSTRAN.txt`](LICENSES/MIT-SYSTRAN.txt), [repositorio](https://github.com/SYSTRAN/faster-whisper) |
| CTranslate2 | Motor usado por Faster-Whisper | MIT | [`LICENSES/MIT-CTranslate2.txt`](LICENSES/MIT-CTranslate2.txt), [repositorio](https://github.com/OpenNMT/CTranslate2) |
| Pillow | Procesamiento de imágenes | MIT-CMU | [`LICENSES/MIT-CMU-Pillow.txt`](LICENSES/MIT-CMU-Pillow.txt), [repositorio](https://github.com/python-pillow/Pillow) |
| PyAV | Integración multimedia con FFmpeg | BSD-3-Clause | [`LICENSES/BSD-3-Clause-PyAV.txt`](LICENSES/BSD-3-Clause-PyAV.txt), [repositorio](https://github.com/PyAV-Org/PyAV) |
| PyTorch | Inferencia de modelos | BSD-3-Clause para el proyecto principal; la distribución incluye avisos de componentes adicionales | [`LICENSES/BSD-3-Clause-PyTorch.txt`](LICENSES/BSD-3-Clause-PyTorch.txt), [repositorio y licencias](https://github.com/pytorch/pytorch) |
| Transformers | Carga y ejecución de modelos | Apache-2.0 | [`LICENSES/Apache-2.0.txt`](LICENSES/Apache-2.0.txt), [repositorio](https://github.com/huggingface/transformers) |
| Safetensors | Formato de pesos de modelos | Apache-2.0 | [`LICENSES/Apache-2.0.txt`](LICENSES/Apache-2.0.txt), [repositorio](https://github.com/huggingface/safetensors) |
| Hugging Face Hub | Descarga de modelos | Apache-2.0 | [`LICENSES/Apache-2.0.txt`](LICENSES/Apache-2.0.txt), [repositorio](https://github.com/huggingface/huggingface_hub) |
| Tokenizers | Tokenización de Transformers | Apache-2.0 | [`LICENSES/Apache-2.0.txt`](LICENSES/Apache-2.0.txt), [repositorio](https://github.com/huggingface/tokenizers) |
| NumPy | Dependencia transitiva de análisis numérico | BSD-3-Clause y avisos de componentes incluidos | [repositorio](https://github.com/numpy/numpy) |
| PySide6-Essentials / Qt for Python | Interfaz Qt Widgets opcional | LGPLv3, GPLv2/GPLv3 o licencia comercial, según modalidad | [`LICENSES/LGPL-3.0.txt`](LICENSES/LGPL-3.0.txt), [licencias oficiales de Qt for Python](https://doc.qt.io/qtforpython-6/) |
| PyInstaller | Herramienta de empaquetado | GPL-2.0-or-later con excepción del bootloader; solo herramienta de construcción | [`LICENSES/GPL-2.0.txt`](LICENSES/GPL-2.0.txt), [aviso de PyInstaller](https://pyinstaller.org/en/stable/license.html) |
| pytest | Pruebas | MIT | [repositorio](https://github.com/pytest-dev/pytest) |
| coverage.py | Cobertura de pruebas | Apache-2.0 | [`LICENSES/Apache-2.0.txt`](LICENSES/Apache-2.0.txt), [repositorio](https://github.com/nedbat/coveragepy) |

Los wheels de PyTorch, Qt/PySide6, PyAV y otras dependencias pueden incorporar bibliotecas nativas adicionales. Sus avisos específicos deben conservarse desde los paquetes binarios exactos que se utilicen; las licencias de los proyectos principales no reemplazan esas licencias transitivas.

## FFmpeg y FFprobe

Las recetas Linux obtienen un binario estático de la variante `linux64-gpl` de [FFmpeg-Builds](https://github.com/FFmpeg-Builds/FFmpeg-Builds). El origen, release, asset y hash se registran en [`packaging/linux/FFMPEG-BUILD-NOTICE.md`](packaging/linux/FFMPEG-BUILD-NOTICE.md).

La variante `gpl` incluye componentes que requieren la licencia GPL. **No se debe redistribuir un AppImage o Flatpak que incorpore ese binario hasta acompañarlo con el código fuente correspondiente al build exacto, sus opciones de configuración, parches y avisos de las bibliotecas incluidas**, conforme a los requisitos aplicables. El repositorio de código fuente de Riluma no contiene el binario FFmpeg descargado ni su paquete completo de fuentes correspondientes.

Referencias:

- [Consideraciones legales oficiales de FFmpeg](https://www.ffmpeg.org/legal.html)
- [FFmpeg-Builds: variantes y dependencias](https://github.com/FFmpeg-Builds/FFmpeg-Builds)
- [Descargas de fuentes de FFmpeg](https://ffmpeg.org/download.html)

## Modelos de IA

Los pesos de modelos no se consideran parte de la licencia GPL de Riluma. Cada modelo tiene su propia licencia y condiciones; un hash SHA-256 solo acredita integridad, no derechos de redistribución.

| Modelo fijado | Uso | Licencia declarada en su ficha consultada | Condición de publicación |
|---|---|---|---|
| `hustvl/yolos-tiny` | Detección de objetos y sujetos | Apache-2.0 | Conservar avisos y licencia del modelo. [Ficha](https://huggingface.co/hustvl/yolos-tiny) |
| `Systran/faster-whisper-medium` | Transcripción | MIT | Conservar avisos y licencia del modelo. [Ficha](https://huggingface.co/Systran/faster-whisper-medium) |
| `openai/clip-vit-base-patch32` | Análisis semántico de escenas | La ficha consultada no muestra una licencia SPDX explícita | No redistribuir los pesos incluidos o empaquetados hasta aclarar la licencia y los derechos de esa revisión. [Ficha](https://huggingface.co/openai/clip-vit-base-patch32) |

## Recursos gráficos y tipográficos

Los iconos, fuentes, imágenes de muestra y otros recursos incluidos deben auditarse individualmente antes de un release. No añadas nuevos recursos al repositorio sin registrar su origen, titular y licencia.

## Alcance y mantenimiento

- Este inventario se refiere a las dependencias declaradas en `pyproject.toml`, `requirements*.txt` y los scripts de empaquetado de esta versión.
- La resolución de dependencias no está completamente fijada mediante lockfile; una instalación posterior puede obtener versiones diferentes.
- Antes de cada release, genera un SBOM del contenido real (por ejemplo, de los paquetes Python y del árbol final de PyInstaller) y actualiza este documento con sus versiones, licencias y avisos.
- No interpretes esta lista como asesoramiento legal ni como confirmación de que un paquete binario concreto ya cumple todos los requisitos de redistribución.
