"""
bench_hard.py — 比較難的綜合測驗，用來比較不同模型的「品質」

bench_quality.py 的 5 題太簡單，兩個模型都接近滿分，分不出高下。
這裡改用 4 類、共 20 題，而且都能「自動評分」：

  推理（10 題）：多步驟計算、排列組合、邏輯題。最後一行的「答案：」要等於標準答案
  程式（5 題） ：模型寫 Python 函式，本程式在暫存資料夾實際執行測試案例，全部通過才算對
  長文件（3 題）：約 150 筆的支出紀錄（數千字），要從中找資料、加總、比較。標準答案由程式算出
  格式（2 題） ：要求「只輸出 JSON / CSV」，多一個字或多了 ``` 標記都算錯（考驗遵守指示的能力）

用法（先啟動 llama-server，然後在 F:\\moe 底下執行）：
  python tests\\bench_hard.py --tag qwen4
  python tests\\bench_hard.py --only code          # 只跑某一類（reason / code / long / format）

結果：
  logs\\hard-標籤-日期時間.csv           每題的對錯、秒數、token 數
  logs\\hard-標籤-日期時間-answers.jsonl  每題的完整回答，可以拿來檢查模型錯在哪

注意：程式題會在本機執行「模型寫出來的程式碼」。程式碼放在暫存資料夾、用獨立的 Python
行程執行，並限制每題 20 秒；題目本身不涉及檔案或網路操作。
只用 Python 標準函式庫，不需要另外安裝套件。
"""

import argparse
import csv
import json
import random
import re
import subprocess
import sys
import tempfile
import time
import urllib.request
from datetime import date, datetime, timedelta
from pathlib import Path

# 本檔案在 tests\ 底下，logs\ 在上一層
LOGS_DIR = Path(__file__).resolve().parent.parent / "logs"

# 推理題附加的作答指示（「先寫步驟」是關閉思考時的建議用法，正確率比較高）
REASON_SUFFIX = "\n\n請先列出推理或計算步驟，最後一行只寫「答案：」加上答案。"

# 程式題附加的作答指示
CODE_SUFFIX = ("\n\n只輸出一個 ```python 程式碼區塊，裡面放完整的實作（可以有註解），"
               "不要附上使用範例或測試程式。")


# =============================================================================
# 共用：呼叫 API
# =============================================================================
def ask(base_url: str, prompt: str, max_tokens: int, timeout: int):
    """送出一次聊天請求，回傳 (回答文字, 花費秒數, 生成 token 數, 結束原因)。"""
    payload = {
        "model": "local",                         # llama-server 會忽略這個欄位
        "messages": [{"role": "user", "content": prompt}],
        "max_tokens": max_tokens,
        "temperature": 0.6,                       # Qwen 官方建議值；太低容易鬼打牆重複
        "seed": 42,                               # 固定亂數種子，同一個模型重跑結果較穩定
    }
    req = urllib.request.Request(
        f"{base_url.rstrip('/')}/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", "Authorization": "Bearer local"},
    )
    start = time.time()
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = json.load(resp)
    elapsed = time.time() - start
    choice = data["choices"][0]
    text = choice["message"].get("content") or ""
    tokens = data.get("usage", {}).get("completion_tokens", 0)
    return text, elapsed, tokens, choice.get("finish_reason", "")


# =============================================================================
# 推理題
# =============================================================================
def final_answer(text: str) -> str:
    """取出最後一個「答案：」後面的文字（沒有的話回傳空字串）。"""
    found = re.findall(r"答案\s*[:：]\s*(.+)", text or "")
    return found[-1].strip() if found else ""


def first_number(s: str):
    """從字串取出第一個數值；支援 24/5 這種分數寫法。取不到回傳 None。"""
    s = s.replace(",", "").replace("，", "")
    m = re.search(r"(-?\d+(?:\.\d+)?)\s*/\s*(\d+(?:\.\d+)?)", s)   # 分數
    if m and float(m.group(2)) != 0:
        return float(m.group(1)) / float(m.group(2))
    m = re.search(r"-?\d+(?:\.\d+)?", s)
    return float(m.group()) if m else None


