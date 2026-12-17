"""web 與 workspace 的邏輯測試（不連網、不用開模型）。

在 F:\\moe\\mcp 底下執行：python tests\\test_logic\\test_web_workspace.py
"""

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from logic.shared.http import FetchError                  # noqa: E402
from logic.web import extract, fetch                       # noqa: E402
from logic.workspace import tools as ws                    # noqa: E402


class Extract(unittest.TestCase):
    def test_html(self):
        title, text = extract.html_to_text(
            "<html><head><title>標題</title><script>var x=1</script></head>"
            "<body><nav>選單</nav><h1>大標</h1><p>第一段&amp;文字</p><p>第二段</p><footer>版權</footer></body></html>")
        self.assertEqual(title, "標題")
        self.assertEqual(text, "大標\n第一段&文字\n第二段")

    def test_rss(self):
        name, items = extract.parse_feed(
            "<rss><channel><title>新聞</title><item><title>A</title><link>https://a.tw/1</link>"
            "<pubDate>Wed, 16 Dec 2026 10:00:00 +0800</pubDate><description>&lt;p&gt;摘要&lt;/p&gt;</description></item></channel></rss>")
        self.assertEqual(name, "新聞")
        self.assertEqual(items[0]["link"], "https://a.tw/1")
        self.assertEqual(items[0]["summary"], "摘要")

    def test_atom(self):
        name, items = extract.parse_feed(
            '<feed xmlns="http://www.w3.org/2005/Atom"><title>部落格</title>'
            '<entry><title>B</title><link href="https://b.tw/2"/><updated>2026-12-16</updated></entry></feed>')
        self.assertEqual((name, items[0]["title"], items[0]["link"]), ("部落格", "B", "https://b.tw/2"))


class UrlCheck(unittest.TestCase):
    def test_blocks_local_and_private(self):
        for url in ["http://127.0.0.1:8080/v1/models", "http://localhost:8090/", "http://192.168.1.1/",
                    "http://10.0.0.5/", "http://[::1]/", "file:///C:/Windows/win.ini", "ftp://example.com/"]:
            with self.assertRaises(FetchError, msg=url):
                fetch.check_url(url)


class Workspace(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name) / "agent_workspace"
        self.patch = mock.patch.object(ws, "ROOT", self.root)
        self.patch.start()

    def tearDown(self):
        self.patch.stop()
        self.tmp.cleanup()

    def test_write_append_read(self):
        ws.write_workspace_file("計畫\\夜市.md", "第一行\n")
        ws.write_workspace_file("計畫/夜市.md", "第二行\n", mode="append")
        self.assertEqual((self.root / "計畫" / "夜市.md").read_text(encoding="utf-8"), "第一行\n第二行\n")
        self.assertIn("第二行", ws.read_workspace_file("計畫\\夜市.md"))
        self.assertIn("夜市.md", ws.list_workspace_files())

    def test_new_does_not_overwrite(self):
        ws.write_workspace_file("a.txt", "1")
        with self.assertRaises(ValueError):
            ws.write_workspace_file("a.txt", "2")
        ws.write_workspace_file("a.txt", "2", mode="overwrite")
        self.assertEqual((self.root / "a.txt").read_text(encoding="utf-8"), "2")

    def test_cannot_escape(self):
        outside = Path(self.tmp.name) / "outside.txt"
        for bad in ["..\\outside.txt", "../outside.txt", "a\\..\\..\\outside.txt", str(outside),
                    "C:\\Windows\\x.txt", "F:\\moe\\agents_team\\x.md", "a.txt:secret", "NUL.txt", "con"]:
            with self.assertRaises(ValueError, msg=bad):
                ws.write_workspace_file(bad, "x")
        self.assertFalse(outside.exists())

    def test_absolute_inside_is_ok(self):
        ws.write_workspace_file(str(self.root / "b.md"), "ok")
        self.assertTrue((self.root / "b.md").exists())

    def test_no_executables(self):
        for name in ["run.bat", "x.ps1", "a.exe", "noext"]:
            with self.assertRaises(ValueError, msg=name):
                ws.write_workspace_file(name, "x")

    def test_junction_cannot_escape(self):
        outside = Path(self.tmp.name) / "outside"
        outside.mkdir()
        self.root.mkdir(exist_ok=True)
        link = self.root / "link"
        r = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(outside)], capture_output=True)
        if r.returncode != 0:
            self.skipTest("這台電腦不能建立連結")
        with self.assertRaises(ValueError):
            ws.write_workspace_file("link\\x.txt", "x")
        self.assertFalse((outside / "x.txt").exists())


if __name__ == "__main__":
    unittest.main(verbosity=2)
