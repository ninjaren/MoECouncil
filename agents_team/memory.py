r"""
memory.py — 對話線記憶（2026-12-17）

每條對話線一個資料夾，記憶只在這條對話線裡有效；覺得記憶太長、太雜，就開新的對話線。

  F:\agent_memory\<Windows 使用者名稱>\對話線\<編號>\
    資訊.json         標題、建立和更新時間
    記憶.md           紀錄助理 Clio 整理的重點，依主題分段，每條有編號
    對話.jsonl        每一題的問題和 Luna 的結論（頁面切回這條對話線時顯示用）
    修改紀錄.jsonl     Clio 每次改了什麼：改之前、改之後、理由、是哪一場會議
    請求紀錄.jsonl     每次送給模型的完整內容和模型的回答（team.py 寫入）
    備份\             每次修改前的 記憶.md

  F:\agent_memory\<Windows 使用者名稱>\已刪除\<編號>\
    在控制頁刪掉的對話線搬到這裡（連同它的 logs\team-*.md），想救回來就搬回 對話線\。

Clio 不直接寫檔，只交出「改動清單」（新增／修改／刪除），由這裡的程式照著改。
改之前一定先備份，所以寫錯了可以從 備份\ 拿回來，也能從修改紀錄追到是哪一場會議改的。

放在專案外面（F:\agent_memory\），代理人的存檔工具（只能寫 F:\agent_workspace\）碰不到。
資料夾先分到使用者（用 Windows 的使用者名稱），以後有別人要用就多一個資料夾。

只用 Python 標準函式庫。
"""

import json
import os
import re
import shutil
from datetime import datetime
from pathlib import Path

# 使用者名稱不寫死在程式裡（2026-12-18 上傳 GitHub 前改）；在原本那台電腦上算出來的路徑跟以前一樣
ROOT = Path(r"F:\agent_memory") / os.environ.get("USERNAME", "user")
THREADS = ROOT / "對話線"
WARN_CHARS = 2500        # 記憶超過這麼多字，頁面提醒可以開新對話線
MAX_CHANGES = 5          # Clio 一次最多改幾條（12/17 實測 8 條時每題都記滿，三題就 24 條）
MAX_TEXT = 120           # 一條記憶最多幾個字
MAX_TOPIC = 12           # 主題名稱最多幾個字

_ITEM = re.compile(r"^- \[(\d+)\] (.+)$")
_DATE_END = re.compile(r"（\d{1,2}/\d{1,2}）$")


# ── 對話線 ─────────────────────────────────────────
def _dir(thread_id: str) -> Path:
    """對話線的資料夾。編號只能是建立時產生的那種格式，避免被拿來指到別的地方。"""
    if not re.fullmatch(r"\d{8}-\d{6}(-\d+)?", thread_id or ""):
        raise ValueError("對話線編號不對")
    return THREADS / thread_id


def new_thread(question: str) -> str:
    """開一條新的對話線，標題用第一個問題的開頭。回傳編號。"""
    base = f"{datetime.now():%Y%m%d-%H%M%S}"
    thread_id, n = base, 1
    while (THREADS / thread_id).exists():
        n += 1
        thread_id = f"{base}-{n}"
    folder = THREADS / thread_id
    folder.mkdir(parents=True)
    title = " ".join(question.split())[:24] or "新對話線"
    now = datetime.now().isoformat(timespec="seconds")
    _write_json(folder / "資訊.json", {"title": title, "created": now, "updated": now})
    return thread_id


def exists(thread_id: str) -> bool:
    try:
        return (_dir(thread_id) / "資訊.json").is_file()
    except ValueError:
        return False


def info(thread_id: str) -> dict:
    folder = _dir(thread_id)
    meta = json.loads((folder / "資訊.json").read_text(encoding="utf-8"))
    text = memory_text(thread_id)
    return {"id": thread_id, **meta, "chars": len(text), "warn": len(text) > WARN_CHARS}


def list_threads() -> list[dict]:
    """所有對話線，最近更新的在前面。"""
    if not THREADS.is_dir():
        return []
    out = [info(p.name) for p in THREADS.iterdir() if exists(p.name)]
    return sorted(out, key=lambda t: t["updated"], reverse=True)


def history(thread_id: str) -> list[dict]:
    """這條對話線問過的每一題（問題、單次或任務、Luna 的結論）。"""
    path = _dir(thread_id) / "對話.jsonl"
    if not path.is_file():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def add_exchange(thread_id: str, question: str, mode: str, conclusion: str, meeting: str) -> None:
    folder = _dir(thread_id)
    _append(folder / "對話.jsonl", {"time": _now(), "question": question, "mode": mode,
                                   "conclusion": conclusion, "meeting": meeting})
    meta = json.loads((folder / "資訊.json").read_text(encoding="utf-8"))
    meta["updated"] = _now()
    _write_json(folder / "資訊.json", meta)


