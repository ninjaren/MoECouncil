"""對話線記憶的離線測試（不用開模型）：改動清單、備份、修改紀錄、請求紀錄、整場流程。

執行：python agents_team\\tests\\test_memory.py
"""

import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))   # F:\moe\agents_team

import memory  # noqa: E402
import team    # noqa: E402


class TempRoot(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.patch = mock.patch.object(memory, "THREADS", Path(self.tmp.name) / "對話線")
        self.patch.start()

    def tearDown(self):
        self.patch.stop()
        self.tmp.cleanup()


class Changes(TempRoot):
    def test_add_update_delete(self):
        t = memory.new_thread("夜市擺攤要賣什麼？")
        done = memory.apply_changes(t, [
            {"action": "add", "topic": "夜市擺攤", "text": "使用者說預算 3 萬"},
            {"action": "add", "topic": "夜市擺攤", "text": "否決現煮：沒有攤位格"},
        ], "夜市擺攤要賣什麼？", "team-1.md")
        self.assertEqual(len(done), 2)
        mem = memory.load(t)
        self.assertEqual([i for i, _ in mem["topics"]["夜市擺攤"]], [1, 2])
        self.assertTrue(mem["topics"]["夜市擺攤"][0][1].endswith("）"))      # 自動加日期

        memory.apply_changes(t, [{"action": "update", "id": 1, "text": "使用者說預算改成 2 萬"},
                                 {"action": "delete", "id": 2, "reason": "使用者說有攤位格了"}], "改預算", "team-2.md")
        mem = memory.load(t)
        self.assertEqual(len(mem["topics"]["夜市擺攤"]), 1)
        self.assertIn("2 萬", mem["topics"]["夜市擺攤"][0][1])
        self.assertIn("改預算", mem["last"])

        # 每次改之前都備份；修改紀錄記下改前改後和是哪場會議
        folder = memory.THREADS / t
        self.assertEqual(len(list((folder / "備份").glob("*.md"))), 1)
        logs = [json.loads(x) for x in (folder / "修改紀錄.jsonl").read_text(encoding="utf-8").splitlines()]
        self.assertEqual(logs[1]["meeting"], "team-2.md")
        self.assertIn("3 萬", logs[1]["changes"][0]["before"])
        self.assertIn("沒有攤位格", logs[1]["changes"][1]["before"])

    def test_bad_changes_are_skipped(self):
        t = memory.new_thread("q")
        done = memory.apply_changes(t, [{"action": "update", "id": 99, "text": "x"},
                                        {"action": "add", "text": ""},
                                        {"action": "explode"}], "q", "m")
        self.assertTrue(all(d.startswith("略過") for d in done))
        self.assertEqual(memory.load(t)["topics"], {})

    def test_limits(self):
        t = memory.new_thread("q")
        many = [{"action": "add", "topic": "很長很長很長很長很長很長很長的主題", "text": "字" * 500}] * 20
        memory.apply_changes(t, many, "q", "m")
        mem = memory.load(t)
        self.assertEqual(sum(len(v) for v in mem["topics"].values()), memory.MAX_CHANGES)
        topic = next(iter(mem["topics"]))
        self.assertLessEqual(len(topic), memory.MAX_TOPIC)

    def test_delete_thread_moves_to_trash(self):
        logs = Path(self.tmp.name) / "logs"
        logs.mkdir()
        (logs / "team-1.md").write_text("完整發言", encoding="utf-8")
        (logs / "team-other.md").write_text("別條的", encoding="utf-8")
        t = memory.new_thread("夜市擺攤要賣什麼？")
        memory.add_exchange(t, "夜市擺攤要賣什麼？", "single", "先試賣", "team-1.md")
        memory.add_exchange(t, "第二題", "single", "結論", "../../逃出去.md")   # 不能拿來指到 logs 外面
        target = memory.delete_thread(t, logs)
        self.assertFalse(memory.exists(t))
        self.assertEqual(memory.list_threads(), [])
        self.assertEqual(target, memory.THREADS.parent / "已刪除" / t)
        self.assertTrue((target / "對話.jsonl").is_file())
        self.assertTrue((target / "會議紀錄" / "team-1.md").is_file())
        self.assertFalse((logs / "team-1.md").exists())
        self.assertTrue((logs / "team-other.md").is_file())               # 別條對話線的不動
        with self.assertRaises(FileNotFoundError):
            memory.delete_thread(t, logs)
        with self.assertRaises(ValueError):
            memory.delete_thread("..\\別的", logs)

    def test_delete_same_thread_twice_keeps_both(self):
        t = memory.new_thread("第一次")
        first = memory.delete_thread(t)
        shutil.copytree(first, memory.THREADS / t)                        # 複製回來，已刪除裡還留著一份
        second = memory.delete_thread(t)
        self.assertNotEqual(first, second)
        self.assertTrue(first.is_dir() and second.is_dir())

    def test_hand_edited_file_still_reads(self):
        t = memory.new_thread("q")
        (memory.THREADS / t / "記憶.md").write_text(
            "# 記憶：q\n\n## 0050\n- [3] 決定先觀望（12/17）\n隨手寫的筆記\n- [7] 每月可投入 5000（12/17）\n",
            encoding="utf-8")
        self.assertEqual([i for i, _ in memory.load(t)["topics"]["0050"]], [3, 7])
        memory.apply_changes(t, [{"action": "add", "topic": "0050", "text": "新的一條"}], "q", "m")
        self.assertEqual(memory.load(t)["topics"]["0050"][-1][0], 8)

    def test_thread_id_cannot_escape(self):
        for bad in ["..\\..\\moe", "C:\\Windows", "20261217-1", ""]:
            self.assertFalse(memory.exists(bad))
            with self.assertRaises(ValueError):
                memory.memory_text(bad)


class WholeMeeting(TempRoot):
    """整場流程：帶著記憶開會 → Clio 交出改動清單 → 記憶更新、對話存下、每次請求都有紀錄。"""

    def fake_chat(self, base_url, model, messages, timeout, who="", **extra):
        self.seen.append((who, messages[-1]["content"]))
        if who == "luna-分派":
            content = json.dumps({"reason": "找 Ada", "plan": [{"member": "vera", "task": "看風險"}]})
        elif who == "clio":
            content = json.dumps({"changes": [{"action": "add", "topic": "0050", "text": "使用者決定先觀望"}]})
        else:
            content = f"{who} 的回答"
        reply = {"role": "assistant", "content": content}
        team.log_request(who, model, messages, extra, reply, 0.1)
        return reply

    def test_memory_flows_through(self):
        self.seen = []
        t = memory.new_thread("0050 能買嗎")
        with mock.patch.object(team, "chat", self.fake_chat):
            turns = list(team.run_with_memory(t, "0050 能買嗎", members=["vera"]))
            self.assertEqual([x["kind"] for x in turns], ["plan", "answer", "summary", "memory"])
            self.assertIn("新增 [1]", turns[-1]["text"])
            self.assertIsNone(team.REQUEST_LOG)                       # 用完換回來

            # 第二題：Luna 和成員都看得到第一題記下的重點
            self.seen = []
            list(team.run_with_memory(t, "那定期定額呢", members=["vera"]))
        prompts = dict(self.seen)
        for who in ("luna-分派", "vera", "luna-彙整", "clio"):
            self.assertIn("使用者決定先觀望", prompts[who], who)
        self.assertIn("上一題", prompts["vera"])

        folder = memory.THREADS / t
        self.assertEqual([h["question"] for h in memory.history(t)], ["0050 能買嗎", "那定期定額呢"])
        requests = (folder / "請求紀錄.jsonl").read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(requests), 8)                             # 兩題 × 分派、回答、彙整、Clio

    def test_stopped_before_summary_keeps_memory(self):
        self.seen = []
        t = memory.new_thread("q")
        with mock.patch.object(team, "chat", self.fake_chat):
            steps = team.run_with_memory(t, "q", members=["vera"])
            next(steps)                                                # 只拿到分派就停
            steps.close()
        self.assertEqual(memory.history(t), [])
        self.assertEqual(memory.memory_text(t), "")
        self.assertIsNone(team.REQUEST_LOG)