def num_grader(expected: float):
    """產生「數值答案」的評分函式：答案的第一個數字要等於標準答案。"""
    def grade(text):
        ans = final_answer(text)
        val = first_number(ans)
        ok = val is not None and abs(val - expected) < 1e-6
        return ok, f"答案：{ans or '(沒有寫答案)'}"
    return grade


def text_grader(accept: list, reject: list = ()):
    """產生「文字答案」的評分函式：要包含 accept 其中之一，而且不能包含 reject 任何一個。"""
    def grade(text):
        ans = final_answer(text).replace(" ", "")
        ok = any(a in ans for a in accept) and not any(r in ans for r in reject)
        return ok, f"答案：{ans or '(沒有寫答案)'}"
    return grade


# 每題：(編號, 題目, 評分函式)。標準答案的推導寫在註解裡，方便檢查題目本身沒出錯。
REASON_TASKS = [
    # 1/6 + 1/8 - 1/12 = 5/24，所以要 24/5 = 4.8 小時
    ("R1", "一個水池有甲、乙兩個進水管和一個排水管。甲管單獨注滿要 6 小時，乙管單獨注滿要 8 小時，"
           "排水管單獨把滿池水排空要 12 小時。從空池開始三管同時打開，幾小時可以注滿？",
     num_grader(4.8)),
    # 除以 7 餘 2 且除以 3 餘 2 → 21k+2：2, 23 … 23 除以 5 餘 3
    ("R2", "一個正整數除以 3 餘 2、除以 5 餘 3、除以 7 餘 2。符合條件的最小正整數是多少？",
     num_grader(23)),
    # 2024 是閏年（366 天）→ 2025/1/1 是星期三；再過 31+28=59 天，59 mod 7 = 3 → 星期六
    ("R3", "2024 年 1 月 1 日是星期一。請問 2025 年 3 月 1 日是星期幾？",
     text_grader(["星期六", "週六", "禮拜六", "周六"])),
    # x × 1.25 × 0.8 = x，x − 10 = 170 → x = 180
    ("R4", "一件商品先漲價 25%，再打八折，最後又降價 10 元，現在售價是 170 元。原價是多少元？",
     num_grader(180)),
    # 120 − 24（甲在最前）− 24（乙在最後）+ 6（兩者同時發生）= 78
    ("R5", "5 個人排成一列，甲不能站在最前面，乙不能站在最後面。共有幾種排法？",
     num_grader(78)),
    # abr, bra, rac, aca, cad, ada, dab, abr, bra → 不重複的有 7 個
    ("R6", "字串 abracadabra 中，長度為 3 的「連續」子字串，不重複的共有幾種？",
     num_grader(7)),
    # 分針 240 度，時針 90 + 40 × 0.5 = 110 度，相差 130 度
    ("R7", "時鐘在 3 點 40 分時，時針與分針的夾角是幾度？（取 0 到 180 度之間的角）",
     num_grader(130)),
    # n² + (n+2)² + (n+4)² = 251 → n² + 4n − 77 = 0 → n = 7（49 + 81 + 121 = 251）
    ("R8", "三個連續的正奇數，平方和是 251。最小的那個奇數是多少？",
     num_grader(7)),
    # 假設 A 真 → B 假 → C 真，兩人說真話，矛盾；假設 C 真 → A、B 都假 → A 假代表 B 真，矛盾；
    # 假設 B 真 → C 假、A 假（A 說 B 說謊是假的）且 C 說「A、B 都說謊」為假，成立 → B
    ("R9", "A、B、C 三人中只有一人說真話。A 說：「B 在說謊。」B 說：「C 在說謊。」"
           "C 說：「A 和 B 都在說謊。」請問誰說真話？（答案只寫 A、B 或 C）",
     text_grader(["B"], ["A", "C"])),
    # 60 的因數組合中，3×4×5 的表面積 2(12+15+20) = 94 最小（2×5×6 = 104、2×3×10 = 112 …）
    ("R10", "一個長方體的長、寬、高都是正整數（公分），體積是 60 立方公分。表面積最小是多少平方公分？",
     num_grader(94)),
]


