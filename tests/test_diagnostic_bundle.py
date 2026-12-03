"""
woldvein Trainer v0.5.0 — 诊断包导出单测（离线，临时目录）。

运行：
    python -m pytest tests/test_diagnostic_bundle.py -v
"""
import os
import sys
import zipfile
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.diagnostic import export_diagnosis_bundle


class TestDiagnosisBundle(unittest.TestCase):

    def test_bundle_contains_report_extra_and_manifest(self):
        tmp = tempfile.mkdtemp()
        log_file = os.path.join(tmp, "trainer.log")
        with open(log_file, "w", encoding="utf-8") as f:
            f.write("log line")

        out = os.path.join(tmp, "bundle.zip")
        ok, result = export_diagnosis_bundle("诊断报告正文", extra_files=[log_file], output_path=out)

        self.assertTrue(ok, result)
        self.assertTrue(os.path.isfile(out))

        with zipfile.ZipFile(out) as z:
            names = z.namelist()
            self.assertIn("diagnosis_report.txt", names)
            self.assertIn("files/trainer.log", names)
            self.assertIn("manifest.txt", names)
            self.assertEqual(z.read("diagnosis_report.txt").decode("utf-8"), "诊断报告正文")

    def test_missing_extra_files_are_skipped(self):
        tmp = tempfile.mkdtemp()
        out = os.path.join(tmp, "bundle2.zip")
        ok, result = export_diagnosis_bundle("r", extra_files=[os.path.join(tmp, "nope.log")], output_path=out)
        self.assertTrue(ok, result)
        with zipfile.ZipFile(out) as z:
            self.assertIn("diagnosis_report.txt", z.namelist())

    def test_bad_output_path_returns_failure(self):
        ok, result = export_diagnosis_bundle("r", output_path=os.path.join("Z:\\no\\such\\dir", "b.zip"))
        self.assertFalse(ok)


if __name__ == "__main__":
    unittest.main()
