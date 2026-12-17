"""把 HTML 變成純文字、把 RSS/Atom 變成文章清單，只用標準函式庫。"""

import html
import re
import xml.etree.ElementTree as ET
from html.parser import HTMLParser

SKIP = {"script", "style", "noscript", "svg", "nav", "footer", "header", "form", "iframe", "button", "aside", "template"}
BLOCK = {"p", "div", "br", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6", "section", "article", "table", "ul", "ol", "pre", "blockquote"}


class _Text(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts, self.skip, self.title, self.in_title = [], 0, "", False

    def handle_starttag(self, tag, attrs):
        if tag in SKIP:
            self.skip += 1
        elif tag == "title":
            self.in_title = True
        elif tag in BLOCK:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in SKIP and self.skip:
            self.skip -= 1
        elif tag == "title":
            self.in_title = False
        elif tag in BLOCK:
            self.parts.append("\n")

    def handle_data(self, data):
        if self.in_title:
            self.title += data
        elif not self.skip:
            self.parts.append(data)


def html_to_text(page: str) -> tuple[str, str]:
    """回傳 (標題, 內文)。內文去掉多餘空白，太短的行（選單、按鈕）合併掉。"""
    p = _Text()
    p.feed(page)
    lines = [re.sub(r"\s+", " ", line).strip() for line in "".join(p.parts).split("\n")]
    lines = [l for l in lines if len(l) >= 2]
    out = []
    for l in lines:                                   # 去掉連續重複的行
        if not out or out[-1] != l:
            out.append(l)
    return p.title.strip(), "\n".join(out)


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _child(el, *names):
    for c in el:
        if _local(c.tag) in names:
            return c
    return None


def _text(el) -> str:
    if el is None:
        return ""
    t = "".join(el.itertext()).strip()
    return re.sub(r"\s+", " ", html_to_text(html.unescape(t))[1] if "<" in t else t)


def parse_feed(xml_text: str) -> tuple[str, list[dict]]:
    """RSS 2.0 或 Atom → (來源名稱, [{"title", "link", "date", "summary"}])。"""
    root = ET.fromstring(xml_text.encode("utf-8") if isinstance(xml_text, str) else xml_text)
    channel = _child(root, "channel")
    if channel is None:                               # Atom 沒有 channel
        channel = root
    name = _text(_child(channel, "title"))
    items = []
    for el in channel.iter():
        if _local(el.tag) not in ("item", "entry"):
            continue
        link_el = _child(el, "link")
        link = (link_el.get("href") or _text(link_el)) if link_el is not None else ""
        items.append({
            "title": _text(_child(el, "title")),
            "link": link,
            "date": _text(_child(el, "pubDate", "published", "updated", "date")),
            "summary": _text(_child(el, "description", "summary", "content"))[:200],
        })
    return name, items
