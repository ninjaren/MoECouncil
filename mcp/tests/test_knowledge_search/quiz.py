"""釣魚知識的「找得到嗎」考題：問一句話，看回傳的前 3 段裡有沒有該找到的那段。

題目用一般人會講的話問，刻意不照抄文件標題（例如問「浮標往上浮」，答案標題是「回浮（托餌）」）。
每題列出「算對」的段落：檔名 + 標題裡要出現的字，命中其中一段就算對。
最後六題是知識庫裡沒有的事，正確答案是「找不到」。

  前 1 名命中：最相關的那段排第一
  前 3 名命中：工具回傳的 3 段裡有它（AI 實際讀得到）

用法（在 F:\\moe\\mcp 底下執行）：
  python tests\\test_knowledge_search\\quiz.py                 # 現在的方法
  python tests\\test_knowledge_search\\quiz.py --method bigram # 只用兩字一組比對
  python tests\\test_knowledge_search\\quiz.py --method vector # 向量模型（要先開 scripts\\start-server.ps1，會一起開向量伺服器）

結果存到 F:\\moe\\logs\\mcp\\knowledge_search\\方法-日期時間.md
"""

import argparse
import sys
import time
from datetime import datetime
from pathlib import Path

MCP = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(MCP))
from logic.fishing_conditions import knowledge, vectors  # noqa: E402

OUT_DIR = MCP.parent / "logs" / "mcp" / "knowledge_search"

SIG = "signal_reading.txt"
CASES = [
    ("浮標一直往下沉，是魚在咬嗎？", [(SIG, "頓口"), (SIG, "下沉不動"), (SIG, "陰口")]),
    ("浮標突然往上浮起來是什麼意思？", [(SIG, "回浮")]),
    ("魚一直有在咬，可是我拉起來都沒有魚", [("failure_analysis.txt", "揚空"), (SIG, "感覺空")]),
    ("好多小魚在搶餌，很煩怎麼辦？", [("bait_strategy.txt", "小魚鬧"), (SIG, "小魚")]),
    ("釣到一半線就斷掉了", [("failure_analysis.txt", "斷線"), ("tilapia_commercial_pool.txt", "斷線")]),
    ("魚上鉤了，拉到一半又跑掉", [("failure_analysis.txt", "脫鉤"), ("seabass_lure.txt", "脫鉤"),
                                ("tilapia_commercial_pool.txt", "脫鉤")]),
    ("快要下雨的時候適合去釣魚嗎？", [("fish_weather_behavior.txt", "下雨前")]),
    ("寒流來的時候還釣得到魚嗎？", [("fish_weather_behavior.txt", "寒流")]),
    ("竿子說的快調、慢調差在哪裡？", [("lure_rod_action.txt", "調性"), ("fishing_rod_guide.txt", "調性"),
                                ("fishing_gear_basics.txt", "調性")]),
    ("路亞竿 ML 跟 MH 要選哪一支？", [("lure_rod_action.txt", "ML vs M vs MH"), ("lure_rod_action.txt", "硬度")]),
    ("磯釣竿上面寫 1.5 號是什麼意思？", [("iso_rod_numbers.txt", "號數")]),
    ("去釣蝦場要準備什麼餌？", [("shrimp_bait_guide.txt", "餌料"), ("shrimp_fishing.txt", "餌料")]),
    ("花枝跟軟絲要怎麼分？", [("taiwan_fish_aliases.txt", "頭足類")]),
    ("晚上去漁港可以釣白帶魚嗎？", [("harbor_fishing.txt", "白帶魚")]),
    ("第一次去礁岩釣魚，要帶哪些保命的東西？", [("rock_fishing.txt", "安全")]),
    ("水很混濁的時候，假餌要挑什麼顏色？", [("lure_advanced_techniques.txt", "水混用對比色")]),
    ("消波塊的縫要怎麼釣石斑？", [("rockfish_tactics.txt", "消波塊"), ("rockfish_tactics.txt", "縫隙"),
                              ("rockfish_tactics.txt", "石斑")]),
    ("比目魚要挑什麼潮水去釣？", [("saltwater_flounder_tactics.txt", "潮汐")]),
    ("打窩要怎麼打才有效？", [("bait_strategy.txt", "打底")]),
    ("第一次搭船出海釣魚要注意什麼？", [("boat_fishing.txt", "出海注意")]),
    # 知識庫裡沒有的事：應該找不到
    ("0050 現在適合買嗎？", None),
    ("台北哪裡有好吃的牛肉麵？", None),
    ("幫我寫一封請假信", None),
    ("夜市擺攤賣飾品好嗎？", None),
    ("魚湯要怎麼煮才不腥？", None),
    ("買一台釣魚用的車要多少錢？", None),
]
# 注意：向量的門檻（vectors.MIN_SCORE）是用最後這幾題和其他問題校正出來的，這幾題對向量法比較有利。



def _vector(q: str) -> list[dict]:
    hits = vectors.search(q)
    if hits is None:
        raise SystemExit("向量伺服器沒開：先執行 scripts\\start-server.ps1（不要加 -NoEmbedding）")
    return hits


METHODS = {"bigram": knowledge.search, "vector": _vector}


def is_hit(section: dict, answers) -> bool:
    return any(section["file"] == f and word in section["heading"] for f, word in answers)


def run(method: str) -> tuple[str, int, int, int]:
    search = METHODS[method]
    lines, top1, top3, seconds = [], 0, 0, []
    for no, (q, answers) in enumerate(CASES, 1):
        start = time.time()
        hits = search(q)
        seconds.append(time.time() - start)
        got = "；".join(f"{h['file'].removesuffix('.txt')} > {h['heading'][:30]}"
                       + (f"（{h['score']:.2f}）" if "score" in h else "") for h in hits) or "（找不到）"
        if answers is None:
            ok1 = ok3 = not hits
        else:
            ok1 = bool(hits) and is_hit(hits[0], answers)
            ok3 = any(is_hit(h, answers) for h in hits)
        top1 += ok1
        top3 += ok3
        mark = "✅" if ok1 else ("🟡" if ok3 else "❌")
        lines.append(f"| {no} | {mark} | {q} | {got} |")
    avg = sum(seconds) / len(seconds)
    report = (f"# 釣魚知識考題（{method}，{datetime.now():%Y-%m-%d %H:%M}）\n\n"
              f"前 1 名命中 {top1}/{len(CASES)}，前 3 名命中 {top3}/{len(CASES)}，平均每題 {avg * 1000:.0f} 毫秒\n\n"
              "✅ 第一名就對　🟡 前三名裡有　❌ 沒找到（最後六題：找不到才算對）\n\n"
              "| 題 | 結果 | 問題 | 找到的前 3 段 |\n|---|---|---|---|\n" + "\n".join(lines) + "\n")
    return report, top1, top3, len(CASES)


def main():
    ap = argparse.ArgumentParser(description="釣魚知識的找得到嗎考題")
    ap.add_argument("--method", default="bigram", choices=sorted(METHODS))
    args = ap.parse_args()
    report, top1, top3, n = run(args.method)
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    out = OUT_DIR / f"{args.method}-{datetime.now():%Y%m%d-%H%M%S}.md"
    out.write_text(report, encoding="utf-8")
    sys.stdout.reconfigure(encoding="utf-8")
    print(report)
    print(f"結果：{out}")


if __name__ == "__main__":
    main()
