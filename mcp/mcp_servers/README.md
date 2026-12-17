# mcp_servers：MCP 外殼

一個檔就是一個 server。這裡只宣告工具（名稱、說明、參數），實際工作交給 `logic\`。

| 檔案 | 做什麼 | 對應的邏輯 | 狀態 |
|---|---|---|---|
| `stdio_server.py` | 共用的 MCP 外殼：握手、列工具、執行工具。只用 Python 內建功能，不用裝 MCP 套件 | `logic\shared\tool_call.py` | ✅ |
| `market_data_server.py` | 股價、歷史走勢、估值、大盤、加密貨幣、匯率（6 個，唯讀） | `logic\market_data\` | ✅ 2026-12-17 |
| `fishing_conditions_server.py` | 海況評分、日出日落、查釣魚知識（3 個）。潮汐、天氣、警報要等中央氣象署金鑰 | `logic\fishing_conditions\` | ✅ 2026-12-17 |
| `trade_check_server.py` | 下單前檢查、目前持倉的風險 | `logic\trade_check\` | 還沒做 |

兩個 server 都還沒接到任何程式上，給誰用之後再決定。設定範例在 `settings\client_setup_examples\`。
每次工具呼叫一樣會記在 `F:\moe\logs\mcp\tool_calls\`，呼叫者寫成 `mcp:market_data`、`mcp:fishing_conditions`。

測試（不用開模型）：`python tests\test_mcp_servers.py`；加 `--live` 會真的查一次 0050 和富基漁港。

拆成兩個投資 server 的原因：

- Qwen4 一次看到的工具比較少，比較不容易選錯。
- 美股和加密貨幣以後可以改用官方的公開 MCP，只要換掉 `market_data_server`，下單前檢查不受影響。
