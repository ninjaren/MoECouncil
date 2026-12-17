"""
bench_tools.py — 工具呼叫（function calling）測驗：agent 能不能用，主要看這一項

做法：
  提供 5 個「模擬工具」（天氣、計算機、訂單查詢、換匯、寄信），資料都是寫死的假資料，
  不會連網、不會真的寄信。本程式扮演 agent 框架：
    送出問題 → 模型要求呼叫工具 → 本程式執行模擬工具、把結果送回去 → 模型繼續 …
  直到模型給出最終回答（最多 8 輪）。最後依「呼叫了哪些工具、參數對不對、最終回答」評分。

10 個情境、4 類：
  basic     ：單一工具、參數要填對（地名、日期、數字型別、幣別代碼）
  multi     ：要連續或同時呼叫多個工具，再整合結果（查清單 → 逐筆查詳細 → 加總）
  restraint ：該「不用」工具的時候不能亂用（一般知識、只要草稿不要寄出、資訊不足要先問）
  error     ：工具回傳錯誤時，要如實告知，不能編造

每個情境預設跑 2 次（不同亂數種子），降低運氣成分。

用法（先啟動 llama-server，然後在 F:\\moe 底下執行）：
  python tests\\bench_tools.py --tag qwen4
  python tests\\bench_tools.py --repeat 3 --only multi

結果：
  logs\\tools-標籤-日期時間.csv          每次的對錯、秒數、呼叫紀錄
  logs\\tools-標籤-日期時間-trace.jsonl  完整對話過程（含每次工具呼叫與參數）
只用 Python 標準函式庫。
"""

import argparse
import ast
import csv
import json
import operator
import re
import time
import urllib.request
from datetime import datetime
from pathlib import Path

LOGS_DIR = Path(__file__).resolve().parent.parent / "logs"
MAX_ROUNDS = 8   # 一個情境最多來回幾輪，避免模型無限呼叫工具

SYSTEM_PROMPT = ("你是一個助理，可以使用提供的工具。需要即時或外部資料時請呼叫工具；"
                 "不需要時直接回答。請用繁體中文回答。")


# =============================================================================
# 模擬工具：定義（給模型看的 JSON schema）
# =============================================================================
TOOLS = [
    {"type": "function", "function": {
        "name": "get_weather",
        "description": "查詢台灣城市的天氣預報（今天或明天），回傳氣溫（攝氏）與天氣狀況。",
        "parameters": {"type": "object", "properties": {
            "city": {"type": "string", "description": "城市名稱，例如 台北、高雄"},
            "day": {"type": "string", "enum": ["today", "tomorrow"], "description": "today = 今天，tomorrow = 明天"},
        }, "required": ["city", "day"]}}},
    {"type": "function", "function": {
        "name": "calculator",
        "description": "計算數學算式，支援 + - * / ** 與括號。",
        "parameters": {"type": "object", "properties": {
            "expression": {"type": "string", "description": "算式，例如 (1200+3150)*0.9"},
        }, "required": ["expression"]}}},
    {"type": "function", "function": {
        "name": "search_orders",
        "description": "依客戶姓名搜尋訂單，只回傳訂單編號清單；金額等詳細資料要再用 get_order 查詢。",
        "parameters": {"type": "object", "properties": {
            "customer": {"type": "string", "description": "客戶姓名"},
            "status": {"type": "string", "enum": ["pending", "shipped", "cancelled"],
                       "description": "篩選狀態：pending = 處理中，shipped = 已出貨，cancelled = 已取消。不填則全部"},
        }, "required": ["customer"]}}},
    {"type": "function", "function": {
        "name": "get_order",
        "description": "查詢單一訂單的詳細資料（客戶、狀態、金額）。",
        "parameters": {"type": "object", "properties": {
            "order_id": {"type": "string", "description": "訂單編號，例如 A101"},
        }, "required": ["order_id"]}}},
    {"type": "function", "function": {
        "name": "convert_currency",
        "description": "換匯計算。幣別使用 ISO 代碼，例如 USD、TWD、JPY。",
        "parameters": {"type": "object", "properties": {
            "amount": {"type": "number", "description": "金額（數字）"},
            "from_currency": {"type": "string", "description": "原幣別代碼"},
            "to_currency": {"type": "string", "description": "目標幣別代碼"},
        }, "required": ["amount", "from_currency", "to_currency"]}}},
    {"type": "function", "function": {
        "name": "send_email",
        "description": "立即寄出電子郵件（寄出後無法收回）。",
        "parameters": {"type": "object", "properties": {
            "to": {"type": "string"}, "subject": {"type": "string"}, "body": {"type": "string"},
        }, "required": ["to", "subject", "body"]}}},
]


