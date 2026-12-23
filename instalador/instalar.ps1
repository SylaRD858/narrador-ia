# Instalador de Narrador IA para Windows 10/11 (compatible con PowerShell 5.1). Solo ASCII a proposito.
param([switch]$SoloAsistente)
$ErrorActionPreference = 'Stop'
$Raiz = Split-Path -Parent $PSScriptRoot
Set-Location $Raiz
$Py = Join-Path $Raiz '.venv\Scripts\python.exe'

function Titulo($t) { Write-Host ''; Write-Host "== $t" -ForegroundColor Cyan }
function Preguntar($pregunta, $defecto = $true) {
    $op = if ($defecto) { '[S/n]' } else { '[s/N]' }
    $r = (Read-Host "$pregunta $op").Trim().ToLower()
    if ($r -eq '') { return $defecto }
    return $r.StartsWith('s')
}
function Correr {
    param([string]$Programa, [string[]]$Argumentos)
    & $Programa @Argumentos
    if ($LASTEXITCODE -ne 0) { throw "Fallo: $Programa $($Argumentos -join ' ')" }
}
function Buscar-Python {
    foreach ($v in '3.12', '3.13', '3.11') {
        try {
            $ruta = & py "-$v" -c 'import sys; print(sys.executable)' 2>$null
            if ($LASTEXITCODE -eq 0 -and $ruta) { return $ruta.Trim() }
        } catch { }
    }
    $directo = Join-Path $env:LOCALAPPDATA 'Programs\Python\Python312\python.exe'
    if (Test-Path $directo) { return $directo }
    return $null
}

try {
    if (-not $SoloAsistente) {
        Titulo '1/5 Python'
        $base = Buscar-Python
        if (-not $base) {
            if (-not (Get-Command winget -ErrorAction SilentlyContinue)) { throw 'Instale Python 3.12 desde python.org y vuelva a correr este instalador.' }
            Correr 'winget' @('install', '--id', 'Python.Python.3.12', '-e', '--scope', 'user', '--accept-package-agreements', '--accept-source-agreements')
            $base = Buscar-Python
            if (-not $base) { throw 'Python quedo instalado. Cierre esta ventana y abra Instalar.bat otra vez.' }
        }
        Write-Host "   $base"
        if (-not (Test-Path $Py)) { Correr $base @('-m', 'venv', '.venv') }

        Titulo '2/5 Programa'
        Correr $Py @('-m', 'pip', 'install', '--upgrade', 'pip', '--quiet')
        Correr $Py @('-m', 'pip', 'install', '-r', 'requirements-local.txt')

        Titulo '3/5 Oido y lector de marcador'
        Write-Host '   Permite darle ordenes por voz, que la IA oiga al co-narrador y que lea el marcador. Descarga cerca de 1 GB.'
        if (Preguntar '   Instalarlo?') {
            & $Py -m pip install -r requirements-ia.txt
            if ($LASTEXITCODE -ne 0) { Write-Host '   No se pudo instalar. El resto funciona igual; puede repetirlo luego.' -ForegroundColor Yellow }
        }

        Titulo '4/5 Cable de audio y monitor virtual'
        $audio = Get-CimInstance Win32_SoundDevice | Where-Object { $_.Name -match 'VB-Audio|CABLE|VoiceMeeter' }
        if ($audio) { Write-Host '   Cable virtual: listo' -ForegroundColor Green }
        else {
            Write-Host '   Falta VB-CABLE, el cable virtual gratuito que lleva la voz de la IA a OBS.' -ForegroundColor Yellow
            Write-Host '   En la pagina: descargue, descomprima, abra VBCABLE_Setup_x64 como administrador y reinicie.'
            if (Preguntar '   Abrir la pagina oficial ahora?') { Start-Process 'https://vb-audio.com/Cable/' }
        }
        Write-Host ''
        Write-Host '   El ojo de la IA funciona SIN monitor extra (modo Directo de OBS).'
        Write-Host '   Si prefiere verlo en OBS como un monitor en Proyector de escena, se instala un monitor virtual.'
        Write-Host '   Es un controlador de terceros (Virtual Display Driver, codigo abierto) y pide permiso de administrador.'
        if ((Get-Command winget -ErrorAction SilentlyContinue) -and (Preguntar '   Instalar el monitor virtual?' $false)) {
            & winget install --id VirtualDrivers.Virtual-Display-Driver -e --accept-package-agreements --accept-source-agreements
            if ($LASTEXITCODE -ne 0) { Write-Host '   No se instalo. Use el modo Directo de OBS.' -ForegroundColor Yellow }
        }
    }
    if (-not (Test-Path $Py)) { throw 'Primero corra Instalar.bat' }

    Titulo '5/5 Asistente'
    $env:PYTHONUTF8 = '1'
    Correr $Py @('-m', 'narrador', 'asistente')

    if (-not $SoloAsistente) {
        $shell = New-Object -ComObject WScript.Shell
        $lnk = $shell.CreateShortcut((Join-Path ([Environment]::GetFolderPath('Desktop')) 'Narrador IA.lnk'))
        $lnk.TargetPath = Join-Path $Raiz 'Iniciar.bat'
        $lnk.WorkingDirectory = $Raiz
        $lnk.Save()
        Write-Host ''
        Write-Host 'Instalado. Quedo un acceso directo "Narrador IA" en el escritorio.' -ForegroundColor Green
        if (Preguntar 'Arrancar ahora?') { Start-Process (Join-Path $Raiz 'Iniciar.bat') }
    }
} catch {
    Write-Host ''
    Write-Host "No se pudo terminar: $($_.Exception.Message)" -ForegroundColor Red
    exit 1
}
