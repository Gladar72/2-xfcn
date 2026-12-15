from pathlib import Path
import runpy
import tempfile
import unittest
from unittest.mock import Mock, patch
from urllib.error import HTTPError
from urllib.parse import parse_qs

SCRIPT = Path(__file__).resolve().parents[2] / "deploy/yandex/telegram-direct.py"


class DirectTests(unittest.TestCase):
    def setUp(self):
        self.work = tempfile.TemporaryDirectory()
        self.addCleanup(self.work.cleanup)
        self.env = Path(self.work.name) / ".env"
        self.orig = b"APP_URL=https://mesto-go.ru\nTELEGRAM_WEBHOOK_SECRET=fake\nTELEGRAM_BOT_TOKEN=fake\nUNRELATED=value\n"
        self.env.write_bytes(self.orig)
        d = runpy.run_path(str(SCRIPT))
        self.start = d['main']
        g = self.start.__globals__
        g['ENV'] = self.env
        g['probe']['config'].__globals__['ROOT'] = self.env.parent
        self.probe = g['probe']
        self.expected = d['HOOK']
        self.probe['check'] = Mock(side_effect=[{'url': d['LEGACY'], 'pending_update_count':2},
                                              {'url': self.expected, 'pending_update_count':0}])
        self.probe['container'] = Mock(return_value=True)
        self.recreate = g['recreate'] = Mock()
        self.open = Mock()
        for p in (patch('subprocess.check_output',return_value=b'same'),
                  patch('urllib.request.build_opener', return_value=self.open),
                  patch('time.sleep')):
            p.start()
            self.addCleanup(p.stop)
        self.unauth = HTTPError(self.expected,401,"unauthorized",None,None)
        self.answer = Mock()
        self.answer.__enter__ = Mock(return_value=self.answer)
        self.answer.__exit__ = Mock(return_value=False)
        self.answer.read.return_value = b'{"ok":true}'
        self.open.open.side_effect = [self.unauth, self.answer]

    def test_refresh(self):
        import sys
        inputs = self.env.with_name("inputs.env")
        inputs.write_text("TELEGRAM_API_ROOT=https://tg.mesto-go.ru/api/telegram/relay\n"
                          "TELEGRAM_WEBHOOK_URL=https://tg.mesto-go.ru/api/telegram/webhook\nUNRELATED=new\n")
        env_script = str(SCRIPT.with_name("make-env.py"))
        with patch.object(sys, "argv", [env_script, str(self.env), str(inputs)]):
            runpy.run_path(env_script)
            self.assertIn("TELEGRAM_API_ROOT=https://tg.mesto-go.ru/",self.env.read_text())
            self.start()
            runpy.run_path(env_script)
        self.assertIn("TELEGRAM_API_ROOT=https://api.telegram.org", self.env.read_text())
        self.assertIn("TELEGRAM_WEBHOOK_URL="+self.expected, self.env.read_text())
        self.assertIn("UNRELATED=new",self.env.read_text())

    def test_move(self):
        self.start()
        self.assertIn("UNRELATED=value",self.env.read_text())
        self.assertIn('TELEGRAM_API_ROOT=https://api.telegram.org', self.env.read_text())
        self.assertEqual(self.env.stat().st_mode & 0o777, 0o600)
        self.recreate.assert_called_once()
        args = self.open.open.call_args
        self.assertTrue(args.args[0].endswith('/setWebhook'))
        form = parse_qs(args.kwargs['data'].decode())
        self.assertEqual(form["drop_pending_updates"], ["false"])
        self.assertEqual(form["url"], [self.expected])
        self.assertEqual(form["secret_token"], ["fake"])

    def test_outage_no_edits(self):
        self.probe['check'].side_effect = RuntimeError()
        with self.assertRaises(RuntimeError):
            self.start()
        self.assertEqual(self.env.read_bytes(),self.orig)
        self.recreate.assert_not_called()
        self.open.open.assert_not_called()

    def test_unknown_webhook(self):
        self.probe['check'].side_effect = [{'url':'https://example.test/other'}]
        with self.assertRaises(RuntimeError):
            self.start()
        self.recreate.assert_not_called()

    def test_rollback(self):
        self.recreate.side_effect = [RuntimeError(), None]
        with self.assertRaises(RuntimeError):
            self.start()
        self.assertEqual(self.env.read_bytes(),self.orig)
        self.assertEqual(self.recreate.call_count,2)
        self.open.open.assert_not_called()

    def test_unprotected(self):
        self.open.open.side_effect = [self.answer]
        with self.assertRaises(RuntimeError):
            self.start()
        self.assertEqual(self.env.read_bytes(),self.orig)
        self.assertEqual(self.open.open.call_count,1)

    def test_already_direct(self):
        self.env.write_bytes(self.orig + ("TELEGRAM_API_ROOT=https://api.telegram.org\nTELEGRAM_WEBHOOK_URL="+self.expected+"\n").encode())
        self.probe['check'].side_effect = [{'url':self.expected,'pending_update_count':0}]*2
        self.start()
        self.assertEqual(self.open.open.call_count,1)
        self.recreate.assert_not_called()

    def test_container_refuses(self):
        self.probe['container'].return_value=False
        with self.assertRaises(RuntimeError):
            self.start()
        self.assertEqual(self.env.read_bytes(),self.orig)
        self.open.open.assert_not_called()


if __name__ == '__main__':
    unittest.main()
