"""
team.py — 七人團隊討論：Luna 先看問題分派工作，成員輪流回答，最後由 Luna 彙整

流程：
  1. 分派：Luna 讀問題，決定請誰回答、誰先誰後、每個人的任務（不一定每個人都會被叫到）
  2. 回答：被分派的人一個一個講，每個人都看得到問題、自己的任務，以及前面的人說了什麼
  3. 彙整：Luna 整理共識、分歧、還缺的資訊，列出要你做的決定
一次只送一個請求給模型，不會同時跑。

任務模式（--task）：把上面的流程當成「一輪」，每輪後 Luna 判斷方案「可行／再改／換方向」。
不是可行就帶著這次的結論和被否決的理由再跑一輪，直到可行或到達輪數上限（--rounds，預設 3）。
也可以設時間上限（--minutes）：時間到，正在講的人講完，Luna 做結尾統合。

每個人的 System Prompt = 自己檔案裡 ```text 區塊的內容 + shared_rules.md 的守則。

對話線記憶（--thread）：記憶跟著對話線走。Luna 分派前、每個人回答前都會看到這條對話線的記憶；
Luna 彙整完，紀錄助理 Clio 交出改動清單，由 memory.py 照著改記憶檔（改之前先備份）。
每次送給模型的完整內容和回答，都記在對話線的 請求紀錄.jsonl（沒有用對話線時記在 logs\\requests\\）。

用法（先啟動伺服器，然後在 F:\\moe 底下執行）：
  python agents_team\\team.py "我該不該把一半存款拿去買 0050？"
  python agents_team\\team.py "問題" --members vera,nora    # Luna 只能從這幾個人裡分派
  python agents_team\\team.py "問題" --model qwen3.6
  python agents_team\\team.py "幫我想一個能自己做的賺錢方式" --task --rounds 3
  python agents_team\\team.py "目標" --task --rounds 0 --minutes 60   # 不限輪數，討論 60 分鐘
  python agents_team\\team.py "問題" --thread new                     # 開新對話線，會記住重點
  python agents_team\\team.py "接著問" --thread 20261217-140000       # 接著同一條對話線問

討論紀錄存在 logs\\team-日期時間.md。

控制頁面（control_server.py）也是 import 這個檔案，呼叫 run_team()。
它會一個人講完就交出一筆結果，頁面可以邊跑邊顯示。任務模式呼叫 run_task()，用法相同。

只用 Python 標準函式庫。
"""

import argparse
import json
import re
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path

import memory

TEAM_DIR = Path(__file__).resolve().parent
LOGS_DIR = TEAM_DIR.parent / "logs"

# 工具放在 F:\moe\mcp\logic（純邏輯，之後的 MCP server 也包同一份）
sys.path.insert(0, str(TEAM_DIR.parent / "mcp"))
from logic.market_data import tools as market_tools          # noqa: E402
from logic.shared.tool_call import call_tool, schemas        # noqa: E402
from logic.time_and_math import tools as time_math_tools     # noqa: E402
from logic.web import tools as web_tools                     # noqa: E402
from logic.workspace import tools as workspace_tools         # noqa: E402
from logic.web_crawler import tools as crawler_tools         # noqa: E402
from logic.github_trending import tools as github_tools      # noqa: E402
from logic.qr_code import tools as qr_tools                  # noqa: E402
from logic.clipboard import tools as clipboard_tools         # noqa: E402
from logic.fishing_conditions import tools as fishing_tools  # noqa: E402

