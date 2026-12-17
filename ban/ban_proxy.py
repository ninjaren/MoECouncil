# -*- coding: utf-8 -*-
"""
ban_proxy.py — 封鎖轉送程式：放在 llama-server 前面，替每個生成請求加上封鎖清單（logit bias）

為什麼需要它：
    封鎖清單有兩萬多個 token，塞不進 llama-server 的啟動參數，只能每次請求時帶上。
    聊天網頁、VS Code、Python 腳本都不會自己帶，所以在中間加一層轉送程式統一處理。

架構：
    使用者（聊天網頁 / VS Code / Python） → 本程式 127.0.0.1:8080 → llama-server 127.0.0.1:8081
    - 生成文字的請求（chat/completions 等）：在 JSON 裡加上 logit_bias 後轉送
    - 其他請求（聊天網頁、/health、/props…）：原封不動轉送
    - 串流回應（SSE）邊收邊送，不會等整段寫完

router 模式（一個 llama-server 管理多個模型，依請求的 "model" 欄位切換）：
    - --models 列出 router 認得的模型名稱。請求的 model 沒寫、或不在清單裡（例如 "local"），
      一律改成 --default-model 再轉送；否則 router 會直接回 400 錯誤。
    - --ban-models 列出要封鎖的模型（詞彙表和封鎖清單一致的那些）。其他模型的請求原樣轉送，
      因為封鎖清單是照 token 編號記的，套到詞彙表不同的模型會封錯字。
    - 沒給 --banlist 時只做上面的模型名稱轉換，不封鎖。

暫時不想封鎖時：
    - 直接連 llama-server：http://127.0.0.1:8081
    - 或在請求加上 HTTP 標頭  X-Ban: off

安全設計：
    - 封鎖清單是照 token 編號記的。啟動後會向 llama-server 查詢詞彙表大小，
      跟清單記錄的不一致（例如換了模型）就「不封鎖」並印出警告，避免封錯 token。
    - 加上 --parent-pid 時，啟動它的 PowerShell 視窗關掉，本程式也會自動結束。

只用 Python 標準函式庫，不需要另外安裝套件。

用法（通常由 scripts\\start-server.ps1 自動啟動）：
    python ban\\ban_proxy.py --banlist ban\\banlist-qwen4.json --listen-port 8080 --backend-port 8081
"""
import argparse
import ctypes
import http.client
import json
import os
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

# 會生成文字、需要加上封鎖的端點（不含網址的 ? 查詢字串）
INJECT_PATHS = {
    "/v1/chat/completions", "/chat/completions",
    "/v1/completions", "/completions", "/completion",
    "/v1/messages",   # Anthropic 相容端點
    "/infill",
}

# 逐站轉送時不能照抄的標頭（只對單一連線有效）
HOP_HEADERS = {"connection", "keep-alive", "proxy-authenticate", "proxy-authorization",
               "te", "trailer", "transfer-encoding", "upgrade", "host", "content-length"}


class State:
    """整個程式共用的狀態"""
    backend_host = "127.0.0.1"
    backend_port = 8081
    ban_ids = []          # 要封鎖的 token 編號
    ban_list_json = []    # 預先組好的 [[編號, false], ...]，false = 完全禁止
    expected_vocab = 0    # 封鎖清單記錄的詞彙表大小
    verified = False      # 已確認 llama-server 的詞彙表跟清單一致
    status_msg = "等待 llama-server 啟動…"
    # router 模式用（單一模型模式時都是空的）
    models = set()        # router 認得的模型名稱
    default_model = ""    # 請求沒寫或寫了不認得的 model 時，改用這個
    ban_models = set()    # 要封鎖的模型；空的 = 全部都封鎖（單一模型模式）
    renamed = set()       # 已經記錄過「改成預設模型」的名稱，同一個名稱只記一次


def log(msg):
    print(time.strftime("%H:%M:%S"), msg, flush=True)


def loaded_vocab(data):
    """
    從 /v1/models 的回應找出可以拿來比對的詞彙表大小；還沒有已載入的模型就回傳 None。
    單一模型模式只有一筆；router 模式會列出所有模型，只有「已載入」的才有 n_vocab，
    而且只看要封鎖的那幾個模型（--ban-models）。
    """
    for m in data.get("data", []):
        if State.ban_models and m.get("id") not in State.ban_models:
            continue
        n_vocab = (m.get("meta") or {}).get("n_vocab")
        if n_vocab:
            return n_vocab
    return None


