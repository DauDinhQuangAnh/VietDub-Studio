[CmdletBinding()]
param(
    [switch]$Stop,
    [switch]$Status,
    [int]$Port = 5175
)

$ErrorActionPreference = 'Stop'
$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$PythonExe = Join-Path $RepoRoot '.venv\Scripts\python.exe'
$BridgeScript = Join-Path $RepoRoot 'scripts\tiktok_host_bridge.py'
$StorageDir = Join-Path $RepoRoot 'storage'
$PidFile = Join-Path $StorageDir 'tiktok_web\.bridge.pid'
$LogFile = Join-Path $StorageDir 'tiktok_web\bridge.log'
$HealthUrl = "http://127.0.0.1:$Port/health"

function Test-BridgeHealth {
    try {
        $resp = Invoke-RestMethod -Uri $HealthUrl -TimeoutSec 2
        return $resp
    } catch {
        return $null
    }
}

if ($Status) {
    $health = Test-BridgeHealth
    if ($health) {
        Write-Host "Host Chrome Bridge ĐANG CHẠY tại http://127.0.0.1:$Port (chrome=$($health.chrome_found), profile=$($health.profile_exists))"
        return
    }
    Write-Host "Host Chrome Bridge CHƯA CHẠY."
    return
}

if ($Stop) {
    if (Test-Path $PidFile) {
        $savedPid = (Get-Content $PidFile -ErrorAction SilentlyContinue | Select-Object -First 1).Trim()
        if ($savedPid -match '^\d+$') {
            Stop-Process -Id ([int]$savedPid) -Force -ErrorAction SilentlyContinue
        }
        Remove-Item $PidFile -Force -ErrorAction SilentlyContinue
    }
    $conn = Get-NetTCPConnection -LocalAddress '127.0.0.1' -LocalPort $Port -State Listen -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($conn) {
        Stop-Process -Id $conn.OwningProcess -Force -ErrorAction SilentlyContinue
    }
    Write-Host 'Đã dừng Host Chrome Bridge.'
    return
}

$existing = Test-BridgeHealth
if ($existing) {
    Write-Host "Host Chrome Bridge đã sẵn sàng tại http://127.0.0.1:$Port"
    return
}

if (-not (Test-Path $PythonExe)) {
    throw "Không tìm thấy môi trường Python tại: $PythonExe"
}
if (-not (Test-Path $BridgeScript)) {
    throw "Không tìm thấy script bridge tại: $BridgeScript"
}

$metaDir = Split-Path -Parent $PidFile
New-Item -ItemType Directory -Force -Path $metaDir | Out-Null

$env:TIKTOK_BRIDGE_PORT = "$Port"
$env:TIKTOK_BRIDGE_STORAGE_DIR = $StorageDir

$proc = Start-Process -FilePath $PythonExe `
    -ArgumentList "-u `"$BridgeScript`"" `
    -WorkingDirectory $RepoRoot `
    -WindowStyle Hidden `
    -RedirectStandardOutput $LogFile `
    -RedirectStandardError (Join-Path $metaDir 'bridge.err.log') `
    -PassThru

Set-Content -Path $PidFile -Value $proc.Id -Encoding ASCII

$ready = $null
for ($i = 0; $i -lt 25; $i++) {
    Start-Sleep -Milliseconds 300
    $ready = Test-BridgeHealth
    if ($ready) { break }
}

if (-not $ready) {
    throw "Không thể khởi động Host Chrome Bridge trên 127.0.0.1:$Port. Kiểm tra $LogFile"
}

Write-Host "Host Chrome Bridge sẵn sàng tại http://127.0.0.1:$Port (chrome=$($ready.chrome_found))"
