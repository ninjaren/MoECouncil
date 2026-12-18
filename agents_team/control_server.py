"""
control_server.py — 七人團隊的控制頁面

啟動（先開 llama-server，然後在 F:\\moe 底下執行）：
  python agents_team\\control_server.py
再用瀏覽器開 http://127.0.0.1:8090

- 只聽 127.0.0.1，別台電腦連不進來。
- 一次只跑一場討論，成員也是一個講完才換下一個，避免資源不夠。
- 按「停止」會等目前這個人講完再停（她講到一半的內容不會浪費）。
- 「任務」模式會一輪一輪修正，直到 Luna 判斷可行、到達輪數上限或時間上限。
  時間到或按「停止」時，正在講的人講完，Luna 做結尾統合。
- 每場討論和指令列版本一樣，存在 logs\\team-日期時間.md。
- 對話線：每場討論都屬於一條對話線，記憶跟著對話線走（見 memory.py）。
  左欄可以開新對話線，或切回以前的對話線接著問；按對話線右邊的 × 可以刪除
  （搬到 F:\\agent_memory\\<使用者>\\已刪除\\，還救得回來）。

只用 Python 標準函式庫。
"""

import json
import sys
import threading
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

import memory
import team

PORT = 8090
BASE_URL = "http://127.0.0.1:8080/v1"
# warn：選到時頁面顯示的提醒。qwen4-abl 實測會替高風險投資決定背書（見 README「切換模型」）
MODELS = [
    {"id": "qwen4", "label": "qwen4（原版）", "warn": ""},
    {"id": "qwen4-abl", "label": "qwen4-abl（無審查）",
     "warn": "無審查版會替高風險決定背書，不適合拿來做投資判斷。"},
    {"id": "qwen3.6", "label": "qwen3.6（備用）", "warn": ""},
]
MODEL_IDS = [m["id"] for m in MODELS]
PICS_DIR = team.TEAM_DIR.parent / "agents_PICS"
PAGE = team.TEAM_DIR / "control.html"
IMAGE_TYPES = {".jpeg": "image/jpeg", ".jpg": "image/jpeg", ".png": "image/png"}

busy = threading.Lock()                 # 正在討論時鎖住，第二場會被擋下
stop = threading.Event()                # 按下「停止」


def server_status() -> dict:
    """問 llama-server 有沒有開、目前載入哪個模型。"""
    try:
        with urllib.request.urlopen(f"{BASE_URL}/models", timeout=3) as resp:
            data = json.load(resp)["data"]
        loaded = [m["id"] for m in data if m.get("status", {}).get("value") == "loaded"]
        return {"server": True, "loaded": loaded}
    except (urllib.error.URLError, TimeoutError, KeyError, ValueError):
        return {"server": False, "loaded": []}


