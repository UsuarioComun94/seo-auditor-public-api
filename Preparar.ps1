param([switch]$OmitirDependencias)
$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
$log = Join-Path $PSScriptRoot 'preparacion.log'
$exitCode = 0
$stage = 'Inicio'
function Write-Log {
    param([string]$Message)
    Add-Content -LiteralPath $log -Value $Message -Encoding UTF8
    Write-Host $Message
}
function Invoke-Checked {
    param([string]$Exe, [string[]]$Arguments)
    $id = [Guid]::NewGuid().ToString('N')
    $out = Join-Path ([IO.Path]::GetTempPath()) "seo-$id.out"
    $err = Join-Path ([IO.Path]::GetTempPath()) "seo-$id.err"
    try {
        Write-Log "Ejecutando: $Exe $($Arguments -join ' ')"
        $p = Start-Process -FilePath $Exe -ArgumentList $Arguments -WorkingDirectory $PSScriptRoot -NoNewWindow -Wait -PassThru -RedirectStandardOutput $out -RedirectStandardError $err
        foreach ($file in @($out, $err)) {
            if (Test-Path -LiteralPath $file) {
                $content = Get-Content -LiteralPath $file -Raw -Encoding UTF8
                if ($content) { Write-Log $content.TrimEnd() }
            }
        }
        Write-Log "Codigo de salida: $($p.ExitCode)"
        if ($p.ExitCode -ne 0) { throw "Fallo en $stage (codigo $($p.ExitCode)). Consultar la salida anterior." }
    } finally {
        Remove-Item -LiteralPath $out,$err -Force -ErrorAction SilentlyContinue
    }
}
try {
    'SEO Auditor / Preparacion local corregida' | Set-Content -LiteralPath $log -Encoding UTF8
    $stage = 'Entorno virtual'
    $python = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
    if (-not (Test-Path -LiteralPath $python)) {
        if ($OmitirDependencias) { throw 'No existe el entorno virtual. Ejecutar sin -OmitirDependencias.' }
        $launcher = Get-Command py.exe -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
        if ($launcher) {
            Invoke-Checked -Exe $launcher.Source -Arguments @('-3','-m','venv','.venv')
        } else {
            $launcher = Get-Command python.exe -CommandType Application | Select-Object -First 1
            Invoke-Checked -Exe $launcher.Source -Arguments @('-m','venv','.venv')
        }
    }
    $stage = 'Dependencias'
    if ($OmitirDependencias) {
        Write-Log 'Se conserva el entorno virtual existente.'
    } else {
        Invoke-Checked -Exe $python -Arguments @('-m','pip','--disable-pip-version-check','install','-r','requirements-dev.txt')
    }
    Invoke-Checked -Exe $python -Arguments @('-m','pip','check')
    $stage = 'Instalacion del motor original'
    Invoke-Checked -Exe $python -Arguments @('install_engine.py')
    $stage = 'Prueba del motor original'
    Invoke-Checked -Exe $python -Arguments @('smoke_engine.py')
    $stage = 'Pruebas del backend'
    Invoke-Checked -Exe $python -Arguments @('-m','pytest','-q')
    Write-Log 'PREPARACION_OK'
} catch {
    $exitCode = 1
    Write-Log "PREPARACION_ERROR: $stage"
    Write-Log ($_ | Out-String)
} finally {
    try {
        Get-Content -LiteralPath $log -Raw -Encoding UTF8 | Set-Clipboard
        Write-Host 'Log copiado al portapapeles.'
    } catch {
        Write-Warning "No se pudo copiar el log. Disponible en: $log"
    }
}
exit $exitCode
