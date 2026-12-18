# =============================================================================
# start-control.ps1 — 打開團隊控制頁（http://127.0.0.1:8090）（2026-12-19）
#
# 做的事和「python agents_team\control_server.py」一樣，多了幾個貼心的地方：
#   - 控制頁已經開著：不會再開一個，直接幫你打開瀏覽器
#   - 模型伺服器（start-server.ps1）還沒開：提醒你一聲，控制頁照樣開
#   - 控制頁準備好後，自動用預設瀏覽器打開頁面
#   - 按 Ctrl+C 或關掉這個視窗，控制頁就跟著結束
#
# 用法（在專案資料夾執行；模型請先在另一個視窗用 .\scripts\start-server.ps1 開好）：
#   .\scripts\start-control.ps1
#   .\scripts\start-control.ps1 -NoBrowser    # 不要自動打開瀏覽器
#
# 連接埠寫在 config.ps1 的 ControlPort，要和 agents_team\control_server.py 的 PORT 一樣。
# =============================================================================
param(
    [switch]$NoBrowser        # 不要自動打開瀏覽器
)
$ErrorActionPreference = 'Stop'
. "$PSScriptRoot\lib.ps1"

$port = $Config.ControlPort
$url = "http://127.0.0.1:$port"

# ---- 已經開著就不要再開一個 ------------------------------------------------------
if (Test-PortInUse -Port $port) {
    Write-Host "控制頁已經在執行了：$url" -ForegroundColor Green
    Write-Host '（想重開的話，先關掉原本跑控制頁的視窗，或結束占用這個連接埠的程式。）'
    if (-not $NoBrowser) { Start-Process $url }
    return
}

$python = Get-PythonExe
if (-not $python) {
    throw '找不到 python。請先安裝 Python 3.11 以上，安裝時勾選「Add python.exe to PATH」。'
}

# ---- 模型伺服器沒開只提醒，不擋：控制頁可以先開，模型晚點再開 ------------------------------
if (-not (Test-PortInUse -Port $Config.Port)) {
    Write-Warning "模型伺服器（連接埠 $($Config.Port)）還沒開。頁面打得開，但要先在另一個視窗執行 .\scripts\start-server.ps1 才能開始討論。"
}

# ---- 啟動控制頁 ----------------------------------------------------------------
Write-Step "啟動團隊控制頁：$url（按 Ctrl+C 結束）"
$server = Join-Path $MoeRoot 'agents_team\control_server.py'
$proc = Start-Process -FilePath $python -ArgumentList '-X', 'utf8', "`"$server`"" `
                      -WorkingDirectory $MoeRoot -NoNewWindow -PassThru
try {
    # 等它開始聽連接埠（通常一兩秒），再打開瀏覽器
    $deadline = (Get-Date).AddSeconds(20)
    while (-not (Test-PortInUse -Port $port) -and -not $proc.HasExited -and (Get-Date) -lt $deadline) {
        Start-Sleep -Milliseconds 300
    }
    if ($proc.HasExited) {
        throw "控制頁沒有啟動成功（結束代碼 $($proc.ExitCode)），請看上面的錯誤訊息。"
    }
    if (-not $NoBrowser -and (Test-PortInUse -Port $port)) { Start-Process $url }
    $proc.WaitForExit()
} finally {
    # 按 Ctrl+C 時 PowerShell 先停下來；確保控制頁也一起結束，不會留在背景
    if (-not $proc.HasExited) { Stop-Process -Id $proc.Id -Force -ErrorAction SilentlyContinue }
}
