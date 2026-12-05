"""启动游戏命令行安全回归：trainer 转发层 AppID 白名单校验。"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.injector_client import InjectorClient


class FakeApi:
    def __init__(self):
        self.launched = []

    def launch_game(self, appid):
        self.launched.append(appid)
        return True


class TestClientLaunchSafety(unittest.TestCase):
    def test_bad_appid_not_passed_to_api(self):
        """含 shell 元字符 / 非数字 / 空值的 AppID 必须在转发层被拒绝。"""
        client = InjectorClient.__new__(InjectorClient)
        api = FakeApi()
        client._api = api
        for bad in [
            "2656540&calc", "2656540;whoami", "2656540|dir",
            "abc 123", "", None, "../x", "2656540`id`",
        ]:
            self.assertFalse(client.launch_game(bad), f"应拒绝非法 AppID: {bad!r}")
        self.assertEqual(api.launched, [], "非法 AppID 不得透传到注入器 API")

    def test_valid_appid_passthrough(self):
        """合法数字 AppID 正常透传。"""
        client = InjectorClient.__new__(InjectorClient)
        api = FakeApi()
        client._api = api
        self.assertTrue(client.launch_game("2656540"))
        self.assertEqual(api.launched, ["2656540"])


if __name__ == "__main__":
    unittest.main()
