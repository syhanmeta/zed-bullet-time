<#
.SYNOPSIS
    ThinkStation P8 (or new Windows PC) reproducible setup orchestrator for zed-bullet-time.
.DESCRIPTION
    Modular setup script covering all 3 subsystems (ZED SDK + CUDA, ComfyUI, Unreal Engine 5.8).
    Reads exact verified URLs and SHA256 hashes from setup/manifest_downloads.json.

    Examples:
      # 1) Download & SHA256-verify CUDA 13.0.2 + ZED SDK 5.6.1 + pyzed wheel (prefers GitHub Release if -UseRelease):
      .\setup\setup_thinkstation_p8.ps1 -DownloadInstallers

      # 2) Launch UAC installers in the right order (CUDA first, then ZED SDK):
      .\setup\setup_thinkstation_p8.ps1 -LaunchInstallers

      # 3) After reboot, set up Python venv + pyzed + verify ZED 2i:
      .\setup\post_install_pyzed.ps1

      # 4) Install ComfyUI custom nodes + LaMa (+ optional SD1.5) into D:\ComfyUI:
      .\setup\setup_thinkstation_p8.ps1 -SetupComfyUI -ComfyDir "D:\ComfyUI"

      # 5) Enable UE 5.8 plugins + build & install ZEDLiveLink + Stereolabs zed-UE5:
      .\setup\setup_thinkstation_p8.ps1 -SetupUnreal -UEEngineDir "C:\Program Files\Epic Games\UE_5.8" -UEProjectPath "D:\UnrealProjects58\ZedBulletTime\ZedBulletTime.uproject"
#>
[CmdletBinding()]
param(
    [switch]$DownloadInstallers,
    [switch]$UseRelease,
    [switch]$LaunchInstallers,
    [switch]$SetupComfyUI,
    [switch]$DownloadSD15,
    [switch]$SetupUnreal,
    [switch]$SkipZedUE5Build,
    [string]$DownloadDir = "$env:USERPROFILE\Downloads\zed-setup",
    [string]$ComfyDir = "D:\ComfyUI",
    [string]$UEEngineDir = "C:\Program Files\Epic Games\UE_5.8",
    [string]$UEProjectPath = "D:\UnrealProjects58\ZedBulletTime\ZedBulletTime.uproject",
    [string]$UEStagingDir = "D:\UnrealProjects58\ZedPluginsStaging"
)

$ErrorActionPreference = 'Stop'
$manifestPath = Join-Path $PSScriptRoot 'manifest_downloads.json'
$manifest = Get-Content $manifestPath -Raw -Encoding UTF8 | ConvertFrom-Json

if (-not ($DownloadInstallers -or $LaunchInstallers -or $SetupComfyUI -or $SetupUnreal)) {
    Write-Host "Specify one or more switches: -DownloadInstallers, -LaunchInstallers, -SetupComfyUI, -SetupUnreal" -ForegroundColor Yellow
    Write-Host "See setup\README_P8_SETUP.md for the full ThinkStation P8 migration guide."
    exit 0
}

function Download-VerifiedFile {
    param(
        [string]$Url,
        [string]$DestPath,
        [string]$ExpectedSha256 = "",
        [string]$ReleaseRepo = "",
        [string]$ReleaseTag = "",
        [string]$ReleaseAsset = ""
    )
    New-Item -ItemType Directory -Force -Path (Split-Path -Parent $DestPath) | Out-Null
    if (Test-Path $DestPath) {
        if ($ExpectedSha256) {
            $got = (Get-FileHash -Path $DestPath -Algorithm SHA256).Hash
            if ($got -ieq $ExpectedSha256) {
                Write-Host "  [OK] Already cached & SHA256 verified: $DestPath" -ForegroundColor Green
                return
            }
            Write-Warning "Existing file hash mismatch ($got != $ExpectedSha256); re-downloading."
        } else {
            Write-Host "  [OK] Already exists: $DestPath" -ForegroundColor Green
            return
        }
    }

    $downloaded = $false
    if ($UseRelease -and $ReleaseRepo -and $ReleaseTag -and $ReleaseAsset -and (Get-Command gh -ErrorAction SilentlyContinue)) {
        Write-Host "  Downloading $ReleaseAsset from GitHub Release $ReleaseRepo@$ReleaseTag ..." -ForegroundColor Cyan
        & gh release download $ReleaseTag --repo $ReleaseRepo --pattern $ReleaseAsset --dir (Split-Path -Parent $DestPath) --clobber
        if ($LASTEXITCODE -eq 0 -and (Test-Path $DestPath)) { $downloaded = $true }
    }
    if (-not $downloaded) {
        Write-Host "  Downloading $Url -> $DestPath ..." -ForegroundColor Cyan
        & curl.exe -fL --retry 3 --progress-bar -o $DestPath $Url
        if ($LASTEXITCODE -ne 0) { throw "Download failed for $Url (exit $LASTEXITCODE)" }
    }
    if ($ExpectedSha256) {
        $got = (Get-FileHash -Path $DestPath -Algorithm SHA256).Hash
        if ($got -ine $ExpectedSha256) {
            throw "SHA256 mismatch for $DestPath! Expected $ExpectedSha256, got $got"
        }
        Write-Host "  [OK] SHA256 verified: $got" -ForegroundColor Green
    }
}

