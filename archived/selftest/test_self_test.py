"""自测反馈模块离线单测：落盘、最后点击为准、统计、批量、导入导出、点击流水。"""
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src import self_test


class TestSelfTest(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self._orig = self_test.runtime_config_dir
        self_test.runtime_config_dir = lambda: self.tmp.name

    def tearDown(self):
        self_test.runtime_config_dir = self._orig
        self.tmp.cleanup()

    def test_checklist_ids_unique(self):
        items = self_test.all_items()
        ids = [x["id"] for x in items]
        self.assertEqual(len(ids), len(set(ids)))
        # 每条目必备字段
        for m in items:
            for k in ("id", "nav", "group", "name", "fn", "type"):
                self.assertIn(k, m)

    def test_record_overwrite_last_wins(self):
        i0 = self_test.all_items()[0]["id"]
        self_test.record(i0, "bad", "无效现象")
        # 最后一次点击覆盖前面的状态与反馈
        self_test.record(i0, "ok", "起效后改")
        r = self_test.load_results()
        self.assertEqual(r[i0]["status"], "ok")
        self.assertEqual(r[i0]["feedback"], "起效后改")

    def test_invalid_status_falls_back_untested(self):
        i0 = self_test.all_items()[0]["id"]
        self_test.record(i0, "bogus", "x")
        self.assertEqual(self_test.load_results()[i0]["status"], "untested")

    def test_stats_counts(self):
        items = self_test.all_items()
        self_test.record(items[0]["id"], "ok")
        self_test.record(items[1]["id"], "bad")
        s = self_test.stats()
        self.assertEqual(s["ok"], 1)
        self.assertEqual(s["bad"], 1)
        self.assertEqual(s["total"], len(items))
        self.assertEqual(s["tested"], 2)

    def test_batch_mark(self):
        n, _ = self_test.batch_mark("error")
        self.assertEqual(n, self_test.total_count())
        self.assertEqual(self_test.stats()["error"], self_test.total_count())

    def test_clear_all(self):
        self_test.record(self_test.all_items()[0]["id"], "ok")
        self_test.clear_all()
        self.assertEqual(self_test.stats()["untested"], self_test.total_count())

    def test_import_json_roundtrip(self):
        items = self_test.all_items()
        self_test.record(items[2]["id"], "doubt", "存疑点")
        p = os.path.join(self.tmp.name, "out.json")
        self_test.export_json(p)
        self_test.clear_all()
        n, err = self_test.import_json(p)
        self.assertIsNone(err)
        self.assertEqual(n, self_test.total_count())
        r = self_test.load_results()
        self.assertEqual(r[items[2]["id"]]["status"], "doubt")
        self.assertEqual(r[items[2]["id"]]["feedback"], "存疑点")

    def test_export_csv_has_header(self):
        p = os.path.join(self.tmp.name, "out.csv")
        self_test.export_csv(p)
        with open(p, encoding="utf-8-sig") as f:
            text = f.read()
        self.assertIn("导航", text)
        self.assertIn("状态", text)
        self.assertIn("反馈", text)

    def test_click_log_appended(self):
        i0 = self_test.all_items()[0]["id"]
        self_test.record(i0, "ok")
        with open(self_test.click_log_path(), encoding="utf-8") as f:
            log = f.read()
        self.assertIn(i0, log)
        self.assertIn("ok", log)

    def test_load_missing_file_returns_empty(self):
        self.assertEqual(self_test.load_results(), {})

    def test_flat_format_compatible(self):
        """兼容网页 localStorage 扁平格式回填。"""
        i0 = self_test.all_items()[0]["id"]
        flat = {i0: {"status": "bad", "feedback": "扁平格式"}}
        os.makedirs(self_test.result_dir(), exist_ok=True)
        with open(self_test.json_path(), "w", encoding="utf-8") as f:
            json.dump(flat, f)
        r = self_test.load_results()
        self.assertEqual(r[i0]["status"], "bad")
        self.assertEqual(r[i0]["feedback"], "扁平格式")


if __name__ == "__main__":
    unittest.main()