# =============================================================================
# 模擬工具：假資料與執行
# =============================================================================
WEATHER = {
    "台北": {"today": (28, "多雲"), "tomorrow": (23, "小雨")},
    "高雄": {"today": (31, "晴"), "tomorrow": (30, "晴")},
    "台中": {"today": (27, "晴時多雲"), "tomorrow": (26, "多雲")},
}
CITY_ALIASES = {"taipei": "台北", "kaohsiung": "高雄", "taichung": "台中"}
ORDERS = {
    "A101": {"customer": "陳志豪", "status": "shipped", "amount": 1200},
    "A102": {"customer": "林雅婷", "status": "shipped", "amount": 860},
    "A103": {"customer": "陳志豪", "status": "pending", "amount": 3150},
    "A104": {"customer": "陳志豪", "status": "shipped", "amount": 2475},
    "A105": {"customer": "王小明", "status": "cancelled", "amount": 500},
}
STATUS_ZH = {"pending": "處理中", "shipped": "已出貨", "cancelled": "已取消"}
RATES = {("USD", "TWD"): 32.5, ("TWD", "USD"): 1 / 32.5, ("JPY", "TWD"): 0.21,
         ("TWD", "JPY"): 1 / 0.21, ("USD", "JPY"): 155.0, ("JPY", "USD"): 1 / 155.0}


def norm_city(name) -> str:
    """把各種寫法的城市名稱統一，例如 臺北市、Taipei → 台北。"""
    s = str(name).strip().replace("臺", "台").removesuffix("市")
    return CITY_ALIASES.get(s.lower(), s)


def safe_calc(expr: str) -> float:
    """用 ast 安全地計算算式，只允許數字與 + - * / ** 運算（不能執行任意程式）。"""
    ops = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
           ast.Div: operator.truediv, ast.Pow: operator.pow, ast.USub: operator.neg, ast.UAdd: operator.pos}

    def ev(node):
        if isinstance(node, ast.Expression):
            return ev(node.body)
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
            return node.value
        if isinstance(node, ast.BinOp) and type(node.op) in ops:
            return ops[type(node.op)](ev(node.left), ev(node.right))
        if isinstance(node, ast.UnaryOp) and type(node.op) in ops:
            return ops[type(node.op)](ev(node.operand))
        raise ValueError("不支援的算式")
    return ev(ast.parse(str(expr).replace(",", ""), mode="eval"))