# ------------------------------------------------------------------ 1. Installers
if ($DownloadInstallers) {
    Write-Host "`n=== Downloading CUDA 13.0.2 + ZED SDK 5.6.1 + pyzed wheel ===" -ForegroundColor Cyan
    foreach ($item in $manifest.installers) {
        $dest = Join-Path $DownloadDir $item.filename
        Download-VerifiedFile -Url $item.url -DestPath $dest -ExpectedSha256 $item.sha256 `
            -ReleaseRepo $manifest.github_repo -ReleaseTag $manifest.github_release_tag -ReleaseAsset $item.release_asset
    }
}

if ($LaunchInstallers) {
    Write-Host "`n=== Launching Admin Installers (1: CUDA 13.0.2 -> 2: ZED SDK 5.6.1) ===" -ForegroundColor Cyan
    $cudaExe = Join-Path $DownloadDir 'cuda_13.0.2_windows_network.exe'
    $zedExe  = Join-Path $DownloadDir 'ZED_SDK_Windows_cuda13.0_tensorrt10.13_v5.6.1.exe'
    if (-not (Test-Path $cudaExe) -or -not (Test-Path $zedExe)) {
        throw "Installers missing in $DownloadDir. Run with -DownloadInstallers first."
    }
    if (-not (Test-Path 'C:\Program Files\NVIDIA GPU Computing Toolkit\CUDA\v13.0')) {
        Write-Host "  1) Launching CUDA 13.0.2 installer (finish Express install, then return here)..." -ForegroundColor Yellow
        Start-Process -FilePath $cudaExe -Verb RunAs -Wait
    } else {
        Write-Host "  [OK] CUDA 13.0 already present." -ForegroundColor Green
    }
    if (-not (Test-Path 'C:\Program Files (x86)\ZED SDK')) {
        Write-Host "  2) Launching ZED SDK 5.6.1 installer..." -ForegroundColor Yellow
        Start-Process -FilePath $zedExe -Verb RunAs -Wait
    } else {
        Write-Host "  [OK] ZED SDK already present." -ForegroundColor Green
    }
    Write-Host "`nReboot Windows, then run: .\setup\post_install_pyzed.ps1" -ForegroundColor Green
}

# ------------------------------------------------------------------ 2. ComfyUI
if ($SetupComfyUI) {
    Write-Host "`n=== Setting up ComfyUI plugins & models in $ComfyDir ===" -ForegroundColor Cyan
    if (-not (Test-Path $ComfyDir)) {
        throw "ComfyUI directory not found at $ComfyDir. Clone/install ComfyUI 0.46+ first."
    }
    $comfyPy = if (Test-Path (Join-Path $ComfyDir 'venv\Scripts\python.exe')) {
        Join-Path $ComfyDir 'venv\Scripts\python.exe'
    } elseif (Test-Path (Join-Path $ComfyDir 'python_embeded\python.exe')) {
        Join-Path $ComfyDir 'python_embeded\python.exe'
    } else {
        throw "Could not locate ComfyUI Python under $ComfyDir (expected venv or python_embeded)."
    }
    Write-Host "  Using ComfyUI Python: $comfyPy"

    $mgrReq = Join-Path $ComfyDir 'manager_requirements.txt'
    if (Test-Path $mgrReq) {
        Write-Host "  Installing ComfyUI-Manager v4 requirements..." -ForegroundColor Cyan
        & $comfyPy -m pip install -r $mgrReq
        if ($LASTEXITCODE -ne 0) { throw "Failed installing manager_requirements.txt" }
    }

    $nodesDir = Join-Path $ComfyDir 'custom_nodes'
    New-Item -ItemType Directory -Force -Path $nodesDir | Out-Null
    foreach ($node in $manifest.comfyui.custom_nodes) {
        $target = Join-Path $nodesDir $node.name
        if (-not (Test-Path $target)) {
            Write-Host "  Cloning $($node.name)..." -ForegroundColor Cyan
            & git clone $node.repo $target
            if ($LASTEXITCODE -ne 0) { throw "git clone failed for $($node.name)" }
        } else {
            Write-Host "  [OK] Custom node already present: $target" -ForegroundColor Green
        }
        $nodeReq = Join-Path $target 'requirements.txt'
        if (Test-Path $nodeReq) {
            & $comfyPy -m pip install -r $nodeReq
        }
        if ($node.extra_pip) {
            & $comfyPy -m pip install @($node.extra_pip)
        }
    }

    # Ungated models: always download LaMa (196 MB); SD 1.5 (4.27 GB) only if -DownloadSD15
    foreach ($m in $manifest.comfyui.ungated_models) {
        if ($m.name -match 'SD 1\.5' -and -not $DownloadSD15) {
            Write-Host "  [SKIP] $($m.name) (pass -DownloadSD15 to download 4.27GB SD1.5 fallback)" -ForegroundColor DarkYellow
            continue
        }
        $dest = Join-Path $ComfyDir $m.target_subpath
        Download-VerifiedFile -Url $m.url -DestPath $dest
    }

    Write-Host "`n  Note: Gated Hugging Face models (SV3D, FLUX.1 Fill [dev] for P8 48GB) require manual license acceptance." -ForegroundColor Yellow
    Write-Host "  See setup\README_P8_SETUP.md for exact huggingface-cli download commands." -ForegroundColor Yellow
}

# ------------------------------------------------------------------ 3. Unreal Engine 5.8
if ($SetupUnreal) {
    Write-Host "`n=== Setting up Unreal Engine 5.8 plugins for $UEProjectPath ===" -ForegroundColor Cyan
    $runUat = Join-Path $UEEngineDir 'Engine\Build\BatchFiles\RunUAT.bat'
    if (-not (Test-Path $runUat)) { throw "RunUAT.bat not found at $runUat. Pass -UEEngineDir." }
    if (-not (Test-Path $UEProjectPath)) { throw "UE project not found at $UEProjectPath. Pass -UEProjectPath." }

    $projDir    = Split-Path -Parent $UEProjectPath
    $pluginsDir = Join-Path $projDir 'Plugins'
    New-Item -ItemType Directory -Force -Path $pluginsDir, $UEStagingDir | Out-Null

    # Enable built-in plugins in .uproject
    Copy-Item -Force $UEProjectPath "$UEProjectPath.bak"
    $uproj = Get-Content $UEProjectPath -Raw | ConvertFrom-Json
    if (-not $uproj.Plugins) { $uproj | Add-Member -NotePropertyName Plugins -NotePropertyValue @() }
    foreach ($pname in $manifest.unreal.builtin_plugins) {
        if (-not ($uproj.Plugins | Where-Object { $_.Name -eq $pname })) {
            $uproj.Plugins += [PSCustomObject]@{ Name = $pname; Enabled = $true }
        }
    }

    # Build & install Stereolabs plugins
    foreach ($sp in $manifest.unreal.stereolabs_plugins) {
        if ($sp.name -eq 'Stereolabs' -and $SkipZedUE5Build) {
            Write-Host "  [SKIP] Stereolabs zed-UE5 build (-SkipZedUE5Build)" -ForegroundColor DarkYellow
            continue
        }
        if ($sp.requires_zed_sdk_at_build -and -not (Test-Path 'C:\Program Files (x86)\ZED SDK')) {
            Write-Warning "Skipping $($sp.name): requires ZED SDK 5.6 + CUDA installed first."
            continue
        }
        $repoName = ($sp.repo -split '/')[-1] -replace '\.git$', ''
        $cloneDir = Join-Path $UEStagingDir $repoName
        if (-not (Test-Path $cloneDir)) {
            & git clone --depth 1 $sp.repo $cloneDir
            if ($LASTEXITCODE -ne 0) { throw "git clone failed for $($sp.repo)" }
        }
        if ($sp.patch) {
            $patchFile = Join-Path (Split-Path -Parent $PSScriptRoot) $sp.patch
            Push-Location $cloneDir
            try {
                & git apply --check $patchFile 2>$null
                if ($LASTEXITCODE -eq 0) {
                    & git apply $patchFile
                    Write-Host "  Applied UE 5.8 patch: $($sp.patch)" -ForegroundColor Green
                }
            } finally {
                Pop-Location
            }
        }
        $uplugin  = Join-Path $cloneDir $sp.uplugin_rel
        $pkgDir   = Join-Path $UEStagingDir "Prebuilt_UE58\$($sp.name)"
        Write-Host "  Building $($sp.name) via RunUAT BuildPlugin (this takes a few minutes)..." -ForegroundColor Cyan
        & $runUat BuildPlugin "-Plugin=$uplugin" "-Package=$pkgDir" -TargetPlatforms=Win64 -Rocket
        if ($LASTEXITCODE -ne 0) { throw "BuildPlugin failed for $($sp.name)" }

        $dstPlugin = Join-Path $pluginsDir $sp.name
        if (Test-Path $dstPlugin) { Remove-Item -Recurse -Force $dstPlugin }
        Copy-Item -Recurse -Force $pkgDir $dstPlugin
        if (Test-Path (Join-Path $dstPlugin 'HostProject')) {
            Remove-Item -Recurse -Force (Join-Path $dstPlugin 'HostProject')
        }
        if (-not ($uproj.Plugins | Where-Object { $_.Name -eq $sp.name })) {
            $uproj.Plugins += [PSCustomObject]@{ Name = $sp.name; Enabled = $true }
        }
        Write-Host "  [OK] Installed plugin to $dstPlugin" -ForegroundColor Green
    }

    $uproj | ConvertTo-Json -Depth 10 | Set-Content -Path $UEProjectPath -Encoding UTF8
    Write-Host "`n[OK] Unreal Engine 5.8 setup complete for $UEProjectPath" -ForegroundColor Green
}
