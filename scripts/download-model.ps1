# =============================================================================
# download-model.ps1 — 從 Hugging Face 下載 GGUF 模型檔
#
# 下載「目前模型 profile」的所有檔案（設定在 config.ps1 的 $ModelProfiles）：
#   預設 qwen4：Qwen4-35B-A3B-UD-IQ4_XS 兩個分檔（共約 32GB）
#   qwen4-abl ：無審查版，兩個分檔（共約 32GB；第 2 個分檔和 qwen4 相同，見 config.ps1）
#   qwen3.6   ：Qwen3.6-35B-A3B-UD-IQ4_XS.gguf（約 17.7GB，備用）
#
# 特色：
#   - 下載前先檢查硬碟空間（所有分檔合計）
#   - 支援「斷點續傳」：中途斷線或按 Ctrl+C，重新執行就會從斷掉的地方接著下載
#   - 已經下載完整的分檔會自動略過
#   - 下載完比對檔案大小；加 -VerifyHash 會再比對 SHA256（每 10GB 約需 1 分鐘）
#
# 用法：
#   .\download-model.ps1                            # 下載預設模型（qwen4）
#   $env:MOE_MODEL = 'qwen3.6'; .\download-model.ps1 # 下載備用的 Qwen3.6
#   .\download-model.ps1 -VerifyHash                # 下載完再比對 SHA256
# =============================================================================
param(
    [switch]$VerifyHash   # 下載完是否計算 SHA256 驗證檔案完整性
)
$ErrorActionPreference = 'Stop'
. "$PSScriptRoot\lib.ps1"

$repo = $Config.ModelRepo
Write-Host "模型 profile：$($Config.ModelName)（$repo）"

# ---- 1. 向 Hugging Face 查詢每個檔案的大小與 SHA256 ---------------------------------
Write-Step "查詢 $repo 的檔案清單"
$tree = Invoke-RestMethod -Uri "https://huggingface.co/api/models/$repo/tree/main?recursive=true"
$items = foreach ($file in $Config.ModelFiles) {
    $info = $tree | Where-Object { $_.path -eq $file }
    if (-not $info) { throw "在 $repo 找不到 $file ，請確認 config.ps1 的檔名" }
    [pscustomobject]@{
        RepoPath = $file                                                   # 模型庫裡的路徑
        Dest     = Join-Path $Config.ModelsDir (Split-Path -Leaf $file)    # 本機存放位置（不保留子資料夾）
        Size     = [int64]$info.size
        Sha      = $info.lfs.oid                                           # 大檔（LFS）會附 SHA256
    }
}
foreach ($it in $items) { Write-Host ("  {0}  {1:N1} GB" -f (Split-Path -Leaf $it.Dest), ($it.Size / 1e9)) }

# ---- 2. 檢查硬碟空間（所有還沒下載完的部分合計，再預留 1GB） ----------------------------
[int64]$need = 1GB
foreach ($it in $items) {
    [int64]$have = if (Test-Path $it.Dest) { (Get-Item $it.Dest).Length } else { 0 }
    # 一律用 Int64：單檔超過 2GB，用預設的 Int32 會溢位（[math]::Max 會挑錯版本）
    $need += [math]::Max([int64]0, $it.Size - $have)
}
$drive = (Get-Item $Config.ModelsDir).PSDrive
if ($drive.Free -lt $need) {
    throw ("硬碟空間不足：需要 {0:N1} GB，只剩 {1:N1} GB" -f ($need / 1e9), ($drive.Free / 1e9))
}

# ---- 3. 逐一下載、驗證 -------------------------------------------------------------
foreach ($it in $items) {
    $name = Split-Path -Leaf $it.Dest
    if ((Test-Path $it.Dest) -and ((Get-Item $it.Dest).Length -eq $it.Size)) {
        Write-Host "$name 已完整存在，略過下載。" -ForegroundColor Green
    } else {
        Write-Step "下載 $name（可隨時 Ctrl+C 中斷，重新執行會續傳）"
        $url = "https://huggingface.co/$repo/resolve/main/$($it.RepoPath)"
        # curl.exe 參數：-L 跟隨轉址、-C - 自動從已下載的位置續傳、--fail 遇到 HTTP 錯誤就失敗、
        #               --retry 5 網路不穩時自動重試
        $code = Invoke-Curl @('-L', '-C', '-', '--fail', '--retry', '5', '-o', $it.Dest, $url)
        if ($code -ne 0) { throw "下載失敗（curl 結束碼 $code），重新執行可續傳" }
    }

    # 驗證大小
    $actual = (Get-Item $it.Dest).Length
    if ($actual -ne $it.Size) {
        throw "$name 大小不符：預期 $($it.Size)，實際 $actual。重新執行可續傳"
    }
    Write-Host "$name 大小正確。"

    # 選擇性驗證 SHA256
    if ($VerifyHash -and $it.Sha) {
        Write-Host "計算 $name 的 SHA256 中..."
        $sha = (Get-FileHash -Path $it.Dest -Algorithm SHA256).Hash.ToLower()
        if ($sha -ne $it.Sha.ToLower()) {
            throw "$name 的 SHA256 不符，檔案可能損毀。請刪除 $($it.Dest) 後重新下載"
        }
        Write-Host "$name 的 SHA256 正確。"
    }
}
Write-Host "完成：$($Config.ModelsDir)\$($Config.ModelFile)" -ForegroundColor Green
