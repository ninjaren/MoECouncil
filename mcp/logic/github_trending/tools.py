"""GitHub 趨勢（1 個工具）：抓 github.com/trending 的熱門專案。改寫自 byte_town 的 github_tools.py。

GitHub 沒有官方的趨勢 API，所以直接讀趨勢頁面（只用標準函式庫，不用 BeautifulSoup）。
頁面改版時這裡可能要跟著改；抓不到時會照實說。專案描述是作者寫的原文（大多是英文）。
"""

import html
import re

from ..web.fetch import fetch

PERIODS = {"daily": ("今天", "today"), "weekly": ("本週", "this week"), "monthly": ("本月", "this month")}


def _text(fragment: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", fragment))).strip()


def parse_trending(page: str) -> list[dict]:
    repos = []
    for chunk in page.split('<article class="Box-row"')[1:]:
        m = re.search(r'<h2[^>]*>\s*<a[^>]*href="/([^"/?]+/[^"/?]+)"', chunk)
        if not m:
            continue
        repo = m.group(1)
        desc = re.search(r'<p class="col-9[^"]*"[^>]*>(.*?)</p>', chunk, re.S)
        lang = re.search(r'itemprop="programmingLanguage">(.*?)<', chunk)
        total = re.search(rf'href="/{re.escape(repo)}/stargazers"[^>]*>(.*?)</a>', chunk, re.S)
        gained = re.search(r"([\d,]+)\s+stars?\s+(?:today|this week|this month)", chunk)
        repos.append({
            "repo": repo,
            "description": _text(desc.group(1)) if desc else "",
            "language": _text(lang.group(1)) if lang else "",
            "total_stars": int(re.sub(r"\D", "", _text(total.group(1))) or 0) if total else 0,
            "gained_stars": int(gained.group(1).replace(",", "")) if gained else 0,
        })
    return repos


def get_github_trending(period: str = "weekly", language: str = "", count: int = 10) -> str:
    period = period if period in PERIODS else "weekly"
    count = min(max(int(count), 1), 25)
    lang = re.sub(r"[^a-z0-9+#.-]", "", (language or "").strip().lower().replace(" ", "-"))
    url = "https://github.com/trending" + (f"/{lang}" if lang else "") + f"?since={period}"
    _, _, page = fetch(url)
    repos = parse_trending(page)[:count]
    label = PERIODS[period][0]
    if not repos:
        return f"讀不到 GitHub {label}的熱門專案（{url}），可能是頁面改版或這個語言沒有資料。"
    lines = [f"GitHub {label}熱門專案{'（' + lang + '）' if lang else ''}，前 {len(repos)} 名（描述是作者寫的原文）："]
    for i, r in enumerate(repos, 1):
        meta = "｜".join(x for x in (r["language"], f"{label} +{r['gained_stars']:,} 星" if r["gained_stars"] else "",
                                     f"總共 {r['total_stars']:,} 星" if r["total_stars"] else "") if x)
        lines.append(f"{i}. {r['repo']}（{meta}）\n   https://github.com/{r['repo']}"
                     + (f"\n   {r['description']}" if r["description"] else ""))
    lines.append(f"來源：{url}（{label}依新增星星數排名）")
    return "\n".join(lines)


TOOLS = [
    {"name": "get_github_trending", "run": get_github_trending,
     "description": "查 GitHub 上最近最熱門的開源專案（依新增星星數排名），回傳專案名稱、語言、星星數、作者寫的描述。適合找新點子、看技術趨勢。",
     "parameters": {"type": "object", "properties": {
         "period": {"type": "string", "enum": ["daily", "weekly", "monthly"], "description": "daily 今天、weekly 本週（預設）、monthly 本月"},
         "language": {"type": "string", "description": "只看某種程式語言，例如 python、typescript；留空看全部"},
         "count": {"type": "integer", "description": "幾筆，1～25，預設 10"}}}},
]
