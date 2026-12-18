# Unified installer for the Vexel Web3 Attendance Platform (Windows / Docker Desktop).
#
#   .\install.ps1                 # auto: offline bundle if present, else online
#   .\install.ps1 -Mode offline   # air-gapped: bundled images + bundled Docker Desktop installers
#   .\install.ps1 -Mode online    # fresh install: winget/official installer, build locally
#
# Runtime is always 100% offline/LAN-only; "online" only affects installation.
param(
    [ValidateSet("auto", "offline", "online")]
    [string]$Mode = "auto"
)

$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

# ---------------------------------------------------------------- mode detection
$imageTar = @("attendance-images.tar", "..\attendance-images.tar") |
    Where-Object { Test-Path $_ } | Select-Object -First 1
$hasInstallers = Test-Path "docker-installers\windows"

function Test-Internet {
    try {
        (Invoke-WebRequest -Uri "https://download.docker.com" -Method Head -TimeoutSec 5 -UseBasicParsing) | Out-Null
        return $true
    } catch {
        return $false
    }
}

if ($Mode -eq "auto") {
    if ($imageTar -or $hasInstallers) {
        $Mode = "offline"
    } elseif (Test-Internet) {
        $Mode = "online"
    } else {
        throw "No offline bundle found and no internet connectivity. Copy the attendance-airgapped-release folder here, or connect and rerun with -Mode online."
    }
}
Write-Host ">> install mode: $Mode"

# ---------------------------------------------------------------- checksums
if ($Mode -eq "offline" -and (Test-Path SHA256SUMS.txt)) {
    Write-Host ">> verifying SHA256 checksums"
    foreach ($line in Get-Content SHA256SUMS.txt) {
        if ($line -match '^([0-9a-f]{64})\s+\*?(.+)$') {
            $expected = $Matches[1]
            $name = $Matches[2].Trim() -replace '^\./', '' -replace '^\.\./', ''
            if (-not (Test-Path $name)) {
                Write-Warning "missing $name (skipped)"
                continue
            }
            $actual = (Get-FileHash $name -Algorithm SHA256).Hash.ToLower()
            if ($actual -ne $expected) { throw "checksum mismatch: $name" }
        }
    }
}