# 誰可以用哪些工具。沒有數量上限（2026-12-17 拿掉原本「最多 6 個」的假設）：
# 真正會出錯的是功能相近的工具互相搞混，要靠實測來看，不是靠數量
READ_FILE = [t for t in workspace_tools.TOOLS if t["name"] == "read_workspace_file"]
MEMBER_TOOLS = {
    "nora": [t for t in market_tools.TOOLS if t["name"] in market_tools.AGENT_TOOLS]
            + [t for t in time_math_tools.TOOLS if t["name"] == "calculate"]
            + web_tools.TOOLS[:2],                          # 搜尋、讀網頁：查新聞、除息日這類市場工具查不到的
    "ada": web_tools.TOOLS[:2] + workspace_tools.TOOLS      # 搜尋、讀網頁＋專用資料夾的寫入、列出、讀取
           + qr_tools.TOOLS + clipboard_tools.TOOLS + fishing_tools.TOOLS,   # 做出東西、放剪貼簿、排釣魚行程
    "sophia": web_tools.TOOLS + crawler_tools.TOOLS + READ_FILE,   # 搜尋、讀網頁、RSS、爬網站＋讀爬下來的全文
    "emma": web_tools.TOOLS[:2] + github_tools.TOOLS,       # 搜尋、讀網頁＋GitHub 趨勢找靈感
    "rhea": web_tools.TOOLS[:2],
    "vera": [t for t in market_tools.TOOLS if t["name"] == "get_price_history"]   # 最大回撤、波動率
            + [t for t in time_math_tools.TOOLS if t["name"] == "calculate"],      # 把最壞情況算成金額（2026-12-18）
}
# 工具的中文短名：Luna 的分派名單和控制頁面都用這份
TOOL_LABELS = {
    "get_stock_quote": "股票報價", "get_price_history": "歷史價格", "get_market_index": "大盤指數",
    "get_crypto_quote": "加密貨幣", "get_exchange_rate": "匯率", "calculate": "計算機",
    "get_valuation": "估值", "get_current_time": "時間",
    "web_search": "搜尋", "read_webpage": "讀網頁", "read_rss": "讀 RSS", "crawl_website": "爬網站",
    "write_workspace_file": "存檔", "list_workspace_files": "看資料夾", "read_workspace_file": "讀檔",
    "create_qr_code": "做 QR code", "read_clipboard": "讀剪貼簿", "write_clipboard": "放進剪貼簿",
    "get_sea_conditions": "海況", "get_sun_times": "日出日落", "search_fishing_knowledge": "釣魚知識",
    "get_github_trending": "GitHub 趨勢", "get_ip_info": "IP 查詢",
}


def tools_line(member: str) -> str:
    """某個人能用的工具，用中文短名列出；沒有工具就說沒有。"""
    names = [TOOL_LABELS.get(t["name"], t["name"]) for t in MEMBER_TOOLS.get(member, [])]
    return "、".join(names) if names else "沒有工具"


MAX_TOOL_ROUNDS = 4                  # 一個人最多來回查幾輪資料，避免一直查下去
NO_DATA_LIMIT = 3                    # 查了幾次都沒資料就停手，照實說查不到

# Luna 可以分派的成員（也是頁面上的排列順序）。實際發言順序由 Luna 每次決定。
ORDER = ["emma", "ada", "sophia", "nora", "vera", "rhea"]
NAMES = {"luna": "Luna", "sophia": "Sophia", "ada": "Ada",
         "nora": "Nora", "vera": "Vera", "emma": "Emma", "rhea": "Rhea", "clio": "Clio"}
# 回答的隨機程度，沒列的人用 0.7。Emma 調高，點子比較敢跳；Clio 調低，記憶要穩。
TEMPERATURE = {"emma": 1.0, "clio": 0.2}
ROLES = {"luna": "管理", "sophia": "思考", "ada": "實作",
         "nora": "驗證", "vera": "把關", "emma": "創新", "rhea": "反對", "clio": "紀錄"}


def load_persona(member: str) -> str:
    return next(TEAM_DIR.glob(f"*_{member}.md")).read_text(encoding="utf-8")


def load_field(member: str, field: str) -> str:
    """讀出人設檔裡 `- **欄位**：內容` 這一行，例如職位、做什麼。"""
    found = re.search(rf"\*\*{field}\*\*：(.+)", load_persona(member))
    return found.group(1).strip() if found else ""


def load_title(member: str) -> str:
    return load_field(member, "職位")


def load_prompt(member: str) -> str:
    """讀出某個成員的 System Prompt，並接上共同守則。"""
    persona = load_persona(member)
    block = re.search(r"```text\n(.*?)```", persona, re.S).group(1).strip()
    rules = (TEAM_DIR / "shared_rules.md").read_text(encoding="utf-8")
    rules = "\n".join(line for line in rules.splitlines() if re.match(r"\d+\.", line))
    return f"{block}\n\n全體成員共同守則：\n{rules}"


# 每次請求的完整紀錄寫到哪裡。run_with_memory() 會換成對話線的 請求紀錄.jsonl。
# 一次只跑一場（控制頁有鎖），所以用一個全域變數就夠。
REQUEST_LOG: Path | None = None


def log_request(who: str, model: str, messages: list, extra: dict, reply: dict | None, seconds: float, error=""):
    """記下這次送了什麼、模型回了什麼。模型的思考模式是關的（--reasoning-budget 0），所以回答就是全部。"""
    path = REQUEST_LOG or LOGS_DIR / "requests" / f"{datetime.now():%Y%m%d}.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    rec = {"time": datetime.now().isoformat(timespec="seconds"), "who": who, "model": model,
           "seconds": round(seconds, 1), "messages": messages,
           "options": {k: v for k, v in extra.items() if k != "tools"},
           "tools": [t["function"]["name"] for t in extra.get("tools", [])], "reply": reply}
    if error:
        rec["error"] = error
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")


