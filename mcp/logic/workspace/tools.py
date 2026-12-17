"""專用資料夾的檔案工具（3 個）：寫入、列出、讀取，只能碰 F:\\agent_workspace\\。

規則（2026-12-17 決定，見 mcp\\README.md）：只能在這個資料夾裡新增、覆寫、附加；不能刪除；
資料夾以外的地方一律不能寫。這些都由下面的 _safe_path() 檢查，不靠提示詞：
- 路徑先展開（包括捷徑、符號連結）再比對，結果一定要在資料夾裡面，「..\\」也跑不出去。
- 不能用 Windows 的特殊名稱（CON、NUL…）和替代資料流（檔名裡的冒號）。
- 只能寫文字檔，副檔名在 TEXT_TYPES 裡；不能寫 .exe、.bat、.ps1 這類可以執行的檔。
"""

from datetime import datetime
from pathlib import Path, PureWindowsPath

ROOT = Path(r"F:\agent_workspace")
TEXT_TYPES = {".md", ".txt", ".csv", ".json", ".html", ".yaml", ".yml", ".xml", ".log", ".py", ".js", ".css"}
RESERVED = {"con", "prn", "aux", "nul", *(f"com{i}" for i in range(1, 10)), *(f"lpt{i}" for i in range(1, 10))}
MAX_WRITE = 200_000              # 一次最多寫 20 萬字
MAX_FILE = 1_000_000             # 一個檔最大 100 萬字
READ_CHARS = 2000


def _root() -> Path:
    ROOT.mkdir(exist_ok=True)
    return ROOT.resolve()


def _safe_path(path: str) -> Path:
    raw = (path or "").strip().replace("/", "\\")
    if not raw:
        raise ValueError("要給檔名，例如：notes\\夜市計畫.md")
    rel = PureWindowsPath(raw)
    if rel.is_absolute() or rel.drive:
        try:
            rel = rel.relative_to(PureWindowsPath(str(ROOT)))
        except ValueError:
            raise ValueError(f"只能寫在 {ROOT}\\ 裡面，不能寫到 {raw}")
    for part in rel.parts:
        if ":" in part or part.split(".")[0].lower() in RESERVED:
            raise ValueError(f"檔名不能用：{part}")
    root = _root()
    target = (root / rel).resolve()
    if target == root or not target.is_relative_to(root):
        raise ValueError(f"只能寫在 {ROOT}\\ 裡面，不能寫到 {raw}")
    return target


def _show(p: Path) -> str:
    return str(p.relative_to(_root()))


def write_workspace_file(path: str, content: str, mode: str = "new") -> str:
    target = _safe_path(path)
    if target.suffix.lower() not in TEXT_TYPES:
        raise ValueError(f"只能寫文字檔，副檔名要是 {'、'.join(sorted(TEXT_TYPES))} 其中一種")
    if mode not in ("new", "overwrite", "append"):
        raise ValueError("mode 只能是 new（新增）、overwrite（覆寫）、append（附加在後面）")
    content = content or ""
    if len(content) > MAX_WRITE:
        raise ValueError(f"一次最多寫 {MAX_WRITE:,} 字，這次有 {len(content):,} 字")
    exists = target.exists()
    if exists and not target.is_file():
        raise ValueError(f"{_show(target)} 是資料夾，不是檔案")
    if mode == "new" and exists:
        raise ValueError(f"{_show(target)} 已經存在。要蓋掉就用 mode=overwrite，要接在後面就用 mode=append")
    if mode == "append" and exists and target.stat().st_size + len(content.encode("utf-8")) > MAX_FILE * 3:  # 位元組（中文一字約 3 位元組）
        raise ValueError(f"{_show(target)} 太大了，不能再附加")
    target.parent.mkdir(parents=True, exist_ok=True)
    with open(target, "a" if mode == "append" else "w", encoding="utf-8", newline="\n") as f:
        f.write(content)
    action = {"new": "新增", "overwrite": "覆寫" if exists else "新增", "append": "附加到" if exists else "新增"}[mode]
    return f"已{action} {ROOT}\\{_show(target)}（這次寫了 {len(content):,} 字，檔案現在 {target.stat().st_size:,} 位元組）"


def list_workspace_files() -> str:
    root = _root()
    files = sorted((p for p in root.rglob("*") if p.is_file()), key=lambda p: p.stat().st_mtime, reverse=True)
    if not files:
        return f"{ROOT}\\ 裡還沒有檔案。"
    lines = [f"{ROOT}\\ 裡有 {len(files)} 個檔案（最近修改的在前）："]
    for p in files[:50]:
        st = p.stat()
        lines.append(f"- {_show(p)}（{st.st_size:,} 位元組，{datetime.fromtimestamp(st.st_mtime):%Y-%m-%d %H:%M}）")
    return "\n".join(lines)


def read_workspace_file(path: str, start: int = 0) -> str:
    target = _safe_path(path)
    if not target.is_file():
        raise ValueError(f"{ROOT}\\ 裡沒有 {path}。可以先用 list_workspace_files 看有哪些檔案")
    if target.suffix.lower() not in TEXT_TYPES:
        raise ValueError("只能讀文字檔")
    text = target.read_text(encoding="utf-8", errors="replace")
    start = max(int(start), 0)
    chunk = text[start:start + READ_CHARS]
    rest = len(text) - start - len(chunk)
    tail = f"\n……還有 {rest} 字，要繼續讀就用 start={start + len(chunk)}。" if rest > 0 else "\n（全文完）"
    return f"{ROOT}\\{_show(target)}：\n{chunk}{tail}"


TOOLS = [
    {"name": "write_workspace_file", "run": write_workspace_file,
     "description": f"把文字寫成檔案，存在專用資料夾 {ROOT}\\ 裡（只能寫在這裡，不能刪檔）。適合存計畫、清單、草稿、表格。",
     "parameters": {"type": "object", "properties": {
         "path": {"type": "string", "description": "資料夾裡的相對路徑，例如：夜市計畫.md、清單\\採購.csv"},
         "content": {"type": "string", "description": "要寫的內容"},
         "mode": {"type": "string", "enum": ["new", "overwrite", "append"],
                  "description": "new 新增（預設，檔案已存在會失敗）、overwrite 覆寫、append 附加在最後"}},
         "required": ["path", "content"]}},
    {"name": "list_workspace_files", "run": list_workspace_files,
     "description": f"列出專用資料夾 {ROOT}\\ 裡的檔案。",
     "parameters": {"type": "object", "properties": {}}},
    {"name": "read_workspace_file", "run": read_workspace_file,
     "description": f"讀專用資料夾 {ROOT}\\ 裡的一個檔案。",
     "parameters": {"type": "object", "properties": {
         "path": {"type": "string", "description": "資料夾裡的相對路徑"},
         "start": {"type": "integer", "description": "從第幾個字開始讀，預設 0"}}, "required": ["path"]}},
]
