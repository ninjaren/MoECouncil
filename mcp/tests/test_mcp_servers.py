"""MCP server 的協定測試：像真的用戶端一樣把 server 開起來，送訊息、讀回應（不用開模型）。

只有 search_fishing_knowledge 會真的執行（讀本機檔案，不連網），其他只檢查協定。
在 F:\\moe\\mcp 底下執行：python tests\\test_mcp_servers.py
加 --live 會再真的查一次 0050 股價和富基漁港海況（要連網）。
"""

import json
import subprocess
import sys
import unittest
from pathlib import Path

SERVERS = Path(__file__).resolve().parents[1] / "mcp_servers"
# 釣魚知識不放上 GitHub：沒有知識檔時，真的去查知識的那一項就跳過
HAS_KNOWLEDGE = any((SERVERS.parent / "logic" / "fishing_conditions" / "data" / "knowledge").glob("*.txt"))


class Client:
    """最小的 MCP 用戶端：一行一個 JSON。"""

    def __init__(self, script: str):
        self.proc = subprocess.Popen([sys.executable, str(SERVERS / script)], stdin=subprocess.PIPE,
                                     stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.next_id = 0

    def send(self, method: str, params: dict | None = None, notify: bool = False):
        msg = {"jsonrpc": "2.0", "method": method, **({"params": params} if params is not None else {})}
        if not notify:
            self.next_id += 1
            msg["id"] = self.next_id
        self.raw(json.dumps(msg, ensure_ascii=False))
        return None if notify else self.read()

    def raw(self, line: str):
        self.proc.stdin.write((line + "\n").encode("utf-8"))
        self.proc.stdin.flush()

    def read(self) -> dict:
        return json.loads(self.proc.stdout.readline().decode("utf-8"))

    def handshake(self) -> dict:
        reply = self.send("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                         "clientInfo": {"name": "test", "version": "0"}})
        self.send("notifications/initialized", notify=True)
        return reply

    def close(self):
        self.proc.stdin.close()
        self.proc.wait(timeout=10)
        self.proc.stdout.close()
        self.proc.stderr.close()


class Protocol(unittest.TestCase):
    def setUp(self):
        self.clients = []

    def tearDown(self):
        for c in self.clients:
            c.close()

    def open(self, script: str) -> Client:
        c = Client(script)
        self.clients.append(c)
        return c

    def test_handshake_and_list(self):
        for script, n in [("market_data_server.py", 6), ("fishing_conditions_server.py", 3)]:
            c = self.open(script)
            init = c.handshake()["result"]
            self.assertEqual(init["protocolVersion"], "2025-06-18")
            self.assertIn("tools", init["capabilities"])
            tools = c.send("tools/list")["result"]["tools"]
            self.assertEqual(len(tools), n, script)
            for t in tools:
                self.assertEqual(t["inputSchema"]["type"], "object")
                self.assertTrue(t["annotations"]["readOnlyHint"])

    def test_old_client_version(self):
        c = self.open("market_data_server.py")
        reply = c.send("initialize", {"protocolVersion": "2024-11-05", "capabilities": {}})
        self.assertEqual(reply["result"]["protocolVersion"], "2024-11-05")
        reply = c.send("initialize", {"protocolVersion": "1999-01-01", "capabilities": {}})
        self.assertEqual(reply["result"]["protocolVersion"], "2025-06-18")

    @unittest.skipUnless(HAS_KNOWLEDGE, "沒有釣魚知識 data\\knowledge\\（不放上 GitHub）")
    def test_call_tool(self):
        c = self.open("fishing_conditions_server.py")
        c.handshake()
        reply = c.send("tools/call", {"name": "search_fishing_knowledge", "arguments": {"query": "浮標一直沉下去"}})
        result = reply["result"]
        self.assertFalse(result["isError"])
        self.assertIn("signal_reading.txt", result["content"][0]["text"])

    def test_errors_do_not_kill_server(self):
        c = self.open("market_data_server.py")
        c.handshake()
        self.assertEqual(c.send("tools/call", {"name": "place_order", "arguments": {}})["error"]["code"], -32602)
        self.assertEqual(c.send("resources/list")["error"]["code"], -32601)
        c.raw("這不是 JSON")
        self.assertEqual(c.read()["error"]["code"], -32700)
        bad = c.send("tools/call", {"name": "get_stock_quote", "arguments": {"wrong": 1}})["result"]
        self.assertTrue(bad["isError"])                      # 參數錯：回錯誤文字，不是讓 server 當掉
        self.assertEqual(c.send("ping")["result"], {})        # 還活著


def live():
    sys.stdout.reconfigure(encoding="utf-8")
    for script, tool, args in [("market_data_server.py", "get_stock_quote", {"symbols": "0050"}),
                               ("fishing_conditions_server.py", "get_sea_conditions", {"place": "富基漁港", "days": 1})]:
        c = Client(script)
        c.handshake()
        r = c.send("tools/call", {"name": tool, "arguments": args})["result"]
        print(f"=== {script} {tool} isError={r['isError']}\n{r['content'][0]['text'][:400]}\n")
        c.close()


if __name__ == "__main__":
    if "--live" in sys.argv:
        live()
    else:
        unittest.main(verbosity=2)
