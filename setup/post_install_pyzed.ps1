<#
.SYNOPSIS
    Post-install helper for Stereolabs ZED SDK 5.6 + pyzed into a Python 3.8-3.15 venv.
.DESCRIPTION
    Run AFTER installing CUDA 13.0 + ZED SDK 5.6.1 and restarting Windows.
    1. Refreshes ZED_SDK_ROOT_DIR / CUDA_PATH / PATH from registry.
    2. Creates the target venv if missing and installs project runtime dependencies.
    3. Copies get_python_api.py to a writable folder and installs pyzed into the venv.
    4. Verifies `import pyzed.sl as sl`, prints SDK version, and lists connected ZED camera(s).
#>
[CmdletBinding()]
param(
    [string]$VenvDir = "$env:USERPROFILE\venvs\zed-bt",
    [string]$PythonExe = "python",
    [string]$DownloadDir = "$env:USERPROFILE\Downloads\zed-setup"
)

$ErrorActionPreference = 'Stop'
$repoDir = Split-Path -Parent $PSScriptRoot
$venvPy  = Join-Path $VenvDir 'Scripts\python.exe'
$workDir = Join-Path $DownloadDir 'pyzed-install-work'

Write-Host "=== 1. Refreshing environment variables from registry ===" -ForegroundColor Cyan
foreach ($name in @('ZED_SDK_ROOT_DIR', 'CUDA_PATH', 'CUDA_PATH_V13_0')) {
    $mVal = [Environment]::GetEnvironmentVariable($name, 'Machine')
    $uVal = [Environment]::GetEnvironmentVariable($name, 'User')
    $val = if ($mVal) { $mVal } else { $uVal }
    if ($val) {
        [Environment]::SetEnvironmentVariable($name, $val, 'Process')
        Write-Host "  $name = $val"
    }
}
$mPath = [Environment]::GetEnvironmentVariable('Path', 'Machine')
$uPath = [Environment]::GetEnvironmentVariable('Path', 'User')
$env:Path = ($mPath, $uPath | Where-Object { $_ }) -join ';'

Write-Host "`n=== 2. Checking ZED SDK & CUDA installation ===" -ForegroundColor Cyan
$sdkRoot = if ($env:ZED_SDK_ROOT_DIR -and (Test-Path $env:ZED_SDK_ROOT_DIR)) {
    $env:ZED_SDK_ROOT_DIR
} elseif (Test-Path 'C:\Program Files (x86)\ZED SDK') {
    'C:\Program Files (x86)\ZED SDK'
} elseif (Test-Path 'C:\Program Files\ZED SDK') {
    'C:\Program Files\ZED SDK'
} else {
    $null
}

if (-not $sdkRoot) {
    Write-Error "ZED SDK not found! Install CUDA 13.0 and ZED SDK 5.6.1 as Administrator first, then reboot."
    exit 1
}

$getApiSrc = Join-Path $sdkRoot 'get_python_api.py'
$zedDll    = Join-Path $sdkRoot 'bin\sl_zed64.dll'
Write-Host "  ZED SDK root : $sdkRoot"
if (-not (Test-Path $getApiSrc)) {
    Write-Error "Missing $getApiSrc. ZED SDK installation appears incomplete."
    exit 1
}
if (Test-Path $zedDll) {
    Write-Host "  Found DLL    : $zedDll"
}

$nvcc = Get-Command nvcc -ErrorAction SilentlyContinue
if ($nvcc) {
    Write-Host "  nvcc         : $($nvcc.Source)"
    & nvcc --version | Select-String 'release' | ForEach-Object { Write-Host "  $_" }
} else {
    Write-Warning "nvcc not found in PATH. Ensure CUDA Toolkit 13.0 is installed and Windows was rebooted."
}

Write-Host "`n=== 3. Checking / creating Python venv ($VenvDir) ===" -ForegroundColor Cyan
if (-not (Test-Path $venvPy)) {
    New-Item -ItemType Directory -Force -Path (Split-Path -Parent $VenvDir) | Out-Null
    & $PythonExe -m venv $VenvDir
    if ($LASTEXITCODE -ne 0) { throw "Failed to create venv at $VenvDir" }
}
& $venvPy --version
& $venvPy -m pip install --upgrade pip wheel setuptools
& $venvPy -m pip install -r (Join-Path $repoDir 'requirements.txt') requests cython

Write-Host "`n=== 4. Running Stereolabs get_python_api.py in writable work folder ===" -ForegroundColor Cyan
New-Item -ItemType Directory -Force -Path $workDir | Out-Null
$localScript = Join-Path $workDir 'get_python_api.py'
Copy-Item -Force $getApiSrc $localScript

Push-Location $workDir
try {
    & $venvPy $localScript
    if ($LASTEXITCODE -ne 0) {
        Write-Warning "get_python_api.py exited with code $LASTEXITCODE."
        $cachedWhl = Get-ChildItem -Path $DownloadDir -Filter 'pyzed-*.whl' -ErrorAction SilentlyContinue | Select-Object -First 1
        if ($cachedWhl) {
            Write-Host "Attempting fallback install from pre-downloaded wheel: $($cachedWhl.FullName)" -ForegroundColor Yellow
            & $venvPy -m pip install --force-reinstall $cachedWhl.FullName
            if ($LASTEXITCODE -ne 0) {
                throw "Fallback wheel install failed with exit code $LASTEXITCODE"
            }
        } else {
            throw "get_python_api.py failed with exit code $LASTEXITCODE"
        }
    }
} finally {
    Pop-Location
}

Write-Host "`n=== 5. Verifying pyzed import & ZED camera detection ===" -ForegroundColor Cyan
$verifyCode = @'
import sys
import pyzed.sl as sl

print("Python       :", sys.executable)
print("pyzed file   :", sl.__file__)
print("ZED SDK ver  :", sl.Camera.get_sdk_version())

devices = sl.Camera.get_device_list()
print("Cameras found:", len(devices))
for d in devices:
    print(f"  - Model: {d.camera_model} | Serial: {d.serial_number} | State: {d.camera_state} | Input: {d.input_type}")
'@

$verifyCode | & $venvPy -
if ($LASTEXITCODE -ne 0) {
    Write-Error "pyzed verification failed! If you have not rebooted after installing ZED SDK / CUDA, please restart Windows and re-run this script."
    exit $LASTEXITCODE
}

Write-Host "`n=== 6. Verifying zed-bullet-time CLI ===" -ForegroundColor Cyan
Push-Location $repoDir
try {
    & $venvPy -m bt capture --help | Select-Object -First 10
} finally {
    Pop-Location
}

Write-Host "`nSUCCESS! Ready to capture from ZED 2i:" -ForegroundColor Green
Write-Host "  cd `"$repoDir`"" -ForegroundColor White
Write-Host "  & `"$venvPy`" -m bt capture --out captures/take01 --seconds 3 --resolution HD720 --fps 60 --body BODY_38 --matte auto-fixed" -ForegroundColor White