def chat(base_url: str, model: str, messages: list, timeout: int, who: str = "", **extra) -> dict:
    """送出一次聊天請求，回傳模型的 message。extra 會直接加進請求（例如限定 JSON 格式、工具）。
    who 是誰在講話（例如 nora、luna-分派），只用在請求紀錄。"""
    payload = {"model": model, "messages": messages, "max_tokens": 800, "temperature": 0.7, **extra}
    req = urllib.request.Request(
        f"{base_url.rstrip('/')}/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", "Authorization": "Bearer local"},
    )
    start = time.time()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            reply = json.load(resp)["choices"][0]["message"]
    except Exception as e:
        detail = f"{type(e).__name__}: {e}"
        if isinstance(e, urllib.error.HTTPError):          # 伺服器回錯誤時，把它說的原因也記下來
            detail += " " + e.read()[:500].decode("utf-8", "replace")
        log_request(who, model, messages, extra, None, time.time() - start, detail)
        raise
    log_request(who, model, messages, extra, reply, time.time() - start)
    return reply


def ask(base_url: str, model: str, system: str, user: str, timeout: int, who: str = "", **extra) -> str:
    """一問一答，回傳回答文字。"""
    messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
    return (chat(base_url, model, messages, timeout, who, **extra).get("content") or "").strip()


def ask_with_tools(base_url: str, model: str, system: str, user: str, timeout: int,
                   tools: list, caller: str, **extra) -> tuple[str, list]:
    """可以查資料的一問一答：模型要求呼叫工具 → 執行 → 把結果送回去 → … 直到給出回答。
    回傳 (回答, 這次的工具呼叫紀錄)。
    兩種情況會叫她停手、直接回答（不再給工具）：
      - 查了 NO_DATA_LIMIT 次都沒資料：照實說「查了 N 次都沒有找到」，不要硬撐（2026-12-17 使用者要求）
      - 查了 MAX_TOOL_ROUNDS 輪：用已經查到的資料回答"""
    messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
    calls, misses = [], 0
    extra.setdefault("max_tokens", 1500)        # 存檔這類工具的參數可能很長，800 會被截斷
    for rnd in range(MAX_TOOL_ROUNDS + 1):
        stop = rnd == MAX_TOOL_ROUNDS or misses >= NO_DATA_LIMIT
        if stop:
            messages.append({"role": "user", "content": (
                f"你已經查了 {misses} 次都沒有找到資料。不要再查了，先照實說「我查了 {misses} 次都沒有找到資料」，"
                "再用已經查到的內容回答，查不到的部分不要猜。" if misses >= NO_DATA_LIMIT else
                "查資料的次數用完了。不要再查，直接用上面已經查到的資料回答；還沒查到的部分照實說沒查到。")})
        msg = chat(base_url, model, messages, timeout, caller, tools=schemas(tools),
                   tool_choice="none" if stop else "auto", parallel_tool_calls=True, **extra)
        requested = [] if stop else (msg.get("tool_calls") or [])
        if not requested:
            text = strip_tool_calls(msg.get("content") or "")
            if not text and calls:                       # 只想繼續查、沒寫回答：不給工具再問一次
                text = strip_tool_calls(chat(base_url, model, messages, timeout, caller, **extra).get("content") or "")
            return text or "（查了資料，但沒有整理出回答）", calls
        # 參數被截斷（不是完整的 JSON）時：不執行，也不能原樣送回去——llama-server 解析不了會回 HTTP 500
        # （2026-12-17 Ada 存檔寫到一半被截斷，整場會議中斷）
        broken = set()
        for c in requested:
            fn = c.setdefault("function", {})
            try:
                json.loads(fn.get("arguments") or "{}")
            except ValueError:
                broken.add(c.get("id", ""))
                fn["arguments"] = "{}"
        messages.append({"role": "assistant", "content": msg.get("content") or "", "tool_calls": requested})
        for c in requested:
            fn = c.get("function") or {}
            if c.get("id", "") in broken:
                messages.append({"role": "tool", "tool_call_id": c.get("id", ""),
                                 "content": "參數不完整（內容太長，寫到一半被截斷），這次沒有執行。內容很長就分成幾次寫，或只在回答裡寫重點。"})
                continue
            record = call_tool(tools, fn.get("name", ""), fn.get("arguments") or "{}", caller)
            calls.append(record)
            misses += found_nothing(record)
            messages.append({"role": "tool", "tool_call_id": c.get("id", ""), "content": record["result"]})
    return "（查了太多次資料，沒有給出回答）", calls


