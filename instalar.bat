@echo off
cd /d "%~dp0"
echo Preparando Python portable dentro de esta carpeta (solo la primera vez, necesita internet)...
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0instalar.ps1" || goto error
echo.
echo Instalacion terminada. Ejecuta iniciar.bat
echo Ya puedes copiar esta carpeta entera a otro PC: funcionara sin instalar nada.
pause
exit /b 0
:error
echo La instalacion ha fallado. Revisa la conexion a internet y vuelve a intentarlo.
pause
exit /b 1
