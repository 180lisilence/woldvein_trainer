"""
woldvein Trainer v0.5.1 — save_codec 离线单测（不连游戏、不读本机存档）。

运行：
    python -m pytest tests/test_save_codec.py -v
"""
import json
import os
import sqlite3
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src import save_codec


class TestRotation(unittest.TestCase):
    def test_rol_ror_inverse_all_bytes(self):
        for v in range(256):
            self.assertEqual(save_codec.rol3(save_codec.ror3(v)), v)
            self.assertEqual(save_codec.ror3(save_codec.rol3(v)), v)

    def test_rol3_matches_disasm(self):
        # 0x44 -> rol3: (0x44<<3)|(0x44>>5) = 0x220|2 = 0x222 -> 0x22
        self.assertEqual(save_codec.rol3(0x44), 0x22)
        self.assertEqual(save_codec.ror3(0x22), 0x44)


class TestBlockReverse(unittest.TestCase):
    def test_self_inverse(self):
        data = bytes(range(40))
        self.assertEqual(save_codec.reverse_blocks(save_codec.reverse_blocks(data)), data)

    def test_tail_untouched(self):
        data = b"0123456789abcdefXYZ"  # 19 字节，尾部 3 字节
        out = save_codec.reverse_blocks(data)
        self.assertEqual(out[-3:], b"XYZ")

    def test_full_block_reversed(self):
        block = b"0123456789abcdef"
        self.assertEqual(save_codec.reverse_blocks(block), block[::-1])


class TestCodecRoundtrip(unittest.TestCase):
    def test_roundtrip_lengths(self):
        plain = b'{"Serialization":{"tbObjInfos":[{"CID":1,"tbData":{"m_nDay":5}}]}}'
        for n in range(0, len(plain) + 1):
            chunk = plain[:n]
            self.assertEqual(save_codec.decode_blob(save_codec.encode_blob(chunk)), chunk)

    def test_roundtrip_high_bytes(self):
        plain = bytes(range(256)) * 3 + b"\x00\xff\x80"
        self.assertEqual(save_codec.decode_blob(save_codec.encode_blob(plain)), plain)

    def test_decode_matches_static_vector(self):
        # 由真机存档正文首字节 0x44 反推：rol3(0x44)=0x22，与明文 JSON 首字节 "{" 0x7b 不同，
        # 这里只校验辅助置换与旋转的组合是双射且可还原。
        blob = save_codec.encode_blob(b'{"a":1}')
        self.assertNotEqual(blob, b'{"a":1}')
        self.assertEqual(save_codec.decode_blob(blob), b'{"a":1}')


class TestReadBoh(unittest.TestCase):
    def _build_boh(self, path: str, body_plain: bytes, meta: dict):
        con = sqlite3.connect(path)
        con.execute(
            "CREATE TABLE userdata(path TEXT PRIMARY KEY, size INTEGER, buffer BLOB, time DATETIME)"
        )
        con.execute(
            "INSERT INTO userdata(path,size,buffer) VALUES(?,?,?)",
            ("/demo-uuid", len(body_plain), save_codec.encode_blob(body_plain)),
        )
        con.execute(
            "INSERT INTO userdata(path,size,buffer) VALUES(?,?,?)",
            ("/demo-uuid.meta", len(json.dumps(meta)),
             json.dumps(meta, ensure_ascii=False).encode("utf-8")),
        )
        con.execute(
            "INSERT INTO userdata(path,size,buffer) VALUES(?,?,?)",
            ("/TRANSLATE_V", 5, b"9.2.1"),
        )
        con.commit()
        con.close()

    def test_read_synthetic_container(self):
        meta = {"szName": "自定义存档1", "nArchiveType": 0}
        body = b'{"Serialization":{"tbObjInfos":[{"CID":11}]}}'
        with tempfile.TemporaryDirectory() as td:
            boh = os.path.join(td, "demo.boh")
            self._build_boh(boh, body, meta)
            info = save_codec.read_boh(boh)

        self.assertEqual(info["version"], "9.2.1")
        self.assertEqual(info["meta"], meta)
        self.assertEqual(info["body"], body)
        parsed = save_codec.parse_body(info["body"])
        self.assertEqual(parsed["Serialization"]["tbObjInfos"][0]["CID"], 11)


class TestRewriteBody(unittest.TestCase):
    def _build(self, path: str, body: bytes, meta: dict):
        con = sqlite3.connect(path)
        con.execute(
            "CREATE TABLE userdata(path TEXT PRIMARY KEY, size INTEGER, buffer BLOB, time DATETIME)"
        )
        con.execute("INSERT INTO userdata(path,size,buffer) VALUES(?,?,?)",
                    ("/u", len(body), save_codec.encode_blob(body)))
        con.execute("INSERT INTO userdata(path,size,buffer) VALUES(?,?,?)",
                    ("/u.meta", len(json.dumps(meta)),
                     json.dumps(meta, ensure_ascii=False).encode("utf-8")))
        con.execute("INSERT INTO userdata(path,size,buffer) VALUES(?,?,?)",
                    ("/TRANSLATE_V", 5, b"9.2.1"))
        con.commit()
        con.close()

    def test_rewrite_roundtrip_with_backup(self):
        body_a = b'{"Serialization":{"tbObjInfos":[{"CID":11}]}}'
        body_b = b'{"Serialization":{"tbObjInfos":[{"CID":11,"tbData":{"m_nDay":9}}]}}'
        with tempfile.TemporaryDirectory() as td:
            boh = os.path.join(td, "demo.boh")
            self._build(boh, body_a, {"szName": "t"})
            res = save_codec.rewrite_body(boh, body_b, backup=True)
            self.assertTrue(os.path.exists(res["backup"]))
            info = save_codec.read_boh(boh)
            self.assertEqual(info["body"], body_b)
            self.assertEqual(res["encoded_len"], len(save_codec.encode_blob(body_b)))

    def test_invalid_json_rejected_original_untouched(self):
        body_a = b'{"Serialization":{"tbObjInfos":[]}}'
        with tempfile.TemporaryDirectory() as td:
            boh = os.path.join(td, "demo.boh")
            self._build(boh, body_a, {"szName": "t"})
            with self.assertRaises(ValueError):
                save_codec.rewrite_body(boh, b"{not json", backup=True)
            info = save_codec.read_boh(boh)
            self.assertEqual(info["body"], body_a)
            # 校验失败不应留下备份
            self.assertFalse(os.path.exists(os.path.join(td, "backups")))

    def test_backup_disabled(self):
        body = b'{"Serialization":{"tbObjInfos":[]}}'
        with tempfile.TemporaryDirectory() as td:
            boh = os.path.join(td, "demo.boh")
            self._build(boh, body, {"szName": "t"})
            res = save_codec.rewrite_body(boh, body, backup=False)
            self.assertEqual(res["backup"], "")


if __name__ == "__main__":
    unittest.main()
