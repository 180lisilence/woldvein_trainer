"""完整性哈希校验离线单测。"""
import hashlib
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.integrity import (
    sha256_file, save_manifest, load_manifest, verify_manifest, summarize,
)


class TestIntegrity(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "app.bin")
        with open(self.path, "wb") as f:
            f.write(b"hello world")

    def tearDown(self):
        self.tmp.cleanup()

    def test_sha256_matches_hashlib(self):
        expected = hashlib.sha256(b"hello world").hexdigest()
        self.assertEqual(sha256_file(self.path), expected)

    def test_manifest_roundtrip_and_verify(self):
        manifest = {self.path: sha256_file(self.path)}
        mf = os.path.join(self.tmp.name, "integrity.json")
        save_manifest(manifest, mf)
        loaded = load_manifest(mf)
        self.assertEqual(loaded, manifest)

        report = verify_manifest(loaded)
        self.assertTrue(report[self.path]["ok"])
        passed, failed, items = summarize(report)
        self.assertEqual(passed, 1)
        self.assertEqual(failed, 0)

    def test_tamper_detected(self):
        manifest = {"app.bin": sha256_file(self.path)}
        # 覆盖写内容制造篡改
        with open(self.path, "wb") as f:
            f.write(b"tampered")
        report = verify_manifest(manifest, root=self.tmp.name)
        self.assertFalse(report["app.bin"]["ok"])
        _, failed, items = summarize(report)
        self.assertEqual(failed, 1)
        self.assertEqual(items, ["app.bin"])


if __name__ == "__main__":
    unittest.main()
