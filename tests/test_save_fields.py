"""
woldvein Trainer v0.5.1 — save_fields 离线单测（不连游戏、不读本机存档）。

运行：
    python -m pytest tests/test_save_fields.py -v
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src import save_fields


def _ser(objs):
    return {"tbCollectorKeyList": [], "tbObjInfos": objs}


class TestSourceNormalize(unittest.TestCase):
    def test_dict_keys_string_and_int(self):
        m = save_fields._source_map({"1": 100, 2: 200, "x": 1})
        self.assertEqual(m, {1: 100, 2: 200})

    def test_array_index_maps_to_source_id_plus_one(self):
        m = save_fields._source_map([19999, 10000, 10000])
        self.assertEqual(m, {1: 19999, 2: 10000, 3: 10000})

    def test_unknown_source_gets_label(self):
        res = save_fields.extract_resources(_ser([
            {"CID": 64, "tbData": {"tbBaseData": {"m_tbSource": {"99": 7}}}}
        ]))
        self.assertEqual(res[99]["name"], "未知资源99")
        self.assertEqual(res[99]["value"], 7)


class TestExtractResources(unittest.TestCase):
    def test_camp_base_prefers_post_fallback(self):
        ser = _ser([
            {"CID": 64, "tbData": {"tbBaseData": {"m_tbSource": {"1": 500, "2": 40}}}},
            {"CID": 17, "tbData": {"m_unstorage": {"1": 517, "5": 60}}},
        ])
        res = save_fields.extract_resources(ser)
        self.assertEqual(res[1]["value"], 500)   # 营地基础资源优先
        self.assertEqual(res[2]["value"], 40)
        self.assertEqual(res[5]["value"], 60)     # 兜底补缺失项
        self.assertEqual(res[1]["name"], "金钱")
        self.assertEqual(res[5]["name"], "食物")

    def test_camp_zero_filled_by_post(self):
        ser = _ser([
            {"CID": 64, "tbData": {"tbBaseData": {"m_tbSource": {"1": 0, "2": 40}}}},
            {"CID": 17, "tbData": {"m_unstorage": {"1": 517, "5": 60}}},
        ])
        res = save_fields.extract_resources(ser)
        self.assertEqual(res[1]["value"], 517)   # 营地为 0，用经营库存兜底
        self.assertEqual(res[2]["value"], 40)    # 营地非零保留
        self.assertEqual(res[5]["value"], 60)

    def test_array_format_old_save(self):
        ser = _ser([
            {"CID": 64, "tbData": {"tbBaseData": {"m_tbSource": [19999, 10000, 10000]}}}
        ])
        res = save_fields.extract_resources(ser)
        self.assertEqual(res[1]["value"], 19999)
        self.assertEqual(res[3]["value"], 10000)


class TestExtractTimeEnv(unittest.TestCase):
    def test_time_fields(self):
        ser = _ser([{"CID": 11, "tbData": {
            "m_nYear": 2, "m_nMonth": 1, "m_nDay": 5, "m_nSeason": 1,
            "m_nHour": 0, "m_nCurTime": 731, "m_nTimeSpeed": 1, "junk": 9}}])
        t = save_fields.extract_time(ser)
        self.assertEqual(t["m_nYear"], 2)
        self.assertEqual(t["m_nDay"], 5)
        self.assertNotIn("junk", t)

    def test_env_fields(self):
        ser = _ser([{"CID": 3, "tbData": {
            "m_nCurWeather": 1, "m_nCurWindLevel": 1, "m_nCurDisaster": 0}}])
        e = save_fields.extract_env(ser)
        self.assertEqual(e["m_nCurWeather"], 1)
        self.assertEqual(e["m_nCurDisaster"], 0)


class TestSummarize(unittest.TestCase):
    def test_counts(self):
        ser = _ser([
            {"CID": 11, "tbData": {}},
            {"CID": 19, "tbData": {}},
            {"CID": 19, "tbData": {}},
        ])
        s = save_fields.summarize(ser)
        self.assertEqual(s["object_count"], 3)
        self.assertEqual(s["cid_counts"], {11: 1, 19: 2})


if __name__ == "__main__":
    unittest.main()
