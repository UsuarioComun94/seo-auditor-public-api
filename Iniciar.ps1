$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
$python = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
if (-not (Test-Path $python)) { throw 'Ejecutar Preparar.ps1 primero.' }
$env:PUBLIC_AUDIT_ENABLED = '0'
& $python install_engine.py --verify
if ($LASTEXITCODE -ne 0) { throw 'Motor no verificado. Ejecutar Preparar.ps1.' }
Write-Host 'Abrir http://127.0.0.1:8000 en el navegador. Ctrl+C para detener.'
& $python -m uvicorn app:app --host 127.0.0.1 --port 8000 --workers 1 --no-proxy-headers --no-access-log --limit-concurrency 12 --timeout-keep-alive 5
