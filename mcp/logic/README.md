# logic：純邏輯

這裡的程式不知道 MCP 的存在。`mcp_servers\` 會呼叫這裡，排程器或其他腳本也可以直接用。

| 資料夾 | 放什麼 |
|---|---|
| `shared\` | 大家共用：讀設定和金鑰、HTTP 重試、快取、工具呼叫紀錄、統一的錯誤格式 |
| `market_data\` | 抓市場資料（報價、K 線、估值）。一個資料來源一個檔：`yahoo.py`、`twse.py`、`coingecko.py`、`exchange_rate.py`；給模型用的工具都在 `tools.py` |
| `time_and_math\` | 現在時間、計算機（AST 白名單，不執行任何程式碼） |
| `web\` | 網路搜尋（ddgs）、讀網頁（HTML 轉純文字）、讀 RSS／Atom。`fetch.py` 擋掉本機和內網位址 |
| `workspace\` | `F:\agent_workspace\` 的寫入、列出、讀取。路徑檢查在 `_safe_path()` |
| `github_trending\` | 讀 github.com/trending 頁面（正規表示式解析，不用 BeautifulSoup） |
| `clipboard\` | 讀寫剪貼簿的文字（pyperclip，這台電腦已安裝） |
| `qr_code\` | 文字做成 QR code PNG（qrcode＋Pillow，這台電腦已安裝），存檔路徑沿用 `workspace\` 的檢查 |
| `ip_lookup\` | ip-api.com 查 IP 或網域的位置、業者 |
| `web_crawler\` | 爬同網站的多頁。複製自 `F:\python_project\web crawler`：`crawler.py` 流程與規則、`fetch_requests.py`／`fetch_playwright.py` 抓取（後者是文字太少時的備援）、`extract_bs4.py` 轉文字、`robots.py`、`url_utils.py` 擋內網。原本的插件註冊表拿掉了，直接建立。給模型的工具在 `tools.py` |
| `trade_check\` | 下單前檢查：照 `settings\trade_check\` 的規則檢查、算部位風險和近期波動 |
| `fishing_conditions\` | 釣魚活動（海釣、池釣）。目前有：海況評分（Open-Meteo，評分規則照搬 real_live 的 `scoring.py`）、日出日落、查釣魚知識（照標題切成約 500 段；太長的段先照空行、再照句子切，不切在句子中間。查詢先用向量模型比意思（`vectors.py`，向量伺服器由 `scripts\start-server.ps1` 一起開），沒開就改用雙字詞比對，罕見的詞權重高）。地名先查 `data\spots.csv` 的釣點，找不到再問 Open-Meteo 地名查詢。潮汐、天氣預報、警報之後接中央氣象署（授權碼 12/18 已放在 `F:\moe\不上git\mcp\.env`） |

`trade_check\` 需要資料時直接 import `market_data\`，不是透過 MCP 呼叫另一個 MCP。

## 技術備註

- **搜尋先用 Yahoo**：這台電腦上 ddgs 的 bing、brave 回傳的是 `/go/v1/…` 開頭的轉址，不是真的網址，所以 `web\tools.py` 先用 yahoo，失敗才讓 ddgs 自己挑；不是 http 開頭的連結一律丟掉。
- **估值工具沒給代理人**：`get_valuation` 還在，但本益比、殖利率已經併進股價報價，代理人用 `AGENT_TOOLS` 那 5 個就夠。
- **今天日期自動附上**：`agents_team\team.py` 每題都會先告訴代理人今天幾號，所以「現在時間」工具也沒給代理人。