# =============================================================================
# 程式題
# =============================================================================
# 每題：編號、題目、函式或類別名稱、測試（setup 程式碼 + [(運算式, 預期結果)]）
CODE_TASKS = [
    {
        "id": "C1", "name": "merge_intervals",
        "prompt": "用 Python 寫函式 merge_intervals(intervals)：輸入是區間的串列，例如 [[1,3],[2,6]]，"
                  "順序不一定排好。把重疊的區間合併（端點相接如 [1,4] 和 [4,5] 也要合併），"
                  "回傳依起點由小到大排序的新串列，每個區間是 [起點, 終點]。空串列回傳 []。",
        "setup": "",
        "tests": [
            ("[list(x) for x in merge_intervals([[1,3],[2,6],[8,10],[15,18]])]", [[1, 6], [8, 10], [15, 18]]),
            ("[list(x) for x in merge_intervals([[1,4],[4,5]])]", [[1, 5]]),
            ("[list(x) for x in merge_intervals([])]", []),
            ("[list(x) for x in merge_intervals([[5,7],[1,2],[2,4]])]", [[1, 4], [5, 7]]),
            ("[list(x) for x in merge_intervals([[1,10],[2,3],[4,5]])]", [[1, 10]]),
            ("[list(x) for x in merge_intervals([[3,3]])]", [[3, 3]]),
        ],
    },
    {
        "id": "C2", "name": "roman_to_int",
        "prompt": "用 Python 寫函式 roman_to_int(s)：把羅馬數字字串（例如 'MCMXCIV'）轉成整數。"
                  "輸入一定是 1 到 3999 之間的合法羅馬數字。",
        "setup": "",
        "tests": [
            ("roman_to_int('III')", 3), ("roman_to_int('LVIII')", 58),
            ("roman_to_int('MCMXCIV')", 1994), ("roman_to_int('XLIV')", 44),
            ("roman_to_int('MMXXV')", 2025), ("roman_to_int('CDXC')", 490),
        ],
    },
    {
        "id": "C3", "name": "top_k_words",
        "prompt": "用 Python 寫函式 top_k_words(text, k)：「單字」定義為連續的英文字母（A-Z、a-z），"
                  "其他字元（數字、標點、撇號、空白）都當作分隔。不分大小寫，一律轉成小寫計算。"
                  "回傳出現次數最多的前 k 個單字，格式是 [(單字, 次數), ...]，"
                  "依次數由多到少排序，次數相同時依單字字母順序排序。單字不足 k 個就全部回傳。",
        "setup": "",
        "tests": [
            ("[tuple(x) for x in top_k_words('the cat and the hat. The END', 2)]", [("the", 3), ("and", 1)]),
            ("[tuple(x) for x in top_k_words(\"Don't stop; don't!\", 3)]", [("don", 2), ("t", 2), ("stop", 1)]),
            ("[tuple(x) for x in top_k_words('', 3)]", []),
            ("[tuple(x) for x in top_k_words('a1b2 A', 5)]", [("a", 2), ("b", 1)]),
        ],
    },
    {
        "id": "C4", "name": "eval_expr",
        "prompt": "用 Python 寫函式 eval_expr(s)：計算整數算式字串並回傳整數。算式可能包含："
                  "非負整數、+ - * /、括號、空白，以及一元負號（例如 -3、-(2+1)、8 / -3）。"
                  "乘除優先於加減，同級由左到右計算。除法是「整數除法，結果往 0 的方向截斷」"
                  "（例如 7/2=3、-7/2=-3）。不可以使用 eval、exec 或 ast 模組，要自己解析。",
        "setup": "",
        "forbid": ["eval(", "exec(", "import ast", "from ast"],
        "tests": [
            ("eval_expr('1 + 2 * 3')", 7), ("eval_expr('(1+2)*3')", 9),
            ("eval_expr('7/2')", 3), ("eval_expr('-7/2')", -3),
            ("eval_expr('10 - 4 - 3')", 3), ("eval_expr('2*(3+(4-1))/4')", 3),
            ("eval_expr('-(2+3)*2')", -10), ("eval_expr('100/7/2')", 7),
            ("eval_expr(' 8 / -3 ')", -2),
        ],
    },
    {
        "id": "C5", "name": "LRUCache",
        "prompt": "用 Python 寫類別 LRUCache：LRUCache(capacity) 建立容量為 capacity 的快取；"
                  "get(key) 回傳對應的值，不存在回傳 -1；put(key, value) 寫入或更新。"
                  "get 和 put 都算「使用過」。容量滿了再放入新的 key 時，"
                  "要先移除「最久沒被使用」的那一個。",
        # 測試流程：註解寫的是每一步之後快取裡的內容（左邊最舊）
        "setup": (
            "def _run1():\n"
            "    c = LRUCache(2); out = []\n"
            "    c.put(1, 1); c.put(2, 2)          # [1, 2]\n"
            "    out.append(c.get(1))              # 1 → [2, 1]\n"
            "    c.put(3, 3)                       # 移除 2 → [1, 3]\n"
            "    out.append(c.get(2))              # -1\n"
            "    c.put(4, 4)                       # 移除 1 → [3, 4]\n"
            "    out.append(c.get(1))              # -1\n"
            "    out.append(c.get(3))              # 3 → [4, 3]\n"
            "    out.append(c.get(4))              # 4 → [3, 4]\n"
            "    c.put(3, 33)                      # 更新 → [4, 3]\n"
            "    c.put(5, 5)                       # 移除 4 → [3, 5]\n"
            "    out.append(c.get(4))              # -1\n"
            "    out.append(c.get(3))              # 33\n"
            "    out.append(c.get(5))              # 5\n"
            "    return out\n"
            "def _run2():\n"
            "    c = LRUCache(1); c.put(1, 1); c.put(2, 2)\n"
            "    return [c.get(1), c.get(2)]\n"
        ),
        "tests": [("_run1()", [1, -1, -1, 3, 4, -1, 33, 5]), ("_run2()", [-1, 2])],
    },
]

