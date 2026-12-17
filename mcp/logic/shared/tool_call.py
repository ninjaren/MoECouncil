"""執行一次工具呼叫，並把呼叫留紀錄（F:\\moe\\logs\\mcp\\tool_calls\\日期.jsonl）。

工具的格式：{"name", "description", "parameters"（JSON schema）, "run"（函式，回傳文字）}
"""

import json
import time
from datetime import datetime
from pathlib import Path

LOG_DIR = Path(__file__).resolve().parents[3] / "logs" / "mcp" / "tool_calls"
MAX_RESULT = 2500        # 回給模型的結果最多幾個字，太長會拖慢回答


def schemas(tools: list[dict]) -> list[dict]:
    """轉成 OpenAI function calling 的格式。"""
    return [{"type": "function", "function": {k: t[k] for k in ("name", "description", "parameters")}}
            for t in tools]


def call_tool(tools: list[dict], name: str, arguments, caller: str = "") -> dict:
    """執行工具，回傳 {"name", "args", "result", "ok", "seconds"}。不會丟例外：錯誤也寫成文字回給模型。"""
    start = time.time()
    tool = next((t for t in tools if t["name"] == name), None)
    try:
        args = json.loads(arguments) if isinstance(arguments, str) else dict(arguments or {})
    except ValueError:
        args = {}
    if tool is None:
        result, ok = f"沒有這個工具：{name}", False
    else:
        try:
            result, ok = str(tool["run"](**args)), True
        except TypeError as e:
            result, ok = f"參數不對：{e}", False
        except Exception as e:                       # 工具失敗要照實告訴模型，不能讓整場討論掛掉
            result, ok = f"查詢失敗：{e}", False
    if len(result) > MAX_RESULT:
        result = result[:MAX_RESULT] + "\n…（太長，已截斷）"
    record = {"name": name, "args": args, "result": result, "ok": ok, "seconds": round(time.time() - start, 2)}
    _log(caller, record)
    return record


def _log(caller: str, record: dict):
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    line = {"time": datetime.now().isoformat(timespec="seconds"), "caller": caller, **record}
    with open(LOG_DIR / f"{datetime.now():%Y%m%d}.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps(line, ensure_ascii=False) + "\n")