def found_nothing(record: dict) -> bool:
    """這次查詢有沒有落空：工具出錯、搜尋沒結果、代碼查不到。"""
    if not record["ok"]:
        return True
    result = record["result"]
    first = result.split("\n", 1)[0]
    # 只認工具自己寫的固定字句（網頁內文裡的「找不到」不算）
    return (any(m in first for m in ("沒有結果", "沒有可讀的文字", "讀不出文章清單", "沒有文章", "找不到「"))
            or "：查不到（" in result)


def strip_tool_calls(text: str) -> str:
    """模型不能再用工具時，偶爾還是會把想呼叫的工具寫成 <tool_call>…</tool_call> 文字，要清掉。"""
    text = re.sub(r"<tool_call>.*?</tool_call>", "", text, flags=re.S)
    return re.sub(r"<tool_call>.*", "", text, flags=re.S).strip()


def today_line() -> str:
    now = datetime.now()
    return f"今天是 {now:%Y-%m-%d}（星期{'一二三四五六日'[now.weekday()]}），台灣時間 {now:%H:%M}。"


def memory_block(mem: str) -> str:
    """給團隊看的記憶。空的就不放。"""
    if not mem:
        return ""
    return ("這條對話線之前的重點（紀錄助理 Clio 整理）：\n" + mem + "\n"
            "只用跟這一題有關的。裡面是當時說過的話，可能已經變了；需要最新數字就重新查。")


def plan_team(question: str, pool: list[str], model: str, base_url: str, timeout: int, hint: str = "",
              mem: str = ""):
    """分派階段：Luna 決定請誰、照什麼順序、各做什麼。回傳 (理由, [(成員, 任務), ...])。
    用 JSON schema 限定格式，成員只能從 pool 裡選；萬一還是讀不出來，就改用預設順序。"""
    roster = "\n".join(f"- {m}：{NAMES[m]}（{load_title(m)}），{load_field(m, '做什麼')}。工具：{tools_line(m)}"
                       for m in pool)
    user = (f"{today_line()}\n\n" + (memory_block(mem) + "\n\n" if mem else "") +
            f"使用者的問題：\n{question}\n\n可以分派的成員（member 欄位填冒號前的英文代號）：\n{roster}\n\n"
            "現在是分派階段，先不要回答問題。決定要請哪些人、照什麼順序回答，"
            "給每個人一句具體任務。只找這個問題真正需要的人，至少 1 人。")
    if hint:
        user += f"\n\n{hint}"
    schema = {
        "type": "object",
        "properties": {
            "reason": {"type": "string"},
            "plan": {"type": "array", "minItems": 1, "maxItems": len(pool), "items": {
                "type": "object",
                "properties": {"member": {"type": "string", "enum": pool}, "task": {"type": "string"}},
                "required": ["member", "task"]}},
        },
        "required": ["reason", "plan"],
    }
    text = ask(base_url, model, load_prompt("luna"), user, timeout, "luna-分派", max_tokens=500,
               response_format={"type": "json_schema", "json_schema": {"name": "plan", "schema": schema}})
    try:
        data = json.loads(text)
        plan, seen = [], set()
        for item in data["plan"]:
            m, task = item["member"], item["task"].strip()
            if m in pool and m not in seen:
                plan.append((m, task))
                seen.add(m)
        if plan:
            return data.get("reason", "").strip(), plan
    except (ValueError, KeyError, TypeError, AttributeError):
        pass
    return "（分派結果讀不出來，改用預設順序）", [(m, "從你負責的角度回答。") for m in pool]


def build_user_message(question: str, said: list[tuple[str, str]], task: str | None, mem: str = "") -> str:
    """把記憶、問題、前面成員的發言、這一輪的任務組成要送出的內容。task 是 None 代表 Luna 彙整。"""
    parts = [today_line()] + ([memory_block(mem)] if mem else []) + [f"使用者的問題：\n{question}"]
    if said:
        parts.append("團隊成員目前的發言：\n\n" +
                     "\n\n".join(f"【{NAMES[m]}】\n{text}" for m, text in said))
    if task is None:
        who = "、".join(NAMES[m] for m, _ in said)
        parts.append(f"這次你請了 {who} 發言。現在是彙整階段，請彙整以上意見。")
    else:
        parts.append(f"Luna 交給你的任務：{task}\n\n輪到你了，只從你負責的角度回答。")
    return "\n\n".join(parts)


