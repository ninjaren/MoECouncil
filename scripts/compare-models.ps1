# =============================================================================
# compare-models.ps1 — 讓多個模型輪流跑同一份測驗，最後列出對照表
#
# 流程（對每個模型）：
#   切換模型 profile → 在背景啟動 llama-server → 等它準備好 → 跑測驗 → 關閉伺服器
# 一次只開一個模型（兩個同時開，記憶體一定不夠）。
#
# 用法：
#   .\compare-models.ps1                                   # 預設：qwen3.6 和 qwen4 跑 bench_hard.py
#   .\compare-models.ps1 -Models qwen4                     # 只跑一個模型
#   .\compare-models.ps1 -BenchArgs '--only','code'        # 傳參數給測驗程式（例如只跑程式題）
#   .\compare-models.ps1 -Bench tests\bench_tools.py       # 改跑工具呼叫測驗
#
# 結果：每個模型一份 logs\<前綴>-模型-日期時間.csv（前綴由測驗程式決定，
#       bench_hard.py 是 hard、bench_tools.py 是 tools），畫面最後會印出對照表。
# =============================================================================
param(
    [string[]]$Models    = @('qwen3.6', 'qwen4'),   # 要比較的模型 profile（見 config.ps1）
    [string]  $Bench     = 'tests\bench_hard.py',   # 測驗程式（相對於 F:\moe）
    [string[]]$BenchArgs = @()                      # 額外傳給測驗程式的參數
)
# 結果檔的前綴：bench_hard.py → hard、bench_tools.py → tools（取檔名 bench_ 後面那段）
$resultPrefix = [IO.Path]::GetFileNameWithoutExtension($Bench) -replace '^bench_', ''
$ErrorActionPreference = 'Stop'
$originalModel = $env:MOE_MODEL     # 記住原本的設定，結束時還原
$summary = @()

try {
    foreach ($m in $Models) {
        # 切換模型後重新載入 lib.ps1，$Config 才會換成這個模型的設定
        $env:MOE_MODEL = $m
        . "$PSScriptRoot\lib.ps1"
        Write-Step "模型 $m（$($Config.ModelFile)，n-cpu-moe $($Config.NCpuMoe)）"

        $exe = Get-LlamaServerExe
        if (Test-PortInUse) { throw "連接埠 $($Config.Port) 已被占用，請先關掉正在跑的 llama-server。" }
        Stop-OllamaModels

        # 在背景啟動伺服器，輸出寫到記錄檔
        $stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
        $log   = Join-Path $Config.LogsDir "compare-$m-$stamp.log"
        $proc  = Start-Process -FilePath $exe -ArgumentList (Join-ProcessArgs (Get-LlamaServerArgs)) `
                     -PassThru -WindowStyle Hidden -RedirectStandardError $log -RedirectStandardOutput "$log.out"
        try {
            if (-not (Wait-ServerReady -Process $proc -TimeoutSec 600)) {
                Write-Host "伺服器啟動失敗，略過 $m（見 $log）" -ForegroundColor Red
                continue
            }
            # 跑測驗；--tag 讓結果檔名帶上模型名稱
            $before = Get-Date
            $env:PYTHONIOENCODING = 'utf-8'
            & python -I (Join-Path $MoeRoot $Bench) --tag $m @BenchArgs | Write-Host

            # 讀回這次測驗寫出的 CSV，整理成對照表的一列
            $csv = Get-ChildItem $Config.LogsDir -Filter "$resultPrefix-$m-*.csv" |
                   Where-Object LastWriteTime -ge $before | Sort-Object LastWriteTime | Select-Object -Last 1
            if ($csv) {
                $rows = Import-Csv $csv.FullName -Encoding UTF8
                $row = [ordered]@{ Model = $m }
                # 類別依 CSV 裡出現的順序（不同測驗的類別不一樣）
                foreach ($cat in ($rows | ForEach-Object category | Select-Object -Unique)) {
                    $sub = @($rows | Where-Object category -eq $cat)
                    if ($sub.Count) {
                        # 外面包 @()：PowerShell 5.1 只篩出一筆時不是陣列，.Count 會是空的
                        $ok = @($sub | Where-Object ok -eq '1').Count
                        $row[$cat] = "$ok/$($sub.Count)"
                    }
                }
                $row['Total']   = "$(@($rows | Where-Object ok -eq '1').Count)/$(@($rows).Count)"
                $row['Seconds'] = [math]::Round(($rows | Measure-Object -Property seconds -Sum).Sum)
                $summary += [pscustomobject]$row
            }
        } finally {
            # 不論成功失敗都關掉這一輪的伺服器，並等顯示記憶體釋放
            if (-not $proc.HasExited) { Stop-Process -Id $proc.Id -Force }
            Start-Sleep -Seconds 3
        }
    }
} finally {
    # 還原 MOE_MODEL，避免影響這個視窗之後執行的其他腳本
    if ($originalModel) { $env:MOE_MODEL = $originalModel } else { Remove-Item Env:MOE_MODEL -ErrorAction SilentlyContinue }
}

Write-Step '對照表（hard：reason 推理、code 程式、long 長文件、format 格式；tools：basic 單一工具、multi 多步驟、restraint 克制、error 錯誤處理）'
$summary | Format-Table -AutoSize
