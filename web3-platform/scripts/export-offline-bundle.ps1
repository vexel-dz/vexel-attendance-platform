# Build and export a fully self-contained air-gapped release bundle (Windows build machine).
#
#   .\scripts\export-offline-bundle.ps1
#   .\scripts\export-offline-bundle.ps1 -NoDockerEngine
#
# Result:
#   dist\attendance-offline-bundle.zip
#     └── attendance-images.tar
#     └── docker-compose.yml / docker-compose.linux-usb.yml / Caddyfile / .env.example
#     └── install.sh / install.ps1 / import-offline-bundle.sh / import-offline-bundle.ps1
#     └── docker-installers\windows\  (Docker Desktop Installer.exe + WSL2 kernel .msi)
#     └── SHA256SUMS.txt
param(
    [switch]$NoDockerEngine
)
$ErrorActionPreference = "Stop"
Set-Location (Join-Path $PSScriptRoot "..")

$bundleDir = "dist\attendance-airgapped-release"
$imagesTar = Join-Path $bundleDir "attendance-images.tar"
$zipPath = "dist\attendance-offline-bundle.zip"

# compose interpolation requires ADMIN_TOKEN to be set even at build time
if (-not $env:ADMIN_TOKEN) { $env:ADMIN_TOKEN = "build-time-placeholder" }

Write-Host ">> building all images"
docker compose build
if ($LASTEXITCODE -ne 0) { throw "docker compose build failed" }

$images = @(docker compose config --images | Sort-Object -Unique)
Write-Host (">> images: " + ($images -join ", "))

New-Item -ItemType Directory -Force -Path $bundleDir | Out-Null
Write-Host ">> saving images to $imagesTar (this can take a while)"
docker save -o $imagesTar @images
if ($LASTEXITCODE -ne 0) { throw "docker save failed" }

Write-Host ">> copying project files"
Copy-Item docker-compose.yml, docker-compose.linux-usb.yml, Caddyfile, .env.example,
    install.sh, install.ps1, scripts\import-offline-bundle.sh, scripts\import-offline-bundle.ps1 `
    -Destination $bundleDir -Force

# Pre-compiled USB bridge binaries.
$usbImage = $images | Where-Object { $_ -match "usb-bridge" } | Select-Object -First 1
if ($usbImage) {
    $cid = docker create $usbImage
    docker cp "${cid}:/usr/local/bin/usb-bridge" (Join-Path $bundleDir "usb-bridge")
    docker rm $cid | Out-Null
}
if (Test-Path "usb-bridge\target\release\usb-bridge.exe") {
    Copy-Item "usb-bridge\target\release\usb-bridge.exe" $bundleDir -Force
}

if (-not $NoDockerEngine) {
    $winDir = Join-Path $bundleDir "docker-installers\windows"
    New-Item -ItemType Directory -Force -Path $winDir | Out-Null

    $desktop = Join-Path $winDir "Docker Desktop Installer.exe"
    if (-not (Test-Path $desktop)) {
        Write-Host ">> downloading Docker Desktop Installer"
        Invoke-WebRequest -Uri "https://desktop.docker.com/win/main/amd64/Docker%20Desktop%20Installer.exe" `
            -OutFile $desktop -UseBasicParsing
    }
    $wsl = Join-Path $winDir "wsl_update_x64.msi"
    if (-not (Test-Path $wsl)) {
        Write-Host ">> downloading the WSL2 kernel update"
        Invoke-WebRequest -Uri "https://wslstorestorage.blob.core.windows.net/wslblob/wsl_update_x64.msi" `
            -OutFile $wsl -UseBasicParsing
    }
    if (-not (Test-Path (Join-Path $bundleDir "docker-installers\linux-deb"))) {
        Write-Warning "Linux .deb installers are not bundled from Windows - run scripts/export-offline-bundle.sh on a Linux build machine (or copy them in manually)."
    }
}

Write-Host ">> writing SHA256SUMS.txt"
$bundleRoot = (Resolve-Path $bundleDir).Path
$sumLines = Get-ChildItem $bundleDir -Recurse -File |
    Where-Object { $_.Name -ne "SHA256SUMS.txt" } |
    ForEach-Object {
        $rel = $_.FullName.Substring($bundleRoot.Length + 1).Replace('\', '/')
        "$((Get-FileHash $_.FullName -Algorithm SHA256).Hash.ToLower())  $rel"
    }
Set-Content (Join-Path $bundleDir "SHA256SUMS.txt") $sumLines

Write-Host ">> compressing release"
Compress-Archive -Path (Join-Path $bundleDir "*") -DestinationPath $zipPath -Force

Write-Host ""
Write-Host "Air-gapped release ready: $zipPath"
Write-Host "Copy dist\ to a USB drive, then on the offline Windows machine:"
Write-Host "  Expand-Archive attendance-offline-bundle.zip -DestinationPath attendance-release"
Write-Host "  cd attendance-release; .\install.ps1 -Mode offline"
