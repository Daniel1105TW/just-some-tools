#Requires -Version 5.1
$ErrorActionPreference = "Continue"
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8

$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$MainPy = Join-Path $ScriptDir "main.py"

function Write-Info($msg) { Write-Host "[檢查] $msg" -ForegroundColor Cyan }
function Write-Ok($msg)   { Write-Host "[完成] $msg" -ForegroundColor Green }
function Write-Warn($msg) { Write-Host "[提示] $msg" -ForegroundColor Yellow }
function Write-Err($msg)  { Write-Host "[錯誤] $msg" -ForegroundColor Red }

# 1. 重新載入環境變數（讓剛裝好的 python / winget 立刻生效）
function Refresh-EnvPath {
    $machinePath = [System.Environment]::GetEnvironmentVariable("Path", "Machine")
    $userPath    = [System.Environment]::GetEnvironmentVariable("Path", "User")
    $env:Path    = "$machinePath;$userPath"
}

# 2. 驗證指定的 python 執行檔是否完整可用（排除 Store 空殼與損毀環境）
function Test-HealthyPython($exe, $extraArgs = @()) {
    try {
        $null = & $exe @extraArgs -c "import sys, linecache, tkinter, ssl; sys.exit(0)" 2>$null
        return ($LASTEXITCODE -eq 0)
    } catch {
        return $false
    }
}

# 3. 尋找系統中可用的 Python
function Find-HealthyPython {
    # 優先透過 py launcher 尋找穩定版本
    if (Get-Command "py" -ErrorAction SilentlyContinue) {
        foreach ($ver in @("-3.12", "-3.13", "-3.11", "-3.14", "-3")) {
            if (Test-HealthyPython "py" @($ver)) {
                return @{ Exe = "py"; Args = @($ver) }
            }
        }
    }

    # 再檢查預設 python 指令
    if (Get-Command "python" -ErrorAction SilentlyContinue) {
        if (Test-HealthyPython "python") {
            return @{ Exe = "python"; Args = @() }
        }
    }

    # 最後掃描常見安裝路徑
    $candidates = @(
        "$env:LocalAppData\Programs\Python\Python312\python.exe",
        "$env:LocalAppData\Programs\Python\Python313\python.exe",
        "C:\Python312\python.exe",
        "C:\Python313\python.exe",
        "C:\Python314\python.exe"
    )
    foreach ($path in $candidates) {
        if ((Test-Path $path) -and (Test-HealthyPython $path)) {
            return @{ Exe = $path; Args = @() }
        }
    }

    return $null
}

Write-Host "==========================================" -ForegroundColor DarkCyan
Write-Host "   Winget 應用程式安裝器 - 環境啟動檢查" -ForegroundColor White
Write-Host "==========================================" -ForegroundColor DarkCyan

# Step 1: 檢查 winget
Write-Info "檢查 winget..."
if (-not (Get-Command "winget" -ErrorAction SilentlyContinue)) {
    Write-Warn "找不到 winget，正在嘗試下載並安裝官方 App Installer..."
    try {
        $ProgressPreference = 'SilentlyContinue'
        $msixUrl = "https://aka.ms/getwinget"
        $tempMsix = Join-Path $env:TEMP "Microsoft.DesktopAppInstaller.msixbundle"
        Invoke-WebRequest -Uri $msixUrl -OutFile $tempMsix -UseBasicParsing
        Add-AppxPackage -Path $tempMsix -ErrorAction Stop
        Remove-Item $tempMsix -Force -ErrorAction SilentlyContinue
        Refresh-EnvPath
        Write-Ok "winget 安裝成功。"
    } catch {
        Write-Err "自動安裝 winget 失敗：$($_.Exception.Message)"
        Write-Warn "請開啟 Microsoft Store 搜尋並安裝『應用程式安裝程式 (App Installer)』後再重試。"
        Read-Host "按 Enter 鍵結束"
        exit 1
    }
} else {
    Write-Ok "winget 已就緒。"
}

# Step 2: 檢查並自動安裝 Python
Write-Info "檢查可用的 Python 環境（含 tkinter、linecache、ssl）..."
$py = Find-HealthyPython

if (-not $py) {
    Write-Warn "未偵測到完整的 Python 環境（可能未安裝或已損毀），將自動安裝 Python 3.12..."
    & winget install --id Python.Python.3.12 -e --silent --accept-package-agreements --accept-source-agreements
    Refresh-EnvPath
    Start-Sleep -Seconds 2
    $py = Find-HealthyPython

    if (-not $py) {
        Write-Err "自動安裝 Python 3.12 後仍無法偵測到可用環境。"
        Write-Warn "請確認網路連線正常，或關閉視窗後重新執行一次『啟動安裝器.bat』。"
        Read-Host "按 Enter 鍵結束"
        exit 1
    }
    Write-Ok "Python 3.12 安裝完成並驗證通過。"
} else {
    $verText = & $py.Exe @($py.Args) -c "import sys; print(sys.version.split()[0])"
    Write-Ok "偵測到可用 Python：$verText ($($py.Exe) $($py.Args -join ' '))"
}

# Step 3: 檢查並安裝 pip / customtkinter
Write-Info "檢查 customtkinter 套件..."
$null = & $py.Exe @($py.Args) -c "import customtkinter" 2>$null
if ($LASTEXITCODE -ne 0) {
    Write-Warn "尚未安裝 customtkinter，正在自動安裝..."
    # 確保 pip 可用
    $null = & $py.Exe @($py.Args) -m pip --version 2>$null
    if ($LASTEXITCODE -ne 0) {
        Write-Info "正在修復 pip..."
        & $py.Exe @($py.Args) -m ensurepip --upgrade
    }
    & $py.Exe @($py.Args) -m pip install --upgrade pip customtkinter
    if ($LASTEXITCODE -ne 0) {
        Write-Err "customtkinter 安裝失敗，請檢查上方錯誤訊息或網路狀態。"
        Read-Host "按 Enter 鍵結束"
        exit 1
    }
    Write-Ok "customtkinter 安裝完成。"
} else {
    Write-Ok "customtkinter 已安裝。"
}

# Step 4: 確認 main.py 存在並啟動
if (-not (Test-Path $MainPy)) {
    Write-Err "找不到主程式：$MainPy"
    Read-Host "按 Enter 鍵結束"
    exit 1
}

Write-Ok "所有環境就緒，正在啟動主程式..."
& $py.Exe @($py.Args) $MainPy
if ($LASTEXITCODE -ne 0) {
    Write-Err "主程式結束時發生錯誤（代碼：$LASTEXITCODE）。"
    Read-Host "按 Enter 鍵結束"
}