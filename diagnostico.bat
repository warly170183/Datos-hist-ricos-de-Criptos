@echo off
cd /d "%~dp0"
if not exist python\python.exe (echo Ejecuta primero instalar.bat & pause & exit /b 1)
python\python.exe -m app.diagnostico
pause