def delete_thread(thread_id: str, logs_dir: Path | None = None) -> Path:
    """刪除一條對話線（2026-12-19）：不是真的刪掉，是整個資料夾搬到 已刪除\\<編號>\\，
    刪錯了把資料夾搬回 對話線\\ 就回來了。有給 logs_dir 時，這條對話線的會議紀錄
    （logs\\team-*.md，每個人的完整發言）也一起搬到 已刪除\\<編號>\\會議紀錄\\。回傳搬到哪裡。"""
    folder = _dir(thread_id)
    if not exists(thread_id):
        raise FileNotFoundError("沒有這條對話線")
    meetings = {h.get("meeting") for h in history(thread_id)} - {None, ""}
    trash = THREADS.parent / "已刪除"
    trash.mkdir(parents=True, exist_ok=True)
    target, n = trash / thread_id, 1
    while target.exists():                       # 同一條刪過又搬回來再刪：不要蓋掉上一次的
        n += 1
        target = trash / f"{thread_id}-刪除{n}"
    shutil.move(str(folder), str(target))
    if logs_dir:
        for name in meetings:
            log = Path(logs_dir) / Path(name).name   # 只取檔名，不讓紀錄裡的字串指到別的地方
            if log.is_file():
                (target / "會議紀錄").mkdir(exist_ok=True)
                shutil.move(str(log), str(target / "會議紀錄" / log.name))
    return target


def request_log(thread_id: str) -> Path:
    return _dir(thread_id) / "請求紀錄.jsonl"


# ── 記憶的讀寫 ─────────────────────────────────────
def load(thread_id: str) -> dict:
    """讀 記憶.md，拆成 {"last": 上一題那行, "topics": {主題: [(編號, 內容), ...]}}。
    格式很固定，你自己用記事本改也讀得回來：## 開頭是主題，「- [編號] 內容」是一條。"""
    path = _dir(thread_id) / "記憶.md"
    mem = {"last": "", "topics": {}}
    if not path.is_file():
        return mem
    topic = None
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.rstrip()
        if line.startswith("上一題"):
            mem["last"] = line
        elif line.startswith("## "):
            topic = line[3:].strip()
            mem["topics"].setdefault(topic, [])
        elif (m := _ITEM.match(line)) and topic:
            mem["topics"][topic].append((int(m.group(1)), m.group(2).strip()))
    return mem


def render(mem: dict, title: str = "") -> str:
    lines = [f"# 記憶：{title}" if title else "# 記憶", ""]
    if mem["last"]:
        lines += [mem["last"], ""]
    for topic, items in mem["topics"].items():
        if not items:
            continue
        lines.append(f"## {topic}")
        lines += [f"- [{i}] {text}" for i, text in items]
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def memory_text(thread_id: str) -> str:
    """給模型看的記憶（沒有任何內容時回傳空字串）。"""
    mem = load(thread_id)
    if not mem["last"] and not any(mem["topics"].values()):
        return ""
    return render(mem).split("\n", 2)[2].strip()        # 去掉第一行標題


def apply_changes(thread_id: str, changes: list, question: str, meeting: str) -> list[str]:
    """照 Clio 的改動清單修改記憶：先備份 → 逐條套用（不合格的略過並記下原因）→ 寫回 → 記修改紀錄。
    另外由程式自己更新「上一題」那一行（不靠模型）。回傳給人看的修改說明，一條一行。"""
    folder = _dir(thread_id)
    path = folder / "記憶.md"
    title = json.loads((folder / "資訊.json").read_text(encoding="utf-8"))["title"]
    mem = load(thread_id)
    before = path.read_text(encoding="utf-8") if path.is_file() else ""
    if before:
        (folder / "備份").mkdir(exist_ok=True)
        shutil.copy2(path, folder / "備份" / f"記憶-{datetime.now():%Y%m%d-%H%M%S-%f}.md")

    today = f"（{datetime.now().month}/{datetime.now().day}）"
    where = {i: topic for topic, items in mem["topics"].items() for i, _ in items}
    next_id = max(where, default=0) + 1
    done, records = [], []
    for c in (changes or [])[:MAX_CHANGES]:
        action = (c.get("action") or "").strip()
        text = " ".join((c.get("text") or "").split())[:MAX_TEXT]
        if text and not _DATE_END.search(text):
            text += today
        reason = (c.get("reason") or "").strip()
        rec = {"action": action, "reason": reason}
        try:
            if action == "add":
                topic = " ".join((c.get("topic") or "").split())[:MAX_TOPIC] or "其他"
                if not text:
                    raise ValueError("沒有內容")
                mem["topics"].setdefault(topic, []).append((next_id, text))
                where[next_id] = topic
                rec.update(id=next_id, topic=topic, after=text)
                done.append(f"新增 [{next_id}]（{topic}）{text}")
                next_id += 1
            elif action in ("update", "delete"):
                item = int(c.get("id") or 0)
                if item not in where:
                    raise ValueError(f"沒有第 {item} 條")
                items = mem["topics"][where[item]]
                k = next(n for n, (i, _) in enumerate(items) if i == item)
                rec.update(id=item, topic=where[item], before=items[k][1])
                if action == "update":
                    if not text:
                        raise ValueError("沒有內容")
                    items[k] = (item, text)
                    rec["after"] = text
                    done.append(f"修改 [{item}] {text}")
                else:
                    del items[k]
                    del where[item]
                    done.append(f"刪除 [{item}] {rec['before']}" + (f"：{reason}" if reason else ""))
            else:
                raise ValueError(f"不認得的動作「{action}」")
        except (ValueError, TypeError) as e:
            rec["skipped"] = str(e)
            done.append(f"略過一筆：{e}")
        records.append(rec)

    mem["last"] = f"上一題{today}：{' '.join(question.split())[:80]}"
    path.write_text(render(mem, title), encoding="utf-8")
    _append(folder / "修改紀錄.jsonl", {"time": _now(), "meeting": meeting, "question": question,
                                       "changes": records})
    return done


# ── 小工具 ─────────────────────────────────────────
def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _write_json(path: Path, data) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")


def _append(path: Path, data) -> None:
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(data, ensure_ascii=False) + "\n")
