import json
import os
import unittest
from unittest import mock

from spirotech import server

from . import site_data
from .stub_portal import Portal


class Server(unittest.TestCase):
    def setUp(self):
        self.portal = Portal()
        self.addCleanup(self.portal.close)
        env = {'SPIROTECH_URL': self.portal.url, 'SPIROTECH_USER': site_data.USER, 'SPIROTECH_PASSWORD': site_data.PASSWORD,
               'SPIROTECH_SETTINGS': os.devnull, 'SPIROTECH_SECRETS': os.devnull}
        patch = mock.patch.dict(os.environ, env)
        patch.start()
        self.addCleanup(patch.stop)
        server.reset()
        self.addCleanup(server.reset)

    def call(self, name, **args):
        res = server.handle({'jsonrpc': '2.0', 'id': 1, 'method': 'tools/call', 'params': {'name': name, 'arguments': args}})
        text = res['content'][0]['text']
        return (text if res.get('isError') else json.loads(text)), bool(res.get('isError'))

    def test_every_tool_is_listed_as_read_only(self):
        tools = server.handle({'id': 1, 'method': 'tools/list'})['tools']
        self.assertEqual(len(tools), 8)
        for tool in tools:
            self.assertTrue(tool['name'].startswith('spirotech_'))
            self.assertTrue(tool['annotations']['readOnlyHint'])
            self.assertFalse(tool['inputSchema']['additionalProperties'])

    def test_initialize_carries_the_instructions(self):
        out = server.handle({'id': 1, 'method': 'initialize', 'params': {'protocolVersion': '2025-06-18'}})
        self.assertIn('Everything here reads', out['instructions'])

    def test_every_tool_answers(self):
        for name, args in (('spirotech_whoami', {}), ('spirotech_devices', {}), ('spirotech_alerts', {'limit': 5}),
                           ('spirotech_status', {'device': 'värme'}), ('spirotech_events', {'device': 'värme'}),
                           ('spirotech_faults', {'device': 'värme'}), ('spirotech_statistics', {'device': 'värme'}),
                           ('spirotech_values', {'device': 'värme', 'match': 'pressure'})):
            out, failed = self.call(name, **args)
            self.assertFalse(failed, (name, out))
        self.assertEqual([r for r in self.portal.requests if r[0] != 'GET'], [('POST', '/login')])

    def test_a_reading_is_reused_until_refresh(self):
        lives = lambda: sum(1 for _, path in self.portal.requests if path.endswith('/live'))  # noqa: E731
        self.call('spirotech_status', device='värme')
        self.call('spirotech_events', device='värme')
        self.assertEqual(lives(), 1)
        self.call('spirotech_status', device='värme', refresh=True)
        self.assertEqual(lives(), 2)

    def test_errors_are_answers_not_crashes(self):
        out, failed = self.call('spirotech_status')
        self.assertTrue(failed)
        self.assertIn('say which', out)
        out, failed = self.call('spirotech_status', device='värme', page=2)
        self.assertIn('has no argument page', out)
        out, failed = self.call('spirotech_status', device=5)
        self.assertIn('device must be a string', out)
        out, failed = self.call('spirotech_nothing')
        self.assertTrue(failed)

    def test_a_notification_runs_nothing(self):
        self.assertIsNone(server.handle({'method': 'tools/call', 'params': {'name': 'spirotech_devices'}}))
        self.assertEqual(self.portal.requests, [])

    def test_the_password_never_leaves_in_an_answer(self):
        with mock.patch.object(server.Spirotech, 'devices', side_effect=RuntimeError(f'boom {site_data.PASSWORD}')), \
                mock.patch('sys.stderr'):
            out, failed = self.call('spirotech_devices')
        self.assertTrue(failed)
        self.assertNotIn(site_data.PASSWORD, out)


if __name__ == '__main__':
    unittest.main()
