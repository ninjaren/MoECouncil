# =============================================================================
# tune-batch.ps1 — 測試不同「批次大小」(-b / -ub) 對讀取長提示詞速度的影響
#
# 原理：
#   -ub（micro-batch）是讀取提示詞時「一次處理多少個 token」。
#   專家層放在系統記憶體時，批次越大，llama.cpp 越能把專家權重搬到顯示卡上
#   一次算完一大批 token，讀取速度通常會明顯變快。
#   代價是顯示記憶體的計算緩衝區變大，所以 --n-cpu-moe 可能要往上調。
#
# 做法（對每個批次大小）：
#   1. 從 config.ps1 的 NCpuMoe 開始啟動伺服器
#   2. 若啟動失敗、或顯示記憶體餘裕不足 VramReserveMiB，就把 n-cpu-moe 加 1 再試
#   3. 成功後測：生成速度、顯示記憶體、以及數種長度提示詞的讀取速度
#
# 結果寫到 logs\batch-日期時間.csv。找到滿意的組合後，手動改 config.ps1：
#   NCpuMoe 與 CommonArgs（例如 @('-b','2048','-ub','2048')）
#
# 用法：
#   .\tune-batch.ps1                          # 預設測 1024、2048
#   .\tune-batch.ps1 -Batches 512,1024,2048   # 連預設值 512 一起重測
# =============================================================================
param(
    [int[]]$Batches = @(1024, 2048),        # 要測的批次大小
    [int[]]$PromptSizes = @(2000, 10000, 20000),   # 讀取速度測試用的提示詞長度（約略 token 數）
    [int]$MaxExtraLayers = 6                # n-cpu-moe 最多往上加幾層，避免無止盡地試
)
$ErrorActionPreference = 'Stop'
. "$PSScriptRoot\lib.ps1"

$exe = Get-LlamaServerExe
if (Test-PortInUse) { throw "連接埠 $($Config.Port) 已被占用，請先關掉正在跑的 llama-server。" }
Stop-OllamaModels

# 檔名加上模型 profile 名稱，切換模型後的結果才不會混在一起
$stamp   = "$($Config.ModelName)-" + (Get-Date -Format 'yyyyMMdd-HHmmss')
$csvPath = Join-Path $Config.LogsDir "batch-$stamp.csv"
Write-Host "模型 profile：$($Config.ModelName)（$($Config.ModelFile)）"
$baseUrl = Get-ServerBaseUrl
$python  = 'python'
$benchPy = Join-Path $MoeRoot 'tests\bench_prompt.py'
$results = @()

function Start-TestServer {
    # 用指定的 n-cpu-moe 和批次大小在背景啟動伺服器，回傳程序物件
    param([int]$NCpuMoe, [int]$Batch, [string]$LogFile)
    $argList = (Get-LlamaServerArgs -NCpuMoe $NCpuMoe) + @('-b', "$Batch", '-ub', "$Batch")
    Start-Process -FilePath $exe -ArgumentList (Join-ProcessArgs $argList) -PassThru -WindowStyle Hidden `
                  -RedirectStandardError $LogFile -RedirectStandardOutput "$LogFile.out"
}

function Stop-TestServer {
    # 關閉測試用的伺服器，並等顯示記憶體釋放
    param($Process)
    if ($Process -and -not $Process.HasExited) { Stop-Process -Id $Process.Id -Force }
    Start-Sleep -Seconds 3
}

function Measure-GenSpeed {
    # 讓模型寫一段約 300 個 token 的文章，回傳生成速度（token/秒）
    $body = @{
        messages    = @(@{ role = 'user'; content = '請寫一篇約 500 字的文章，介紹台灣夜市的歷史與特色。' })
        max_tokens  = 300
        temperature = 0
    } | ConvertTo-Json -Depth 5
    $r = Invoke-RestMethod -Uri "$baseUrl/v1/chat/completions" -Method Post `
            -Body ([Text.Encoding]::UTF8.GetBytes($body)) -ContentType 'application/json; charset=utf-8' -TimeoutSec 600
    return [math]::Round($r.timings.predicted_per_second, 1)
}

foreach ($batch in $Batches) {
    $fitted = $false

    # ---- 找出這個批次大小下，顯示記憶體放得下的最小 n-cpu-moe ----
    for ($n = $Config.NCpuMoe; $n -le $Config.NCpuMoe + $MaxExtraLayers; $n++) {
        Write-Step "批次 $batch，n-cpu-moe $n"
        $log  = Join-Path $Config.LogsDir "batch-$stamp-b$batch-n$n.log"
        $proc = Start-TestServer -NCpuMoe $n -Batch $batch -LogFile $log
        if (-not (Wait-ServerReady -Process $proc)) {
            Write-Host '啟動失敗（多半是顯示記憶體不足），n-cpu-moe 加 1 再試' -ForegroundColor Yellow
            Stop-TestServer $proc
            continue
        }
        try {
            # 先做一次生成：計算緩衝區要實際用到才會占滿，量到的顯示記憶體才準
            $gen = Measure-GenSpeed
            $gpu = Get-GpuMemory
            Write-Host "生成 $gen tok/s，顯示記憶體 $($gpu.UsedMiB)/$($gpu.TotalMiB) MiB"
            if ($gpu.UsedMiB -gt ($gpu.TotalMiB - $Config.VramReserveMiB)) {
                Write-Host "顯示記憶體餘裕少於 $($Config.VramReserveMiB) MiB，n-cpu-moe 加 1 再試" -ForegroundColor Yellow
                Stop-TestServer $proc
                continue
            }

            # ---- 放得下：測讀取長提示詞的速度（呼叫 bench_prompt.py） ----
            $before = Get-Date
            $env:PYTHONIOENCODING = 'utf-8'
            & $python -I $benchPy --tag $Config.ModelName --sizes @($PromptSizes | ForEach-Object { "$_" }) | Write-Host
            # 找出 bench_prompt.py 剛剛寫出的 CSV，讀進來合併到結果
            $csv = Get-ChildItem $Config.LogsDir -Filter 'prompt-*.csv' |
                   Where-Object LastWriteTime -ge $before | Sort-Object LastWriteTime | Select-Object -Last 1
            $pp = if ($csv) { Import-Csv $csv.FullName -Encoding UTF8 } else { @() }

            # 顯示記憶體在讀完長提示詞後再量一次，取比較大的值
            $gpu2 = Get-GpuMemory
            $row = [ordered]@{
                Batch = $batch; NCpuMoe = $n; GenTokPerSec = $gen
                VramUsedMiB = [math]::Max($gpu.UsedMiB, $gpu2.UsedMiB); VramTotalMiB = $gpu.TotalMiB
            }
            foreach ($p in $pp) {
                # 每種長度一欄，例如 PP_10000 = 讀取約一萬 token 時的速度
                $row["PP_$($p.target_tokens)"] = $p.prompt_tok_per_s
            }
            $results += [pscustomobject]$row
            $fitted = $true
        } finally {
            Stop-TestServer $proc
        }
        if ($fitted) { break }
    }
    if (-not $fitted) { Write-Host "批次 $batch 在 n-cpu-moe 加到 $($Config.NCpuMoe + $MaxExtraLayers) 仍放不下，略過" -ForegroundColor Red }
}

# ---- 輸出結果 ------------------------------------------------------------------
Write-Step '結果'
if ($results) {
    $results | Export-Csv -Path $csvPath -NoTypeInformation -Encoding UTF8
    $results | Format-Table -AutoSize
    Write-Host "完整結果：$csvPath"
} else {
    Write-Host '沒有成功的組合。' -ForegroundColor Yellow
}
