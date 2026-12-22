@echo off
title LEDCOM IoT Spooler Fiscal
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo [LEDCOM IoT] Creando entorno virtual Python...
    python -m venv .venv
    if errorlevel 1 (
        echo ERROR: No se pudo crear el entorno virtual. Verifica que Python 3.10+ este instalado.
        pause
        exit /b 1
    )
    echo [LEDCOM IoT] Instalando dependencias...
    ".venv\Scripts\pip.exe" install -r requirements.txt
)

echo [LEDCOM IoT] Iniciando servicio en el Systray (http://127.0.0.1:8899)...
start "" ".venv\Scripts\pythonw.exe" app.py --no-open-existing
timeout /t 2 /nobreak >nul
start "" "http://127.0.0.1:8899"
exit /b 0
