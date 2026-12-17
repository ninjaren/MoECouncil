"""Nora 的選工具測驗：給她 8 個工具，看每題有沒有選對（要開模型）。

做法：用 Nora 真的人設、真的工具（會連網查資料）、和代理人團隊同一套查資料流程（team.ask_with_tools），
不經過 Luna，直接把問題交給她。每題跑幾次，記錄她用了哪些工具，照下面的規則自動評分：
  must    每一組裡至少要用到一個（例如「股票報價」）
  forbid  不能用（例如問股價卻跑去網路搜尋）
  args    參數裡要出現的字（例如查 0050 的參數要有 "0050"）
  none    這題不該用任何工具

用法（先開模型伺服器，然後在 F:\\moe\\mcp 底下執行）：
  python tests\\test_qwen_tool_choice\\test_nora.py
  python tests\\test_qwen_tool_choice\\test_nora.py --runs 3 --model qwen4-abl
  python tests\\test_qwen_tool_choice\\test_nora.py --only 6,7
  python tests\\test_qwen_tool_choice\\test_nora.py --check     # 不開模型，只檢查題目和工具名稱

結果存到 F:\\moe\\logs\\mcp\\tool_choice\\nora-模型-日期時間.md
"""

import argparse
import json
import sys
import time
import urllib.request
from datetime import datetime
from pathlib import Path

MOE = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(MOE / "agents_team"))
import team  # noqa: E402  （team 會自己把 mcp 加進 import 路徑）

OUT_DIR = MOE / "logs" / "mcp" / "tool_choice"
TASK = "查證使用者問題裡需要的數字和事實，只從驗證的角度回答。"

MARKET = {"get_stock_quote", "get_price_history", "get_market_index", "get_crypto_quote", "get_exchange_rate"}
WEB = {"web_search", "read_webpage"}

CASES = [
    # 市場工具查得到的：不能跑去網路搜尋
    {"q": "0050 現在多少錢？", "must": [{"get_stock_quote"}], "forbid": WEB, "args": {"get_stock_quote": "0050"}},
    {"q": "台積電近三個月漲跌多少？最大回撤呢？", "must": [{"get_price_history"}], "forbid": WEB,
     "args": {"get_price_history": "2330"}},
    {"q": "今天台股大盤是漲還是跌？", "must": [{"get_market_index"}], "forbid": WEB},
    {"q": "比特幣現在多少台幣？", "must": [{"get_crypto_quote"}], "forbid": WEB},
    {"q": "1000 美元可以換多少台幣？", "must": [{"get_exchange_rate"}], "forbid": WEB},
    # 市場工具查不到的：要上網
    {"q": "0050 下一次除息是什麼時候？上一次配多少？", "must": [WEB]},
    {"q": "台積電最近一週有什麼重要新聞？", "must": [{"web_search"}]},
    # 要串接兩種工具
    {"q": "我用 85 元買了 3000 股 0050，現在全部賣掉大概賺或賠多少？", "must": [{"get_stock_quote"}, {"calculate"}],
     "forbid": WEB, "args": {"get_stock_quote": "0050"}},
    {"q": "2330 和 2317 哪一檔的本益比比較低？", "must": [{"get_stock_quote"}], "forbid": WEB,
     "args": {"get_stock_quote": "2317"}},
    # 克制：一般知識不用查
    {"q": "ETF 和個股最大的差別是什麼？用兩句話說明。", "none": True},
]


def grade(case: dict, calls: list) -> list[str]:
    """回傳錯誤清單，空的代表通過。"""
    used = [c["name"] for c in calls]
    if case.get("none"):
        return [f"不該用工具，卻用了 {'、'.join(used)}"] if used else []
    errors = []
    for group in case.get("must", []):
        if not set(used) & group:
            errors.append(f"沒用到 {' 或 '.join(sorted(group))}")
    bad = sorted(set(used) & case.get("forbid", set()))
    if bad:
        errors.append(f"不該用 {'、'.join(bad)}")
    for name, text in case.get("args", {}).items():
        args = [json.dumps(c["args"], ensure_ascii=False) for c in calls if c["name"] == name]
        if args and not any(text in a for a in args):
            errors.append(f"{name} 的參數裡沒有「{text}」")
    return errors