def run_team(question: str, members=None, model="qwen4",
             base_url="http://127.0.0.1:8080/v1", timeout=300, hint="", should_stop=None, mem=""):
    """Luna 分派 → 被分派的人依序發言 → Luna 彙整。一次只送一個請求。
    should_stop：每個人開口前會問一次，回傳 True 就跳過剩下的人（連彙整也不做），交給呼叫的人收尾。
    每完成一步就 yield 一筆 {"kind", "member", "name", "text", "seconds", ...}：
      kind = "plan"（Luna 分派，多一個 plan 欄位）、"answer"（成員回答，多一個 task 欄位）、"summary"（Luna 彙整）
    members 是 Luna 可以分派的人，不給就是除了 Luna 以外的六人。hint 是只給分派階段看的額外指示。"""
    pool = [m for m in ORDER if members is None or m in members]

    start = time.time()
    reason, plan = plan_team(question, pool, model, base_url, timeout, hint, mem)
    lines = [f"{i}. {NAMES[m]}：{task}" for i, (m, task) in enumerate(plan, 1)]
    yield {"kind": "plan", "member": "luna", "name": NAMES["luna"],
           "text": (reason + "\n\n" if reason else "") + "\n".join(lines),
           "plan": [{"member": m, "name": NAMES[m], "task": t} for m, t in plan],
           "seconds": round(time.time() - start, 1)}

    said = []
    for member, task in plan + [("luna", None)]:
        if should_stop and should_stop():
            return
        start = time.time()
        system, user = load_prompt(member), build_user_message(question, said, task, mem)
        temperature = TEMPERATURE.get(member, 0.7)
        calls = []
        if task is not None and member in MEMBER_TOOLS:
            text, calls = ask_with_tools(base_url, model, system, user, timeout, MEMBER_TOOLS[member],
                                         caller=member, temperature=temperature)
        else:
            text = ask(base_url, model, system, user, timeout, "luna-彙整" if task is None else member,
                       temperature=temperature)
        said.append((member, text))
        yield {"kind": "summary" if task is None else "answer", "member": member,
               "name": NAMES[member], "text": text, "task": task, "tools": calls,
               "seconds": round(time.time() - start, 1)}


VERDICTS = ["可行", "再改", "換方向"]


def limit(rounds) -> str:
    return f"（最多 {rounds} 輪）" if rounds else ""


def judge(goal: str, summary: str, round_no: int, rounds: int, model: str, base_url: str, timeout: int):
    """判斷階段：Luna 看這一輪的彙整，決定可行／再改／換方向。回傳 (判斷, 理由, 下一輪要解決的事)。"""
    user = (f"任務目標：\n{goal}\n\n第 {round_no} 輪{limit(rounds)}的彙整：\n{summary}\n\n"
            "現在是判斷階段，判斷這個方案能不能交給使用者：\n"
            "- 可行：三個條件都要有。① 在使用者的限制內、第一步馬上能做；"
            "② 這一步能低成本測出 Rhea（或其他人）提出的最強反對；"
            "③ 第一步寫清楚怎麼判讀結果：什麼結果就繼續、什麼結果就放棄。\n"
            "- 再改：方向對，但少了上面任何一個條件，或還有缺口要補。\n"
            "- 換方向：前提不成立，或風險超過使用者能承受的。\n"
            "只有使用者才知道的資訊（地區、工時、人脈等）不算缺口，照合理假設判斷。\n"
            "reason 寫一句理由；next 用一兩句寫下一輪要解決的事（可行就留空）。")
    schema = {
        "type": "object",
        # maxLength 讓模型寫不長，JSON 就不會被 max_tokens 截斷
        "properties": {"verdict": {"type": "string", "enum": VERDICTS},
                       "reason": {"type": "string", "maxLength": 120},
                       "next": {"type": "string", "maxLength": 150}},
        "required": ["verdict", "reason", "next"],
    }
    text = ask(base_url, model, load_prompt("luna"), user, timeout, "luna-判斷", max_tokens=600,
               response_format={"type": "json_schema", "json_schema": {"name": "verdict", "schema": schema}})
    try:
        data = json.loads(text)
        if data["verdict"] in VERDICTS:
            return data["verdict"], data["reason"].strip(), data["next"].strip()
    except (ValueError, KeyError, TypeError, AttributeError):
        pass
    found = re.search(r'"verdict"\s*:\s*"(可行|再改|換方向)"', text)     # JSON 壞了，至少救回判斷
    if found:
        return found.group(1), "（理由沒有完整讀出來）", ""
    return "再改", "（判斷結果讀不出來，當作再改）", ""


def history_lines(history: list) -> str:
    return "\n".join(f"- 第 {i} 輪：{v}。{why}" + (f" 這一輪要解決：{nxt}" if nxt else "")
                     for i, (v, why, nxt) in enumerate(history, 1))


