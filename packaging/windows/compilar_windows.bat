@echo off
setlocal

rem Resolve the repository root from packaging/windows, independently of the
rem directory from which this script is launched.
set "RILUMA_ROOT=%~dp0..\.."
for %%I in ("%RILUMA_ROOT%") do set "RILUMA_ROOT=%%~fI"

if not exist "%RILUMA_ROOT%\build.py" (
    echo ERROR: no se encontro build.py en "%RILUMA_ROOT%".
    echo Comprueba que el repositorio Riluma esta completo.
    exit /b 1
)

pushd "%RILUMA_ROOT%" || exit /b 1
set /p RILUMA_VERSION=<src\VERSION

echo =====================================================
echo              COMPILADOR RILUMA %RILUMA_VERSION%
echo =====================================================
echo AutoDirector, Torch CPU, Transformers, CLIP y YOLOS se preparan automaticamente.
echo La primera compilacion necesita Internet y varios GB de espacio libre.
echo.

where py >nul 2>nul
if not errorlevel 1 (
    py -3 "%RILUMA_ROOT%\build.py" %*
) else (
    python "%RILUMA_ROOT%\build.py" %*
)

if errorlevel 1 (
    echo.
    echo La compilacion fallo. Revisa el mensaje anterior.
    popd
    pause
    exit /b 1
)

echo.
echo Compilacion finalizada. Revisa la carpeta dist.
popd
pause
