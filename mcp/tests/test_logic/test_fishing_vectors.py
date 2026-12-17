"""釣魚知識的向量查詢測試（不用開向量伺服器：用假的向量代替）。

在 F:\\moe\\mcp 底下執行：python tests\\test_logic\\test_fishing_vectors.py
"""

import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from logic.fishing_conditions import tools, vectors  # noqa: E402

# 釣魚知識不放上 GitHub：沒有知識檔時，用到真段落的測試就跳過
HAS_KNOWLEDGE = any(vectors.knowledge.KNOWLEDGE_DIR.glob("*.txt"))
NO_KNOWLEDGE = "沒有釣魚知識 data\\knowledge\\（不放上 GitHub）"

DIM = 8


def fake_embed(texts, timeout=60):
    """同樣的字給同樣的向量；含「下沉」的文字都指向同一個方向，用來測「意思接近」。"""
    out = []
    for t in texts:
        if "下沉" in t:
            v = np.zeros(DIM, dtype=np.float32)
            v[0] = 1
        else:
            v = np.random.default_rng(abs(hash(t)) % 2**32).standard_normal(DIM).astype(np.float32)
            v[0] = 0
        out.append(v / np.linalg.norm(v))
    fake_embed.calls += len(texts)
    return np.stack(out)


@unittest.skipUnless(HAS_KNOWLEDGE, NO_KNOWLEDGE)
class Vectors(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.file = Path(self.tmp.name) / "vectors.npz"
        vectors._cache.clear()
        fake_embed.calls = 0
        self.patches = [mock.patch.object(vectors, "VECTOR_FILE", self.file),
                        mock.patch.object(vectors, "_embed", fake_embed)]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        vectors._cache.clear()
        self.tmp.cleanup()

    def test_builds_once_then_reuses_file(self):
        n = len(vectors.index())
        self.assertTrue(self.file.is_file())
        self.assertEqual(fake_embed.calls, n)
        vectors._cache.clear()                 # 模擬重新開程式：讀檔，不用重算
        vectors.index()
        self.assertEqual(fake_embed.calls, n)

    def test_only_changed_sections_are_redone(self):
        n = len(vectors.index())
        vectors._cache.clear()
        real = vectors.knowledge.sections()
        changed = [dict(real[0], text=real[0]["text"] + "（改過）")] + real[1:]
        with mock.patch.object(vectors.knowledge, "sections", lambda: changed):
            vectors.index()
        self.assertEqual(fake_embed.calls, n + 1)

    def test_new_model_redoes_everything(self):
        n = len(vectors.index())
        vectors._cache.clear()
        with mock.patch.object(vectors, "MODEL", "另一個模型"):
            vectors.index()
        self.assertEqual(fake_embed.calls, 2 * n)

    def test_finds_by_meaning(self):
        hits = vectors.search("浮標一直下沉")
        self.assertTrue(hits)
        self.assertIn("下沉", vectors._doc_text(hits[0]))

    def test_nothing_close_enough(self):
        with mock.patch.object(vectors, "MIN_SCORE", 1.01):
            self.assertEqual(vectors.search("隨便問問"), [])

    def test_server_down_returns_none(self):
        with mock.patch.object(vectors, "_embed", side_effect=OSError("連不上")):
            self.assertIsNone(vectors.search("浮標"))


@unittest.skipUnless(HAS_KNOWLEDGE, NO_KNOWLEDGE)
class ToolFallback(unittest.TestCase):
    def test_uses_keywords_when_server_down(self):
        with mock.patch.object(vectors, "search", return_value=None):
            text = tools.search_fishing_knowledge("浮標一直沉下去")
        self.assertIn("改用關鍵字比對", text)
        self.assertIn("signal_reading.txt", text)

    def test_says_meaning_when_vectors_work(self):
        hit = dict(vectors.knowledge.sections()[0], score=0.9)
        with mock.patch.object(vectors, "search", return_value=[hit]):
            text = tools.search_fishing_knowledge("隨便")
        self.assertIn("依意思比對", text)
        self.assertIn("沒回答到的部分", text)    # 找到了但不夠時，也提示可以上網查

    def test_not_found(self):
        with mock.patch.object(vectors, "search", return_value=[]):
            text = tools.search_fishing_knowledge("牛肉麵")
        self.assertIn("找不到", text)
        self.assertIn("web_search", text)        # 找不到時提示可以上網查（2026-12-18）


if __name__ == "__main__":
    unittest.main(verbosity=2)
