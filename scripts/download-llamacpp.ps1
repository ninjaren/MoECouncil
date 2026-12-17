# =============================================================================
# download-llamacpp.ps1 — 下載官方編譯好的 llama.cpp（Windows + CUDA 版）
#
# 做的事：
#   1. 從 GitHub 官方 releases（ggml-org/llama.cpp）讀取最近的版本清單
#   2. 挑出「Windows、CUDA 12.x、且不超過 config.ps1 的 CudaMaxVersion」的檔案
#      （你的驅動 560.94 最高支援 CUDA 12.6，太新的 CUDA 版本會跑不起來）
#   3. 同時下載 CUDA 執行階段（cudart）壓縮檔，所以不需要另外安裝 CUDA Toolkit
#   4. 解壓縮到 F:\moe\llama.cpp\，並把版本號寫進 VERSION.txt
#
# 注意：llama.cpp 的每日編譯版（例如 b13171）在 GitHub 上被標成「預先發行版」，
#       而 GitHub 的「latest」指向的版本裡沒有執行檔，所以不能直接用 latest。
#       本腳本改成從最近 30 個版本中，由新到舊找第一個有相容檔案的版本。
#
# 用法：
#   .\download-llamacpp.ps1                # 自動選最新、且有相容檔案的版本
#   .\download-llamacpp.ps1 -Tag b13171    # 指定某個版本
# =============================================================================
param(
    [string]$Tag   # 不指定就自動選最新的相容版本
)
$ErrorActionPreference = 'Stop'   # 任何錯誤都立刻停止，避免裝到一半
. "$PSScriptRoot\lib.ps1"

$headers = @{ 'User-Agent' = 'moe-setup-script' }   # GitHub API 要求要有 User-Agent

function Select-CudaAsset {
    # 從某個版本的檔案清單中，用正規表示式找出符合樣式的檔案，
    # 解析檔名裡的 CUDA 版本，只留下 12.x 且 <= CudaMaxVersion 的，取版本最高的那個。
    param($Release, [string]$Pattern)
    $Release.assets |
        Where-Object { $_.name -match $Pattern } |
        ForEach-Object {
            $v = [version]$Matches[1]
            [pscustomobject]@{ Asset = $_; Cuda = $v }
        } |
        Where-Object { $_.Cuda.Major -eq 12 -and $_.Cuda -le $Config.CudaMaxVersion } |
        Sort-Object Cuda -Descending |
        Select-Object -First 1
}

# 檔名樣式：主程式，例如 llama-b13171-bin-win-cuda-12.4-x64.zip
$mainPattern   = '^llama-.*-bin-win-cuda-(\d+\.\d+)-x64\.zip$'
# 檔名樣式：CUDA 執行階段，例如 cudart-llama-bin-win-cuda-12.4-x64.zip
$cudartPattern = '^cudart-llama-bin-win-cuda-(\d+\.\d+)-x64\.zip$'

# ---- 1. 讀取版本清單 ------------------------------------------------------------
Write-Step '讀取 llama.cpp 版本資訊'
$candidates = if ($Tag) {
    # 指定版本：只看這一個
    @(Invoke-RestMethod -Uri "https://api.github.com/repos/ggml-org/llama.cpp/releases/tags/$Tag" -Headers $headers)
} else {
    # 未指定：取最近 30 個版本（GitHub 依發佈時間由新到舊排序）
    Invoke-RestMethod -Uri 'https://api.github.com/repos/ggml-org/llama.cpp/releases?per_page=30' -Headers $headers
}

# ---- 2. 找第一個有相容 CUDA 檔案的版本 ---------------------------------------------
$release = $null; $main = $null; $cudart = $null
foreach ($r in $candidates) {
    $m = Select-CudaAsset $r $mainPattern
    $c = Select-CudaAsset $r $cudartPattern
    if ($m -and $c) { $release = $r; $main = $m; $cudart = $c; break }
}

if (-not $release) {
    # 找不到就列出看過的版本有哪些 Windows CUDA 檔案，方便判斷要不要更新驅動
    Write-Host '看過的版本中，可用的 Windows CUDA 檔案：' -ForegroundColor Yellow
    $candidates | Select-Object -First 3 | ForEach-Object {
        "  [$($_.tag_name)]"
        $_.assets | Where-Object name -match 'win-cuda' | ForEach-Object { "    $($_.name)" }
    }
    throw "找不到 CUDA 12.x 且 <= $($Config.CudaMaxVersion) 的版本。可更新顯示卡驅動，或用 -Tag 指定較舊的版本。"
}
Write-Host "版本：$($release.tag_name)（發佈於 $($release.published_at)）"
Write-Host "選用 CUDA $($main.Cuda)：$($main.Asset.name)"
# ---- 3. 下載 -----------------------------------------------------------------
Write-Step '下載壓縮檔'
$zips = @()
foreach ($item in @($main, $cudart)) {
    $dest = Join-Path $Config.DownloadsDir $item.Asset.name
    if ((Test-Path $dest) -and ((Get-Item $dest).Length -eq $item.Asset.size)) {
        # 之前已經下載過完整的檔案，就不重抓
        Write-Host "已存在，略過：$($item.Asset.name)"
    } else {
        $mb = [math]::Round($item.Asset.size / 1MB)
        Write-Host "下載 $($item.Asset.name)（約 $mb MB）"
        # 用 Windows 內建的 curl.exe：-L 跟隨轉址、--fail 遇到 HTTP 錯誤就失敗
        $code = Invoke-Curl @('-L', '--fail', '--retry', '3', '-o', $dest, $item.Asset.browser_download_url)
        if ($code -ne 0) { throw "下載失敗（curl 結束碼 $code）：$($item.Asset.name)" }
    }
    $zips += $dest
}

# ---- 4. 解壓縮 ----------------------------------------------------------------
Write-Step "解壓縮到 $($Config.LlamaDir)"
# 先清掉舊版的執行檔（保留 README.md），避免新舊 DLL 混在一起
Get-ChildItem $Config.LlamaDir -Exclude 'README.md' | Remove-Item -Recurse -Force
foreach ($zip in $zips) {
    Expand-Archive -Path $zip -DestinationPath $Config.LlamaDir -Force
}

# 記錄目前安裝的版本，之後排查問題時用得到
"$($release.tag_name)  CUDA $($main.Cuda)  $(Get-Date -Format 'yyyy-MM-dd HH:mm')" |
    Set-Content -Path (Join-Path $Config.LlamaDir 'VERSION.txt') -Encoding UTF8

# ---- 5. 確認可以執行 -----------------------------------------------------------
Write-Step '確認 llama-server 可以執行'
$exe = Get-LlamaServerExe
& $exe --version
Write-Host ''
Write-Host "完成。執行檔：$exe" -ForegroundColor Green
