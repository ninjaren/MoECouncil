# tests

| 資料夾 | 測什麼 | 需要開模型嗎 |
|---|---|---|
| `test_logic\` | `logic\` 裡的計算和規則判斷對不對 | 不用 |
| `test_web_crawler\` | 爬網站：前 4 個檔複製自 web crawler 專案的測試（用本機假網站，含 JavaScript 網頁），`test_tool.py` 測存檔和摘要 | 不用 |
| `test_qwen_tool_choice\` | 給 Qwen4 一個情境，看它有沒有選對工具、填對參數 | 要 |
| `test_knowledge_search\` | 釣魚知識的考題：問一句話，看找回來的前 3 段裡有沒有該找到的那段 | 向量法要開向量伺服器，關鍵字法不用 |

`test_qwen_tool_choice\` 沿用 `F:\moe\tests\bench_tools.py` 的做法：固定情境、每題跑多次、自動評分，結果存到 `F:\moe\logs\`。

## Nora 的選工具測驗（`test_qwen_tool_choice\test_nora.py`）

2026-12-17 拿掉「每人最多 6 個工具」之後寫的。Nora 有 8 個工具，市場工具和網路搜尋都能回答「0050 多少」，這個測驗看她會不會選錯。

- 用 Nora 真的人設、真的工具（會連網查資料）、和代理人團隊同一套查資料流程，不經過 Luna。
- 10 題：5 題該用市場工具（不能上網）、2 題該上網（除息日、新聞）、2 題要串兩種工具、1 題一般知識（不該用工具）。
- 每題預設跑 2 次，自動評分，結果存到 `F:\moe\logs\mcp\tool_choice\`。

```powershell
python tests\test_qwen_tool_choice\test_nora.py            # 先開模型伺服器
python tests\test_qwen_tool_choice\test_nora.py --check    # 不開模型，只檢查題目
```

12/17 用 Qwen4 跑過三次：第一次 18/20；修了 Yahoo 漏資料、查完還想再查這些問題後 19/20；再針對容易錯的題目考 8 次，7/8（常識題偶爾還是會先查股價）。結果在 `F:\moe\logs\mcp\tool_choice\`。

## 釣魚知識考題（`test_knowledge_search\quiz.py`）

2026-12-17 決定要不要換向量模型之前寫的。26 題用一般人講話的方式問，刻意不照抄標題；最後 6 題是知識庫裡沒有的事，找不到才算對。

```powershell
python tests\test_knowledge_search\quiz.py --method vector   # 先開 scripts\start-server.ps1（會一起開向量伺服器）
python tests\test_knowledge_search\quiz.py --method bigram
```

12/17 的成績：向量 23/26，兩字一組 8/26（第一名就對的題數）。結果存在 `F:\moe\logs\mcp\knowledge_search\`。
