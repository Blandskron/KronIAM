# Arranca KronIAM, crea a su propietario, registra tu aplicación y escribe app.env.
#   powershell -ExecutionPolicy Bypass -File kroniam.ps1 tu@correo.org    la primera vez
#   powershell -ExecutionPolicy Bypass -File kroniam.ps1                  después
param([string]$Correo = "")
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

docker compose up --detach --wait
if ($LASTEXITCODE -ne 0) { exit 1 }
$orden = @("compose", "exec", "-T", "kroniam", "sh", "/kit/preparar.sh")
if ($Correo) { $orden += $Correo }
$datos = docker @orden
if ($LASTEXITCODE -ne 0) { exit 1 }
# Sin BOM y con saltos de Unix: lo leen Docker y cualquier biblioteca.
$texto = ($datos -join "`n") + "`n"
[IO.File]::WriteAllText((Join-Path $PSScriptRoot "app.env"), $texto, (New-Object Text.UTF8Encoding $false))
Write-Output "Listo: kroniam/app.env."
