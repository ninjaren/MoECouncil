r"""用向量模型查釣魚知識：把每段知識和問題都換成一串數字，挑數字最接近的幾段（2026-12-17）。

為什麼不用向量資料庫：只有約 500 段，向量存成一個檔案（data\knowledge_vectors.npz，約 2 MB），
每次查詢把 500 段全部比一遍也不到 0.1 秒。資料變成幾萬段時再換資料庫。

向量檔裡存：每段的向量、每段原文的指紋、用哪個模型做的。
  - 知識文件改過：只重做指紋對不上的那幾段。
  - 換了向量模型：整份重做，因為不同模型的數字不能互相比。

向量伺服器（8082，scripts\start-server.ps1 會一起開；不加 -NoEmbedding 就有）沒開時，search() 回傳 None，
由 knowledge.search() 改用兩字一組的關鍵字比對。
"""

import hashlib
import json
import urllib.request
from pathlib import Path

import numpy as np

from . import knowledge

EMBED_URL = "http://127.0.0.1:8082/v1/embeddings"
MODEL = "Qwen3-Embedding-0.6B-Q8_0"
VECTOR_FILE = Path(__file__).resolve().parent / "data" / "knowledge_vectors.npz"
BATCH = 16
# Qwen3-Embedding 的用法：問題前面要加一句說明它要找什麼，知識段落不用加
QUERY_PREFIX = "Instruct: 根據釣魚相關的問題，找出能回答它的知識段落\nQuery:"
MIN_SCORE = 0.65     # 最接近的那段低於這個分數，就當作知識庫裡沒有。
# 12/17 校正：12 題跟釣魚知識無關的問題最高 0.63（颱風天去海邊），28 題該找到的最低 0.66（怎麼綁子線）。
# 兩邊只差 0.03，很窄：知識變多或換模型後要用考題重新校正。

_cache: dict = {}


def _embed(texts: list[str], timeout: int = 60) -> np.ndarray:
    """把幾段文字送去向量伺服器，回傳每段的向量（已經縮放成長度 1，內積就是相似度）。"""
    body = json.dumps({"input": texts, "model": MODEL}).encode()
    req = urllib.request.Request(EMBED_URL, body, {"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        data = json.load(r)["data"]
    vecs = np.array([d["embedding"] for d in sorted(data, key=lambda d: d["index"])], dtype=np.float32)
    return vecs / np.linalg.norm(vecs, axis=1, keepdims=True)


def _doc_text(s: dict) -> str:
    return f"{s['title']} > {s['heading']}\n{s['text']}" if s["heading"] else f"{s['title']}\n{s['text']}"


def _fingerprint(s: dict) -> str:
    return hashlib.sha1(_doc_text(s).encode("utf-8")).hexdigest()


def index() -> np.ndarray:
    """拿到每一段的向量（順序跟 knowledge.sections() 一樣）。缺的、改過的才去重算，算完存檔。"""
    sections = knowledge.sections()
    prints = [_fingerprint(s) for s in sections]
    if _cache.get("prints") == prints:
        return _cache["vectors"]
    old = {}
    if VECTOR_FILE.is_file():
        saved = np.load(VECTOR_FILE)
        if str(saved["model"]) == MODEL:
            old = dict(zip(saved["prints"].tolist(), saved["vectors"]))
    todo = [i for i, p in enumerate(prints) if p not in old]
    for start in range(0, len(todo), BATCH):
        batch = todo[start:start + BATCH]
        for i, v in zip(batch, _embed([_doc_text(sections[i]) for i in batch], timeout=300)):
            old[prints[i]] = v
    vectors = np.stack([old[p] for p in prints])
    if todo:
        np.savez(VECTOR_FILE, model=np.array(MODEL), prints=np.array(prints), vectors=vectors)
    _cache.update(prints=prints, vectors=vectors)
    return vectors


def search(query: str, top: int = 3) -> list[dict] | None:
    """回傳最接近的幾段；全都不夠接近就回傳 []；向量伺服器沒開就回傳 None。"""
    try:
        vectors = index()
        q = _embed([QUERY_PREFIX + query])[0]
    except OSError:          # 連不上伺服器、逾時（urllib 的錯誤都屬於 OSError）
        return None
    scores = vectors @ q
    best = np.argsort(-scores)[:top]
    if scores[best[0]] < MIN_SCORE:
        return []
    sections = knowledge.sections()
    return [{**sections[i], "score": float(scores[i])} for i in best]
