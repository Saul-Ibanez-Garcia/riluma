# Edición avanzada de la línea de tiempo

Este bloque añade operaciones no destructivas para trabajar con varios clips desde la línea de tiempo.

## Selección

- Clic: selecciona un clip. Si pertenece a un grupo, selecciona también los demás miembros.
- Ctrl + clic: añade o quita un clip (o su grupo) de la selección.
- Mayús + clic: selecciona el rango entre el clip ancla y el clip pulsado, dentro de la misma pista.
- Arrastrar una selección de varios clips mueve todos los clips seleccionados por el mismo desplazamiento temporal. Los grupos se mueven como una unidad y conservan sus pistas.

## Portapapeles y duplicación

- **Ctrl+C** copia una instantánea de los clips seleccionados, incluyendo los miembros de los grupos.
- **Ctrl+V** pega en la posición del cabezal. Conserva el espacio temporal relativo, los recortes, velocidad, transformaciones, keyframes y ajustes de audio; crea identificadores nuevos y reutiliza los medios fuente.
- **Ctrl+D** duplica la selección después del final más tardío de los clips copiados.
- Las transiciones conectadas no se copian en esta primera versión. Para copiar esos clips, quita antes la transición.

El portapapeles es interno a la sesión y no se guarda en el proyecto. Los archivos fuente no se duplican ni se modifican.

## Agrupación

- **Ctrl+G** agrupa la selección.
- **Ctrl+Mayús+G** desagrupa la selección.
- Seleccionar, mover, copiar o eliminar un miembro representa al grupo completo.
- Los clips que participan en una transición no se pueden agrupar ni mover como parte de un grupo hasta retirar esa transición.
- El identificador de grupo se almacena en cada clip. Los proyectos anteriores se abren con el identificador vacío, sin migración manual.

## Eliminar y Ripple Delete

- **Supr** elimina los clips seleccionados, sin cerrar huecos.
- **Mayús+Supr** ejecuta Ripple Delete: elimina los clips seleccionados y desplaza hacia la izquierda los clips posteriores de esa misma pista para cerrar los intervalos retirados.

Para evitar desincronizaciones, Ripple Delete se limita a clips de una misma pista. Rechaza la operación cuando otro clip se solapa con alguno de los intervalos que se quieren retirar o cuando un clip seleccionado participa en una transición. No cambia otras pistas ni mueve marcadores globales. Las operaciones se registran como un único paso de deshacer/rehacer.

## Restricciones y seguridad

- Las pistas bloqueadas no se pueden modificar.
- El movimiento de grupos conserva las pistas de cada miembro.
- Pegar requiere que las pistas y los medios originales sigan presentes en el proyecto y que las pistas de destino estén desbloqueadas.
- La selección múltiple, el portapapeles y la selección activa son estado de interfaz; el contenido del montaje y los grupos sí se guardan en el documento.


## Inserción, sobrescritura y sincronización multipista

- **Insertar medio · ripple** (`Ctrl+Shift+I`): inserta el medio seleccionado en la posición del cabezal y abre el mismo espacio en todas las pistas. Los clips que cruzan el punto se dividen conservando sus fragmentos, límites de fuente, velocidad, transformaciones, keyframes de audio y fundidos.
- **Sobrescribir medio** (`Ctrl+Shift+O`): reemplaza únicamente el intervalo y la pista ocupados por el medio insertado. Los fragmentos no cubiertos de los clips existentes se conservan; el contenido posterior no se desplaza.
- **Ripple Delete global** (`Ctrl+Shift+Delete`): elimina temporalmente en todas las pistas los intervalos definidos por la selección, recorta los clips que atraviesan esos intervalos y desplaza el contenido posterior junto con los marcadores.
- Las tres operaciones se registran como una sola acción de deshacer/rehacer. Las operaciones globales se rechazan sin modificar el proyecto si necesitan cambiar una pista bloqueada o cortar un clip participante en una transición.

- **Pegar con inserción** (`Ctrl+Shift+V`): inserta el contenido del portapapeles y desplaza de forma sincronizada las pistas que quedan después del punto de pegado.
- **Pegar sobrescribiendo** (`Ctrl+Alt+V`): sustituye los intervalos correspondientes en las pistas incluidas en el portapapeles, sin mover clips posteriores.


## Selección por marco y movimiento entre pistas

- Arrastra desde un espacio vacío de la línea de tiempo para dibujar un marco de selección. El marco puede abarcar varias pistas y selecciona cualquier clip que intersecte el rectángulo.
- **Mayús + arrastrar** desde un espacio vacío añade los clips encontrados a la selección actual.
- **Ctrl + arrastrar** desde un espacio vacío alterna la selección de los clips encontrados.
- Los miembros de un grupo se incorporan juntos cuando el marco toca cualquiera de ellos.
- Arrastra un clip o grupo seleccionado hacia otra fila para cambiar de pista. En selecciones de varias pistas se conserva el desplazamiento vertical relativo entre todos sus miembros.
- Cada destino se valida por compatibilidad de medio y bloqueo. Si una sola pista destino no admite el clip o está bloqueada, se cancela toda la operación sin modificar el proyecto.
- Los clips que participan en transiciones conservan la protección existente: no se pueden mover hasta retirar la transición.


## Curvas de velocidad, Slip y Roll

El inspector muestra una sección **Velocidad** para clips de vídeo y audio.

- **Aplicar global** fija una velocidad constante entre 0.1x y 16x y elimina los puntos de curva existentes.
- **Añadir punto** crea o actualiza un punto de velocidad en la posición del cabezal. Los tiempos de estos puntos se guardan en segundos de fuente relativos al inicio del recorte.
- La curva entre puntos admite interpolación lineal, acelerar, desacelerar y suave. Los puntos y el trazo de velocidad aparecen dentro del bloque del clip.
- Arrastrar un punto de velocidad en horizontal cambia su posición; arrastrarlo en vertical cambia su rapidez. Los cambios se reflejan en la previsualización y en la exportación, tanto para vídeo como para el audio asociado.
- Arrastrar los rombos de transformación sobre el clip mueve el keyframe al fotograma más cercano. El inspector y el monitor se actualizan con la nueva posición.
- **Alt + arrastrar el cuerpo** aplica *Slip*: cambia el tramo del archivo fuente utilizado sin mover ni cambiar la duración del clip.
- **Alt + arrastrar un borde compartido** aplica *Roll*: desplaza el corte entre dos clips contiguos conservando el inicio y el final del conjunto.
- Slip y Roll respetan límites del archivo, pistas bloqueadas y transiciones. Cada operación se registra como una sola acción de deshacer/rehacer.

Las curvas se conservan al recortar, dividir, cortar con Ripple y generar segmentos de previsualización. La curva de vídeo y su audio integrado usan la misma conversión fuente/tiempo para mantener la sincronía.
