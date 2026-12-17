"""剪貼簿（2 個工具）：讀取、寫入 Windows 剪貼簿的文字。改寫自 byte_town 的 misc_tools.py。

用 pyperclip（這台電腦已經裝了）。只處理文字，圖片和檔案不管。
讀取時要注意：剪貼簿裡可能有你剛複製的密碼或個人資料，模型會看到全部內容。
"""

MAX_READ = 2000


def _pyperclip():
    try:
        import pyperclip
    except ImportError:
        raise RuntimeError("缺少 pyperclip 套件，要先安裝：pip install pyperclip")
    return pyperclip


def read_clipboard() -> str:
    text = _pyperclip().paste() or ""
    if not text.strip():
        return "剪貼簿是空的，或裡面不是文字（例如圖片、檔案）。"
    body = text[:MAX_READ] + (f"\n……後面還有 {len(text) - MAX_READ:,} 字沒顯示" if len(text) > MAX_READ else "")
    return f"剪貼簿內容（共 {len(text):,} 字）：\n{body}"


def write_clipboard(text: str) -> str:
    if not text:
        raise ValueError("要給要放進剪貼簿的文字")
    _pyperclip().copy(text)
    return f"已經放進剪貼簿（{len(text):,} 字），使用者按 Ctrl+V 就能貼上。"


TOOLS = [
    {"name": "read_clipboard", "run": read_clipboard,
     "description": "讀取使用者剪貼簿裡的文字（使用者剛剛複製的內容）。使用者說「我剛複製的」「剪貼簿裡的」時才用。",
     "parameters": {"type": "object", "properties": {}}},
    {"name": "write_clipboard", "run": write_clipboard,
     "description": "把文字放進使用者的剪貼簿，讓使用者直接按 Ctrl+V 貼上。使用者要求「幫我複製」「放到剪貼簿」時才用。",
     "parameters": {"type": "object", "properties": {
         "text": {"type": "string", "description": "要放進剪貼簿的文字"}}, "required": ["text"]}},
]