def task_question(goal: str, round_no: int, rounds, history: list, last_summary: str) -> str:
    """任務模式每一輪交給團隊的內容：目標 + 前幾輪的判斷 + 上一輪的彙整。"""
    parts = [f"任務目標：\n{goal}", f"現在是第 {round_no} 輪{limit(rounds)}。"]
    if history:
        parts.append("前幾輪 Luna 的判斷：\n" + history_lines(history))
        parts.append(f"上一輪的彙整：\n{last_summary}")
        parts.append("在上一輪的基礎上修正；上一輪判斷「換方向」就提出不同的方案。不要重複被否決的做法。")
    return "\n\n".join(parts)


def wrap_up(goal: str, why_end: str, history: list, last_summary: str, partial: list,
            model: str, base_url: str, timeout: int) -> str:
    """結尾統合：時間到或被停止時，Luna 看整場的判斷、最後的彙整和還沒彙整的發言，交出結論。"""
    parts = [f"任務目標：\n{goal}", f"{why_end}，任務要結束了。"]
    if history:
        parts.append("每一輪你的判斷：\n" + history_lines(history))
    if last_summary:
        parts.append(f"最後一次的彙整：\n{last_summary}")
    if partial:
        parts.append("最後一輪還沒彙整的發言：\n\n" + "\n\n".join(f"【{NAMES[m]}】\n{t}" for m, t in partial))
    parts.append("現在是結尾統合，整理整場任務，不要再提新點子。照這個格式回答：\n"
                 "1. 最好的方案：\n2. 試過但否決的方向：（每個寫一句原因）\n"
                 "3. 還沒解決的反對：\n4. 可以先做的一步：\n5. 請你決定：")
    return ask(base_url, model, load_prompt("luna"), "\n\n".join(parts), timeout, "luna-結尾統合")


def run_task(goal: str, members=None, model="qwen4", base_url="http://127.0.0.1:8080/v1",
             timeout=300, rounds=3, minutes=None, stop_event=None, mem=""):
    """任務模式：一輪一輪跑 run_team()，每輪後 Luna 判斷。哪個先到就停：
      - Luna 判斷「可行」
      - 到達 rounds 輪（None = 不限輪數）
      - 到達 minutes 分鐘，或 stop_event 被設定（例如按了「停止」）：
        正在講的人講完，這一輪剩下的人跳過，Luna 做結尾統合
    yield 的內容和 run_team() 一樣，多一個 round 欄位；每輪最後多一筆 kind = "verdict"，
    提早結束時最後一筆是 kind = "final"。last = True 代表任務結束。"""
    if not rounds and not minutes:
        raise ValueError("輪數和時間至少要設一個上限")
    pool = [m for m in ORDER if members is None or m in members]
    hint = ("這是任務模式：這一輪要有人提出或修正一個具體方案"
            + ("，並請 Rhea 挑戰它" if "rhea" in pool else "") + "。")
    deadline = time.time() + minutes * 60 if minutes else None

    def over() -> bool:
        return bool((deadline and time.time() >= deadline) or (stop_event and stop_event.is_set()))

    history, last_summary, partial = [], "", []
    r = 0
    while not rounds or r < rounds:
        if over():
            break
        r += 1
        question = task_question(goal, r, rounds, history, last_summary)
        partial, summarized = [], False
        for turn in run_team(question, pool, model, base_url, timeout, hint, should_stop=over, mem=mem):
            turn["round"] = r
            if turn["kind"] == "summary":
                last_summary, partial, summarized = turn["text"], [], True
            elif turn["kind"] == "answer":
                partial.append((turn["member"], turn["text"]))
            yield turn
        if not summarized or over():
            break

        start = time.time()
        verdict, why, nxt = judge(goal, last_summary, r, rounds, model, base_url, timeout)
        history.append((verdict, why, nxt))
        last = verdict == "可行" or r == rounds
        text = f"判斷：{verdict}\n理由：{why}"
        if not last and nxt:
            text += f"\n下一輪：{nxt}"
        if last and verdict != "可行":
            text += f"\n\n已到 {rounds} 輪上限，上面的彙整是目前最好的版本。"
        yield {"kind": "verdict", "member": "luna", "name": NAMES["luna"], "text": text,
               "verdict": verdict, "round": r, "last": last, "seconds": round(time.time() - start, 1)}
        if last:
            return

    # 時間到或被停止
    if not (history or last_summary or partial):
        return                                  # 還沒有人講過話，沒東西可以統合
    why_end = "使用者按了停止" if stop_event and stop_event.is_set() else f"{minutes:g} 分鐘的時間到了"
    start = time.time()
    text = wrap_up(goal, why_end, history, last_summary, partial, model, base_url, timeout)
    yield {"kind": "final", "member": "luna", "name": NAMES["luna"], "text": text, "reason": why_end,
           "round": r, "last": True, "seconds": round(time.time() - start, 1)}


