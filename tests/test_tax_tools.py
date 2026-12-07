"""
woldvein Trainer — 税收/免税模块离线单测（伪造执行器，不连游戏、不注入）。

运行：
    python -m pytest tests/test_tax_tools.py -v
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src import world_tools


class FakeExecutor:
    """捕获投递的 Lua 代码，返回固定 (success, result)。"""

    def __init__(self, result=(True, "[成功] 测试返回")):
        self.calls = []
        self.result = result

    def __call__(self, code, timeout=None):
        self.calls.append(code)
        return self.result


def _patch_executor(testcase, result=(True, "[成功] 测试返回")):
    fake = FakeExecutor(result)
    testcase._original = world_tools.execute_lua_safe
    world_tools.execute_lua_safe = fake
    testcase.addCleanup(setattr, world_tools, "execute_lua_safe", testcase._original)
    return fake


def _joined(calls):
    return "\n".join(calls)


class TestTaxScriptConstants(unittest.TestCase):
    """脚本常量静态存在性与挂钩关键点。"""

    def test_probe_script_reports_exempt_state(self):
        self.assertIn("免税已挂钩", world_tools.LUA_TAX_PROBE)
        self.assertIn("g_trainer_tax_exempt", world_tools.LUA_TAX_PROBE)

    def test_exempt_enable_hooks_dump_and_pay(self):
        code = world_tools.LUA_TAX_EXEMPT_ENABLE
        # 类 + 实例双挂；保存原版方法；税率/税额清零；不扣款
        for token in ("DumpTaxInfo", "PayForTax", "g_trainer_tax_exempt",
                      "taxFactor = 0", "tax = 0", "curPaytax = 0"):
            self.assertIn(token, code)

    def test_exempt_disable_restores_originals(self):
        code = world_tools.LUA_TAX_EXEMPT_DISABLE
        self.assertIn("g_trainer_tax_orig_DumpTaxInfo", code)
        self.assertIn("g_trainer_tax_orig_PayForTax", code)


class TestTaxPythonWrapper(unittest.TestCase):
    def test_enable_exempt_submits_exempt_enable(self):
        fake = _patch_executor(self)
        ok, msg = world_tools.enable_tax_exempt()
        self.assertTrue(ok)
        self.assertTrue(any("g_trainer_tax_exempt" in c and "exempt_dump" in c for c in fake.calls))

    def test_disable_exempt_submits_exempt_disable(self):
        fake = _patch_executor(self)
        ok, msg = world_tools.disable_tax_exempt()
        self.assertTrue(ok)
        self.assertTrue(any("已恢复原版税收" in c for c in fake.calls))

    def test_probe_submits_probe_script(self):
        fake = _patch_executor(self)
        world_tools.probe_tax()
        self.assertTrue(any("=== 税收状态 ===" in c for c in fake.calls))

    def test_failure_result_propagates(self):
        _patch_executor(self, result=(False, "[错误] 注入器不可用"))
        ok, msg = world_tools.enable_tax_exempt()
        self.assertFalse(ok)
        self.assertIn("注入器不可用", msg)


class TestTaxMutualExclusion(unittest.TestCase):
    """免税与自动纳税互斥：开新档前先退出另一套挂钩。"""

    def test_enable_exempt_first_disables_auto_tax(self):
        fake = _patch_executor(self)
        world_tools.enable_tax_exempt()
        joined = _joined(fake.calls)
        # 先还原自动纳税，再挂免税
        auto_disable_idx = next(i for i, c in enumerate(fake.calls)
                                if "已恢复原版纳税弹窗" in c)
        exempt_idx = next(i for i, c in enumerate(fake.calls)
                          if "exempt_dump" in c)
        self.assertLess(auto_disable_idx, exempt_idx)
        self.assertIn("g_trainer_tax_auto_pay", joined)

    def test_enable_auto_tax_first_disables_exempt(self):
        fake = _patch_executor(self)
        world_tools.enable_auto_tax()
        exempt_disable_idx = next(i for i, c in enumerate(fake.calls)
                                  if "已恢复原版税收" in c)
        auto_idx = next(i for i, c in enumerate(fake.calls)
                        if "g_trainer_tax_auto_pay" in c and "auto_pay" in c)
        self.assertLess(exempt_disable_idx, auto_idx)


if __name__ == "__main__":
    unittest.main()