def verify_backend_loop():
    """
    背景執行：每 2 秒問一次 llama-server 的詞彙表大小，確認跟封鎖清單一致才開始封鎖。
    llama-server 剛啟動時還在載入模型，查不到是正常的，持續等待。
    router 模式下，要封鎖的模型裡任何一個載入後就能確認（它們的詞彙表本來就相同）。
    """
    while not State.verified:
        try:
            conn = http.client.HTTPConnection(State.backend_host, State.backend_port, timeout=5)
            conn.request("GET", "/v1/models")
            data = json.loads(conn.getresponse().read())
            conn.close()
            n_vocab = loaded_vocab(data)
            if n_vocab == State.expected_vocab:
                State.verified = True
                State.status_msg = "封鎖中"
                log(f"已確認詞彙表大小 {n_vocab} 與封鎖清單一致，開始封鎖 {len(State.ban_ids)} 個 token。")
                return
            if n_vocab:
                State.status_msg = f"詞彙表大小不一致（伺服器 {n_vocab}，清單 {State.expected_vocab}），不封鎖"
                log("警告：" + State.status_msg + "。換了模型的話，請重新執行 ban\\build_banlist.py。")
                return
        except Exception:
            pass
        time.sleep(2)


def merge_logit_bias(body):
    """把封鎖清單併進請求原本的 logit_bias（使用者自己設的保留）"""
    existing = body.get("logit_bias")
    if existing is None:
        body["logit_bias"] = State.ban_list_json
    elif isinstance(existing, list):
        body["logit_bias"] = existing + State.ban_list_json
    elif isinstance(existing, dict):
        merged = {str(i): False for i in State.ban_ids}
        merged.update(existing)          # 使用者自己指定的同一個 token 以使用者為準
        body["logit_bias"] = merged
    return body


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    # 關掉預設「每個請求印一行」的紀錄，改成只記錄有封鎖的請求
    def log_message(self, fmt, *args):
        pass

    def _read_body(self):
        """讀取請求內容；支援 Content-Length 和分段傳輸（chunked）兩種"""
        if "chunked" in self.headers.get("Transfer-Encoding", "").lower():
            data = bytearray()
            while True:
                size = int(self.rfile.readline().split(b";")[0].strip() or b"0", 16)
                if size == 0:
                    self.rfile.readline()
                    break
                data += self.rfile.read(size)
                self.rfile.readline()
            return bytes(data)
        n = int(self.headers.get("Content-Length") or 0)
        return self.rfile.read(n) if n else b""

    def _forward(self):
        body = self._read_body()
        path_only = self.path.split("?", 1)[0]
        banned = False

        # 生成請求：router 模式先確認模型名稱，再視情況加上封鎖清單
        if self.command == "POST" and path_only in INJECT_PATHS and body:
            try:
                req = json.loads(body)
            except ValueError:
                req = None   # 不是 JSON 就原樣轉送，讓 llama-server 自己回錯誤
            if isinstance(req, dict):
                changed = False
                model = req.get("model")
                if State.models and model not in State.models:
                    if model not in State.renamed:
                        State.renamed.add(model)
                        shown = "（沒寫）" if model is None else repr(model)
                        log(f"請求的模型 {shown} 不在清單裡，改用預設模型 {State.default_model}（同一個名稱只記一次）")
                    req["model"] = model = State.default_model
                    changed = True
                if (State.verified and self.headers.get("X-Ban", "").lower() != "off"
                        and (not State.ban_models or model in State.ban_models)):
                    merge_logit_bias(req)
                    changed = banned = True
                if changed:
                    body = json.dumps(req, ensure_ascii=False).encode("utf-8")

        headers = {k: v for k, v in self.headers.items() if k.lower() not in HOP_HEADERS}
        headers["Host"] = f"{State.backend_host}:{State.backend_port}"
        has_body = bool(body) or self.command in ("POST", "PUT", "PATCH")
        if has_body:
            headers["Content-Length"] = str(len(body))

        try:
            # 長回答可能要好幾分鐘，所以不設逾時
            conn = http.client.HTTPConnection(State.backend_host, State.backend_port, timeout=None)
            conn.request(self.command, self.path, body=body if has_body else None, headers=headers)
            resp = conn.getresponse()
        except OSError as e:
            msg = json.dumps({"error": {"message": f"轉送程式連不上 llama-server（{e}）", "type": "proxy_error"}},
                             ensure_ascii=False).encode("utf-8")
            self.send_response(502)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(msg)))
            self.end_headers()
            self.wfile.write(msg)
            return

        if banned:
            stream = b'"stream": true' in body          # 上面重新組 JSON 時用的就是這種寫法
            who = f"（{json.loads(body).get('model')}）" if State.models else ""
            log(f"{self.command} {path_only}{who}  已加上封鎖{'（串流）' if stream else ''}")

        # 回應：有 Content-Length 就照用；沒有（串流 / 分段）就改用 chunked 邊收邊送。
        # 1xx、204、304 和 HEAD 依規定沒有內容，不能送 chunked 結尾。
        no_body = self.command == "HEAD" or resp.status in (204, 304) or 100 <= resp.status < 200
        length = resp.getheader("Content-Length")
        self.send_response(resp.status, resp.reason)
        for k, v in resp.getheaders():
            if k.lower() not in HOP_HEADERS:
                self.send_header(k, v)
        if length is not None:
            self.send_header("Content-Length", length)
        elif not no_body:
            self.send_header("Transfer-Encoding", "chunked")
        self.end_headers()

        try:
            if no_body:
                pass
            elif length is not None:
                remaining = int(length)
                while remaining > 0:
                    chunk = resp.read(min(65536, remaining))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    remaining -= len(chunk)
            else:
                while True:
                    chunk = resp.read1(65536)    # 有多少送多少，串流才會即時
                    if not chunk:
                        break
                    self.wfile.write(b"%x\r\n%s\r\n" % (len(chunk), chunk))
                    self.wfile.flush()
                self.wfile.write(b"0\r\n\r\n")
            self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            # 使用者按了「停止」或關掉網頁：關掉跟 llama-server 的連線，它就會停止生成
            self.close_connection = True
        finally:
            conn.close()

    # 所有 HTTP 方法都走同一個轉送流程
    do_GET = do_POST = do_PUT = do_DELETE = do_PATCH = do_OPTIONS = do_HEAD = _forward