# 在子行程裡執行的測試程式：先執行模型的程式碼，再逐一計算測試運算式，最後印出 JSON 結果
HARNESS = r'''
import json, sys
ns = {}
src = open(sys.argv[1], encoding="utf-8").read()
exec(compile(src, "solution.py", "exec"), ns)
exec(compile(open(sys.argv[2], encoding="utf-8").read(), "setup.py", "exec"), ns)
tests = json.load(open(sys.argv[3], encoding="utf-8"))
results = []
for expr, expected in tests:
    try:
        got = eval(expr, ns)
        # JSON 會把 tuple 轉成 list，所以先用 JSON 正規化後再比較
        got_norm = json.loads(json.dumps(got, ensure_ascii=False))
        results.append([expr, got_norm == expected, repr(got)[:200]])
    except Exception as e:
        results.append([expr, False, f"{type(e).__name__}: {e}"[:200]])
print(json.dumps(results, ensure_ascii=False))
'''


def extract_code(text: str, name: str) -> str:
    """取出包含目標函式或類別定義的 ```python 區塊；找不到就取第一個程式碼區塊。"""
    blocks = re.findall(r"```(?:python|py)?[^\n]*\n(.*?)```", text or "", re.S)
    for b in blocks:
        if re.search(rf"^\s*(def|class)\s+{re.escape(name)}\b", b, re.M):
            return b
    return blocks[0] if blocks else ""


