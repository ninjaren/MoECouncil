# =============================================================================
# start-server.ps1 — 啟動 llama-server（OpenAI 相容 API）
#
# 啟動後：
#   - 瀏覽器打開 http://127.0.0.1:8080 有內建的聊天網頁（左下角可以選模型）
#   - Agent 工具連 http://127.0.0.1:8080/v1（API key 隨便填，例如 local）
#   - 按 Ctrl+C 停止伺服器
#
# 用法：
#   .\start-server.ps1                 # router 模式（預設）：所有已下載的模型都能用，依請求切換
#   .\start-server.ps1 -Single         # 單一模型模式（舊的方式）：只開目前的模型
#   .\start-server.ps1 -Think          # 這次開啟思考模式（推理比較準，但慢很多）
#   .\start-server.ps1 -NCpuMoe 26     # 臨時改 --n-cpu-moe 的值（router 模式只套用在預設模型）
#   .\start-server.ps1 -ContextSize 16384
#   .\start-server.ps1 -KeepOllama     # 不要卸載 Ollama 的模型
#   .\start-server.ps1 -NoBan          # 這次不啟用封鎖（簡體字、emoji）
#   .\start-server.ps1 -NoEmbedding    # 這次不開向量模型伺服器（省約 1.1GB 記憶體）
#
# router 模式（2026-12-15 起預設）：
#   一個 llama-server 管理 config.ps1 $ModelProfiles 裡所有已下載的模型。
#   請求的 "model" 欄位寫哪個（qwen4、qwen4-abl、qwen3.6）就用哪個；沒寫或寫了不認得的名稱
#   （例如 "local"），轉送程式會改成預設模型。預設模型 = MOE_MODEL，沒設就是 config.ps1 的 $DefaultModel。
#   系統記憶體只放得下一個模型，換模型時舊的自動卸載，第一個回答約要等 40 秒。
#   設定檔每次啟動時自動產生在 logs\router-models.ini。
#
# 轉送程式（ban\ban_proxy.py，聽 8080，llama-server 改聽 8081）：
#   - router 模式一定會啟動：負責把不認得的模型名稱改成預設模型，並替要封鎖的模型加上封鎖清單。
#   - 單一模型模式只在要封鎖時啟動（和以前一樣）。
#   - 想繞過封鎖就直接連 8081（router 模式下請求要寫正確的模型名稱）。
#   紀錄寫在 logs\ban-proxy.log；這個視窗關掉或按 Ctrl+C，它也會一起結束。
#
# 向量模型伺服器（2026-12-17 起，聽 8082，只用 CPU）：
#   給「查釣魚知識」比意思用，約占 1.1GB 系統記憶體。這個視窗按 Ctrl+C 停止時一起關掉。
#   已經有一個開著（例如上次直接關掉視窗沒關到）就沿用它，結束時也不會去關它。
#   用 -NoEmbedding 不開時，查釣魚知識會自動改用關鍵字比對。紀錄寫在 logs\embedding-server.log。
#
# 預設模型（router 模式）或目前模型（單一模型模式）：
#   $env:MOE_MODEL = 'qwen4-abl'; .\start-server.ps1
#   Remove-Item Env:MOE_MODEL          # 回到 config.ps1 的預設
# =============================================================================
param(
    [int]$NCpuMoe     = -1,   # -1 = 使用 config.ps1 的值
    [int]$ContextSize = -1,   # -1 = 使用 config.ps1 的值
    [switch]$Think,           # 開啟思考模式
    [switch]$KeepOllama,      # 預設會先卸載 Ollama 模型以釋放顯示記憶體
    [switch]$NoBan,           # 這次不啟用封鎖
    [switch]$Single,          # 單一模型模式（不用 router）
    [switch]$NoEmbedding      # 這次不開向量模型伺服器
)
$ErrorActionPreference = 'Stop'
. "$PSScriptRoot\lib.ps1"

# 沒指定的參數就用設定檔的值
if ($ContextSize -lt 0) { $ContextSize = $Config.ContextSize }
$router = -not $Single
$python = Get-PythonExe

