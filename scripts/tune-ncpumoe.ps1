# =============================================================================
# tune-ncpumoe.ps1 — 自動找出最適合這台電腦的 --n-cpu-moe 值
#
# 原理：
#   --n-cpu-moe N 代表「前 N 層的專家權重放在系統記憶體」。
#   N 越小 → 越多權重放在顯示卡 → 通常越快，但顯示記憶體越吃緊。
#   本腳本由大到小測試每個 N：
#     啟動伺服器 → 跑一段固定的生成 → 記錄速度與顯示記憶體 → 關閉伺服器
#   當顯示記憶體超過「總量 - 保留餘裕」或伺服器啟動失敗，就停止往下測。
#
# 結果會寫到 logs\tune-模型名稱-日期時間.csv，最後印出建議值。
# 找到滿意的值後，請手動改 config.ps1 裡該模型 profile 的 NCpuMoe。
#
# 用法：
#   .\tune-ncpumoe.ps1                         # 預設測 40,36,32,28,26,24,22,20
#   .\tune-ncpumoe.ps1 -Values 30,28,26,24     # 自訂要測的值
# =============================================================================
param(
    [int[]]$Values = @(40, 36, 32, 28, 26, 24, 22, 20),   # 要測的 N（請由大到小）
    [int]$MaxTokens = 300                                   # 每次測試要生成的 token 數
)
$ErrorActionPreference = 'Stop'
. "$PSScriptRoot\lib.ps1"

$exe = Get-LlamaServerExe
if (Test-PortInUse) { throw "連接埠 $($Config.Port) 已被占用，請先關掉正在跑的 llama-server。" }
Stop-OllamaModels   # 測試期間不能讓 Ollama 佔用顯示記憶體

# 檔名加上模型 profile 名稱，切換模型後的結果才不會混在一起
$stamp   = "$($Config.ModelName)-" + (Get-Date -Format 'yyyyMMdd-HHmmss')
$csvPath = Join-Path $Config.LogsDir "tune-$stamp.csv"
Write-Host "模型 profile：$($Config.ModelName)（$($Config.ModelFile)）"
$baseUrl = Get-ServerBaseUrl
$results = @()

# 測速用的請求內容：要求寫長一點的文字，才量得到穩定的生成速度
function New-ChatBody {
    param([int]$Tokens, [string]$Prompt)
    @{
        messages    = @(@{ role = 'user'; content = $Prompt })
        max_tokens  = $Tokens
        temperature = 0          # 固定輸出，讓每次測試的工作量接近
    } | ConvertTo-Json -Depth 5
}

function Invoke-Chat {
    # 送出一次聊天請求並回傳結果。用 UTF-8 位元組送出，避免中文在 PowerShell 5.1 變亂碼。
    param([string]$Body)
    Invoke-RestMethod -Uri "$baseUrl/v1/chat/completions" -Method Post `
        -Body ([Text.Encoding]::UTF8.GetBytes($Body)) `
        -ContentType 'application/json; charset=utf-8' -TimeoutSec 600
}

foreach ($n in $Values) {
    Write-Step "測試 --n-cpu-moe $n"
    $logFile = Join-Path $Config.LogsDir "tune-$stamp-n$n.log"
    $row = [ordered]@{ NCpuMoe = $n; Status = ''; GenTokPerSec = ''; PromptTokPerSec = '';
                       VramUsedMiB = ''; VramTotalMiB = ''; FreeRamGB = '' }

    # 在背景啟動伺服器，輸出寫到記錄檔（失敗時可以查原因）
    $argString = Join-ProcessArgs (Get-LlamaServerArgs -NCpuMoe $n)
    $proc = Start-Process -FilePath $exe -ArgumentList $argString -PassThru -WindowStyle Hidden `
                          -RedirectStandardError $logFile -RedirectStandardOutput "$logFile.out"
    try {
        if (-not (Wait-ServerReady -Process $proc)) {
            # 伺服器沒起來，最常見的原因是顯示記憶體不足
            $row.Status = '啟動失敗（多半是顯示記憶體不足，見 log）'
            Write-Host $row.Status -ForegroundColor Red
            $results += [pscustomobject]$row
            break     # N 再小只會更吃顯示記憶體，不用再往下測
        }

        # 暖機：第一次請求包含一些初始化，不列入計算
        Invoke-Chat (New-ChatBody -Tokens 16 -Prompt '你好') | Out-Null

        # 正式測量
        $r = Invoke-Chat (New-ChatBody -Tokens $MaxTokens -Prompt '請寫一篇約 500 字的文章，介紹台灣夜市的歷史與特色。')
        $gpu = Get-GpuMemory

        # llama-server 的回應裡有 timings 欄位：predicted_per_second = 生成速度
        $row.Status          = 'OK'
        $row.GenTokPerSec    = [math]::Round($r.timings.predicted_per_second, 1)
        $row.PromptTokPerSec = [math]::Round($r.timings.prompt_per_second, 1)
        $row.VramUsedMiB     = $gpu.UsedMiB
        $row.VramTotalMiB    = $gpu.TotalMiB
        $row.FreeRamGB       = Get-FreeRamGB
        Write-Host ("生成 {0} tok/s，顯示記憶體 {1}/{2} MiB，可用記憶體 {3} GB" -f `
                    $row.GenTokPerSec, $gpu.UsedMiB, $gpu.TotalMiB, $row.FreeRamGB)

        $results += [pscustomobject]$row

        # 顯示記憶體已經用到保留餘裕以內，再往下測風險太高，停止
        if ($gpu.UsedMiB -gt ($gpu.TotalMiB - $Config.VramReserveMiB)) {
            Write-Host "顯示記憶體餘裕少於 $($Config.VramReserveMiB) MiB，停止往下測。" -ForegroundColor Yellow
            break
        }
    } catch {
        # 生成途中出錯（例如執行時才發生記憶體不足）
        $row.Status = "錯誤：$($_.Exception.Message)"
        Write-Host $row.Status -ForegroundColor Red
        $results += [pscustomobject]$row
        break
    } finally {
        # 不論成功失敗，都要把這一輪的伺服器關掉
        if (-not $proc.HasExited) { Stop-Process -Id $proc.Id -Force }
        Start-Sleep -Seconds 3   # 等顯示記憶體釋放
    }
}

# ---- 輸出結果 ------------------------------------------------------------------
$results | Export-Csv -Path $csvPath -NoTypeInformation -Encoding UTF8
Write-Step '結果'
$results | Format-Table -AutoSize

# 建議值：在「成功且顯示記憶體有保留餘裕」的組合中，選生成速度最快的
$safe = $results | Where-Object {
    $_.Status -eq 'OK' -and $_.VramUsedMiB -le ($_.VramTotalMiB - $Config.VramReserveMiB)
}
if ($safe) {
    $best = $safe | Sort-Object { [double]$_.GenTokPerSec } -Descending | Select-Object -First 1
    Write-Host "建議：--n-cpu-moe $($best.NCpuMoe)（$($best.GenTokPerSec) tok/s）" -ForegroundColor Green
    Write-Host "確認後請把 config.ps1 裡 '$($Config.ModelName)' profile 的 NCpuMoe 改成這個值。"
} else {
    Write-Host '沒有找到有足夠餘裕的組合，請改測更大的值，例如 -Values 44,42,40' -ForegroundColor Yellow
}
Write-Host "完整結果：$csvPath"
