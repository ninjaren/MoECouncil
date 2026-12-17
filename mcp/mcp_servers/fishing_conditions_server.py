"""釣魚 MCP server：海況評分、日出日落、查釣魚知識（3 個，都不用金鑰）。

潮汐、天氣預報、氣象警報要中央氣象署的金鑰，之後再加。
用戶端設定範例見 settings\\client_setup_examples\\。
"""

from stdio_server import serve
from logic.fishing_conditions.tools import TOOLS

INSTRUCTIONS = ("台灣釣點的海況評分（浪、風、氣壓、海溫）、日出日落，以及釣法、餌料、魚種等釣魚知識。"
                "海況是模型預報，評分是經驗規則，不代表安全；出發前要看中央氣象署的警報。")

if __name__ == "__main__":
    serve("fishing_conditions", "1.0.0", INSTRUCTIONS, TOOLS)