# ---- router 模式：產生 INI 設定檔 -----------------------------------------------------
$routerModels = @()
if ($router) {
    if (-not (Test-ProfileDownloaded $Config.ModelName)) {
        throw "預設模型 $($Config.ModelName) 還沒下載完整。請先執行 scripts\download-model.ps1，或用 MOE_MODEL 換一個預設模型。"
    }
    $routerModels = New-RouterPreset -NCpuMoe $NCpuMoe -ContextSize $ContextSize -Think:$Think
    if (-not $python) {
        # 沒有 python 就沒有轉送程式：llama-server 直接聽 8080，請求一定要寫正確的模型名稱
        Write-Warning '找不到 python，無法啟動轉送程式：不封鎖，而且請求的 model 一定要寫正確的模型名稱。'
    }
}
if ($NCpuMoe -lt 0) { $NCpuMoe = $Config.NCpuMoe }

# ---- 決定要不要封鎖 --------------------------------------------------------------
# router 模式：封鎖清單和預設模型相同的模型都封鎖（同一份清單 = 同一個詞彙表）
$banPath = $null
$banModels = @()
if (-not $NoBan -and $Config.BanList) {
    $banPath = Get-BanListPath
    if (-not $banPath) {
        Write-Warning "找不到封鎖清單 $($Config.BanList)，這次不封鎖。產生方式：python ban\build_banlist.py --model models\$($Config.ModelFile) --out $($Config.BanList)"
    } elseif (-not $python) {
        if ($Single) { Write-Warning '找不到 python，無法啟動封鎖轉送程式，這次不封鎖。' }
        $banPath = $null
    }
}
if ($banPath -and $router) {
    $banModels = @($routerModels | Where-Object { $ModelProfiles[$_].BanList -eq $Config.BanList })
}
$useBan   = [bool]$banPath
$useProxy = [bool]$python -and ($router -or $useBan)
# 有轉送程式時 llama-server 聽 BackendPort（8081），8080 讓給轉送程式
$serverPort = if ($useProxy) { $Config.BackendPort } else { $Config.Port }

# ---- 啟動前檢查 ----------------------------------------------------------------
$exe = Get-LlamaServerExe          # 找不到執行檔會直接報錯並提示
foreach ($p in @($Config.Port, $serverPort) | Select-Object -Unique) {
    if (Test-PortInUse -Port $p) {
        throw "連接埠 $p 已被占用，可能已有一個 llama-server 或封鎖轉送程式在跑。"
    }
}
if (-not $KeepOllama) { Stop-OllamaModels }   # 避免和 Ollama 搶顯示記憶體

if ($router) {
    $serverArgs = @('--models-preset', $Config.RouterPreset,
                    '--models-max', "$($Config.RouterMaxModels)",
                    '--host', $Config.ListenHost, '--port', "$serverPort")
} else {
    $serverArgs = Get-LlamaServerArgs -NCpuMoe $NCpuMoe -ContextSize $ContextSize -Port $serverPort -Think:$Think
}

# ---- 顯示這次的設定 ----------------------------------------------------------------
Write-Step "啟動 llama-server（$(if ($router) { 'router 模式' } else { '單一模型模式' })）"
if ($router) {
    Write-Host "模型：      $($routerModels -join '、')（預設 $($Config.ModelName)，啟動時先載入）"
    Write-Host "切換：      請求的 model 寫模型名稱；換模型時第一個回答約要等 40 秒"
    Write-Host "設定檔：    $($Config.RouterPreset)"
} else {
    Write-Host "模型：      $($Config.ModelName)（$($Config.ModelFile)）"
}
Write-Host "n-cpu-moe： $NCpuMoe$(if ($router) { '（預設模型）' })"
Write-Host "context：   $ContextSize"
Write-Host "思考模式：  $(if ($Config.DisableThinking -and -not $Think) { '關閉' } else { '開啟' })"
Write-Host "可用記憶體：$(Get-FreeRamGB) GB"
Write-Host "網址：      $(Get-ServerBaseUrl)   （API：$(Get-ServerBaseUrl)/v1）"
if ($useBan) {
    $target = if ($router) { "，套用在 $($banModels -join '、')" } else { '' }
    Write-Host "封鎖：      啟用（$($Config.BanCategories)），清單 $($Config.BanList)$target"
    Write-Host "不封鎖：    http://$($Config.ListenHost):$($Config.BackendPort)（直接連 llama-server）"
} else {
    Write-Host "封鎖：      未啟用"
}
# ---- 向量模型伺服器要不要開（真正啟動在後面） ----------------------------------------
$embedNote = '未啟用（-NoEmbedding）；查釣魚知識改用關鍵字比對'
$embedStart = $false
if (-not $NoEmbedding) {
    if (Test-PortInUse -Port $Config.EmbeddingPort) {
        $embedNote = "已經開著，沿用（http://127.0.0.1:$($Config.EmbeddingPort)）；結束時不會關它"
    } elseif (-not (Test-Path (Join-Path $Config.ModelsDir $Config.EmbeddingModel))) {
        $embedNote = "找不到 models\$($Config.EmbeddingModel)，這次不開；查釣魚知識改用關鍵字比對"
    } else {
        $embedStart = $true
        $embedNote = "http://127.0.0.1:$($Config.EmbeddingPort)（只用 CPU，約 1.1GB 記憶體）"
    }
}
Write-Host "向量模型：  $embedNote"
Write-Host "按 Ctrl+C 停止。" -ForegroundColor Yellow
Write-Host ''