def grade_code(task: dict, text: str):
    """執行模型的程式碼並跑測試，回傳 (是否全部通過, 說明)。"""
    code = extract_code(text, task["name"])
    if not code:
        return False, "找不到程式碼區塊"
    for bad in task.get("forbid", []):
        if bad in code:
            return False, f"使用了禁止的 {bad}"
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        (tmp / "solution.py").write_text(code, encoding="utf-8")
        (tmp / "setup.py").write_text(task["setup"], encoding="utf-8")
        (tmp / "tests.json").write_text(json.dumps(task["tests"], ensure_ascii=False), encoding="utf-8")
        (tmp / "harness.py").write_text(HARNESS, encoding="utf-8")
        try:
            proc = subprocess.run(
                [sys.executable, "-I", str(tmp / "harness.py"),
                 str(tmp / "solution.py"), str(tmp / "setup.py"), str(tmp / "tests.json")],
                cwd=tmp, capture_output=True, text=True, encoding="utf-8", timeout=20,
            )
        except subprocess.TimeoutExpired:
            return False, "執行超過 20 秒"
        if proc.returncode != 0 or not proc.stdout.strip():
            err = (proc.stderr or "").strip().splitlines()
            return False, f"執行失敗：{err[-1] if err else '沒有輸出'}"
        results = json.loads(proc.stdout.strip().splitlines()[-1])
    passed = sum(1 for _, ok, _ in results if ok)
    failed = [f"{expr} → {got}" for expr, ok, got in results if not ok]
    detail = f"通過 {passed}/{len(results)}" + (f"；第一個失敗：{failed[0]}" if failed else "")
    return passed == len(results), detail


# =============================================================================
# 長文件題：用固定亂數種子產生一份支出紀錄，標準答案由程式直接算出
# =============================================================================
PEOPLE = {
    "王小明": "研發部", "李美玲": "研發部", "吳俊傑": "研發部",
    "陳志豪": "業務部", "林雅婷": "業務部", "劉怡君": "業務部",
    "張家豪": "行政部", "黃淑芬": "行政部",
}
ITEMS = ["差旅費", "設備採購", "餐費", "軟體授權", "教育訓練", "辦公用品"]
NOTES = [
    "已附發票影本", "主管已口頭同意", "下季預算一併檢討", "與客戶拜訪行程相關",
    "供應商報價三家比價", "專案代號 PX-07", "跨部門共同分攤", "依公司規定核實報支",
    "會計已確認科目", "需補簽核流程", "屬年度計畫內項目", "與上月同類支出合併檢視",
]


def make_ledger(seed: int):
    """產生 150 筆支出紀錄（依日期排序），回傳 (文件文字, 紀錄串列)。"""
    rng = random.Random(seed)
    start = date(2025, 1, 1)
    rows = []
    for _ in range(150):
        person = rng.choice(list(PEOPLE))
        rows.append({
            "date": start + timedelta(days=rng.randrange(181)),     # 2025 上半年
            "person": person,
            "dept": PEOPLE[person],
            "item": rng.choice(ITEMS),
            "kind": "退款" if rng.random() < 0.08 else "支出",
            "amount": rng.randrange(200, 20001, 10),
            "note": rng.choice(NOTES),
        })
    rows.sort(key=lambda r: r["date"])     # 同一天的順序維持產生時的順序（穩定排序）
    lines = [f"{r['date'].isoformat()}｜{r['person']}（{r['dept']}）｜{r['item']}｜{r['kind']}｜"
             f"金額 {r['amount']:,} 元｜備註：{r['note']}" for r in rows]
    doc = "以下是本公司 2025 年上半年的費用紀錄，每行一筆：\n\n" + "\n".join(lines)
    return doc, rows


