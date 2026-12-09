# Empaquetado de Windows

Esta carpeta contiene el punto de entrada para compilar Riluma Desktop en Windows.

## Requisitos

- Windows 10 o posterior.
- Python 3.10 o posterior y `py` launcher (recomendado) o `python` en `PATH`.
- Git no es necesario para compilar una copia descargada del código fuente.
- Conexión a Internet y varios GB de espacio libre para instalar dependencias y preparar modelos locales.

## Compilar

Desde la raíz del repositorio, ejecuta en PowerShell o CMD:

```powershell
.\packaging\windows\compilar_windows.bat
```

El script también puede ejecutarse usando una ruta absoluta desde cualquier directorio. Resuelve la raíz del proyecto desde su propia ubicación y delega la compilación en `build.py`.

Las opciones de `build.py` se pueden pasar directamente:

```powershell
.\packaging\windows\compilar_windows.bat --run-tests
.\packaging\windows\compilar_windows.bat --no-ai
```

Los resultados se escriben en `dist/` en la raíz del repositorio. Los entornos y recursos temporales se mantienen en la raíz para que no se mezclen con los scripts de empaquetado.
