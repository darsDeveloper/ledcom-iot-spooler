@echo off
title Compilar LEDCOM-IoT-Spooler.exe
cd /d "%~dp0"

".venv\Scripts\pyinstaller.exe" ^
    --noconfirm ^
    --clean ^
    --onefile ^
    --windowed ^
    --name "LEDCOM-IoT-Spooler" ^
    --add-data "VERSION;." ^
    --add-data "ui\static\index.html;ui\static" ^
    --add-data "ui\static\logo.png;ui\static" ^
    --add-binary "drivers\fiscal\dlls\rigazsaNetsoft-x64.dll;drivers\fiscal\dlls" ^
    --add-binary "drivers\fiscal\dlls\rigazsaNetsoft.dll;drivers\fiscal\dlls" ^
    --hidden-import "uvicorn.logging" ^
    --hidden-import "uvicorn.loops" ^
    --hidden-import "uvicorn.loops.auto" ^
    --hidden-import "uvicorn.protocols" ^
    --hidden-import "uvicorn.protocols.http" ^
    --hidden-import "uvicorn.protocols.http.auto" ^
    --hidden-import "uvicorn.protocols.websockets" ^
    --hidden-import "uvicorn.protocols.websockets.auto" ^
    --hidden-import "uvicorn.lifespan" ^
    --hidden-import "uvicorn.lifespan.on" ^
    --hidden-import "win32print" ^
    --hidden-import "pystray._win32" ^
    app.py

echo.
echo [OK] Ejecutable generado en: dist\LEDCOM-IoT-Spooler.exe
