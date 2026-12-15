import runpy
from pathlib import Path
import unittest
from unittest.mock import patch

CHECK = Path(__file__).resolve().parents[2] / "deploy/yandex/check-telegram-direct.py"


class ReadOnly(unittest.TestCase):
    def setUp(self):
        self.api = runpy.run_path(str(CHECK))
        self.api["direct"].__globals__["config"] = lambda: {"TELEGRAM_BOT_TOKEN": "123:fake"}

    @patch("subprocess.run")
    def test_only_read(self, run):
        for method in ["sendMessage", "setWebhook", "deleteWebhook"]:
            for transport in [False, True]:
                with self.assertRaises(ValueError):
                    self.api["direct"](method, in_app=transport)
        run.assert_not_called()

    @patch("subprocess.run")
    def test_host(self, run):
        run.return_value.returncode = 0
        run.return_value.stdout = b'{"ok":true,"result":{"username":"Mesto_people_bot"}}'
        self.assertEqual(self.api["read"]("getMe")["username"], "Mesto_people_bot")
        self.assertNotIn("123:fake",str(run.call_args.args))
        self.assertEqual(run.call_args.kwargs["input"].strip(), b'url = "https://api.telegram.org/bot123:fake/getMe"')

    @patch("subprocess.run")
    def test_app(self, run):
        run.return_value.returncode = 0
        run.return_value.stdout = b'{"ok":true,"result":{"pending_update_count":4}}'
        self.assertEqual(self.api["direct"]("getWebhookInfo",in_app=True)["pending_update_count"], 4)
        self.assertIn("method:'GET'",run.call_args.args[0][-2])

    @patch("subprocess.run")
    def test_fail_closed(self, run):
        run.return_value.returncode = 28
        with self.assertRaises(RuntimeError):
            self.api["direct"]("getMe")


if __name__ == "__main__":
    unittest.main()
