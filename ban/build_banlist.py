# -*- coding: utf-8 -*-
"""
build_banlist.py — 產生「封鎖清單」：模型詞彙表裡不准模型輸出的 token 編號

原理（logit bias / token banning）：
    模型每寫一小塊（token）之前，會替詞彙表裡每個 token 打分數、換成機率再抽籤。
    把某些 token 的分數設成負無限大，它們就永遠抽不到，模型只能從剩下的候選裡挑。
    這支程式負責找出「要封鎖哪些 token」，實際封鎖由 ban_proxy.py 在每次請求時加上。

目前支援的類別：
    simplified：含有「簡體專用字」的 token。判斷方式（兩個條件都成立才算）：
                1. 用 Windows 內建的簡轉繁（LCMapStringEx）轉換後會變成別的字
                2. 不在 Big5（cp950，台灣常用字集）裡
                所以「台、里、后、只、干、面、志」這些台灣也用的字不會被誤封。
    emoji：     含有 emoji 的 token，以及 emoji 編碼的共用開頭片段
                （例如 🎣🚀📝 在 UTF-8 裡都以 F0 9F 開頭，封掉這個片段就擋住一大批）。

為什麼直接讀 GGUF 檔：
    詞彙表就存在模型檔的開頭（tokenizer.ggml.tokens），直接讀可以拿到每個 token
    精確的位元組內容，不需要先啟動伺服器。

注意：
    - 封鎖清單是照「token 編號」記錄的，只適用於同一個分詞器（詞彙表）的模型。
      換模型（包括無審查版）後要重新產生，ban_proxy.py 啟動時也會比對詞彙表大小。
    - 只能在 Windows 上執行（用到 Windows 的簡轉繁 API）。

用法：
    python ban\\build_banlist.py --model models\\Qwen4-35B-A3B-UD-IQ4_XS-00001-of-00002.gguf --out ban\\banlist-qwen4.json
"""
import argparse
import ctypes
import datetime
import json
import os
import struct
import sys
from ctypes import wintypes

# ---- GGUF 檔案讀取 ---------------------------------------------------------------
# GGUF 開頭的格式：魔術字 'GGUF'、版本、tensor 數量、metadata 數量，接著是一筆筆 metadata（鍵、型別、值）。
# 我們只需要兩筆：tokenizer.ggml.tokens（每個 token 的文字）和 tokenizer.ggml.token_type（token 種類）。

# metadata 值的型別代碼 → 固定長度型別的 struct 格式
_FIXED = {0: "B", 1: "b", 2: "H", 3: "h", 4: "I", 5: "i", 6: "f", 7: "?", 10: "Q", 11: "q", 12: "d"}
_STRING, _ARRAY = 8, 9


class _Reader:
    """循序讀取 GGUF 檔的小工具（小端序）"""

    def __init__(self, f):
        self.f = f

    def read(self, fmt):
        size = struct.calcsize("<" + fmt)
        return struct.unpack("<" + fmt, self.f.read(size))[0]

    def string(self):
        n = self.read("Q")
        return self.f.read(n)

    def skip_value(self, vtype):
        """不需要的 metadata 直接跳過（陣列要逐一跳過，因為字串長度不固定）"""
        if vtype in _FIXED:
            self.f.seek(struct.calcsize("<" + _FIXED[vtype]), os.SEEK_CUR)
        elif vtype == _STRING:
            self.f.seek(self.read("Q"), os.SEEK_CUR)
        elif vtype == _ARRAY:
            etype, count = self.read("I"), self.read("Q")
            if etype in _FIXED:
                self.f.seek(struct.calcsize("<" + _FIXED[etype]) * count, os.SEEK_CUR)
            else:
                for _ in range(count):
                    self.skip_value(etype)
        else:
            raise ValueError(f"不認得的 GGUF 型別代碼：{vtype}")


