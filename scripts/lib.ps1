# =============================================================================
# lib.ps1 — 各腳本共用的函式庫
#
# 用法：在其他腳本開頭寫  . "$PSScriptRoot\lib.ps1"
# 載入後就能使用 $Config（來自 config.ps1）和下面定義的函式。
# 本檔案本身不會執行任何動作，只定義函式。
# =============================================================================

# 先載入設定檔，取得 $Config 和 $MoeRoot
. "$PSScriptRoot\config.ps1"

# Windows PowerShell 5.1 預設可能不用 TLS 1.2，連 GitHub / Hugging Face 會失敗，這裡強制開啟
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12

# 讓主控台正確顯示中文（UTF-8）
[Console]::OutputEncoding = [Text.Encoding]::UTF8


function Write-Step {
    # 印出一行醒目的步驟標題，讓輸出比較好讀
    param([string]$Message)
    Write-Host ''
    Write-Host "==> $Message" -ForegroundColor Cyan
}


function Get-LlamaServerExe {
    # 找出 llama-server.exe 的完整路徑。
    # 官方壓縮檔解開後執行檔可能在根目錄或子資料夾，所以用遞迴搜尋。
    # 找不到時丟出錯誤，並提示先執行下載腳本。
    $exe = Get-ChildItem -Path $Config.LlamaDir -Filter 'llama-server.exe' -Recurse -ErrorAction SilentlyContinue |
           Select-Object -First 1
    if (-not $exe) {
        throw "找不到 llama-server.exe。請先執行 scripts\download-llamacpp.ps1"
    }
    return $exe.FullName
}


function Get-ModelPath {
    # 回傳主模型檔的完整路徑（有分檔時是第一個分檔，llama.cpp 會自動找其餘分檔）。
    # 任何一個分檔不存在都丟出錯誤，並提示先下載。
    foreach ($f in $Config.ModelFiles) {
        $p = Join-Path $Config.ModelsDir (Split-Path -Leaf $f)
        if (-not (Test-Path $p)) {
            throw "找不到模型檔 $p 。請先執行 scripts\download-model.ps1（目前模型 profile：$($Config.ModelName)）"
        }
    }
    return (Join-Path $Config.ModelsDir $Config.ModelFile)
}


function Get-ModelArgs {
    # 組出某個模型 profile 的「模型相關」參數（不含模型檔、host、port）。
    # 單一模型模式（Get-LlamaServerArgs）和 router 模式（New-RouterPreset）共用這一份，
    # 兩種模式的參數才不會不一致。
    param(
        [string]$Name     = $Config.ModelName,
        [int]$NCpuMoe     = -1,                  # -1 = 用該模型 profile 的值
        [int]$ContextSize = $Config.ContextSize,
        [switch]$Think    # 加上這個開關 = 「開啟」思考模式
    )
    $prof = $ModelProfiles[$Name]          # 不用 $profile 這個名字：它是 PowerShell 內建變數
    if ($NCpuMoe -lt 0) { $NCpuMoe = $prof.NCpuMoe }

    $argList = @(
        '-c',          "$ContextSize",       # context 長度
        '-ngl',        "$($Config.GpuLayers)", # 放到 GPU 的層數（99 = 全部）
        '--n-cpu-moe', "$NCpuMoe",           # 前 N 層的專家權重留在系統記憶體（本方案的關鍵）
        '-t',          "$($Config.Threads)", # CPU 執行緒數
        '--jinja'                            # 使用模型內建的聊天範本，工具呼叫才會正常
    )
    # 關閉思考模式：reasoning budget 設 0，模型就不會先寫一大段推理
    if ($Config.DisableThinking -and -not $Think) {
        $argList += @('--reasoning-budget', '0')
    }
    # 每個模型都加的參數，再接上這個模型專用的參數
    $argList += $Config.CommonArgs
    $argList += $prof.ModelArgs
    return ,$argList   # 前面的逗號確保回傳的是陣列，而不是被 PowerShell 攤平
}


function Get-LlamaServerArgs {
    # 單一模型模式：依照 $Config 組出 llama-server 的命令列參數（字串陣列）。
    # 參數可覆寫設定檔的值，調校腳本就是靠這個來測不同的 NCpuMoe。
    param(
        [int]$NCpuMoe     = $Config.NCpuMoe,
        [int]$ContextSize = $Config.ContextSize,
        [int]$Port        = $Config.Port,  # 啟用封鎖時，start-server.ps1 會改傳 BackendPort（8081）
        [switch]$Think    # 加上這個開關 = 這次啟動「開啟」思考模式
    )
    $argList = @(
        '-m',          (Get-ModelPath),      # 模型檔
        '--host',      $Config.ListenHost,   # 監聽位址
        '--port',      "$Port"               # 監聽連接埠
    )
    $argList += Get-ModelArgs -Name $Config.ModelName -NCpuMoe $NCpuMoe -ContextSize $ContextSize -Think:$Think
    return ,$argList
}