# ── 對話線記憶：Luna 彙整完，Clio 交出改動清單 ─────────────────
def discussion_for_record(turns: list[dict]) -> str:
    """給 Clio 看的這次討論。任務模式只給最後一輪（加上判斷或結尾統合），不然太長。"""
    last_round = max((t.get("round") or 0 for t in turns), default=0)
    picked = [t for t in turns if t["kind"] != "plan" and (t.get("round") or 0) == last_round]
    return "\n\n".join(f"【{t['name']}{'（彙整）' if t['kind'] == 'summary' else ''}】\n{t['text']}" for t in picked)


def record(question: str, turns: list[dict], mem: str, model: str, base_url: str, timeout: int) -> list:
    """Clio 讀目前的記憶和這次的討論，交出改動清單（新增／修改／刪除）。讀不出來就當作沒有要改的。"""
    user = (f"{today_line()}\n\n目前的記憶：\n{mem or '（還沒有任何記憶）'}\n\n"
            f"使用者這次的問題：\n{question}\n\n這次的討論：\n\n{discussion_for_record(turns)}\n\n"
            "現在交出改動清單。update 和 delete 的 id 填記憶裡方括號的編號；add 不用填 id。")
    schema = {
        "type": "object",
        "properties": {"changes": {"type": "array", "maxItems": memory.MAX_CHANGES, "items": {
            "type": "object",
            "properties": {"action": {"type": "string", "enum": ["add", "update", "delete"]},
                           "topic": {"type": "string", "maxLength": memory.MAX_TOPIC},
                           "id": {"type": "integer"},
                           "text": {"type": "string", "maxLength": memory.MAX_TEXT},
                           "reason": {"type": "string", "maxLength": 80}},
            "required": ["action", "topic"]}}},     # 主題必填：12/17 實測沒填時全被丟進「其他」
        "required": ["changes"],
    }
    text = ask(base_url, model, load_prompt("clio"), user, timeout, "clio", max_tokens=700,
               temperature=TEMPERATURE["clio"],
               response_format={"type": "json_schema", "json_schema": {"name": "changes", "schema": schema}})
    try:
        changes = json.loads(text)["changes"]
        return changes if isinstance(changes, list) else []
    except (ValueError, KeyError, TypeError):
        return []


def run_with_memory(thread_id: str, question: str, task: bool = False, members=None, model="qwen4",
                    base_url="http://127.0.0.1:8080/v1", timeout=300, rounds=3, minutes=None, stop_event=None):
    """接著某條對話線討論：帶著記憶跑 run_team()（或任務模式 run_task()），討論完由 Clio 更新記憶。
    yield 的內容和 run_team()／run_task() 一樣，最後多一筆 kind = "memory"（Clio 改了什麼）。
    這一場送給模型的所有請求都記在這條對話線的 請求紀錄.jsonl。"""
    global REQUEST_LOG
    REQUEST_LOG = memory.request_log(thread_id)
    stamp = f"{datetime.now():%Y%m%d-%H%M%S}"
    try:
        mem = memory.memory_text(thread_id)
        steps = (run_task(question, members, model, base_url, timeout, rounds, minutes, stop_event, mem=mem)
                 if task else run_team(question, members, model, base_url, timeout, mem=mem))
        turns = []
        for turn in steps:
            turns.append(turn)
            yield turn
        ends = [t for t in turns if t["kind"] in ("summary", "verdict", "final")]
        if not ends:
            return                                        # 還沒彙整就停了：不更新記憶
        conclusion = "\n\n".join(t["text"] for t in ends[-2:]) if task else ends[-1]["text"]
        meeting = f"team-{stamp}.md"
        start = time.time()
        try:
            done = memory.apply_changes(thread_id, record(question, turns, mem, model, base_url, timeout),
                                        question, meeting)
        except (urllib.error.URLError, TimeoutError) as e:
            done = [f"這次沒有更新記憶：{e}"]
        memory.add_exchange(thread_id, question, "task" if task else "single", conclusion, meeting)
        thread = memory.info(thread_id)
        text = "\n".join(done) if any(not d.startswith("略過") for d in done) else "這次沒有新的重點要記。"
        if thread["warn"]:
            text += f"\n\n記憶已經 {thread['chars']:,} 字，覺得太雜可以開新對話線。"
        yield {"kind": "memory", "member": "clio", "name": NAMES["clio"], "text": text, "stamp": stamp,
               "chars": thread["chars"], "seconds": round(time.time() - start, 1)}
    finally:
        REQUEST_LOG = None


