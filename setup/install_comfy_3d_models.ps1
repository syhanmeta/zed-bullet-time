<#
.SYNOPSIS
    Download local 3D reconstruction & novel-view models for ComfyUI 0.46+
    (supports both RTX 3070 8GB dev PC and ThinkStation P8 RTX 6000 Ada 48GB).

.EXAMPLE
    # List all available 3D models and profiles
    .\setup\install_comfy_3d_models.ps1 -List

    # Download quick 8GB models (MoGe-2 + TripoSplat 3DGS, ~4.4 GB)
    .\setup\install_comfy_3d_models.ps1 -ComfyDir D:\ComfyUI -Profile rtx3070_8gb_quick

    # Download full ThinkStation P8 48GB flagship 3D suite (TRELLIS.2/Pixal3D, Hunyuan3D 2.0/2.1, UltraTex, Wan 2.2 14B, SAM3D Body, MoGe-2, TripoSplat)
    .\setup\install_comfy_3d_models.ps1 -ComfyDir D:\ComfyUI -Profile p8_48gb

    # Download specific models only
    .\setup\install_comfy_3d_models.ps1 -ComfyDir D:\ComfyUI -Models moge2,hunyuan3d_mv_turbo,trellis2_pixal3d

    # Include gated HF models (FLUX.1 Fill [dev], SV3D) when HF_TOKEN is set
    $env:HF_TOKEN = "hf_..."
    .\setup\install_comfy_3d_models.ps1 -ComfyDir D:\ComfyUI -Models flux_fill_dev,sv3d -IncludeGated
#>
[CmdletBinding()]
param(
    [string]$ComfyDir = "D:\ComfyUI",
    [ValidateSet("", "rtx3070_8gb_quick", "rtx3070_8gb", "p8_48gb")]
    [string]$Profile = "",
    [string[]]$Models = @(),
    [switch]$IncludeGated,
    [switch]$List,
    [switch]$DryRun
)

$ErrorActionPreference = "Stop"
$manifestPath = Join-Path $PSScriptRoot "manifest_3d_models.json"
if (-not (Test-Path $manifestPath)) {
    throw "Manifest not found: $manifestPath"
}
$manifest = Get-Content -Path $manifestPath -Raw -Encoding UTF8 | ConvertFrom-Json

if ($List -or (-not $Profile -and $Models.Count -eq 0)) {
    Write-Host "=== ComfyUI 0.46+ Local 3D Model Catalog ===" -ForegroundColor Cyan
    Write-Host "Profiles: rtx3070_8gb_quick | rtx3070_8gb | p8_48gb"
    Write-Host ""
    foreach ($m in $manifest.models) {
        $totalMb = ($m.files | Measure-Object -Property size_mb -Sum).Sum
        $gateTag = if ($m.gated) { " [HF_TOKEN/GATED]" } else { " [PUBLIC]" }
        $pcs = ($m.recommended_pc -join ", ")
        Write-Host ("  {0,-20} {1,6:N1} GB | min {2,2}GB VRAM | {3}{4}" -f $m.id, ($totalMb / 1024.0), $m.vram_min_gb, $pcs, $gateTag) -ForegroundColor Yellow
        Write-Host ("    {0} - {1}" -f $m.name, $m.summary)
    }
    exit 0
}

# Expand selected model IDs (also split comma-separated -Models values)
$selectedIds = New-Object System.Collections.Generic.List[string]
if ($Profile) {
    foreach ($id in $manifest.profiles.$Profile) {
        if (-not $selectedIds.Contains($id)) { $selectedIds.Add($id) }
    }
}
foreach ($entry in $Models) {
    foreach ($id in ($entry -split ",")) {
        $t = $id.Trim()
        if ($t -and -not $selectedIds.Contains($t)) { $selectedIds.Add($t) }
    }
}

$byId = @{}
foreach ($m in $manifest.models) { $byId[$m.id] = $m }

