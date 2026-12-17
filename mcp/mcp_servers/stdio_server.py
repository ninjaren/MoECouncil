"""最小的 MCP server 外殼（stdio），只用 Python 標準函式庫。

MCP 的用戶端（Claude Code、Cline 等）會把這支程式開起來，透過標準輸入／輸出一行一個 JSON-RPC 訊息溝通。
這裡只做 server 需要的幾件事：
  initialize            交換版本與能力
  tools/list            列出工具
  tools/call            執行工具（交給 logic\\ 的工具，並留紀錄）
  ping                  確認還活著
其他通知（例如 notifications/initialized）收到就好，不用回。

注意：標準輸出只能放協定訊息，除錯訊息一律寫到標準錯誤（stderr），不然用戶端會讀壞。
"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))     # 讓 import logic 找得到
from logic.shared.tool_call import call_tool                     # noqa: E402

SUPPORTED_VERSIONS = ["2025-06-18", "2025-03-26", "2024-11-05"]


def _tool_info(tool: dict) -> dict:
    return {
        "name": tool["name"],
        "description": tool["description"],
        "inputSchema": tool["parameters"],
        "annotations": {"readOnlyHint": True, "openWorldHint": True},   # 全部唯讀，會連網查資料
    }


def handle(message: dict, name: str, version: str, instructions: str, tools: list) -> dict | None:
    """處理一則訊息，回傳要送回去的訊息；通知（沒有 id）回傳 None。"""
    method, msg_id, params = message.get("method"), message.get("id"), message.get("params") or {}
    if msg_id is None:
        return None
    if method == "initialize":
        asked = params.get("protocolVersion")
        result = {"protocolVersion": asked if asked in SUPPORTED_VERSIONS else SUPPORTED_VERSIONS[0],
                  "capabilities": {"tools": {"listChanged": False}},
                  "serverInfo": {"name": name, "version": version},
                  "instructions": instructions}
    elif method == "ping":
        result = {}
    elif method == "tools/list":
        result = {"tools": [_tool_info(t) for t in tools]}
    elif method == "tools/call":
        tool_name = params.get("name", "")
        if not any(t["name"] == tool_name for t in tools):
            return _error(msg_id, -32602, f"沒有這個工具：{tool_name}")
        record = call_tool(tools, tool_name, params.get("arguments") or {}, caller=f"mcp:{name}")
        result = {"content": [{"type": "text", "text": record["result"]}], "isError": not record["ok"]}
    else:
        return _error(msg_id, -32601, f"不支援的方法：{method}")
    return {"jsonrpc": "2.0", "id": msg_id, "result": result}


def _error(msg_id, code: int, text: str) -> dict:
    return {"jsonrpc": "2.0", "id": msg_id, "error": {"code": code, "message": text}}


def serve(name: str, version: str, instructions: str, tools: list) -> None:
    """一直讀標準輸入，直到用戶端關閉。"""
    out = sys.stdout.buffer
    for raw in sys.stdin.buffer:
        line = raw.decode("utf-8", errors="replace").strip()
        if not line:
            continue
        try:
            message = json.loads(line)
        except ValueError:
            reply = _error(None, -32700, "讀不懂的訊息（不是 JSON）")
        else:
            if not isinstance(message, dict):       # 不處理批次訊息（新版協定已經拿掉了）
                reply = _error(None, -32600, "訊息格式不對")
            else:
                try:
                    reply = handle(message, name, version, instructions, tools)
                except Exception as e:              # 不能讓一則壞訊息把整個 server 弄掛
                    print(f"[{name}] 處理訊息失敗：{e}", file=sys.stderr)
                    reply = _error(message.get("id"), -32603, f"server 內部錯誤：{e}")
        if reply is not None:
            out.write((json.dumps(reply, ensure_ascii=False) + "\n").encode("utf-8"))
            out.flush()