function Get-EmbeddingServerArgs {
    # 向量模型伺服器的參數。找不到模型檔就丟出錯誤。
    $model = Join-Path $Config.ModelsDir $Config.EmbeddingModel
    if (-not (Test-Path $model)) { throw "找不到向量模型：$model" }
    return @(
        '-m', $model,
        '--embedding',              # 只做向量，不聊天
        '--pooling', 'last',        # Qwen3-Embedding 取最後一個字的結果當整段的向量
        '-ngl', '0',                # 全部放 CPU，不跟 Qwen4 搶顯示卡
        '-t', "$($Config.Threads)",
        '-c', '2048', '-b', '2048', '-ub', '2048',   # 一段知識最多 700 字，整段要能一次算完（4096 時多占約 0.3GB 記憶體）
        '--host', '127.0.0.1', '--port', "$($Config.EmbeddingPort)"
    )
}

function Test-ProfileDownloaded {
    # 某個模型 profile 的所有分檔是否都已下載到 models\
    param([string]$Name)
    foreach ($f in $ModelProfiles[$Name].Files) {
        if (-not (Test-Path (Join-Path $Config.ModelsDir (Split-Path -Leaf $f)))) { return $false }
    }
    return $true
}


function ConvertTo-IniLines {
    # 把 llama-server 的參數陣列（'--n-cpu-moe','34','--jinja',…）轉成 INI 的「鍵 = 值」。
    # 短參數換成完整名稱，INI 比較好讀；後面沒有值的參數（例如 --jinja）寫成 = true。
    param([string[]]$ArgList)
    $long = @{ '-m' = 'model'; '-c' = 'ctx-size'; '-ngl' = 'n-gpu-layers'; '-t' = 'threads';
               '-b' = 'batch-size'; '-ub' = 'ubatch-size'; '-ot' = 'override-tensor' }
    $lines = @()
    for ($i = 0; $i -lt $ArgList.Count; $i++) {
        $a = $ArgList[$i]
        $key = if ($long.ContainsKey($a)) { $long[$a] } else { $a.TrimStart('-') }
        $next = if ($i + 1 -lt $ArgList.Count) { $ArgList[$i + 1] } else { $null }
        # 下一個不是參數名稱（不以 - 開頭，或是負數）就當成這個參數的值
        if ($null -ne $next -and ($next -notmatch '^-' -or $next -match '^-\d')) {
            $lines += "$key = $($next -replace '\\', '/')"
            $i++
        } else {
            $lines += "$key = true"
        }
    }
    return ,$lines
}


function New-RouterPreset {
    # 依 $ModelProfiles 產生 router 模式的 INI 設定檔，回傳列進去的模型名稱。
    # 只列已下載的模型；預設模型（$Config.ModelName）設成伺服器啟動時就先載入。
    # -NCpuMoe 只套用在預設模型（臨時調校用）；其他模型用各自 profile 的值。
    param(
        [string]$Path     = $Config.RouterPreset,
        [int]$NCpuMoe     = -1,
        [int]$ContextSize = $Config.ContextSize,
        [switch]$Think
    )
    $lines = @(
        '; 由 scripts\lib.ps1 的 New-RouterPreset 依 config.ps1 自動產生，每次 start-server.ps1 都會覆寫。',
        '; 要改設定請改 config.ps1，不要改這個檔案。',
        "; 產生時間：$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')",
        'version = 1'
    )
    $names = @()
    foreach ($name in ($ModelProfiles.Keys | Sort-Object)) {
        if (-not (Test-ProfileDownloaded $name)) {
            Write-Warning "模型 $name 還沒下載完整，這次不列入 router。"
            continue
        }
        $isDefault = $name -eq $Config.ModelName
        $n = if ($isDefault) { $NCpuMoe } else { -1 }
        $modelPath = Join-Path $Config.ModelsDir (Split-Path -Leaf $ModelProfiles[$name].Files[0])
        $lines += ''
        $lines += "[$name]"
        $lines += ConvertTo-IniLines (@('-m', $modelPath) +
                  (Get-ModelArgs -Name $name -NCpuMoe $n -ContextSize $ContextSize -Think:$Think))
        if ($isDefault) { $lines += 'load-on-startup = true' }
        $names += $name
    }
    # 用不含 BOM 的 UTF-8 寫入（PowerShell 5.1 預設會加 BOM，保險起見避開）
    [IO.File]::WriteAllText($Path, ($lines -join "`r`n") + "`r`n", (New-Object Text.UTF8Encoding $false))
    return ,$names
}


