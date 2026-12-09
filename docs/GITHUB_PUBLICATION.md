# Publicar el código fuente en GitHub

Este paquete contiene el árbol de fuentes limpio, no un repositorio Git con historial. Para publicarlo:

1. Crea en GitHub un repositorio vacío llamado `riluma` (sin README, licencia ni `.gitignore`, porque ya están incluidos aquí).
2. Extrae el ZIP y abre una terminal dentro de la carpeta que contiene `README.md`.
3. Comprueba el contenido antes de crear el primer commit:

```bash
git status --short
git init -b main
git add .
git status --short
```

4. Revisa el listado de archivos preparados y confirma que no incluya modelos, material multimedia, claves, archivos locales o salidas de construcción.
5. Crea y publica el primer commit:

```bash
git commit -m "Initial open-source release"
git remote add origin https://github.com/OWNER/riluma.git
git push -u origin main
```

Sustituye `OWNER` por el propietario real de la cuenta u organización de GitHub.

No subas el archivo ZIP como único contenido del repositorio. GitHub debe recibir los archivos y carpetas extraídos en la raíz del proyecto. Este paquete no incluye `.git/`, credenciales, historial de commits ni modelos de IA.

La licencia elegida para el código original de Riluma es GPL-3.0-or-later. Antes de publicar, revisa que todos los archivos incluidos puedan distribuirse bajo esa licencia y resuelve los puntos pendientes de `PUBLICATION_CHECKLIST.md`.
