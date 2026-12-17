"""市場資料 MCP server：股價、歷史走勢、估值、大盤、加密貨幣、匯率（6 個，全部唯讀，不能下單）。

用戶端設定範例見 settings\\client_setup_examples\\。也可以直接執行測試：
  python mcp_servers\\market_data_server.py      （會等用戶端從標準輸入送訊息）
"""

from stdio_server import serve
from logic.market_data.tools import TOOLS

INSTRUCTIONS = ("台股、美股、ETF、大盤、加密貨幣、匯率的唯讀查詢，不能下單。"
                "每個結果都附資料日期和來源；Yahoo 是非官方資料，證交所的資料是前一個交易日。")

if __name__ == "__main__":
    serve("market_data", "1.0.0", INSTRUCTIONS, TOOLS)