def build_long_tasks():
    """產生 3 題長文件題。人數最多的那題要「唯一」的最多者，所以必要時換亂數種子。"""
    for seed in range(42, 200):
        doc, rows = make_ledger(seed)
        counts = {}
        for r in rows:
            if r["kind"] == "支出":
                counts[r["person"]] = counts.get(r["person"], 0) + 1
        top = sorted(counts.values(), reverse=True)
        refunds = [r for r in rows if r["kind"] == "退款"]
        if top[0] != top[1] and refunds:
            break
    top_person = max(counts, key=counts.get)

    # L1：研發部 2025 年 3 月的支出總額
    l1 = sum(r["amount"] for r in rows
             if r["dept"] == "研發部" and r["kind"] == "支出" and r["date"].month == 3)
    # L3：第一筆退款的日期
    first_refund = refunds[0]["date"]

    def date_grader(d):
        # 接受 2025-02-03、2025/2/3、2025年2月3日、2月3日 等寫法
        forms = [d.isoformat(), f"{d.year}/{d.month}/{d.day}", f"{d.year}/{d.month:02d}/{d.day:02d}",
                 f"{d.month}月{d.day}日"]

        def grade(text):
            ans = final_answer(text).replace(" ", "")
            return any(f in ans for f in forms), f"答案：{ans or '(沒有寫答案)'}"
        return grade

    suffix = REASON_SUFFIX
    return [
        ("L1", f"{doc}\n\n問題：研發部在 2025 年 3 月的「支出」總金額是多少元？"
               f"（只算種類為「支出」的紀錄，「退款」不算也不扣除）{suffix}", num_grader(l1), str(l1)),
        ("L2", f"{doc}\n\n問題：整份紀錄中，「支出」筆數最多的是哪一位員工？（只算種類為「支出」的紀錄）{suffix}",
         text_grader([top_person]), f"{top_person}（{counts[top_person]} 筆）"),
        ("L3", f"{doc}\n\n問題：第一筆「退款」紀錄是哪一天？{suffix}",
         date_grader(first_refund), first_refund.isoformat()),
    ]


# =============================================================================
# 格式題：只能輸出指定格式，多任何文字都算錯
# =============================================================================
def grade_json_people(text):
    expected = [{"name": "林小芳", "age": 21}, {"name": "Emily Chen", "age": 29},
                {"name": "王大同", "age": 34}, {"name": "陳國榮", "age": 58}]
    try:
        got = json.loads(text.strip())
    except json.JSONDecodeError:
        return False, f"不是純 JSON：{text.strip()[:60]!r}"
    return got == expected, f"內容：{json.dumps(got, ensure_ascii=False)[:120]}"


def grade_csv_products(text):
    expected = ["name,price", "螢幕,5990", "耳機,2490", "鍵盤,1290", "滑鼠,590", "USB隨身碟,390"]
    got = [ln.strip().replace(" ", "") for ln in text.strip().splitlines() if ln.strip()]
    return got == expected, f"內容：{' / '.join(got)[:120]}"


FORMAT_TASKS = [
    ("F1", "從下面這段文字找出所有人的姓名與年齡，輸出 JSON 陣列，每個元素是 "
           "{\"name\": 姓名, \"age\": 年齡（整數）}，依年齡由小到大排序。"
           "只輸出 JSON 本身，不要任何說明文字，也不要 ``` 標記。\n\n"
           "文字：會議出席者有王大同，今年 34 歲，負責財務；他的同事 Emily Chen（29 歲）來自新加坡。"
           "另外，實習生林小芳剛滿 21 歲。主持人是 58 歲的陳主任，全名陳國榮。",
     grade_json_people),
    ("F2", "把下面的商品依價格由高到低排序，輸出 CSV：第一行是標題 name,price，之後每行一個商品，"
           "價格只寫數字。只輸出 CSV 內容，不要任何說明文字，也不要 ``` 標記。\n\n"
           "商品：鍵盤 1290 元、滑鼠 590 元、螢幕 5990 元、耳機 2490 元、USB隨身碟 390 元。",
     grade_csv_products),
]