class BrokenToolArgs(unittest.TestCase):
    """工具參數被截斷：不執行、改成 {} 再送回去，不然 llama-server 會回 HTTP 500（2026-12-17 實際發生過）。"""

    def test_truncated_arguments_not_sent_back(self):
        sent = []

        def fake_chat(base_url, model, messages, timeout, who="", **extra):
            sent.append(json.loads(json.dumps(messages)))
            if len(sent) == 1:
                return {"role": "assistant", "content": "", "tool_calls": [
                    {"id": "x1", "type": "function",
                     "function": {"name": "write_workspace_file", "arguments": '{"path": "a.md", "content": "寫到一半'}}]}
            return {"role": "assistant", "content": "好，我只在回答裡寫重點。"}

        with mock.patch.object(team, "chat", fake_chat), mock.patch.object(team, "call_tool") as tool:
            text, calls = team.ask_with_tools("u", "m", "sys", "q", 10, team.MEMBER_TOOLS["ada"], caller="ada")
        tool.assert_not_called()
        self.assertEqual(text, "好，我只在回答裡寫重點。")
        second = sent[1]
        self.assertEqual(second[2]["tool_calls"][0]["function"]["arguments"], "{}")
        self.assertIn("截斷", second[3]["content"])


if __name__ == "__main__":
    unittest.main()
