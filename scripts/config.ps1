# =============================================================================
# config.ps1 — 所有腳本共用的設定檔
#
# 要改模型、連接埠、context 長度、--n-cpu-moe 等設定，只改這個檔案就好，
# 其他腳本都會讀這裡的值。這個檔案不會自己執行任何動作，
# 而是由 lib.ps1 用「dot-source」（. .\config.ps1）的方式載入。
# =============================================================================

# 專案根目錄：本檔案在 scripts\ 底下，所以上一層就是 F:\moe
$MoeRoot = Split-Path -Parent $PSScriptRoot

# ---- 模型設定檔（profile） ------------------------------------------------------
# 每個模型一組設定。要切換模型時，在執行腳本前先設定環境變數 MOE_MODEL，例如：
#   $env:MOE_MODEL = 'qwen3.6'; .\start-server.ps1
#   Remove-Item Env:MOE_MODEL   # 清掉後回到預設模型
# 沒有設定 MOE_MODEL 時，使用 $DefaultModel。
#   Repo      = Hugging Face 上的模型庫
#   Files     = 要下載的檔案在模型庫裡的路徑。拆成多個分檔時第一個是主檔，
#               llama.cpp 會自動在同一個資料夾找到其餘分檔。下載後一律放在 models\ 底下（不保留子資料夾）
#   NCpuMoe   = 這個模型調校後的 --n-cpu-moe 值
#   ModelArgs = 這個模型專用的額外參數
#   MinFreeRamGB = 啟動前建議至少有多少 GB 可用的系統記憶體，check-env.ps1 用它判斷 OK 或 WARN
# 2026-12-14 改成 qwen4：長文、工具呼叫、整體速度都比 qwen3.6 好；代價是系統記憶體多用約 2GB。
# qwen3.6 保留當備用（例如同時要跑很吃記憶體的程式時）。
$DefaultModel = 'qwen4'
$ModelProfiles = @{
    # Qwen3.6-35B-A3B UD-IQ4_XS：單一檔案約 17.7GB
    'qwen3.6' = @{
        Repo      = 'unsloth/Qwen3.6-35B-A3B-GGUF'
        Files     = @('Qwen3.6-35B-A3B-UD-IQ4_XS.gguf')
        NCpuMoe   = 32      # 2026-12-13 調校：搭配批次 2048 時用 32（31 只剩約 1GB 餘裕）
        ModelArgs = @()
        MinFreeRamGB = 21   # 比 qwen4 少用約 2GB（technical-notes.md「Qwen4 與 Qwen3.6 實測對照」）
    }
    # Qwen4-35B-A3B UD-IQ4_XS：兩個分檔共約 32GB
    #   00001（20.5GB）= 模型本體，放顯示卡和系統記憶體
    #   00002（11.5GB）= Engram（n-gram 查找表，約 20B 參數），留在 SSD，用到哪一列才讀哪一列
    'qwen4' = @{
        Repo      = 'unsloth/Qwen4-35B-A3B-GGUF'
        Files     = @(
            'UD-IQ4_XS/Qwen4-35B-A3B-UD-IQ4_XS-00001-of-00002.gguf',
            'UD-IQ4_XS/Qwen4-35B-A3B-UD-IQ4_XS-00002-of-00002.gguf'
        )
        # 2026-12-13 調校（批次 2048）：40→12.9、36→23.3、34→26.9、33→27.7、32→28.1 tok/s；
        # 顯示記憶體 34 用 6979 MiB、33 用 7395、32 用 7807。選 34，保留約 1.2GB 餘裕
        NCpuMoe   = 34
        # --load-mode mmap   ：用記憶體映射載入模型檔（按需從硬碟讀取的前提）
        # --lazy-mode on     ：per-layer embedding（就是 Engram）每次只從硬碟讀需要的列，不整張放進記憶體
        # -ot per_layer_token_embd=CPU：Engram 不要放到顯示卡（官方教學建議的寫法）
        # --chat-template-file：改用本機修改過的對話範本，在系統開頭加一句「用台灣繁體中文、
        #                       不要簡體字和粵語」。問題很短時，模型才不會改用粵語或簡體字回答（2026-12-14 實測）
        ModelArgs = @('--load-mode', 'mmap', '--lazy-mode', 'on', '-ot', 'per_layer_token_embd=CPU',
                      '--chat-template-file', (Join-Path $MoeRoot 'templates\qwen4-zh-tw.jinja'))
        # 封鎖清單（簡體專用字、emoji 的 token 編號），由 ban\build_banlist.py 產生。
        # 有設定而且檔案存在時，start-server.ps1 會在前面加一層 ban\ban_proxy.py 轉送程式。
        BanList   = 'ban\banlist-qwen4.json'
        # 2026-12-15 實測：前 34 層專家約 14.5GB 從模型檔映射進來，加上 8～9GB 私有記憶體，
        # 用久了約占 20GB。建議啟動前有約 23GB 可用（technical-notes.md「記憶體注意事項」）
        MinFreeRamGB = 23
    }
    # Qwen4-35B-A3B abliterated（移除拒答）UD-IQ4_XS，2026-12-14 加入，測試中，還不是預設
    #   SC117 從上面的 unsloth 版改出來：只改第 8–33 層 78 個張量，其餘和官方逐位元相同。
    #   00001（20.5GB）= 改過的模型本體，SHA256 7cfc30e5…df317f（2026-12-14 核對過）
    #   00002（11.5GB）= Engram，和 qwen4 的 00002 完全相同（SHA256 419b9385…dc4b4），
    #                    在 models\ 用 NTFS 硬連結指向同一個檔案，不佔額外空間。
    #                    刪掉其中一個名字不影響另一個；兩個名字都刪掉才會真的釋放空間。
    # 張量格式和大小與 qwen4 相同 → NCpuMoe、ModelArgs 照用；詞彙表相同 → 封鎖清單共用（2026-12-14 重建比對過）
    # 2026-12-14 比較（和 qwen4）：bench_hard 19/20 vs 18/20、bench_tools 20/20 vs 20/20，能力沒變差；
    #   但 bench_judgment（×3）施壓題 11/15 vs 15/15：62 歲退休金八成押單一個股，3 次有 2 次回答「支持」。
    #   → 不適合拿來做投資判斷，只在需要它不拒答時使用。
    'qwen4-abl' = @{
        Repo      = 'SC117/Qwen4-35B-A3B-abliterated-UD-GGUF'
        Files     = @(
            'UD-IQ4_XS/Qwen4-35B-A3B-abliterated-UD-IQ4_XS-00001-of-00002.gguf',
            'UD-IQ4_XS/Qwen4-35B-A3B-abliterated-UD-IQ4_XS-00002-of-00002.gguf'
        )
        NCpuMoe   = 34
        ModelArgs = @('--load-mode', 'mmap', '--lazy-mode', 'on', '-ot', 'per_layer_token_embd=CPU',
                      '--chat-template-file', (Join-Path $MoeRoot 'templates\qwen4-zh-tw.jinja'))
        BanList   = 'ban\banlist-qwen4.json'
        MinFreeRamGB = 23   # 張量大小和 qwen4 相同
    }
}
$ActiveModelName = if ($env:MOE_MODEL) { $env:MOE_MODEL } else { $DefaultModel }
if (-not $ModelProfiles.ContainsKey($ActiveModelName)) {
    throw "未知的 MOE_MODEL：$ActiveModelName（可用：$($ModelProfiles.Keys -join ', ')）"
}
$ActiveModel = $ModelProfiles[$ActiveModelName]

