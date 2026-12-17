"""釣魚知識：data\\knowledge\\ 的 31 份文字檔（複製自 real_live）怎麼切段，以及關鍵字比對。

平常查詢是用 vectors.py 依意思比對（2026-12-17 起）；這裡的關鍵字比對是向量伺服器沒開時的備用，
切段的結果兩邊共用。

關鍵字比對：中文沒有空格可以斷詞，所以用「兩個字一組」（雙字詞）比對：問題和段落共有的雙字詞越多，分數越高。

切段：先照 ## / ### 標題切。一段超過 MAX_SECTION 字時，先照空行分，還太長再照句子分，
不會切在句子中間（2026-12-17 改；之前是每 700 字硬切，會把一句話拆成兩半）。
"""

import math
import re
from functools import lru_cache
from pathlib import Path

KNOWLEDGE_DIR = Path(__file__).resolve().parent / "data" / "knowledge"
MAX_SECTION = 700
_SENTENCE_END = re.compile(r"(?<=[。！？!?；;\n])")   # 切在句尾標點或換行之後，標點和換行留在原句


def _grams(text: str) -> set[str]:
    text = text.lower().replace("臺", "台")
    words = set(re.findall(r"[a-z0-9]{2,}", text))
    for run in re.findall(r"[一-鿿]+", text):
        words.update(run[i:i + 2] for i in range(len(run) - 1))
        if len(run) == 1:
            words.add(run)
    return words


def _pack(pieces: list[str], sep: str, size: int) -> list[str]:
    """把小片段依序裝箱，每箱不超過 size 字。"""
    out, current = [], ""
    for piece in pieces:
        if current and len(current) + len(sep) + len(piece) > size:
            out.append(current)
            current = piece
        else:
            current = f"{current}{sep}{piece}" if current else piece
    if current:
        out.append(current)
    return out


def split_long(text: str, size: int = MAX_SECTION) -> list[str]:
    """太長的段落：先照空行分，還太長再照句子分。一句話本身就超過 size 才硬切。"""
    if len(text) <= size:
        return [text]
    pieces = []
    for para in (x.strip() for x in re.split(r"\n\s*\n", text)):
        if not para or re.fullmatch(r"-{3,}", para):     # 空的或只有 --- 分隔線：不單獨成一段
            continue
        if len(para) <= size:
            pieces.append(para)
            continue
        sentences = []
        for sent in (x for x in _SENTENCE_END.split(para) if x.strip()):
            sentences += [sent[i:i + size] for i in range(0, len(sent), size)]
        pieces += [x.strip() for x in _pack(sentences, "", size)]
    return _pack(pieces, "\n\n", size)


@lru_cache(maxsize=1)
def sections() -> list[dict]:
    """把每份檔案照 ## / ### 標題切成段落：{"file", "title", "heading", "text", "grams"}。"""
    out = []
    for path in sorted(KNOWLEDGE_DIR.glob("*.txt")):
        lines = path.read_text(encoding="utf-8").splitlines()
        title = next((l.lstrip("# ").strip() for l in lines if l.startswith("# ")), path.stem)
        h2 = h3 = ""
        body: list[str] = []

        def flush():
            text = "\n".join(body).strip()
            if text:
                heading = " > ".join(x for x in (h2, h3) if x)
                for chunk in split_long(text):
                    out.append({"file": path.name, "title": title, "heading": heading, "text": chunk,
                                "grams": _grams(f"{title} {heading} {chunk}"), "head_grams": _grams(f"{title} {heading}")})
            body.clear()

        for line in lines:
            if line.startswith("## ") or line.startswith("### "):
                flush()
                if line.startswith("## "):
                    h2, h3 = line[3:].strip(), ""
                else:
                    h3 = line[4:].strip()
            elif not line.startswith("# "):
                body.append(line)
        flush()
    return out


@lru_cache(maxsize=1)
def _weights() -> dict[str, float]:
    """越少段落出現的雙字詞越有鑑別力（IDF）：「浮標」到處都有，「下沉」「回浮」才是重點。"""
    all_sections = sections()
    count: dict[str, int] = {}
    for s in all_sections:
        for g in s["grams"]:
            count[g] = count.get(g, 0) + 1
    n = len(all_sections)
    return {g: math.log(1 + n / c) for g, c in count.items()}


def search(query: str, top: int = 3) -> list[dict]:
    weights = _weights()
    q = {g: weights[g] for g in _grams(query) if g in weights}   # 知識庫裡完全沒有的詞不計
    total = sum(q.values())
    if not total:
        return []
    scored = []
    for s in sections():
        hit = (sum(w for g, w in q.items() if g in s["grams"])
               + 0.5 * sum(w for g, w in q.items() if g in s["head_grams"])) / total
        if hit > 0.3:
            scored.append((hit, s))
    scored.sort(key=lambda x: -x[0])
    return [s for _, s in scored[:top]]
