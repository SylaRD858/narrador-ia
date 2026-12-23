@echo off
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "instalador\instalar.ps1" -SoloAsistente
pause