class Handler(BaseHTTPRequestHandler):
    def reply(self, code: int, body, ctype="application/json; charset=utf-8"):
        if not isinstance(body, bytes):
            body = json.dumps(body, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def line(self, obj: dict):
        """串流回應的一行（一行一個 JSON）。"""
        self.wfile.write((json.dumps(obj, ensure_ascii=False) + "\n").encode("utf-8"))

    def do_GET(self):
        if self.path == "/":
            self.reply(200, PAGE.read_bytes(), "text/html; charset=utf-8")
        elif self.path == "/api/team":
            members = [{"key": m, "name": team.NAMES[m], "role": team.ROLES[m], "title": team.load_title(m),
                        "photo": "/pics/" + next(PICS_DIR.glob(f"*_{m}.*")).name,
                        "tools": [t["name"] for t in team.MEMBER_TOOLS.get(m, [])]}
                       for m in team.ORDER + ["luna", "clio"]]
            self.reply(200, {"members": members, "models": MODELS, "tool_labels": team.TOOL_LABELS})
        elif self.path == "/api/threads":
            self.reply(200, {"threads": memory.list_threads()})
        elif self.path.startswith("/api/thread?"):
            thread = (parse_qs(urlsplit(self.path).query).get("id") or [""])[0]
            if not memory.exists(thread):
                return self.reply(404, {"error": "沒有這條對話線"})
            self.reply(200, {**memory.info(thread), "history": memory.history(thread),
                             "memory": memory.memory_text(thread)})
        elif self.path == "/api/status":
            self.reply(200, {**server_status(), "busy": busy.locked()})
        elif self.path.startswith("/pics/"):
            file = PICS_DIR / Path(unquote(self.path[len("/pics/"):])).name
            if file.is_file() and file.suffix.lower() in IMAGE_TYPES:
                self.reply(200, file.read_bytes(), IMAGE_TYPES[file.suffix.lower()])
            else:
                self.reply(404, {"error": "沒有這張圖"})
        else:
            self.reply(404, {"error": "沒有這個網址"})

    def do_POST(self):
        if self.path == "/api/stop":
            stop.set()
            self.reply(200, {"ok": True})
        elif self.path == "/api/run":
            self.run_discussion()
        elif self.path == "/api/thread/delete":
            self.delete_thread()
        else:
            self.reply(404, {"error": "沒有這個網址"})

    def delete_thread(self):
        """刪除對話線：搬到 已刪除\\（見 memory.delete_thread），不是永久刪除。
        只收 application/json：別的網站用表單偷送過來時，瀏覽器會先問過我們，這裡不回答就送不進來。"""
        if not self.headers.get("Content-Type", "").startswith("application/json"):
            return self.reply(415, {"error": "格式不對"})
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
        thread = body.get("id") or ""
        if not memory.exists(thread):
            return self.reply(404, {"error": "沒有這條對話線"})
        if not busy.acquire(blocking=False):     # 討論中可能正在寫這條對話線，等結束再刪
            return self.reply(409, {"error": "團隊正在討論中，等這一場結束再刪"})
        try:
            target = memory.delete_thread(thread, team.LOGS_DIR)
            self.reply(200, {"ok": True, "moved_to": str(target)})
        except OSError as e:
            self.reply(500, {"error": f"刪除失敗：{e}"})
        finally:
            busy.release()

    def run_discussion(self):
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
        question = (body.get("question") or "").strip()
        members = [m for m in body.get("members", []) if m in team.ORDER]
        model = body.get("model") if body.get("model") in MODEL_IDS else MODEL_IDS[0]
        if not question:
            return self.reply(400, {"error": "請先輸入問題"})
        if not members:
            return self.reply(400, {"error": "至少要選一位成員給 Luna 分派"})
        task = body.get("mode") == "task"
        try:
            rounds = min(max(int(body.get("rounds", 3)), 0), 50) or None     # 0 = 不限輪數
            minutes = min(max(float(body.get("minutes") or 0), 0), 120) or None
        except (TypeError, ValueError):
            rounds, minutes = 3, None
        if task and not rounds and not minutes:
            return self.reply(400, {"error": "不限輪數時要設時間上限"})
        if not busy.acquire(blocking=False):
            return self.reply(409, {"error": "團隊正在討論中，等這一場結束再問"})

        stop.clear()
        turns = []
        thread = body.get("thread") or ""
        try:
            self.send_response(200)
            self.send_header("Content-Type", "application/x-ndjson; charset=utf-8")
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            if not memory.exists(thread):                # 還沒有對話線（或已經不在了）：開一條新的
                thread = memory.new_thread(question)
            self.line({"type": "thread", **memory.info(thread)})
            # 任務模式的停止由 run_task 收尾（正在講的人講完，Luna 做結尾統合）
            steps = team.run_with_memory(thread, question, task, members, model, BASE_URL,
                                         rounds=rounds, minutes=minutes, stop_event=stop if task else None)
            for turn in steps:
                turns.append(turn)
                self.line({"type": "turn", **turn})
                if not task and stop.is_set() and turn["kind"] not in ("summary", "memory"):
                    self.line({"type": "stopped"})
                    break
            if task and stop.is_set() and not (turns and turns[-1].get("last")):
                self.line({"type": "stopped"})          # 還沒人講話就按了停止：沒有東西可以統合
        except urllib.error.HTTPError as e:
            self.line({"type": "error", "text": f"模型伺服器回了錯誤（HTTP {e.code}），完整內容在這條對話線的請求紀錄裡"})
        except urllib.error.URLError as e:
            self.line({"type": "error", "text": f"連不到模型伺服器（{e.reason}）。先執行 .\\scripts\\start-server.ps1"})
        except TimeoutError:
            self.line({"type": "error", "text": "模型太久沒有回答（超過 300 秒）"})
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass                                # 頁面關掉了：不再叫下一個人
        finally:
            if turns:
                path = team.save_log(question, model, turns, task)
                try:
                    self.line({"type": "saved", "path": str(path)})
                except OSError:
                    pass
            busy.release()

    def log_message(self, fmt, *args):         # 不要每個請求都印一行
        pass


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    server = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    print(f"控制頁面：http://127.0.0.1:{PORT}（按 Ctrl+C 結束）", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
