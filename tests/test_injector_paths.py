# -*- coding: utf-8 -*-
"""注入器候选路径单测：源码直跑的 dist 布局必须进入候选。"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src import injector_client


class TestInjectorCandidatePaths(unittest.TestCase):

    def test_dist_layouts_are_included(self):
        paths = [os.path.normpath(p) for p in injector_client._candidate_paths()]
        here = os.path.dirname(os.path.abspath(injector_client.__file__))
        trainer_root = os.path.dirname(here)
        expect_dist_injector = os.path.normpath(
            os.path.join(trainer_root, "dist", "injector", injector_client.INJECTOR_DIR_NAME))
        expect_dist = os.path.normpath(
            os.path.join(trainer_root, "dist", injector_client.INJECTOR_DIR_NAME))
        self.assertIn(expect_dist_injector, paths)
        self.assertIn(expect_dist, paths)

    def test_locate_returns_none_or_existing_dir(self):
        p = injector_client.locate_injector()
        if p is not None:
            self.assertTrue(os.path.isdir(p))


if __name__ == "__main__":
    unittest.main()
