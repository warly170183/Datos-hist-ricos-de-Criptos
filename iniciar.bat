@echo off
cd /d "%~dp0"
title Titan - Datos historicos
if exist python\python.exe (
  python\python.exe -m app.main %*
) else (
  echo Falta el Python portable. Ejecuta primero instalar.bat
)
pause