def heading(turn: dict) -> str:
    step = {"plan": "・分派", "summary": "・彙整", "verdict": "・判斷", "final": "・結尾統合",
            "memory": "・更新記憶"}.get(turn.get("kind"), "")
    rnd = f"第 {turn['round']} 輪・" if turn.get("round") and turn.get("kind") != "final" else ""
    return f"## {rnd}{turn['name']}{step}（{turn['seconds']} 秒）"


def save_log(question: str, model: str, turns: list[dict], task: bool = False) -> Path:
    """把一次討論（或任務）存成 logs\\team-日期時間.md，回傳檔案路徑。
    有對話線時，檔名用 Clio 那一筆的時間，修改紀錄裡寫的會議檔名才對得上。"""
    lines = [f"# 團隊{'任務' if task else '討論'} {datetime.now():%Y-%m-%d %H:%M}", "",
             f"**{'目標' if task else '問題'}**：{question}", "", f"模型：{model}", ""]
    for t in turns:
        lines.append(f"{heading(t)}\n\n{t['text']}\n")
        if t.get("tools"):                    # 查了哪些資料（完整結果在 logs\mcp\tool_calls\）
            lines.append("查詢紀錄：\n" + "\n".join(
                f"- {c['name']}({json.dumps(c['args'], ensure_ascii=False)})"
                f"{'' if c['ok'] else '（失敗）'} → {c['result'].splitlines()[0][:80]}" for c in t["tools"]) + "\n")
    LOGS_DIR.mkdir(exist_ok=True)
    stamp = next((t["stamp"] for t in turns if t.get("stamp")), f"{datetime.now():%Y%m%d-%H%M%S}")
    path = LOGS_DIR / f"team-{stamp}.md"
    path.write_text("\n".join(lines), encoding="utf-8")
    return path


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser(description="代理人團隊討論")
    p.add_argument("question", help="要問團隊的問題")
    p.add_argument("--members", help="Luna 只能從這幾個人裡分派，逗號分隔，例如 vera,nora")
    p.add_argument("--model", default="qwen4", help="qwen4、qwen4-abl（無審查，不適合投資判斷）或 qwen3.6")
    p.add_argument("--base-url", default="http://127.0.0.1:8080/v1")
    p.add_argument("--timeout", type=int, default=300, help="每個人最多等幾秒（換模型時第一個回答約 40 秒）")
    p.add_argument("--task", action="store_true", help="任務模式：一輪一輪修正，直到 Luna 判斷可行")
    p.add_argument("--rounds", type=int, default=3, help="任務模式最多跑幾輪（1～50，0 = 不限，要搭配 --minutes）")
    p.add_argument("--minutes", type=float, help="任務模式的時間上限（分鐘），時間到由 Luna 做結尾統合")
    p.add_argument("--thread", help="對話線：new 開新的，或填編號接著問（編號見 F:\\agent_memory\\<使用者名稱>\\對話線\\）")
    args = p.parse_args()

    members = None
    if args.members:
        members = [m.strip().lower() for m in args.members.split(",")]
        unknown = [m for m in members if m not in ORDER]
        if unknown:
            sys.exit(f"不認得的成員：{', '.join(unknown)}。可選：{', '.join(ORDER)}")

    if not 0 <= args.rounds <= 50:
        sys.exit("--rounds 要在 0～50 之間")
    if args.rounds == 0 and not args.minutes:
        sys.exit("--rounds 0（不限輪數）要搭配 --minutes")
    if args.thread:
        thread = memory.new_thread(args.question) if args.thread == "new" else args.thread
        if not memory.exists(thread):
            sys.exit(f"找不到對話線 {thread}")
        print(f"對話線：{thread}\n", flush=True)
        steps = run_with_memory(thread, args.question, args.task, members, args.model, args.base_url,
                                args.timeout, args.rounds or None, args.minutes)
    elif args.task:
        steps = run_task(args.question, members, args.model, args.base_url, args.timeout,
                         args.rounds or None, args.minutes)
    else:
        steps = run_team(args.question, members, args.model, args.base_url, args.timeout)

    turns = []
    try:
        for turn in steps:
            print(f"{heading(turn)}\n\n{turn['text']}\n", flush=True)
            turns.append(turn)
    except urllib.error.HTTPError as e:
        sys.exit(f"模型伺服器回了錯誤（HTTP {e.code}），完整內容在請求紀錄裡")
    except urllib.error.URLError as e:
        sys.exit(f"連不到 {args.base_url}（{e.reason}）。先執行 .\\scripts\\start-server.ps1")
    except TimeoutError:
        sys.exit(f"超過 {args.timeout} 秒沒有回答，可以用 --timeout 加長")
    finally:
        if turns:                             # 至少有一個人講完才存
            print(f"紀錄：{save_log(args.question, args.model, turns, args.task)}")


if __name__ == "__main__":
    main()
