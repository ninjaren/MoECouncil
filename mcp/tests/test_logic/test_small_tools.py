"""GitHub 趨勢、剪貼簿、QR code、IP 查詢的邏輯測試（不連網、不碰真的剪貼簿）。

在 F:\\moe\\mcp 底下執行：python tests\\test_logic\\test_small_tools.py
"""

import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from logic.clipboard import tools as clip                # noqa: E402
from logic.github_trending import tools as gh            # noqa: E402
from logic.ip_lookup import tools as ip                  # noqa: E402
from logic.qr_code import tools as qr                    # noqa: E402
from logic.workspace import tools as ws                  # noqa: E402

PAGE = '''<html><article class="Box-row">
  <h2 class="h3 lh-condensed"><a href="/owner/cool-tool" class="Link">owner / cool-tool</a></h2>
  <p class="col-9 color-fg-muted my-1 pr-4">A &amp; B tool</p>
  <span itemprop="programmingLanguage">Python</span>
  <a href="/owner/cool-tool/stargazers" class="Link">  <svg></svg> 12,345 </a>
  <span class="d-inline-block float-sm-right">  1,234 stars this week </span>
</article><article class="Box-row">
  <h2><a href="/a/b">a / b</a></h2>
</article></html>'''


class GithubTrending(unittest.TestCase):
    def test_parse(self):
        repos = gh.parse_trending(PAGE)
        self.assertEqual(repos[0], {"repo": "owner/cool-tool", "description": "A & B tool", "language": "Python",
                                    "total_stars": 12345, "gained_stars": 1234})
        self.assertEqual(repos[1]["repo"], "a/b")             # 沒有描述、語言也要讀得到

    def test_report_and_bad_language(self):
        with mock.patch.object(gh, "fetch", return_value=("u", "text/html", PAGE)) as f:
            text = gh.get_github_trending("weekly", "C++ / ../x", 1)
        self.assertIn("owner/cool-tool", text)
        self.assertNotIn("a/b", text)                          # count=1
        lang_part = f.call_args[0][0].split("/trending/")[1].split("?")[0]
        self.assertNotIn("/", lang_part)                       # 斜線被拿掉，跑不到別的網址

    def test_empty_page(self):
        with mock.patch.object(gh, "fetch", return_value=("u", "text/html", "<html></html>")):
            self.assertIn("讀不到", gh.get_github_trending())


class Clipboard(unittest.TestCase):
    def test_read_write(self):
        fake = mock.Mock()
        fake.paste.return_value = "x" * 2100
        with mock.patch.object(clip, "_pyperclip", return_value=fake):
            self.assertIn("後面還有 100 字", clip.read_clipboard())
            clip.write_clipboard("你好")
            fake.copy.assert_called_once_with("你好")
            fake.paste.return_value = "  "
            self.assertIn("是空的", clip.read_clipboard())
            with self.assertRaises(ValueError):
                clip.write_clipboard("")


class QRCode(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name) / "agent_workspace"
        self.patches = [mock.patch.object(ws, "ROOT", self.root), mock.patch.object(qr, "ROOT", self.root)]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.tmp.cleanup()

    def test_create_and_names(self):
        qr.create_qr_code("https://example.com", "攤位.png")
        self.assertTrue((self.root / "qr_code" / "攤位.png").exists())
        qr.create_qr_code("x", "..\\..\\evil")                 # 斜線和頭尾的點都拿掉，留在資料夾裡
        self.assertTrue((self.root / "qr_code" / "evil.png").exists())
        self.assertFalse((Path(self.tmp.name) / "evil.png").exists())
        with self.assertRaises(ValueError):
            qr.create_qr_code("https://example.com", "攤位")    # 不會蓋掉舊的

    def test_limits(self):
        with self.assertRaises(ValueError):
            qr.create_qr_code("")
        with self.assertRaises(ValueError):
            qr.create_qr_code("a" * 1001)


class IPLookup(unittest.TestCase):
    def test_bad_input(self):
        for bad in ["http://github.com", "github.com/a", "8.8.8.8 ; rm", "台灣"]:
            with self.assertRaises(ValueError, msg=bad):
                ip.get_ip_info(bad)

    def test_private_and_success(self):
        with mock.patch.object(ip, "get_json", return_value={"status": "fail", "message": "private range"}):
            self.assertIn("內網位址", ip.get_ip_info("192.168.1.1"))
        ok = {"status": "success", "query": "8.8.8.8", "country": "United States", "regionName": "Virginia",
              "city": "Ashburn", "isp": "Google LLC", "org": "Google Public DNS", "timezone": "America/New_York",
              "hosting": True}
        with mock.patch.object(ip, "get_json", return_value=ok):
            text = ip.get_ip_info("8.8.8.8")
        self.assertIn("Ashburn", text)
        self.assertIn("機房主機", text)


if __name__ == "__main__":
    unittest.main(verbosity=2)