# ---- 啟動轉送程式（背景） ------------------------------------------------------------
$proxy = $null
if ($useProxy) {
    $proxyLog = Join-Path $Config.LogsDir 'ban-proxy.log'
    $proxyErr = Join-Path $Config.LogsDir 'ban-proxy.err.log'
    $proxyArgs = @('-X', 'utf8', (Join-Path $MoeRoot 'ban\ban_proxy.py'),
                   '--listen-host', $Config.ListenHost,
                   '--listen-port', "$($Config.Port)",
                   '--backend-port', "$($Config.BackendPort)",
                   '--parent-pid', "$PID")      # 這個 PowerShell 結束時，轉送程式也自動結束
    if ($useBan) {
        $proxyArgs += @('--banlist', $banPath, '--categories', $Config.BanCategories)
    }
    if ($router) {
        $proxyArgs += @('--models', ($routerModels -join ','), '--default-model', $Config.ModelName)
        if ($banModels) { $proxyArgs += @('--ban-models', ($banModels -join ',')) }
    }
    $proxy = Start-Process -FilePath $python -ArgumentList (Join-ProcessArgs $proxyArgs) `
             -WindowStyle Hidden -RedirectStandardOutput $proxyLog -RedirectStandardError $proxyErr -PassThru
    Start-Sleep -Seconds 1
    if ($proxy.HasExited) {
        Get-Content $proxyErr -ErrorAction SilentlyContinue | Write-Host
        throw "轉送程式啟動失敗（詳見 $proxyErr）。可以先用 -Single -NoBan 啟動。"
    }
    Write-Host "轉送程式已在背景啟動（PID $($proxy.Id)），紀錄：$proxyLog"
}

# ---- 啟動向量模型伺服器（背景） --------------------------------------------------------
$embed = $null
if ($embedStart) {
    $embedLog = Join-Path $Config.LogsDir 'embedding-server.log'
    $embedErr = Join-Path $Config.LogsDir 'embedding-server.err.log'
    $embed = Start-Process -FilePath $exe -ArgumentList (Join-ProcessArgs (Get-EmbeddingServerArgs)) `
             -WindowStyle Hidden -RedirectStandardOutput $embedLog -RedirectStandardError $embedErr -PassThru
    Start-Sleep -Seconds 2
    if ($embed.HasExited) {
        Write-Warning "向量伺服器啟動失敗（詳見 $embedErr），這次查釣魚知識改用關鍵字比對。"
        $embed = $null
    } else {
        Write-Host "向量伺服器已在背景啟動（PID $($embed.Id)），紀錄：$embedErr"
    }
}

# ---- 前景執行 llama-server ----------------------------------------------------------
# 用 & 直接呼叫，輸出會顯示在這個視窗；Ctrl+C 就能停止。
# PowerShell 會自動幫陣列裡的每個參數處理好引號。
# llama-server 會把一般的執行紀錄寫到 stderr。輸出被重新導向（例如 *> 檔案）時，
# PowerShell 5.1 在 'Stop' 模式下會把第一行 stderr 當成錯誤而中斷，所以這裡改回 'Continue'。
$ErrorActionPreference = 'Continue'
try {
    & $exe @serverArgs
} finally {
    # llama-server 結束（包括按 Ctrl+C）時，一併關掉轉送程式
    if ($proxy -and -not $proxy.HasExited) {
        Stop-Process -Id $proxy.Id -Force -ErrorAction SilentlyContinue
        Write-Host '轉送程式已關閉。'
    }
    # 只關這次自己開的向量伺服器；原本就開著、沿用的不關
    if ($embed -and -not $embed.HasExited) {
        Stop-Process -Id $embed.Id -Force -ErrorAction SilentlyContinue
        Write-Host '向量伺服器已關閉。'
    }
}
