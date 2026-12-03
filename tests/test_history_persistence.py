"""操作历史持久化与回放离线单测。"""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.history_persistence import HistoryStore


class TestHistoryPersistence(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "history.json")
        self.executed = []

        def fake_executor(code, timeout=None):
            self.executed.append(code)
            return True, "ok"

        self.store = HistoryStore(persist_path=self.path, executor=fake_executor)

    def tearDown(self):
        self.tmp.cleanup()

    def test_add_and_query(self):
        rec = self.store.add("resource", "加钱", lua="add_money()", undo_lua="undo_money()")
        self.assertEqual(self.store.list_records(), [rec])
        self.assertEqual(self.store.get(rec["id"])["title"], "加钱")
        self.assertEqual(self.store.categories(), ["resource"])

    def test_remove(self):
        rec = self.store.add("resource", "加钱", lua="x()")
        self.assertTrue(self.store.remove(rec["id"]))
        self.assertEqual(self.store.list_records(), [])

    def test_replay_order(self):
        r1 = self.store.add("a", "第一步", lua="step1()")
        r2 = self.store.add("a", "第二步", lua="step2()")
        results = self.store.replay()
        self.assertEqual([r["result"] for r in results], ["ok", "ok"])
        self.assertEqual(self.executed, ["step1()", "step2()"])
        self.assertEqual({r["id"] for r in results}, {r1["id"], r2["id"]})

    def test_undo_executes_undo_lua(self):
        rec = self.store.add("a", "改值", lua="set(1)", undo_lua="set(0)")
        ok, result = self.store.undo(rec["id"])
        self.assertTrue(ok)
        self.assertIn("set(0)", self.executed)

    def test_persist_reload(self):
        self.store.add("resource", "加钱", lua="add()")
        reloaded = HistoryStore(persist_path=self.path)
        records = reloaded.list_records()
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0]["title"], "加钱")

    def test_undo_without_script(self):
        rec = self.store.add("a", "无撤销", lua="x()")
        ok, result = self.store.undo(rec["id"])
        self.assertFalse(ok)
        self.assertIn("撤销脚本", result)


if __name__ == "__main__":
    unittest.main()