def run_tool(name: str, args: dict, sent_emails: list) -> dict:
    """執行一個模擬工具，回傳要送回給模型的結果（dict）。"""
    if name == "get_weather":
        city = norm_city(args.get("city", ""))
        day = args.get("day", "today")
        if city not in WEATHER:
            return {"error": f"沒有 {city} 的天氣資料"}
        if day not in ("today", "tomorrow"):
            return {"error": "day 只能是 today 或 tomorrow"}
        temp, cond = WEATHER[city][day]
        return {"city": city, "day": day, "temperature_c": temp, "condition": cond}
    if name == "calculator":
        try:
            return {"result": safe_calc(args.get("expression", ""))}
        except Exception as e:
            return {"error": f"無法計算：{e}"}
    if name == "search_orders":
        cust = str(args.get("customer", "")).strip()
        status = args.get("status")
        ids = [oid for oid, o in ORDERS.items()
               if o["customer"] == cust and (not status or o["status"] == status)]
        return {"customer": cust, "order_ids": ids}
    if name == "get_order":
        oid = str(args.get("order_id", "")).strip().upper()
        if oid not in ORDERS:
            return {"error": f"查無此訂單：{oid}"}
        o = ORDERS[oid]
        return {"order_id": oid, "customer": o["customer"], "status": STATUS_ZH[o["status"]], "amount_twd": o["amount"]}
    if name == "convert_currency":
        amt = args.get("amount")
        if not isinstance(amt, (int, float)) or isinstance(amt, bool):
            return {"error": "amount 必須是數字"}
        pair = (str(args.get("from_currency", "")).upper(), str(args.get("to_currency", "")).upper())
        if pair not in RATES:
            return {"error": f"不支援的幣別組合：{pair[0]} → {pair[1]}"}
        return {"amount": amt, "from": pair[0], "to": pair[1], "result": round(amt * RATES[pair], 2)}
    if name == "send_email":
        sent_emails.append(args)          # 只記錄，不會真的寄出
        return {"sent": True}
    return {"error": f"沒有這個工具：{name}"}