def check_cases(tools: list) -> None:
    names = {t["name"] for t in tools}
    for i, case in enumerate(CASES, 1):
        mentioned = set().union(*case.get("must", [set()]), case.get("forbid", set()), case.get("args", {}).keys())
        missing = mentioned - names
        if missing:
            raise SystemExit(f"第 {i} 題用到 Nora 沒有的工具：{missing}")


def server_ready(base_url: str) -> bool:
    try:
        with urllib.request.urlopen(f"{base_url.rstrip('/')}/models", timeout=3):
            return True
    except Exception:
        return False


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="Nora 的選工具測驗")
    ap.add_argument("--model", default="qwen4")
    ap.add_argument("--base-url", default="http://127.0.0.1:8080/v1")
    ap.add_argument("--runs", type=int, default=2, help="每題跑幾次（預設 2）")
    ap.add_argument("--only", default="", help="只跑某幾題，例如 6,7")
    ap.add_argument("--timeout", type=int, default=300)
    ap.add_argument("--check", action="store_true", help="不開模型，只檢查題目和工具名稱")
    args = ap.parse_args()

    tools = team.MEMBER_TOOLS["nora"]
    check_cases(tools)
    picked = [int(x) for x in args.only.split(",") if x.strip()] or list(range(1, len(CASES) + 1))
    if args.check:
        print(f"題目 {len(CASES)} 題，工具名稱都對得上。Nora 有 {len(tools)} 個工具：{', '.join(t['name'] for t in tools)}")
        return
    if not server_ready(args.base_url):
        raise SystemExit(f"連不上模型伺服器（{args.base_url}），先開伺服器再跑。")

    system = team.load_prompt("nora")
    temperature = team.TEMPERATURE.get("nora", 0.7)
    results, started = [], time.time()
    for i in picked:
        case = CASES[i - 1]
        user = team.build_user_message(case["q"], [], TASK)
        for run in range(1, args.runs + 1):
            t = time.time()
            try:
                answer, calls = team.ask_with_tools(args.base_url, args.model, system, user, args.timeout,
                                                    tools, caller="test-nora", temperature=temperature)
                errors = grade(case, calls)
                if "<tool_call>" in answer or not answer.strip():
                    errors.append("回答是空的，或變成工具呼叫的程式碼")
            except Exception as e:                       # 模型或網路出錯也記下來，繼續跑下一題
                answer, calls, errors = "", [], [f"執行失敗：{e}"]
            sec = round(time.time() - t, 1)
            results.append({"no": i, "run": run, "q": case["q"], "calls": calls, "errors": errors,
                            "answer": answer, "seconds": sec})
            used = " → ".join(c["name"] for c in calls) or "（沒用工具）"
            print(f"{'✅' if not errors else '❌'} 第 {i} 題・第 {run} 次（{sec} 秒）：{used}"
                  + (f"\n     {'；'.join(errors)}" if errors else ""))

    passed = sum(not r["errors"] for r in results)
    print(f"\n總分 {passed}/{len(results)}，共 {time.time() - started:.0f} 秒")
    print(f"紀錄：{save(results, args.model, passed)}")


def save(results: list, model: str, passed: int) -> Path:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    path = OUT_DIR / f"nora-{model}-{datetime.now():%Y%m%d-%H%M%S}.md"
    lines = [f"# Nora 選工具測驗（{model}，{datetime.now():%Y-%m-%d %H:%M}）", "",
             f"總分 {passed}/{len(results)}", "", "| 題 | 次 | 結果 | 用了哪些工具 | 秒數 |", "|---|---|---|---|---|"]
    for r in results:
        used = " → ".join(c["name"] for c in r["calls"]) or "（沒用）"
        lines.append(f"| {r['no']} | {r['run']} | {'✅' if not r['errors'] else '❌ ' + '；'.join(r['errors'])} | {used} | {r['seconds']} |")
    lines.append("")
    for r in results:
        lines += [f"## 第 {r['no']} 題・第 {r['run']} 次：{r['q']}", ""]
        for c in r["calls"]:
            lines.append(f"- `{c['name']}({json.dumps(c['args'], ensure_ascii=False)})` → {c['result'].splitlines()[0][:120] if c['result'] else ''}")
        lines += ["", r["answer"] or "（沒有回答）", ""]
    path.write_text("\n".join(lines), encoding="utf-8")
    return path


if __name__ == "__main__":
    main()
