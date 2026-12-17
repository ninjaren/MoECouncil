"""
bench_prompt.py — 測「讀取長提示詞」的速度（prompt processing）

為什麼要測：
  Agent 工具（Cline、Aider 等）每次請求都會附上很長的系統提示和檔案內容，
  常常有好幾千到上萬個 token。模型要先「讀完」這些內容才會開始回答，
  所以讀取速度決定了「按下送出後，要等多久才看到第一個字」。

做法：
  產生不同長度的假提示詞（每次內容都不同，避免伺服器用快取作弊），
  只要求模型回答幾個 token，然後讀取 llama-server 回傳的 timings：
    prompt_n            = 實際讀取的 token 數
    prompt_per_second   = 讀取速度（token/秒）
    prompt_ms           = 讀取花費的時間
    predicted_per_second= 讀完之後的生成速度

用法（伺服器要先啟動）：
  python tests\\bench_prompt.py
  python tests\\bench_prompt.py --sizes 2000 8000 16000

結果會印在畫面上，並存成 logs\\prompt-日期時間.csv。只用 Python 標準函式庫。
"""

import argparse
import csv
import json
import random
import time
import urllib.request
from datetime import datetime
from pathlib import Path

LOGS_DIR = Path(__file__).resolve().parent.parent / "logs"

# 用來拼湊假提示詞的句子：模仿 agent 系統提示和程式碼的樣子
FRAGMENTS = [
    "You are a coding assistant. Follow the user's instructions carefully.",
    "When editing a file, output the full path and a unified diff.",
    "def handler_{n}(request):\n    data = request.get('payload_{n}')\n    return process(data)",
    "Rule {n}: never delete files without asking the user first.",
    "class Service{n}:\n    def __init__(self):\n        self.cache = {{}}\n        self.retries = {n}",
    "Tool `read_file_{n}` takes a path and returns the file content as text.",
    "請以繁體中文回答，第 {n} 條規則：輸出前先檢查格式是否正確。",
]


def make_prompt(approx_tokens: int, seed: int) -> str:
    """產生大約指定 token 數的假提示詞。
    粗估 1 個 token 約 3.5 個字元；加上亂數編號，讓每次內容都不同，伺服器無法重用快取。"""
    rng = random.Random(seed)
    target_chars = int(approx_tokens * 3.5)
    parts, length = [], 0
    while length < target_chars:
        s = rng.choice(FRAGMENTS).format(n=rng.randint(0, 10**9))
        parts.append(s)
        length += len(s) + 1
    return "\n".join(parts)


def run_once(base_url: str, approx_tokens: int, seed: int, timeout: int) -> dict:
    """送出一個長提示詞，回傳 llama-server 的 timings 和實際花費的時間。"""
    body = json.dumps({
        "messages": [
            {"role": "system", "content": make_prompt(approx_tokens, seed)},
            {"role": "user", "content": "用一句話總結上面的規則。"},
        ],
        "max_tokens": 32,        # 只需要幾個 token，重點是量「讀取」的時間
        "temperature": 0,
        "cache_prompt": False,   # llama-server 專用欄位：不要使用提示詞快取
    }).encode("utf-8")
    req = urllib.request.Request(
        f"{base_url.rstrip('/')}/v1/chat/completions",
        data=body, headers={"Content-Type": "application/json"},
    )
    start = time.time()
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = json.load(resp)
    wall = time.time() - start
    t = data.get("timings", {})
    return {
        "target_tokens": approx_tokens,
        "prompt_tokens": t.get("prompt_n", 0),
        "prompt_tok_per_s": round(t.get("prompt_per_second", 0), 1),
        "prompt_seconds": round(t.get("prompt_ms", 0) / 1000, 1),
        "gen_tok_per_s": round(t.get("predicted_per_second", 0), 1),
        "wall_seconds": round(wall, 1),
    }


def main():
    p = argparse.ArgumentParser(description="測讀取長提示詞的速度")
    p.add_argument("--base-url", default="http://127.0.0.1:8080", help="llama-server 網址（不含 /v1）")
    p.add_argument("--sizes", type=int, nargs="+", default=[2000, 8000, 16000, 24000],
                   help="要測的提示詞長度（約略 token 數），不要超過伺服器的 context 長度")
    p.add_argument("--timeout", type=int, default=900, help="每次最多等待秒數")
    # 標籤會加進結果檔名（例如 prompt-qwen4-日期時間.csv），比較不同模型時才分得清楚
    p.add_argument("--tag", default="", help="結果檔名的標籤，例如模型名稱 qwen4")
    args = p.parse_args()

    LOGS_DIR.mkdir(exist_ok=True)
    tag = f"{args.tag}-" if args.tag else ""   # 有標籤才加，沒有就維持原本的檔名格式
    out_path = LOGS_DIR / f"prompt-{tag}{datetime.now():%Y%m%d-%H%M%S}.csv"

    # 暖機：第一次請求包含一些初始化，不列入結果
    run_once(args.base_url, 200, seed=0, timeout=args.timeout)

    rows = []
    print(f"{'目標長度':>8} | {'實際 token':>10} | {'讀取速度':>12} | {'讀取時間':>8} | {'生成速度':>10}")
    print("-" * 66)
    for i, size in enumerate(args.sizes, start=1):
        try:
            r = run_once(args.base_url, size, seed=i, timeout=args.timeout)
        except Exception as e:  # 逾時或超過 context 長度時，印出錯誤並繼續
            print(f"{size:>8} | 錯誤：{e}")
            continue
        rows.append(r)
        print(f"{size:>8} | {r['prompt_tokens']:>10} | {r['prompt_tok_per_s']:>8} tok/s | "
              f"{r['prompt_seconds']:>6} 秒 | {r['gen_tok_per_s']:>6} tok/s")

    if rows:
        # utf-8-sig 讓 Excel 直接打開也不會亂碼
        with open(out_path, "w", newline="", encoding="utf-8-sig") as f:
            w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
            w.writeheader()
            w.writerows(rows)
        print(f"結果已存到 {out_path}")


if __name__ == "__main__":
    main()