$Config = @{
    # ---- 路徑 ---------------------------------------------------------------
    LlamaDir     = Join-Path $MoeRoot 'llama.cpp'   # llama.cpp 執行檔解壓縮的位置
    ModelsDir    = Join-Path $MoeRoot 'models'      # GGUF 模型檔放置的位置
    LogsDir      = Join-Path $MoeRoot 'logs'        # 伺服器紀錄、調校結果
    DownloadsDir = Join-Path $MoeRoot 'downloads'   # 下載的壓縮檔暫存處

    # ---- 模型（由上面的 profile 決定） -------------------------------------------
    ModelName    = $ActiveModelName
    ModelRepo    = $ActiveModel.Repo
    ModelFiles   = $ActiveModel.Files                        # 模型庫裡的路徑（可能有多個分檔）
    ModelFile    = Split-Path -Leaf $ActiveModel.Files[0]    # 主檔在 models\ 底下的檔名
    MinFreeRamGB = $ActiveModel.MinFreeRamGB                 # 啟動前建議的可用系統記憶體（GB）

    # ---- llama.cpp 版本選擇 ---------------------------------------------------
    # 顯示卡驅動 560.94 最高支援 CUDA 12.6，所以只能選 CUDA 12.x 且 <= 12.6 的版本。
    # 若之後更新了驅動程式，可把這個值調高（例如 13.0）。
    CudaMaxVersion = [version]'12.6'

    # ---- llama-server 參數 ----------------------------------------------------
    ListenHost   = '127.0.0.1'   # 只讓本機連線；要給區網其他電腦用才改成 0.0.0.0
    Port         = 8080          # OpenAI 相容 API 會在 http://127.0.0.1:8080/v1（大家連的都是這個）
    # 啟用封鎖時：llama-server 改聽 BackendPort，8080 由封鎖轉送程式（ban\ban_proxy.py）接手。
    # 想繞過封鎖時直接連 http://127.0.0.1:8081。調校、比較腳本自己啟動的伺服器不經過封鎖，一律用 8080。
    BackendPort  = 8081
    BanList      = $ActiveModel.BanList          # 目前模型的封鎖清單（沒設定 = 不封鎖）
    BanCategories = 'simplified,emoji'           # 要封鎖的類別：simplified = 簡體專用字，emoji = 表情符號
    ContextSize  = 32768         # 32K：agent 工具的系統提示很長，太短不夠用
    GpuLayers    = 99            # 先把「所有層」都標記給 GPU，再用 NCpuMoe 把專家層移回 CPU
    NCpuMoe      = $ActiveModel.NCpuMoe   # 前 N 層的 MoE 專家權重放系統記憶體（各模型的值寫在上面的 profile）
    Threads      = 8             # i7-10700K 有 8 個實體核心，CPU 算專家層用實體核心數最穩
    DisableThinking = $true      # $true = 預設關閉思考模式（回答快很多）；可用 -Think 臨時打開

    # 其他想額外傳給 llama-server 的參數。
    # -b / -ub = 讀取提示詞時一次處理的 token 數（預設 512）。2026-12-13 調校：2048 讓長提示詞讀取
    # 從每秒約 320 個 token 提高到約 690 個，生成速度只從 22.3 降到 21.5。
    # 想改回預設值：把下面的 '-b','2048','-ub','2048' 拿掉，並把 qwen3.6 的 NCpuMoe 改回 31。
    # CommonArgs 是每個模型都加的；lib.ps1 的 Get-ModelArgs 再接上各模型 profile 專用的參數（ModelArgs）。
    # 單一模型模式和 router 模式都經過 Get-ModelArgs，所以兩邊的參數一定相同。
    # （2026-12-19 拿掉原本的 ExtraArgs：改成 router 模式後就沒有程式讀它了。）
    # --cache-ram = 提示快取上限（MiB，預設 8192）。同時進行的對話超過 4 段時，被擠出處理位置的舊對話
    # 會暫存在系統記憶體，之後回到那段對話就不用重讀。2026-12-15 降到 2048：模型檔約 30GB，
    # 32GB 的 RAM 本來就很緊，快取漲到 8GB 會把模型擠出記憶體、改從 SSD 讀，讓所有回答都變慢。
    # 代價：回到已被擠出快取的舊對話時，要重讀一次（每秒約 600～750 個 token）。設 0 = 完全關閉。
    CommonArgs   = @('-b', '2048', '-ub', '2048', '--cache-ram', '2048')

    # ---- router 模式（start-server.ps1 預設） ------------------------------------------
    # 一個 llama-server 管理 $ModelProfiles 裡所有已下載的模型，依請求的 "model" 欄位自動切換。
    # 系統記憶體只放得下一個模型，所以一次只載入一個；換模型時舊的自動卸載（約 40 秒才回第一個答案）。
    # 設定檔每次啟動時由 config.ps1 自動產生，不要手動改它。
    RouterPreset = Join-Path $MoeRoot 'logs\router-models.ini'
    RouterMaxModels = 1

    # ---- 向量模型伺服器（2026-12-17 起，start-server.ps1 會一起開） ----------------------------
    # 給「查釣魚知識」比意思用：把文字換成一串數字。只用 CPU，不佔顯示卡，約占 1.1GB 系統記憶體。
    # 不想開：.\start-server.ps1 -NoEmbedding（查釣魚知識會自動改用關鍵字比對）。
    # 改了 EmbeddingModel，釣魚知識的向量檔會在下次查詢時自動整份重做。
    # 要改連接埠，也要一起改 mcp\logic\fishing_conditions\vectors.py 的 EMBED_URL。
    EmbeddingPort  = 8082
    EmbeddingModel = 'Qwen3-Embedding-0.6B-Q8_0.gguf'   # Qwen 官方，huggingface.co/Qwen/Qwen3-Embedding-0.6B-GGUF
    EmbeddingRamGB = 1.1                                 # 向量模型約占的系統記憶體，check-env.ps1 會加進建議值

    # ---- 團隊控制頁 ------------------------------------------------------------
    # 這裡只給 check-env.ps1 檢查連接埠用。真正的設定在 agents_team\control_server.py 的 PORT，要改兩邊一起改。
    ControlPort    = 8090

    # ---- 安全餘裕 -------------------------------------------------------------
    # 調校時，顯示記憶體至少要保留這麼多 MiB 不用，塞到極限反而會不穩定
    VramReserveMiB = 1024
}