# ------------------------------------------------------------------- Docker
function Ensure-Docker {
    if (Get-Command docker -ErrorAction SilentlyContinue) { return }
    if ($Mode -eq "offline") {
        $wslMsi = Get-ChildItem "docker-installers\windows\*.msi" -ErrorAction SilentlyContinue | Select-Object -First 1
        if ($wslMsi) {
            Write-Host ">> installing the WSL2 kernel update"
            Start-Process msiexec.exe -Wait -ArgumentList "/i `"$($wslMsi.FullName)`" /qn"
        }
        $installer = Get-ChildItem "docker-installers\windows\Docker*Installer.exe" -ErrorAction SilentlyContinue | Select-Object -First 1
        if (-not $installer) {
            throw "Docker Desktop is not installed and no bundled installer was found (docker-installers\windows)."
        }
        Write-Host ">> installing Docker Desktop offline (silent)"
        Start-Process -FilePath $installer.FullName -ArgumentList "install --quiet --accept-license" -Wait
    } else {
        if (Get-Command winget -ErrorAction SilentlyContinue) {
            Write-Host ">> installing Docker Desktop with winget"
            winget install --id Docker.DockerDesktop -e --accept-source-agreements --accept-package-agreements
        } else {
            Write-Host ">> winget not available - downloading the official Docker Desktop installer"
            $installer = Join-Path $env:TEMP "DockerDesktopInstaller.exe"
            Invoke-WebRequest -Uri "https://desktop.docker.com/win/main/amd64/Docker%20Desktop%20Installer.exe" -OutFile $installer -UseBasicParsing
            Start-Process -FilePath $installer -ArgumentList "install --quiet --accept-license" -Wait
        }
    }
}

Ensure-Docker

# Start Docker Desktop if it is not running, then wait for the daemon.
$desktopExe = "C:\Program Files\Docker\Docker\Docker Desktop.exe"
if (-not (docker info 2>$null)) {
    if (Test-Path $desktopExe) {
        Write-Host ">> starting Docker Desktop"
        Start-Process $desktopExe
    }
    $ready = $false
    for ($i = 0; $i -lt 120; $i++) {
        docker info *> $null
        if ($LASTEXITCODE -eq 0) { $ready = $true; break }
        Start-Sleep -Seconds 5
    }
    if (-not $ready) { throw "The Docker daemon did not become ready." }
}

# ------------------------------------------------------------ LAN wizard
Write-Host ""
Write-Host ">> LAN configuration"
$detectedIp = (Get-NetIPAddress -AddressFamily IPv4 |
    Where-Object { $_.IPAddress -notmatch '^(127\.|169\.254\.)' -and $_.PrefixOrigin -ne 'WellKnown' } |
    Sort-Object InterfaceMetric |
    Select-Object -First 1).IPAddress
$inputIp = Read-Host "Server LAN IP [$detectedIp]"
$lanIp = if ([string]::IsNullOrWhiteSpace($inputIp)) { $detectedIp } else { $inputIp.Trim() }
if ([string]::IsNullOrWhiteSpace($lanIp)) { throw "Could not detect a LAN IP - enter one." }

if (-not (Test-Path .env)) { Copy-Item .env.example .env }
$envContent = Get-Content .env -Raw
if ($envContent -match "ADMIN_TOKEN=CHANGE_ME") {
    $bytes = New-Object byte[] 32
    [System.Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
    $token = -join ($bytes | ForEach-Object { $_.ToString("x2") })
    $envContent = $envContent -replace "ADMIN_TOKEN=.*", "ADMIN_TOKEN=$token"
    Write-Host ">> generated ADMIN_TOKEN in .env"
}
if ($envContent -match "(?m)^LAN_IP=") {
    $envContent = $envContent -replace "(?m)^LAN_IP=.*", "LAN_IP=$lanIp"
} else {
    $envContent += "`n# Informational - used by the installer and docs only`nLAN_IP=$lanIp`n"
}
Set-Content .env $envContent

# Firewall for LAN access (needs an elevated shell for the rule).
Write-Host ">> firewall rule for ports 80/443 (LAN)"
try {
    New-NetFirewallRule -DisplayName "Vexel LAN 80/443" -Direction Inbound -Protocol TCP `
        -LocalPort 80, 443 -Action Allow -ErrorAction Stop | Out-Null
    Write-Host "   rule created"
} catch {
    Write-Warning "could not create the firewall rule (rerun as Administrator): $($_.Exception.Message)"
}

# ------------------------------------------------------------- install/start
if ($Mode -eq "offline") {
    if (-not $imageTar) { throw "Offline mode needs attendance-images.tar in this folder." }
    Write-Host ">> loading images from $imageTar"
    docker load -i $imageTar
    if ($LASTEXITCODE -ne 0) { throw "docker load failed" }
    Write-Host ">> starting the stack (no build)"
    docker compose up -d --no-build
} else {
    Write-Host ">> building and starting the stack (base images and packages are downloaded now)"
    Write-Host "   note: WASM/ONNX face models are not downloaded automatically - drop them in"
    Write-Host "   frontend/public/models/ before this step to bundle them into the image."
    docker compose up -d --build
}
if ($LASTEXITCODE -ne 0) { throw "docker compose up failed" }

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
Write-Host " Platform is running (offline/LAN-only at runtime)."
Write-Host "   Portal:       https://$lanIp/"
Write-Host "   Trust the CA: http://$lanIp/ca/root.crt"
Write-Host "                 (install once per device, then camera, WebAuthn,"
Write-Host "                  WebUSB and WebHID work in any browser)"
Write-Host "   Admin token:  see ADMIN_TOKEN in .env"
Write-Host "================================================================"