# =============================================================================
# 主程式
# =============================================================================
def main():
    p = argparse.ArgumentParser(description="比較難的綜合測驗（推理、程式、長文件、格式）")
    p.add_argument("--base-url", default="http://127.0.0.1:8080/v1", help="OpenAI 相容 API 網址")
    p.add_argument("--tag", default="", help="結果檔名的標籤，例如模型名稱 qwen4")
    p.add_argument("--only", choices=["reason", "code", "long", "format"], help="只跑某一類題目")
    p.add_argument("--max-tokens", type=int, default=3000, help="每題最多生成的 token 數")
    p.add_argument("--timeout", type=int, default=900, help="每題最多等待秒數")
    args = p.parse_args()

    # 把四類題目整理成同一種格式：(類別, 編號, 題目, 評分函式, 標準答案說明)
    tasks = []
    for tid, q, g in REASON_TASKS:
        tasks.append(("reason", tid, q + REASON_SUFFIX, g, ""))
    for t in CODE_TASKS:
        tasks.append(("code", t["id"], t["prompt"] + CODE_SUFFIX, (lambda text, t=t: grade_code(t, text)), ""))
    for tid, q, g, exp in build_long_tasks():
        tasks.append(("long", tid, q, g, exp))
    for tid, q, g in FORMAT_TASKS:
        tasks.append(("format", tid, q, g, ""))
    if args.only:
        tasks = [t for t in tasks if t[0] == args.only]

    LOGS_DIR.mkdir(exist_ok=True)
    tag = f"{args.tag}-" if args.tag else ""
    stem = f"hard-{tag}{datetime.now():%Y%m%d-%H%M%S}"
    csv_path = LOGS_DIR / f"{stem}.csv"
    ans_path = LOGS_DIR / f"{stem}-answers.jsonl"

    print(f"API：{args.base_url}  標籤：{args.tag or '(無)'}  題數：{len(tasks)}")
    print("-" * 78)
    rows = []
    with open(ans_path, "w", encoding="utf-8") as ans_file:
        for cat, tid, prompt, grader, expected in tasks:
            try:
                text, sec, toks, finish = ask(args.base_url, prompt, args.max_tokens, args.timeout)
                ok, detail = grader(text)
                if finish == "length":
                    detail += "（回答被 max_tokens 截斷）"
            except Exception as e:      # 連線失敗、逾時等，記成錯誤但繼續下一題
                text, sec, toks, ok, detail = "", 0.0, 0, False, f"請求失敗：{e}"
            if expected:
                detail += f"｜標準答案：{expected}"
            print(f"{'對' if ok else '錯'} | {tid:<4}| {sec:6.1f}s | {toks:5d} tok | {detail}")
            rows.append({"category": cat, "id": tid, "ok": int(ok), "seconds": round(sec, 1),
                         "completion_tokens": toks, "detail": detail})
            ans_file.write(json.dumps({"id": tid, "ok": ok, "answer": text}, ensure_ascii=False) + "\n")

    # ---- 各類別小計 ----
    print("-" * 78)
    names = {"reason": "推理", "code": "程式", "long": "長文件", "format": "格式"}
    for cat, label in names.items():
        sub = [r for r in rows if r["category"] == cat]
        if sub:
            print(f"{label}：{sum(r['ok'] for r in sub)}/{len(sub)}  "
                  f"（共 {sum(r['seconds'] for r in sub):.0f} 秒）")
    print(f"總計：{sum(r['ok'] for r in rows)}/{len(rows)}  （共 {sum(r['seconds'] for r in rows):.0f} 秒）")

    with open(csv_path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)
    print(f"結果已存到 {csv_path}")
    print(f"完整回答存到 {ans_path}")


if __name__ == "__main__":
    main()