def read_vocab(path):
    """回傳 (tokens, token_types, tokenizer_model)：tokens 是 GGUF 裡存的原始字串（bytes）"""
    with open(path, "rb") as f:
        r = _Reader(f)
        if f.read(4) != b"GGUF":
            raise ValueError(f"{path} 不是 GGUF 檔")
        r.read("I")                       # 版本
        r.read("Q")                       # tensor 數量（用不到）
        kv_count = r.read("Q")
        tokens, types, model = None, None, None
        for _ in range(kv_count):
            key = r.string().decode("utf-8")
            vtype = r.read("I")
            if key == "tokenizer.ggml.tokens":
                etype, count = r.read("I"), r.read("Q")
                tokens = [r.string() for _ in range(count)]
            elif key == "tokenizer.ggml.token_type":
                etype, count = r.read("I"), r.read("Q")
                fmt = _FIXED[etype]
                types = list(struct.unpack("<" + fmt * count, f.read(struct.calcsize("<" + fmt) * count)))
            elif key == "tokenizer.ggml.model":
                model = r.string().decode("utf-8")
            else:
                r.skip_value(vtype)
            if tokens is not None and types is not None and model is not None:
                break
    if tokens is None:
        raise ValueError("模型檔裡找不到詞彙表（tokenizer.ggml.tokens）")
    return tokens, types, model


# ---- 把 GGUF 裡的 token 字串還原成真正的位元組 -------------------------------------------
# BPE（GPT-2 系列）分詞器把每個位元組對應到一個「看得見的字元」再存檔（例如空白存成 Ġ）。
# 這裡建立反向對照表，把存檔的字串還原回原本的位元組。

def _bytes_to_unicode():
    bs = list(range(ord("!"), ord("~") + 1)) + list(range(ord("¡"), ord("¬") + 1)) + list(range(ord("®"), ord("ÿ") + 1))
    cs = bs[:]
    n = 0
    for b in range(256):
        if b not in bs:
            bs.append(b)
            cs.append(256 + n)
            n += 1
    return {chr(c): b for b, c in zip(bs, cs)}


_U2B = _bytes_to_unicode()


def token_bytes(raw):
    """GGUF 存的 token 字串 → 實際輸出的位元組；遇到對照表外的字元（特殊 token）就原樣用 UTF-8"""
    text = raw.decode("utf-8", errors="replace")
    out = bytearray()
    for ch in text:
        if ch in _U2B:
            out.append(_U2B[ch])
        else:
            out += ch.encode("utf-8")
    return bytes(out)


# ---- 簡體專用字判斷 ------------------------------------------------------------------
_k32 = ctypes.WinDLL("kernel32", use_last_error=True)
_LCMAP_TRADITIONAL_CHINESE = 0x04000000
_lcmap = _k32.LCMapStringEx
_lcmap.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.LPCWSTR, ctypes.c_int,
                   wintypes.LPWSTR, ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p]


def _to_traditional(s):
    """用 Windows 內建的簡轉繁（逐字轉換）"""
    buf = ctypes.create_unicode_buffer(len(s) * 2 + 4)
    n = _lcmap("zh-CN", _LCMAP_TRADITIONAL_CHINESE, s, len(s), buf, len(buf), None, None, None)
    return buf.value[:n]


def _in_big5(ch):
    try:
        ch.encode("cp950")
        return True
    except UnicodeEncodeError:
        return False


_simp_cache = {}


def is_simplified_only(ch):
    """是不是簡體專用字：有不同的繁體寫法，而且不在 Big5 裡"""
    if ch not in _simp_cache:
        o = ord(ch)
        cjk = 0x4E00 <= o <= 0x9FFF or 0x3400 <= o <= 0x4DBF
        _simp_cache[ch] = cjk and not _in_big5(ch) and _to_traditional(ch) != ch
    return _simp_cache[ch]


# ---- emoji 判斷 ----------------------------------------------------------------------
# 這些區段裡幾乎都是 emoji 或裝飾符號，中文、標點、箭頭（←→）、破折號（—）都不在裡面。
EMOJI_RANGES = [
    (0x2300, 0x23FF),    # 技術符號：⌚ ⏰ ⏳ ⏩
    (0x2600, 0x27BF),    # 雜項符號與裝飾符號：☀ ☕ ★ ♥ ✅ ✨ ❤ ✔ ➡
    (0x2B00, 0x2BFF),    # ⬆ ⬇ ⭐ ⭕
    (0x1F000, 0x1FFFF),  # 絕大部分的 emoji：😊 🎣 🚀 📝 👨 🏊
    (0xFE0F, 0xFE0F),    # emoji 樣式選擇符（接在 ⚠ 這類符號後面）
]


