# Start the offline stack on Windows with Docker Desktop.
#   .\scripts\start-windows.ps1
# USB passthrough of /dev/bus/usb is Linux-only; on Windows use the browser's
# WebUSB / WebHID / WebAuthn support instead of the bridge.
$ErrorActionPreference = "Stop"
Set-Location (Join-Path $PSScriptRoot "..")

if (-not (Test-Path .env)) {
    Copy-Item .env.example .env
    Write-Host ">> created .env from .env.example"
}

$envContent = Get-Content .env -Raw
if ($envContent -match "ADMIN_TOKEN=CHANGE_ME") {
    $bytes = New-Object byte[] 32
    [System.Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
    $token = -join ($bytes | ForEach-Object { $_.ToString("x2") })
    $envContent = $envContent -replace "ADMIN_TOKEN=.*", "ADMIN_TOKEN=$token"
    Set-Content .env $envContent
    Write-Host ">> generated a random ADMIN_TOKEN in .env"
}

docker compose up --build -d
docker compose ps

Write-Host ""
Write-Host "Platform is up."
Write-Host "  Open:  https://localhost/"
Write-Host "  Trust the LAN certificate once:  http://localhost/ca/root.crt"
Write-Host ""
Write-Host "Firewall (run once in an ADMIN PowerShell) to reach it from the LAN:"
Write-Host "  New-NetFirewallRule -DisplayName 'Vexel LAN 80/443' -Direction Inbound -Protocol TCP -LocalPort 80,443 -Action Allow"
