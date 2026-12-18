# Import and run the platform on an air-gapped Windows machine (Docker Desktop).
# Run inside the extracted release folder (next to docker-compose.yml):
#   .\import-offline-bundle.ps1
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

# ------------------------------------------------------------- 1. checksums
if (Test-Path SHA256SUMS.txt) {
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
} else {
    Write-Warning "SHA256SUMS.txt missing - continuing without verification"
}

# ------------------------------------------------- 2. Docker Desktop, offline
if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
    $wslMsi = Get-ChildItem "docker-installers\windows\*.msi" -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($wslMsi) {
        Write-Host ">> installing the WSL2 kernel update"
        Start-Process msiexec.exe -Wait -ArgumentList "/i `"$($wslMsi.FullName)`" /qn"
    }
    $installer = Get-ChildItem "docker-installers\windows\Docker*Installer.exe" -ErrorAction SilentlyContinue | Select-Object -First 1
    if (-not $installer) {
        throw "Docker Desktop is missing and no bundled installer was found (docker-installers\windows)."
    }
    Write-Host ">> installing Docker Desktop offline (silent)"
    Start-Process -FilePath $installer.FullName -ArgumentList "install --quiet --accept-license" -Wait
}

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

# ------------------------------------------------------------- 3. load images
if (-not (Test-Path attendance-images.tar)) { throw "attendance-images.tar not found in this folder." }
Write-Host ">> loading images"
docker load -i attendance-images.tar
if ($LASTEXITCODE -ne 0) { throw "docker load failed" }

# ------------------------------------------------------------------ 4. .env
if (-not (Test-Path .env)) {
    Copy-Item .env.example .env
    $lanIp = Read-Host "Server LAN IP (e.g. 10.10.10.50)"
    $envContent = Get-Content .env -Raw
    if ($envContent -match "ADMIN_TOKEN=CHANGE_ME") {
        $bytes = New-Object byte[] 32
        [System.Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
        $token = -join ($bytes | ForEach-Object { $_.ToString("x2") })
        $envContent = $envContent -replace "ADMIN_TOKEN=.*", "ADMIN_TOKEN=$token"
        Write-Host ">> generated ADMIN_TOKEN in .env"
    }
    $envContent += "`n# Informational - used by the import script and docs only`nLAN_IP=$lanIp`n"
    Set-Content .env $envContent
} else {
    Write-Host ">> .env already present - keeping it"
    if ((Get-Content .env -Raw) -match "(?m)^LAN_IP=(.+)$") { $lanIp = $Matches[1].Trim() }
}

# -------------------------------------------------------------- 5. start up
Write-Host ">> starting the stack (offline, no build)"
docker compose up -d --no-build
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
Write-Host "Platform is running."
Write-Host "  Portal:   https://$lanIp/"
Write-Host "  CA trust: http://$lanIp/ca/root.crt  (install once per device)"