def watch_parent(pid):
    """啟動本程式的 PowerShell 結束時，本程式也跟著結束（避免留下沒人管的背景程式）"""
    SYNCHRONIZE = 0x00100000
    k32 = ctypes.WinDLL("kernel32")
    handle = k32.OpenProcess(SYNCHRONIZE, False, pid)
    if not handle:
        log(f"找不到父程序 {pid}，略過自動結束功能。")
        return
    k32.WaitForSingleObject(handle, 0xFFFFFFFF)     # 一直等到父程序結束
    log("啟動視窗已關閉，轉送程式結束。")
    os._exit(0)


def main():
    ap = argparse.ArgumentParser(description="封鎖轉送程式（logit bias proxy）")
    ap.add_argument("--banlist", default="", help="build_banlist.py 產生的 JSON；不給 = 不封鎖")
    ap.add_argument("--categories", default="simplified,emoji", help="要封鎖的類別，用逗號分隔")
    ap.add_argument("--listen-host", default="127.0.0.1")
    ap.add_argument("--listen-port", type=int, default=8080)
    ap.add_argument("--backend-port", type=int, default=8081)
    ap.add_argument("--parent-pid", type=int, default=0, help="這個程序結束時，本程式也結束")
    ap.add_argument("--models", default="", help="router 模式：認得的模型名稱，用逗號分隔")
    ap.add_argument("--default-model", default="", help="router 模式：model 沒寫或不認得時改用這個")
    ap.add_argument("--ban-models", default="", help="router 模式：要封鎖的模型，用逗號分隔（不給 = 全部）")
    args = ap.parse_args()

    split = lambda s: {x.strip() for x in s.split(",") if x.strip()}
    State.models = split(args.models)
    State.ban_models = split(args.ban_models)
    State.default_model = args.default_model
    if State.models and State.default_model not in State.models:
        sys.exit(f"--default-model {State.default_model!r} 不在 --models 清單裡")
    State.backend_port = args.backend_port

    if args.banlist:
        with open(args.banlist, encoding="utf-8") as f:
            bl = json.load(f)
        ids = set()
        for cat in [c.strip() for c in args.categories.split(",") if c.strip()]:
            if cat not in bl["categories"]:
                sys.exit(f"封鎖清單裡沒有「{cat}」這個類別，可用的有：{', '.join(bl['categories'])}")
            ids.update(bl["categories"][cat])
            log(f"類別 {cat}：{len(bl['categories'][cat])} 個 token")
        State.ban_ids = sorted(ids)
        State.ban_list_json = [[i, False] for i in State.ban_ids]
        State.expected_vocab = bl["n_vocab"]
        threading.Thread(target=verify_backend_loop, daemon=True).start()
        ban_desc = f"封鎖清單 {os.path.basename(args.banlist)}（共 {len(State.ban_ids)} 個 token）"
        if State.ban_models:
            ban_desc += f"，套用在 {', '.join(sorted(State.ban_models))}"
    else:
        State.status_msg = "未啟用封鎖"
        ban_desc = "不封鎖"
    if args.parent_pid:
        threading.Thread(target=watch_parent, args=(args.parent_pid,), daemon=True).start()

    server = ThreadingHTTPServer((args.listen_host, args.listen_port), Handler)
    server.daemon_threads = True
    log(f"轉送程式啟動：http://{args.listen_host}:{args.listen_port} → llama-server :{args.backend_port}，{ban_desc}")
    if State.models:
        log(f"router 模式：模型 {', '.join(sorted(State.models))}，預設 {State.default_model}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
