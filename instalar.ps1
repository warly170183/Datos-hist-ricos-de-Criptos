# Prepara un Python portable DENTRO de la carpeta de la app (carpeta python\).
# Solo hace falta una vez y con internet; despues la carpeta entera se puede copiar
# a otro PC y funciona sin instalar nada.
# Los cmdlets llevan -ErrorAction Stop; los programas nativos se juzgan por su codigo de salida
# (en PowerShell 5.1 'Stop' global aborta con cualquier aviso que escriban en stderr).
$ErrorActionPreference = 'Continue'
trap { Write-Host "ERROR: $_"; exit 1 }
$ProgressPreference = 'SilentlyContinue'   # Invoke-WebRequest es muy lento con barra de progreso
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12

$raiz = $PSScriptRoot
$py = Join-Path $raiz 'python'
$exe = Join-Path $py 'python.exe'
$version = '3.12.10'
$url = "https://www.python.org/ftp/python/$version/python-$version-embed-amd64.zip"

if (-not (Test-Path $exe)) {
    Write-Host "Descargando Python $version portable..."
    $zip = Join-Path $env:TEMP "python-$version-embed-amd64.zip"
    Invoke-WebRequest -Uri $url -OutFile $zip -UseBasicParsing -ErrorAction Stop
    Expand-Archive -Path $zip -DestinationPath $py -Force -ErrorAction Stop
    Remove-Item $zip -Force
}

# Rutas relativas: '..' es la carpeta de la app, asi 'import app' funciona desde cualquier sitio.
$pth = Get-ChildItem $py -Filter 'python3*._pth' | Select-Object -First 1
$zipStd = ($pth.BaseName) + '.zip'
Set-Content -Path $pth.FullName -Encoding ascii -Value @($zipStd, '.', 'Lib\site-packages', '..', 'import site')

& $exe -m pip --version 2>&1 | Out-Null
if ($LASTEXITCODE -ne 0) {
    Write-Host 'Instalando pip...'
    $getpip = Join-Path $env:TEMP 'get-pip.py'
    Invoke-WebRequest -Uri 'https://bootstrap.pypa.io/get-pip.py' -OutFile $getpip -UseBasicParsing -ErrorAction Stop
    & $exe $getpip --no-warn-script-location
    if ($LASTEXITCODE -ne 0) { throw 'No se pudo instalar pip' }
    Remove-Item $getpip -Force
}

Write-Host 'Instalando librerias...'
& $exe -m pip install --no-warn-script-location --disable-pip-version-check -r (Join-Path $raiz 'requirements.txt')
if ($LASTEXITCODE -ne 0) { throw 'No se pudieron instalar las librerias' }

& $exe -c "import requests, websocket, pyarrow, sqlite3, app.motor; print('Comprobacion OK')"
if ($LASTEXITCODE -ne 0) { throw 'La comprobacion final ha fallado' }