function Join-ProcessArgs {
    # Start-Process 在 PowerShell 5.1 不會幫含空白的參數加引號，
    # 這裡手動把每個參數加上必要的引號，再合併成一個字串。
    param([string[]]$ArgList)
    ($ArgList | ForEach-Object {
        if ($_ -match '[\s"]') { '"' + ($_ -replace '"', '\"') + '"' } else { $_ }
    }) -join ' '
}


function Get-GpuMemory {
    # 用 nvidia-smi 讀取顯示記憶體的「已用」和「總量」（單位 MiB）
    $line = nvidia-smi --query-gpu=memory.used,memory.total --format=csv,noheader,nounits |
            Select-Object -First 1
    $used, $total = $line -split ',' | ForEach-Object { [int]$_.Trim() }
    return [pscustomobject]@{ UsedMiB = $used; TotalMiB = $total }
}


function Get-FreeRamGB {
    # 回傳目前可用的系統記憶體（GB，小數一位）
    $os = Get-CimInstance Win32_OperatingSystem
    return [math]::Round($os.FreePhysicalMemory / 1MB, 1)
}


function Get-ServerBaseUrl {
    # llama-server 的網址，例如 http://127.0.0.1:8080
    return "http://$($Config.ListenHost):$($Config.Port)"
}


function Wait-ServerReady {
    # 每秒呼叫一次 /health，直到伺服器回應「可用」為止。
    # 如果伺服器程序先結束了（通常是記憶體不足），立刻回傳 $false。
    param(
        [System.Diagnostics.Process]$Process,
        [int]$TimeoutSec = 300   # 第一次載入 17GB 模型可能要一兩分鐘
    )
    $url = "$(Get-ServerBaseUrl)/health"
    $deadline = (Get-Date).AddSeconds($TimeoutSec)
    while ((Get-Date) -lt $deadline) {
        if ($Process -and $Process.HasExited) { return $false }
        try {
            # 模型還在載入時 /health 會回 503，Invoke-RestMethod 會丟例外，所以包在 try 裡
            $r = Invoke-RestMethod -Uri $url -TimeoutSec 5
            if ($r.status -eq 'ok') { return $true }
        } catch { }
        Start-Sleep -Seconds 1
    }
    return $false
}


function Stop-OllamaModels {
    # 把 Ollama 目前載入在顯示記憶體裡的模型全部卸載（不會關閉 Ollama 服務本身）。
    # llama.cpp 和 Ollama 同時佔用 GPU 會互搶顯示記憶體，所以啟動前先清掉。
    if (-not (Get-Command ollama -ErrorAction SilentlyContinue)) { return }
    $lines = ollama ps 2>$null | Select-Object -Skip 1          # 第一行是表頭，略過
    foreach ($line in $lines) {
        $name = ($line -split '\s+')[0]
        if ($name) {
            Write-Host "卸載 Ollama 模型：$name"
            ollama stop $name | Out-Null
        }
    }
}


function Get-BanListPath {
    # 回傳目前模型的封鎖清單完整路徑；沒設定或檔案不存在就回傳 $null（= 不封鎖）
    if (-not $Config.BanList) { return $null }
    $p = Join-Path $MoeRoot $Config.BanList
    if (Test-Path $p) { return $p }
    return $null
}


function Get-PythonExe {
    # 找 python.exe（封鎖轉送程式要用）；找不到回傳 $null
    $cmd = Get-Command python -ErrorAction SilentlyContinue
    if ($cmd) { return $cmd.Source }
    return $null
}


function Test-PortInUse {
    # 檢查連接埠是否已被占用（例如上一個 llama-server 還沒關）
    param([int]$Port = $Config.Port)
    return [bool](Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue)
}

function Invoke-Curl {
    # 呼叫 Windows 內建的 curl.exe 下載檔案，回傳 curl 的結束碼（0 = 成功）。
    # curl 會把「下載進度」寫到錯誤輸出（stderr），而 PowerShell 5.1 在
    # $ErrorActionPreference = 'Stop' 時，可能把它當成錯誤而中斷腳本。
    # 所以在這個函式裡暫時改成 'Continue'（只影響函式內部），成敗一律看結束碼。
    param([string[]]$CurlArgs)
    $ErrorActionPreference = 'Continue'
    & curl.exe @CurlArgs
    return $LASTEXITCODE
}