def _in_emoji_ranges(lo, hi):
    return any(a <= lo and hi <= b for a, b in EMOJI_RANGES)


def _partial_tail_range(b):
    """
    如果 token 結尾是「還沒寫完的 UTF-8 字元」（例如只有 F0 9F），回傳這個開頭可能組成的字元範圍。
    例如 F0 9F → U+1F000～U+1FFFF。沒有未完成的結尾就回傳 None。
    """
    for back in range(1, min(4, len(b)) + 1):
        lead = b[-back]
        if lead & 0xC0 == 0x80:          # 中間位元組，繼續往前找開頭
            continue
        need = 2 if lead & 0xE0 == 0xC0 else 3 if lead & 0xF0 == 0xE0 else 4 if lead & 0xF8 == 0xF0 else 1
        if need <= back:                 # 這個字元已經完整，沒有未完成的結尾
            return None
        prefix = b[-back:]
        lo = (prefix + b"\x80" * (need - back)).decode("utf-8", errors="ignore")
        hi = (prefix + b"\xbf" * (need - back)).decode("utf-8", errors="ignore")
        if len(lo) == 1 and len(hi) == 1:
            return ord(lo), ord(hi)
        return None
    return None


def is_emoji_token(b, text):
    """含有完整的 emoji，或結尾是「只可能組成 emoji」的未完成片段"""
    if any(_in_emoji_ranges(ord(c), ord(c)) for c in text):
        return True
    rng = _partial_tail_range(b)
    return bool(rng and _in_emoji_ranges(*rng))


# ---- 主程式 --------------------------------------------------------------------------
def main():
    ap = argparse.ArgumentParser(description="產生模型的封鎖清單（簡體專用字、emoji）")
    ap.add_argument("--model", required=True, help="GGUF 模型檔（有分檔時用第一個）")
    ap.add_argument("--out", required=True, help="輸出的 JSON 檔")
    args = ap.parse_args()

    tokens, types, tok_model = read_vocab(args.model)
    print(f"詞彙表：{len(tokens)} 個 token（分詞器：{tok_model}）")
    if tok_model != "gpt2":
        print("警告：分詞器不是 gpt2 類型的 BPE，位元組還原方式可能不適用，請檢查結果。", file=sys.stderr)

    cats = {"simplified": [], "emoji": []}
    samples = {"simplified": [], "emoji": []}
    for i, raw in enumerate(tokens):
        if types and types[i] != 1:      # 1 = 一般 token；控制用的特殊 token（<|im_start|> 等）不處理
            continue
        b = token_bytes(raw)
        text = b.decode("utf-8", errors="replace")
        if any(is_simplified_only(c) for c in text):
            cats["simplified"].append(i)
            if len(samples["simplified"]) < 40:
                samples["simplified"].append(text)
        if is_emoji_token(b, text):
            cats["emoji"].append(i)
            if len(samples["emoji"]) < 40:
                samples["emoji"].append(text if "�" not in text else b.hex(" "))

    simp_chars = sorted(c for c, v in _simp_cache.items() if v)
    out = {
        "說明": "封鎖清單：token 編號。由 ban\\build_banlist.py 產生，供 ban\\ban_proxy.py 使用。只適用於同一個詞彙表的模型。",
        "model_file": os.path.basename(args.model),
        "n_vocab": len(tokens),
        "created": datetime.datetime.now().isoformat(timespec="seconds"),
        "categories": cats,
        "simplified_chars": "".join(simp_chars),     # 判定為簡體專用字的字，方便人工檢查有沒有誤判
        "samples": samples,
    }
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False)
    print(f"簡體專用字：{len(simp_chars)} 個字，含這些字的 token：{len(cats['simplified'])} 個")
    print(f"emoji token：{len(cats['emoji'])} 個")
    print(f"已寫入 {args.out}")


if __name__ == "__main__":
    main()
