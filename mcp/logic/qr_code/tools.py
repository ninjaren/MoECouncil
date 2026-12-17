"""QR code（1 個工具）：把文字或網址做成 QR code 圖片。改寫自 byte_town 的 misc_tools.py。

用 qrcode 套件（這台電腦已經裝了，連同 Pillow）。圖片存在專用資料夾 F:\\agent_workspace\\qr_code\\，
路徑檢查和存檔工具一樣（logic\\workspace\\tools.py 的 _safe_path），跑不出那個資料夾。
"""

import re
from datetime import datetime

from ..workspace.tools import ROOT, _safe_path

MAX_TEXT = 1000          # QR code 塞太多字會變得很密、手機很難掃


def create_qr_code(text: str, filename: str = "") -> str:
    if not text:
        raise ValueError("要給要做成 QR code 的文字或網址")
    if len(text) > MAX_TEXT:
        raise ValueError(f"內容太長（{len(text):,} 字），QR code 最多放 {MAX_TEXT} 字，手機才掃得出來")
    try:
        import qrcode
    except ImportError:
        raise RuntimeError("缺少 qrcode 套件，要先安裝：pip install qrcode[pil]")
    name = re.sub(r'[\\/:*?"<>|]', "", (filename or "").strip())
    name = re.sub(r"\.png$", "", name, flags=re.I).strip(" .")      # 去掉 .png 和頭尾的點、空白
    name = name or f"qr_{datetime.now():%Y%m%d_%H%M%S}"
    target = _safe_path(f"qr_code\\{name}.png")
    if target.exists():
        raise ValueError(f"qr_code\\{name}.png 已經存在，換一個檔名")
    qr = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_M, box_size=10, border=4)
    qr.add_data(text)
    qr.make(fit=True)
    target.parent.mkdir(parents=True, exist_ok=True)
    qr.make_image(fill_color="black", back_color="white").save(str(target))
    return f"已做好 QR code：{ROOT}\\qr_code\\{name}.png（內容 {len(text):,} 字，用手機相機掃描就能讀）"


TOOLS = [
    {"name": "create_qr_code", "run": create_qr_code,
     "description": f"把文字或網址做成 QR code 圖片，存在 {ROOT}\\qr_code\\，回傳圖片位置。適合做攤位的掃碼連結、Wi-Fi 分享、聯絡方式。",
     "parameters": {"type": "object", "properties": {
         "text": {"type": "string", "description": "要放進 QR code 的文字或網址"},
         "filename": {"type": "string", "description": "檔名（不用加 .png），留空會用時間自動命名"}}, "required": ["text"]}},
]
