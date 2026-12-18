# Unified technician installer - Vexel Attendance Platform (Windows / Docker Desktop).
#
#   .\install.ps1               # interactive menu
#   .\install.ps1 -Mode offline # air-gapped USB bundle
#   .\install.ps1 -Mode online  # fresh install, builds images locally
param(
    [ValidateSet("menu", "offline", "online")]
    [string]$Mode = "menu"
)

$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

if ($Mode -eq "menu") {
    Write-Host ""
    Write-Host "============================== VEXEL INSTALLER =============================="
    Write-Host " [1] Offline Installation  (air-gapped USB bundle - zero internet required)"
    Write-Host " [2] Online Installation   (download Docker & build fresh images)"
    Write-Host "============================================================================="
    $choice = Read-Host "Choose [1/2]"
    $Mode = switch ($choice) { "1" { "offline" } "2" { "online" } default { throw "invalid choice" } }
}
Write-Host ">> install mode: $Mode"

# ------------------------------------------------------------ checksums
if ($Mode -eq "offline" -and (Test-Path SHA256SUMS.txt)) {
    Write-Host ">> verifying SHA256 checksums"
    foreach ($line in Get-Content SHA256SUMS.txt) {
        if ($line -match '^([0-9a-f]{64})\s+\*?(.+)$') {
            $name = $Matches[2].Trim() -replace '^\./', ''
            if (-not (Test-Path $name)) { Write-Warning "missing $name (skipped)"; continue }
            if ((Get-FileHash $name -Algorithm SHA256).Hash.ToLower() -ne $Matches[1]) {
                throw "checksum mismatch: $name"
            }
        }
    }
}

# ------------------------------------------------------------ Docker
if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
    if ($Mode -eq "offline") {
        $wslMsi = Get-ChildItem "docker-installers\windows\*.msi" -ErrorAction SilentlyContinue | Select-Object -First 1
        if ($wslMsi) {
            Write-Host ">> installing the WSL2 kernel update"
            Start-Process msiexec.exe -Wait -ArgumentList "/i `"$($wslMsi.FullName)`" /qn"
        }
        $installer = Get-ChildItem "docker-installers\windows\Docker*Installer.exe" -ErrorAction SilentlyContinue | Select-Object -First 1
        if (-not $installer) { throw "Docker is missing and no offline installer was bundled." }
        Write-Host ">> installing Docker Desktop offline (silent)"
        Start-Process -FilePath $installer.FullName -ArgumentList "install --quiet --accept-license" -Wait
    } else {
        if (Get-Command winget -ErrorAction SilentlyContinue) {
            winget install --id Docker.DockerDesktop -e --accept-source-agreements --accept-package-agreements
        } else {
            $installer = Join-Path $env:TEMP "DockerDesktopInstaller.exe"
            Invoke-WebRequest -Uri "https://desktop.docker.com/win/main/amd64/Docker%20Desktop%20Installer.exe" -OutFile $installer -UseBasicParsing
            Start-Process -FilePath $installer -ArgumentList "install --quiet --accept-license" -Wait
        }
    }
}
$desktopExe = "C:\Program Files\Docker\Docker\Docker Desktop.exe"
if (-not (docker info 2>$null)) {
    if (Test-Path $desktopExe) { Start-Process $desktopExe }
    $ready = $false
    for ($i = 0; $i -lt 120; $i++) {
        docker info *> $null
        if ($LASTEXITCODE -eq 0) { $ready = $true; break }
        Start-Sleep -Seconds 5
    }
    if (-not $ready) { throw "The Docker daemon did not become ready." }
}

# ------------------------------------------------------------ LAN wizard
$detectedIp = (Get-NetIPAddress -AddressFamily IPv4 |
    Where-Object { $_.IPAddress -notmatch '^(127\.|169\.254\.)' -and $_.PrefixOrigin -ne 'WellKnown' } |
    Sort-Object InterfaceMetric | Select-Object -First 1).IPAddress
$inputIp = Read-Host "Server LAN IP [$detectedIp]"
$lanIp = if ([string]::IsNullOrWhiteSpace($inputIp)) { $detectedIp } else { $inputIp.Trim() }
if ([string]::IsNullOrWhiteSpace($lanIp)) { throw "Enter a LAN IP." }

if (-not (Test-Path .env)) { Copy-Item .env.example .env }
$envContent = Get-Content .env -Raw
foreach ($name in @("SECRET_KEY", "DB_PASSWORD", "DEVICE_API_KEY", "MAIL_ADMIN_KEY")) {
    if ($envContent -match "(?m)^${name}=(CHANGE_ME|change-me)") {
        $bytes = New-Object byte[] 32
        [System.Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
        $value = -join ($bytes | ForEach-Object { $_.ToString("x2") })
        $envContent = $envContent -replace "(?m)^${name}=.*", "${name}=$value"
        Write-Host ">> generated $name"
    }
}
$envContent = $envContent -replace "(?m)^LAN_IP=.*", "LAN_IP=$lanIp"
if ($envContent -notmatch "(?m)^LAN_IP=") { $envContent += "`nLAN_IP=$lanIp`n" }
Set-Content .env $envContent

Write-Host ">> firewall rule for ports 80/443"
try {
    New-NetFirewallRule -DisplayName "Vexel LAN 80/443" -Direction Inbound -Protocol TCP -LocalPort 80, 443 -Action Allow -ErrorAction Stop | Out-Null
} catch {
    Write-Warning "could not create the firewall rule (rerun as Administrator): $($_.Exception.Message)"
}

# ------------------------------------------------------------ install/start
if ($Mode -eq "offline") {
    $imagesTar = @("attendance-images.tar", "vexel-images.tar") | Where-Object { Test-Path $_ } | Select-Object -First 1
    if ($imagesTar) {
        Write-Host ">> loading images from $imagesTar"
        docker load -i $imagesTar
    }
    docker compose up -d --no-build
} else {
    docker compose up -d --build
}
if ($LASTEXITCODE -ne 0) { throw "docker compose up failed" }

Write-Host ">> applying database migrations"
docker compose run --rm --no-deps app alembic upgrade head

Write-Host ">> waiting for the LAN HTTPS endpoint"
$healthy = $false
for ($i = 0; $i -lt 90; $i++) {
    curl.exe -fsSk https://localhost/api/health *> $null
    if ($LASTEXITCODE -eq 0) { $healthy = $true; break }
    Start-Sleep -Seconds 2
}
if (-not $healthy) { throw "The stack did not become healthy - inspect: docker compose logs" }

docker compose ps
Write-Host ""
Write-Host "================================================================"
Write-Host " Platform is running."
Write-Host "   Portal:       https://$lanIp/"
Write-Host "   Trust the CA: http://$lanIp/ca.crt   (install once per device)"
Write-Host "   First run:    https://$lanIp/setup   (create the postmaster)"
Write-Host "================================================================"
