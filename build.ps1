# Build a single-file exe: dist\javflow.exe
# Usage: powershell -ExecutionPolicy Bypass -File .\build.ps1

$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot

$python = (Get-Command python).Source
Write-Host "Python: $python"

& $python -m PyInstaller `
    --noconfirm `
    --clean `
    --onefile `
    --console `
    --name javflow `
    --paths . `
    --distpath dist `
    --workpath build `
    --specpath build `
    javflow\__main__.py

if ($LASTEXITCODE -ne 0) {
    throw "PyInstaller failed with exit code $LASTEXITCODE"
}

$exe = Join-Path $PSScriptRoot 'dist\javflow.exe'
if (-not (Test-Path $exe)) {
    throw "Missing $exe"
}

Write-Host "Built: $exe"
& $exe --version
