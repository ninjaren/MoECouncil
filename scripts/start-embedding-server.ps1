# =============================================================================
# start-embedding-server.ps1 — 只開向量模型伺服器（只用 CPU，不佔顯示卡）
#
# 平常不用執行這個：start-server.ps1 會順便把它開起來，關掉時一起關。
# 只有在 start-server.ps1 用了 -NoEmbedding，之後又想開，或單獨測試時才用它。
#
# 給「查釣魚知識」用：把文字換成一串數字（向量），意思越像的兩段話數字越接近。
# 沒開也沒關係：查釣魚知識會自動改用「兩字一組」的關鍵字比對，只是比較不懂意思。
#
# 用法：
#   .\start-embedding-server.ps1        # 開在 http://127.0.0.1:8082，按 Ctrl+C 停止
#
# 模型和連接埠的設定在 config.ps1 的 EmbeddingModel、EmbeddingPort。
#   目前：models\Qwen3-Embedding-0.6B-Q8_0.gguf（639 MB，Qwen 官方，2026-12-17 下載）
#   來源 https://huggingface.co/Qwen/Qwen3-Embedding-0.6B-GGUF
# =============================================================================
$ErrorActionPreference = 'Stop'
. "$PSScriptRoot\lib.ps1"

if (Test-PortInUse -Port $Config.EmbeddingPort) {
    throw "連接埠 $($Config.EmbeddingPort) 已經有程式在用了（可能向量伺服器已經開著）。"
}
$exe = Get-LlamaServerExe
$serverArgs = Get-EmbeddingServerArgs
Write-Step "啟動向量伺服器：http://127.0.0.1:$($Config.EmbeddingPort)（只用 CPU）"
$ErrorActionPreference = 'Continue'     # llama-server 把執行紀錄寫到 stderr，不要當成錯誤
& $exe @serverArgs
