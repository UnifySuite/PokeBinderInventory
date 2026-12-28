<#
.SYNOPSIS
Compila e instala el modulo nativo en Rust (pokebinder_core) dentro del entorno virtual .venv.
#>
$ErrorActionPreference = "Stop"

$repoRoot = Split-Path -Parent $PSScriptRoot
$cargoBin = Join-Path $env:USERPROFILE ".cargo\bin"
if (Test-Path $cargoBin) {
    $env:PATH = "$cargoBin;$env:PATH"
}

$venvDir = Join-Path $repoRoot ".venv"
$maturinExe = Join-Path $venvDir "Scripts\maturin.exe"
if (-not (Test-Path $maturinExe)) {
    throw "No se encontro maturin en $maturinExe. Ejecuta: .\.venv\Scripts\python.exe -m pip install maturin"
}

$env:VIRTUAL_ENV = $venvDir
$manifestPath = Join-Path $repoRoot "rust_core\Cargo.toml"

Write-Host "Compilando pokebinder_core en modo --release..." -ForegroundColor Cyan
& $maturinExe develop --release --manifest-path $manifestPath
if ($LASTEXITCODE -ne 0) {
    exit $LASTEXITCODE
}
Write-Host "pokebinder_core compilado e instalado correctamente en .venv." -ForegroundColor Green