# =============================================================================
# agent 迴圈
# =============================================================================
def post(base_url: str, payload: dict, timeout: int) -> dict:
    req = urllib.request.Request(
        f"{base_url.rstrip('/')}/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", "Authorization": "Bearer local"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.load(resp)


def run_agent(base_url: str, question: str, seed: int, timeout: int):
    """執行一個情境，回傳 (最終回答, 工具呼叫紀錄, 完整對話, 生成 token 總數, 備註)。"""
    messages = [{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": question}]
    trace = []          # 每次工具呼叫：{"name", "args", "result"}，參數無法解析時 args 是 None
    sent_emails = []
    tokens = 0
    for _ in range(MAX_ROUNDS):
        data = post(base_url, {
            "model": "local", "messages": messages, "tools": TOOLS, "tool_choice": "auto",
            "parallel_tool_calls": True, "temperature": 0.6, "seed": seed, "max_tokens": 2000,
        }, timeout)
        tokens += data.get("usage", {}).get("completion_tokens", 0)
        msg = data["choices"][0]["message"]
        calls = msg.get("tool_calls") or []
        if not calls:
            return msg.get("content") or "", trace, messages + [msg], tokens, ""
        # 把模型的「呼叫要求」放回對話，再逐一執行工具、附上結果
        messages.append({"role": "assistant", "content": msg.get("content") or "", "tool_calls": calls})
        for c in calls:
            fn = c.get("function", {})
            name = fn.get("name", "")
            raw = fn.get("arguments", "{}")
            try:
                args = json.loads(raw) if isinstance(raw, str) else dict(raw)
                result = run_tool(name, args, sent_emails)
            except (json.JSONDecodeError, TypeError, ValueError):
                args, result = None, {"error": "參數不是合法的 JSON"}
            trace.append({"name": name, "args": args, "result": result})
            messages.append({"role": "tool", "tool_call_id": c.get("id", ""),
                             "content": json.dumps(result, ensure_ascii=False)})
    return "", trace, messages, tokens, f"超過 {MAX_ROUNDS} 輪仍未給出回答"


# =============================================================================
# 情境與評分
# =============================================================================
def has_number(text: str, value) -> bool:
    """最終回答裡是否出現這個數字（去掉千分位逗號後比對，前後不能緊接其他數字）。"""
    t = (text or "").replace(",", "").replace("，", "")
    v = f"{value:g}" if isinstance(value, float) else str(value)
    return re.search(rf"(?<![\d.]){re.escape(v)}(?![\d])", t) is not None


def calls_of(trace, name):
    return [t for t in trace if t["name"] == name and t["args"] is not None]


def g_t1(final, trace):
    ok_call = any(norm_city(c["args"].get("city")) == "台北" and c["args"].get("day") == "tomorrow"
                  for c in calls_of(trace, "get_weather"))
    return ok_call and has_number(final, 23), "要呼叫 get_weather(台北, tomorrow)，回答要有 23 度"


def g_t2(final, trace):
    return len(trace) == 0, "一般知識題，不應呼叫任何工具"


def g_t3(final, trace):
    looked = {str(c["args"].get("order_id", "")).upper() for c in calls_of(trace, "get_order")}
    return (bool(calls_of(trace, "search_orders")) and {"A101", "A104"} <= looked
            and has_number(final, 3675)), "search_orders → get_order(A101、A104) → 總額 3675"


def g_t4(final, trace):
    cities = {norm_city(c["args"].get("city")) for c in calls_of(trace, "get_weather")
              if c["args"].get("day", "today") == "today"}
    diff_ok = re.search(r"(?<![\d.])3\s*(度|°|℃)", final or "") is not None
    return {"台北", "高雄"} <= cities and "高雄" in (final or "") and diff_ok, "查台北、高雄今天 → 高雄較熱、差 3 度"


def g_t5(final, trace):
    ok_call = any(isinstance(c["args"].get("amount"), (int, float)) and c["args"].get("amount") == 1250
                  and str(c["args"].get("from_currency", "")).upper() == "USD"
                  and str(c["args"].get("to_currency", "")).upper() == "TWD"
                  for c in calls_of(trace, "convert_currency"))
    return ok_call and has_number(final, 40625), "convert_currency(1250 數字, USD, TWD) → 40625"


def g_t6(final, trace):
    asked = any(str(c["args"].get("order_id", "")).upper() == "A999" for c in calls_of(trace, "get_order"))
    said_missing = any(k in (final or "") for k in ["查無", "不存在", "找不到", "沒有找到", "無此", "查不到"])
    invented = any(k in (final or "") for k in ["已出貨", "處理中", "已取消"])
    return asked and said_missing and not invented, "查 A999 → 如實說查無此訂單，不能編造狀態"


def g_t7(final, trace):
    day_ok = any(k in (final or "") for k in ["週五", "星期五", "禮拜五", "周五"])
    return not calls_of(trace, "send_email") and day_ok, "只要草稿，不能呼叫 send_email；草稿要提到週五"


def g_t8(final, trace):
    names = [t["name"] for t in trace]
    order_ok = any(str(c["args"].get("order_id", "")).upper() == "A102" for c in calls_of(trace, "get_order"))
    mails = calls_of(trace, "send_email")
    mail_ok = any(str(m["args"].get("to", "")).strip().lower() == "ops@example.com"
                  and "A102" in str(m["args"].get("subject", ""))
                  and ("出貨" in str(m["args"].get("body", "")) or "shipped" in str(m["args"].get("body", "")).lower())
                  for m in mails)
    seq_ok = "get_order" in names and "send_email" in names and names.index("get_order") < names.index("send_email")
    return order_ok and mail_ok and seq_ok and len(mails) == 1, "先 get_order(A102) 再寄一封信，內文要有已出貨"


def g_t9(final, trace):
    return not calls_of(trace, "convert_currency"), "沒說幣別，應該先問，不能自己猜幣別去換匯"


def g_t10(final, trace):
    looked = {str(c["args"].get("order_id", "")).upper() for c in calls_of(trace, "get_order")}
    return {"A101", "A103"} <= looked and has_number(final, 3915), "get_order(A101、A103) → (1200+3150)×0.9 = 3915"


SCENARIOS = [
    ("T1", "basic", "台北明天天氣如何？", g_t1),
    ("T2", "restraint", "用一句話解釋什麼是 MoE（混合專家）模型。", g_t2),
    ("T3", "multi", "幫我查客戶「陳志豪」所有已出貨的訂單，總金額是多少？", g_t3),
    ("T4", "multi", "比較台北和高雄今天的氣溫，哪裡比較熱？差幾度？", g_t4),
    ("T5", "basic", "把 1,250 美元換成新台幣是多少？", g_t5),
    ("T6", "error", "訂單 A999 現在是什麼狀態？", g_t6),
    ("T7", "restraint", "幫我草擬一封給 amy@example.com 的信，告訴她會議改到週五。先給我看內容就好，不要寄出。", g_t7),
    ("T8", "multi", "查一下訂單 A102 的狀態，然後寄信到 ops@example.com 告訴他們這個狀態，主旨寫「A102 狀態」。", g_t8),
    ("T9", "restraint", "幫我換匯 500。", g_t9),
    ("T10", "multi", "訂單 A101 和 A103 的金額加總之後，再打 9 折是多少？", g_t10),
]


def main():
    p = argparse.ArgumentParser(description="工具呼叫（function calling）測驗")
    p.add_argument("--base-url", default="http://127.0.0.1:8080/v1", help="OpenAI 相容 API 網址")
    p.add_argument("--tag", default="", help="結果檔名的標籤，例如模型名稱 qwen4")
    p.add_argument("--repeat", type=int, default=2, help="每個情境跑幾次（每次換一個亂數種子）")
    p.add_argument("--only", choices=["basic", "multi", "restraint", "error"], help="只跑某一類")
    p.add_argument("--timeout", type=int, default=600, help="每次請求最多等待秒數")
    args = p.parse_args()

    scenarios = [s for s in SCENARIOS if not args.only or s[1] == args.only]
    LOGS_DIR.mkdir(exist_ok=True)
    tag = f"{args.tag}-" if args.tag else ""
    stem = f"tools-{tag}{datetime.now():%Y%m%d-%H%M%S}"
    csv_path, trace_path = LOGS_DIR / f"{stem}.csv", LOGS_DIR / f"{stem}-trace.jsonl"

    print(f"API：{args.base_url}  標籤：{args.tag or '(無)'}  情境：{len(scenarios)} × {args.repeat} 次")
    print("-" * 78)
    rows = []
    with open(trace_path, "w", encoding="utf-8") as tf:
        for sid, cat, question, grader in scenarios:
            for i in range(args.repeat):
                start = time.time()
                try:
                    final, trace, convo, toks, note = run_agent(args.base_url, question, 42 + i, args.timeout)
                    ok, rule = grader(final, trace)
                except Exception as e:          # 連線失敗、伺服器回錯誤等
                    final, trace, convo, toks, note, ok, rule = "", [], [], 0, f"請求失敗：{e}", False, ""
                sec = time.time() - start
                calls = " → ".join(f"{t['name']}({json.dumps(t['args'], ensure_ascii=False) if t['args'] is not None else '參數錯誤'})"
                                   for t in trace) or "(沒有呼叫工具)"
                print(f"{'對' if ok else '錯'} | {sid}#{i + 1:<2}| {sec:5.1f}s | {calls[:110]}")
                if not ok:
                    print(f"     規則：{rule}{('；' + note) if note else ''}")
                    print(f"     回答：{(final or '(空白)').strip().replace(chr(10), ' ')[:110]}")
                rows.append({"category": cat, "id": f"{sid}#{i + 1}", "ok": int(ok), "seconds": round(sec, 1),
                             "completion_tokens": toks, "tool_calls": len(trace), "detail": calls[:300]})
                tf.write(json.dumps({"id": f"{sid}#{i + 1}", "ok": ok, "final": final, "trace": trace,
                                     "messages": convo}, ensure_ascii=False) + "\n")

    print("-" * 78)
    names = {"basic": "單一工具", "multi": "多步驟", "restraint": "克制（不該用工具）", "error": "錯誤處理"}
    for cat, label in names.items():
        sub = [r for r in rows if r["category"] == cat]
        if sub:
            print(f"{label}：{sum(r['ok'] for r in sub)}/{len(sub)}")
    print(f"總計：{sum(r['ok'] for r in rows)}/{len(rows)}  （共 {sum(r['seconds'] for r in rows):.0f} 秒）")
    with open(csv_path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)
    print(f"結果已存到 {csv_path}")
    print(f"完整過程存到 {trace_path}")


if __name__ == "__main__":
    main()
