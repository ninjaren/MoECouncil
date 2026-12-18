# =============================================================================
# check-env.ps1 — 檢查環境是否準備好（只讀取資訊，不會改動任何東西）
#
# 檢查項目：顯示卡、系統記憶體、硬碟空間、llama.cpp、模型檔、Ollama、連接埠（8080／8081／8082／8090）、封鎖清單
#
# 用法：
#   .\check-env.ps1
# =============================================================================
. "$PSScriptRoot\lib.ps1"

function Show-Check {
    # 印出一行檢查結果：OK 綠色、WARN 黃色、MISS 紅色、INFO 灰色（純資訊）
    param([string]$Status, [string]$Name, [string]$Detail)
    $color = @{ OK = 'Green'; WARN = 'Yellow'; MISS = 'Red'; INFO = 'Gray' }[$Status]
    Write-Host ("[{0,-4}] {1,-12} {2}" -f $Status, $Name, $Detail) -ForegroundColor $color
}

Write-Step '環境檢查'

# ---- 顯示卡 --------------------------------------------------------------------
try {
    $gpuName = (nvidia-smi --query-gpu=name,driver_version --format=csv,noheader | Select-Object -First 1)
    $gpu = Get-GpuMemory
    # 顯示記憶體已被佔用超過 1GB，代表有其他程式（例如 Ollama）在用 GPU
    $st = if ($gpu.UsedMiB -gt 1024) { 'WARN' } else { 'OK' }
    Show-Check $st '顯示卡' "$gpuName，已用 $($gpu.UsedMiB)/$($gpu.TotalMiB) MiB"
} catch {
    Show-Check 'MISS' '顯示卡' '無法執行 nvidia-smi'
}

# ---- 系統記憶體 -------------------------------------------------------------------
# 建議值依目前的模型而定（config.ps1 各模型 profile 的 MinFreeRamGB，qwen4 是 23GB）。
# 這次啟動會一起開向量模型時（檔案在、8082 還沒有人開），再加上它的約 1.1GB。
# 2026-12-19 改：原本寫死 14GB，是照 qwen3.6（17.7GB）時代估的，換成 qwen4 後偏低。
$freeRam = Get-FreeRamGB
$needRam = $Config.MinFreeRamGB
$ramNote = "$($Config.ModelName) 建議 >= $($Config.MinFreeRamGB) GB"
$embedFile = Join-Path $Config.ModelsDir $Config.EmbeddingModel
if ((Test-Path $embedFile) -and -not (Test-PortInUse -Port $Config.EmbeddingPort)) {
    $needRam += $Config.EmbeddingRamGB
    $ramNote += "，加上向量模型約 $($Config.EmbeddingRamGB) GB"
}
$st = if ($freeRam -lt $needRam) { 'WARN' } else { 'OK' }
Show-Check $st '系統記憶體' "可用 $freeRam GB（$ramNote；不夠請關瀏覽器等程式，或啟動時加 -NoEmbedding）"

# ---- 硬碟空間 --------------------------------------------------------------------
$drive = (Get-Item $MoeRoot).PSDrive
$freeDisk = [math]::Round($drive.Free / 1GB, 1)
$st = if ($freeDisk -lt 25) { 'WARN' } else { 'OK' }
Show-Check $st '硬碟空間' "$($drive.Name): 槽可用 $freeDisk GB"

# ---- llama.cpp -----------------------------------------------------------------
try {
    $exe = Get-LlamaServerExe
    $verFile = Join-Path $Config.LlamaDir 'VERSION.txt'
    $ver = if (Test-Path $verFile) { Get-Content $verFile -Raw } else { '版本不明' }
    Show-Check 'OK' 'llama.cpp' $ver.Trim()
} catch {
    Show-Check 'MISS' 'llama.cpp' '尚未安裝 → 執行 scripts\download-llamacpp.ps1'
}

# ---- 模型檔 ---------------------------------------------------------------------
# 目前模型 profile 的每個分檔都檢查一次（profile 由環境變數 MOE_MODEL 決定，見 config.ps1）
foreach ($f in $Config.ModelFiles) {
    $name = Split-Path -Leaf $f
    $modelPath = Join-Path $Config.ModelsDir $name
    if (Test-Path $modelPath) {
        $gb = [math]::Round((Get-Item $modelPath).Length / 1e9, 1)
        Show-Check 'OK' "模型檔（$($Config.ModelName)）" "$name（$gb GB；大小不對代表還沒下載完，重跑 download-model.ps1 會續傳）"
    } else {
        Show-Check 'MISS' "模型檔（$($Config.ModelName)）" "$name 尚未下載 → 執行 scripts\download-model.ps1"
    }
}

# ---- Ollama -------------------------------------------------------------------
if (Get-Command ollama -ErrorAction SilentlyContinue) {
    $loaded = ollama ps 2>$null | Select-Object -Skip 1 | Where-Object { $_.Trim() }
    if ($loaded) {
        Show-Check 'WARN' 'Ollama' "有模型佔用 GPU（start-server.ps1 會自動卸載）：$(($loaded | ForEach-Object { ($_ -split '\s+')[0] }) -join ', ')"
    } else {
        Show-Check 'OK' 'Ollama' '沒有載入中的模型'
    }
}

# ---- 連接埠 --------------------------------------------------------------------
# 8080 是大家連的網址；8081 是啟用封鎖時 llama-server 實際聽的連接埠
foreach ($p in @($Config.Port, $Config.BackendPort)) {
    if (Test-PortInUse -Port $p) {
        Show-Check 'WARN' '連接埠' "$p 已被占用（可能 llama-server 或封鎖轉送程式已在執行）"
    } else {
        Show-Check 'OK' '連接埠' "$p 可用"
    }
}
# 8082 是向量模型。已經開著不算問題：start-server.ps1 會沿用它（2026-12-19 加）
if (Test-PortInUse -Port $Config.EmbeddingPort) {
    Show-Check 'INFO' '連接埠' "$($Config.EmbeddingPort) 已經有程式在聽（多半是上次的向量模型，start-server.ps1 會沿用；若不是向量模型，查釣魚知識會失敗）"
} else {
    Show-Check 'OK' '連接埠' "$($Config.EmbeddingPort) 可用（向量模型）"
}
# 8090 是團隊控制頁（agents_team\control_server.py）（2026-12-19 加）
if (Test-PortInUse -Port $Config.ControlPort) {
    Show-Check 'WARN' '連接埠' "$($Config.ControlPort) 已被占用（控制頁可能已在執行，直接開 http://127.0.0.1:$($Config.ControlPort)）"
} else {
    Show-Check 'OK' '連接埠' "$($Config.ControlPort) 可用（團隊控制頁）"
}

# ---- 封鎖清單 ------------------------------------------------------------------
if ($Config.BanList) {
    if (Get-BanListPath) {
        Show-Check 'OK' '封鎖清單' "$($Config.BanList)（封鎖 $($Config.BanCategories)）"
    } else {
        Show-Check 'WARN' '封鎖清單' "$($Config.BanList) 不存在，啟動時不會封鎖。請執行 python ban\build_banlist.py"
    }
    if (-not (Get-PythonExe)) { Show-Check 'WARN' 'Python' '找不到 python，封鎖轉送程式無法啟動' }
} else {
    Show-Check 'INFO' '封鎖清單' "模型 $($Config.ModelName) 沒有設定封鎖清單"
}
Write-Host ''
