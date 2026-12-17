# 用戶端設定範例

這裡只是範例，**還沒有接到任何程式上**（2026-12-17 決定：工具先做好，給誰用之後再分配）。

`mcp_servers.json` 的格式，Claude Code（專案根目錄的 `.mcp.json`）、Claude 桌面版、Cline 都通用：要接哪個程式，就把內容貼進那個程式的 MCP 設定。

Claude Code 也可以用指令加：

```powershell
claude mcp add market_data -- python F:\moe\mcp\mcp_servers\market_data_server.py
claude mcp add fishing_conditions -- python F:\moe\mcp\mcp_servers\fishing_conditions_server.py
```

`python` 要能在命令列直接執行（這台電腦是 Python 3.13）。server 只用 Python 內建功能，加上已經裝好的 `certifi`。
