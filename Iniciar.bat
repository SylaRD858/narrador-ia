@echo off
title Narrador IA (no cierre esta ventana durante la transmision)
cd /d "%~dp0"
set PYTHONUTF8=1
if not exist ".venv\Scripts\python.exe" (
  echo Primero abra Instalar.bat
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -m narrador %*
pause
