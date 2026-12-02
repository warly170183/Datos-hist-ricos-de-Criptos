@echo off
cd /d "%~dp0"
if exist .venv rmdir /s /q .venv
py -3 -m venv .venv || python -m venv .venv || goto error
.venv\Scripts\python -m pip install -r requirements.txt || goto error
echo Instalacion terminada. Ejecuta iniciar.bat
pause
exit /b 0
:error
echo La instalacion ha fallado. Comprueba que Python 3.11 o superior esta instalado.
pause
exit /b 1
