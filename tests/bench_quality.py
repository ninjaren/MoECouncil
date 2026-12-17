"""
bench_quality.py — 用固定題目比較模型的「正確率」和「回答時間」

可以測任何 OpenAI 相容 API，同一組題目能拿來比較不同模型（例如 qwen4、qwen3.6）。
（以前拿來對照的 Ollama qwen3:8b 已在 2026-12-13 刪除。）

用法（在 F:\\moe 底下執行）：
  # 測 llama-server（預設網址 http://127.0.0.1:8080/v1）
  python tests\\bench_quality.py

  # 要求模型先寫步驟再回答（關閉思考時正確率比較高）
  python tests\\bench_quality.py --mode steps

  # 指定模型，並關閉思考（送出 reasoning_effort: "none"）
  python tests\\bench_quality.py --model qwen3.6 --no-think

結果會印在畫面上，並存成 logs\\quality-日期時間.csv。
只用 Python 標準函式庫，不需要另外安裝套件。
"""

import argparse
import csv
import json
import time
import urllib.request
from datetime import datetime
from pathlib import Path

# 題目與標準答案。判斷方式：模型最後一行的答案裡「包含」標準答案就算對。
QUESTIONS = [
    ("球拍和球共 110 元，球拍比球貴 100 元。球多少元？", "5"),
    ("小明有 3 個姊姊，每個姊姊都有 2 個弟弟。小明家共有幾個小孩？", "5"),
    ("1 到 100（含）之間，有幾個整數能被 3 或 5 整除？", "47"),
    ("今天是星期三，100 天後是星期幾？", "星期五"),
    ("一個水池，甲管單獨注滿要 6 小時，乙管單獨注滿要 3 小時。兩管同時開，幾小時注滿？", "2"),
]

# 兩種作答方式要附加在題目後面的指示
SUFFIX = {
    "answer": "\n最後一行只寫「答案：」加上答案，不要其他文字。",
    "steps": "\n請先簡短列出計算步驟，最後一行只寫「答案：」加上答案。",
}

# 本檔案在 tests\ 底下，logs\ 在上一層
LOGS_DIR = Path(__file__).resolve().parent.parent / "logs"


def ask(base_url: str, model: str, prompt: str, max_tokens: int, timeout: int,
        no_think: bool = False):
    """送出一次聊天請求，回傳 (花費秒數, 回應的 JSON)。"""
    payload = {
        "model": model,  # router 模式依這個欄位切換模型；不認得的名稱會用預設模型
        "messages": [{"role": "user", "content": prompt}],
        "max_tokens": max_tokens,
        "temperature": 0.6,  # Qwen 官方建議的溫度；每次結果會有一點差異
    }
    if no_think:
        # Ollama 的 OpenAI 相容 API 會忽略題目裡的 /no_think，要用這個參數才能真的關掉思考。
        # llama-server 的思考開關由啟動參數（--reasoning-budget）決定，這個欄位不影響它。
        payload["reasoning_effort"] = "none"
    body = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        f"{base_url.rstrip('/')}/chat/completions",
        data=body,
        headers={"Content-Type": "application/json", "Authorization": "Bearer local"},
    )
    start = time.time()
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = json.load(resp)
    return time.time() - start, data


def last_line(text: str) -> str:
    """取出回答的最後一個非空白行（我們要求模型把答案寫在最後一行）。"""
    lines = [ln.strip() for ln in (text or "").splitlines() if ln.strip()]
    return lines[-1] if lines else "(空白)"


def main():
    # ---- 命令列參數 ----
    p = argparse.ArgumentParser(description="用固定題目比較模型正確率與速度")
    p.add_argument("--base-url", default="http://127.0.0.1:8080/v1", help="OpenAI 相容 API 網址")
    p.add_argument("--model", default="local", help="模型名稱，例如 qwen4、qwen3.6（router 依這個切換）")
    p.add_argument("--mode", choices=["answer", "steps"], default="answer",
                   help="answer = 只寫答案；steps = 先寫步驟再回答")
    p.add_argument("--no-think", action="store_true",
                   help="送出 reasoning_effort: none 關閉思考（伺服器沒有預設關掉思考時才需要）")
    p.add_argument("--max-tokens", type=int, default=8000, help="每題最多生成的 token 數")
    p.add_argument("--timeout", type=int, default=600, help="每題最多等待秒數")
    # 標籤會加進結果檔名（例如 quality-qwen4-日期時間.csv），比較不同模型時才分得清楚
    p.add_argument("--tag", default="", help="結果檔名的標籤，例如模型名稱 qwen4")
    args = p.parse_args()

    LOGS_DIR.mkdir(exist_ok=True)
    tag = f"{args.tag}-" if args.tag else ""   # 有標籤才加，沒有就維持原本的檔名格式
    out_path = LOGS_DIR / f"quality-{tag}{datetime.now():%Y%m%d-%H%M%S}.csv"
    rows = []
    correct = 0

    print(f"API：{args.base_url}  模型：{args.model}  作答方式：{args.mode}")
    print("-" * 70)

    for question, expected in QUESTIONS:
        prompt = question + SUFFIX[args.mode]
        try:
            sec, data = ask(args.base_url, args.model, prompt, args.max_tokens, args.timeout,
                            args.no_think)
            msg = data["choices"][0]["message"]
            answer = last_line(msg.get("content", ""))
            # 推理內容的欄位名稱不同：llama-server 用 reasoning_content，Ollama 用 reasoning。
            # 用它的長度判斷模型有沒有在思考。
            thinking_chars = len(msg.get("reasoning_content") or msg.get("reasoning") or "")
            tokens = data.get("usage", {}).get("completion_tokens", 0)
            ok = expected in answer
            correct += ok
            status = "對" if ok else "錯"
        except Exception as e:  # 逾時或連線失敗時記錄錯誤，繼續下一題
            sec, tokens, thinking_chars, answer, status = 0, 0, 0, f"ERROR {e}", "錯誤"

        print(f"{status} | {sec:6.1f}s | {tokens:5d} tok | 思考 {thinking_chars:5d} 字 | "
              f"正解 {expected} | {answer}")
        rows.append({
            "question": question, "expected": expected, "answer": answer, "result": status,
            "seconds": round(sec, 1), "tokens": tokens, "thinking_chars": thinking_chars,
        })

    print("-" * 70)
    print(f"正確 {correct}/{len(QUESTIONS)}")

    # utf-8-sig 讓 Excel 直接打開也不會亂碼
    with open(out_path, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)
    print(f"結果已存到 {out_path}")


if __name__ == "__main__":
    main()