$downloads = New-Object System.Collections.Generic.List[object]
$seenDest = @{}
foreach ($id in $selectedIds) {
    if (-not $byId.ContainsKey($id)) {
        throw "Unknown model id '$id'. Run with -List to inspect valid IDs."
    }
    $m = $byId[$id]
    if ($m.gated -and -not $IncludeGated) {
        Write-Warning "Skipping gated model '$id' (accept license at $($m.license_url), set `$env:HF_TOKEN, and pass -IncludeGated)."
        continue
    }
    if ($m.gated -and -not $env:HF_TOKEN) {
        throw "Model '$id' requires `$env:HF_TOKEN after accepting license at $($m.license_url)"
    }
    foreach ($f in $m.files) {
        $destDir = Join-Path (Join-Path $ComfyDir "models") $f.dir
        $destPath = Join-Path $destDir $f.filename
        if (-not $seenDest.ContainsKey($destPath)) {
            $seenDest[$destPath] = $true
            $downloads.Add([PSCustomObject]@{
                ModelId  = $id
                Dir      = $destDir
                Path     = $destPath
                Filename = $f.filename
                SizeMB   = [double]$f.size_mb
                Url      = $f.url
                Gated    = [bool]$m.gated
            })
        }
    }
}

$totalGb = (($downloads | Measure-Object -Property SizeMB -Sum).Sum) / 1024.0
Write-Host ("Selected {0} model pack(s) -> {1} unique file(s), ~{2:N2} GB total -> {3}" -f $selectedIds.Count, $downloads.Count, $totalGb, (Join-Path $ComfyDir "models")) -ForegroundColor Cyan

$curl = Get-Command curl.exe -ErrorAction SilentlyContinue
foreach ($d in $downloads) {
    if (Test-Path $d.Path) {
        $existingMb = (Get-Item $d.Path).Length / 1MB
        if ($existingMb -ge ($d.SizeMB * 0.90)) {
            Write-Host ("[SKIP] {0} already present ({1:N1} MB)" -f $d.Filename, $existingMb) -ForegroundColor Green
            continue
        }
        Write-Warning ("Incomplete file {0} ({1:N1} MB < expected {2:N1} MB); resuming/redownloading..." -f $d.Filename, $existingMb, $d.SizeMB)
    }
    if ($DryRun) {
        Write-Host ("[DRY-RUN] {0} ({1:N1} MB) -> {2}" -f $d.Filename, $d.SizeMB, $d.Path)
        continue
    }
    New-Item -ItemType Directory -Path $d.Dir -Force | Out-Null
    $partPath = $d.Path + ".part"
    Write-Host ("[GET] {0} ({1:N1} MB) <- {2}" -f $d.Filename, $d.SizeMB, $d.Url) -ForegroundColor Yellow
    if ($curl) {
        $downloaded = $false
        for ($attempt = 1; $attempt -le 5; $attempt++) {
            $curlArgs = @("-L", "--fail", "--retry", "3", "--retry-delay", "3", "--speed-time", "30", "--speed-limit", "10240", "-C", "-", "--no-progress-meter", "-o", $partPath)
            if ($d.Gated -and $env:HF_TOKEN) {
                $curlArgs += @("-H", "Authorization: Bearer $($env:HF_TOKEN)")
            }
            $curlArgs += $d.Url
            & $curl.Source @curlArgs
            if ($LASTEXITCODE -eq 0) {
                $downloaded = $true
                break
            }
            Write-Warning ("curl attempt {0}/5 exited with {1} for {2}; resuming in 3s..." -f $attempt, $LASTEXITCODE, $d.Filename)
            Start-Sleep -Seconds 3
        }
        if (-not $downloaded) {
            throw "curl failed downloading $($d.Url) after 5 attempts (last exit $LASTEXITCODE)"
        }
    } else {
        $headers = @{}
        if ($d.Gated -and $env:HF_TOKEN) { $headers["Authorization"] = "Bearer $($env:HF_TOKEN)" }
        Invoke-WebRequest -Uri $d.Url -OutFile $partPath -Headers $headers -UseBasicParsing
    }
    Move-Item -Path $partPath -Destination $d.Path -Force
    $actualMb = (Get-Item $d.Path).Length / 1MB
    Write-Host ("[OK]  {0} ({1:N1} MB)" -f $d.Path, $actualMb) -ForegroundColor Green
}

Write-Host "Done. Restart ComfyUI (or refresh models) to use the newly installed 3D models." -ForegroundColor Cyan
