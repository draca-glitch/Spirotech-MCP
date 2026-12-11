import json
import os
import tempfile
import unittest
from unittest import mock

from spirotech import control, server
from spirotech.client import Spirotech, SpirotechError, load_config

from . import site_data
from .stub_portal import Portal

SERIAL = 'S990000001'


class Base(unittest.TestCase):
    writes = '1'

    def setUp(self):
        self.portal = Portal()
        self.addCleanup(self.portal.close)
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        settings = os.path.join(self.dir.name, 'settings.env')
        with open(settings, 'w') as f:
            f.write(f'SPIROTECH_WRITES={self.writes}\n')
        self.log = os.path.join(self.dir.name, 'state', 'writes.jsonl')
        env = {'SPIROTECH_URL': self.portal.url, 'SPIROTECH_USER': site_data.USER, 'SPIROTECH_PASSWORD': site_data.PASSWORD,
               'SPIROTECH_SETTINGS': settings, 'SPIROTECH_SECRETS': os.devnull, 'SPIROTECH_LOG': self.log}
        patch = mock.patch.dict(os.environ, env)
        patch.start()
        self.addCleanup(patch.stop)
        for name in ('RCE_EVERY', 'POLL_EVERY'):
            fast = mock.patch.object(control, name, 0.01)
            fast.start()
            self.addCleanup(fast.stop)
        server.reset()
        self.addCleanup(server.reset)
        self.s = Spirotech(load_config())
        self.dev = self.s.resolve(SERIAL)

    def plan(self, setting, value):
        return control.plan_setting(self.dev, self.s.live(SERIAL), setting, value)

    def sent(self):
        return [c for c in self.portal.commands if c[1] != 'setRCE']

    def states(self):
        with open(self.log) as f:
            return [json.loads(line)['state'] for line in f]

    def call(self, name, **args):
        res = server.handle({'jsonrpc': '2.0', 'id': 1, 'method': 'tools/call', 'params': {'name': name, 'arguments': args}})
        text = res['content'][0]['text']
        return (text if res.get('isError') else json.loads(text)), bool(res.get('isError'))


class Plans(Base):
    def test_settings_are_listed_with_value_and_range(self):
        rows = {r['setting']: r for r in control.list_settings(self.dev, self.s.live(SERIAL))['settings']}
        self.assertEqual(rows['degass_1_start_hour']['value'], 22)
        self.assertEqual((rows['max_system_pressure']['value'], rows['max_system_pressure']['unit']), (3.0, 'bar'))
        self.assertEqual(rows['system_fluid']['value'], 'water')
        self.assertEqual(rows['degass_1_start_enabled']['value'], 'on')
        self.assertEqual(rows['block_weekdays']['value'], [])
        self.assertFalse(rows['degass_2_start_hour']['settable'])       # the invented device reports no second time

    def test_a_value_is_sent_as_the_page_sends_it(self):
        self.assertEqual(self.plan('max_system_pressure', 3.5)['value'], '350')
        self.assertEqual(self.plan('max_system_pressure', 2.3)['value'], '230')      # not 229: 100 * 2.3 is 229.99…
        self.assertEqual(self.plan('lower_delta_pressure', 0.15)['value'], '15')
        self.assertEqual(self.plan('min_refill_flow', 1.2)['value'], '1.2')
        self.assertEqual(self.plan('degass_1_start_hour', 21)['value'], '21')
        self.assertEqual(self.plan('system_fluid', 'water_glycol')['value'], '1')
        self.assertEqual(self.plan('degass_1_stop_enabled', True)['value'], '1')
        self.assertEqual(self.plan('block_weekdays', 'Saturday, sunday')['value'], '96')
        self.assertEqual(self.plan('setDH1', 5)['setting'], 'degass_1_start_hour')

    def test_a_plan_says_from_and_to(self):
        plan = self.plan('degass_1_start_hour', 21)
        self.assertEqual((plan['from'], plan['to'], plan['command']), (22, 21, 'setDH1'))
        self.assertIn('already', self.plan('degass_1_start_hour', 22)['notes'][0])
        self.assertIn('installer', self.plan('vacuum_phase', 20)['notes'][0])

    def test_values_off_the_range_or_the_grid_are_refused(self):
        for setting, value, why in (('degass_1_start_hour', 24, 'from 0 to 23'), ('degass_1_start_hour', 2.5, 'steps of 1'),
                                    ('alternative_degassing_duration', 45, 'steps of 30'), ('vacuum_phase', 4, 'from 5 to 99'),
                                    ('degass_1_start_hour', '21', 'is a number'), ('degass_1_start_hour', True, 'is a number'),
                                    ('system_fluid', 'oil', 'one of'), ('block_weekdays', 'someday', 'weekdays'),
                                    ('max_system_pressure', float('nan'), 'is a number'), ('nonsense', 1, 'no setting')):
            with self.assertRaisesRegex(SpirotechError, why, msg=(setting, value)):
                self.plan(setting, value)

    def test_the_pressures_keep_their_order_and_the_limits_of_the_device(self):
        with self.assertRaisesRegex(SpirotechError, 'above the maximum the device states'):
            self.plan('max_system_pressure', 4.3)
        with self.assertRaisesRegex(SpirotechError, 'in order'):
            self.plan('max_system_pressure', 1.5)
        with self.assertRaisesRegex(SpirotechError, 'in order'):
            self.plan('refill_pressure', 1.5)
        with self.assertRaisesRegex(SpirotechError, 'below the minimum'):
            self.plan('refill_pressure', 0.7)

    def test_a_block_period_never_set_can_be_set(self):
        plan = self.plan('block_1_start_day', 24)
        self.assertEqual((plan['from'], plan['to'], plan['value']), (0, 24, '24'))
        with self.assertRaisesRegex(SpirotechError, 'from 1 to 31'):
            self.plan('block_1_start_day', 0)

    def test_a_setting_the_device_does_not_report_is_not_offered(self):
        with self.assertRaisesRegex(SpirotechError, 'cannot be set on this device'):
            self.plan('degass_2_start_hour', 5)

    def test_a_value_outside_the_table_means_the_table_does_not_fit(self):
        live = {**site_data.live(SERIAL), 'getVT9': '250'}
        with self.assertRaisesRegex(SpirotechError, 'cannot be set on this device'):
            control.plan_setting(self.dev, live, 'vacuum_phase', 20)

    def test_unknown_commands_are_refused(self):
        with self.assertRaisesRegex(SpirotechError, 'no command'):
            control.plan_command(self.dev, self.s.live(SERIAL), 'factory_reset')


class Sending(Base):
    def test_a_setting_is_sent_once_and_seen(self):
        self.portal.lag = 2
        out = control.send(self.s, self.plan('degass_1_start_hour', 21), 5)
        self.assertEqual(self.sent(), [(SERIAL, 'setDH1', '21')])
        self.assertTrue(out['verified'])
        self.assertEqual(out['device_reports'], 21)
        self.assertEqual(self.states(), ['sending', 'accepted', 'seen'])

    def test_a_scaled_setting_is_seen_in_its_own_unit(self):
        out = control.send(self.s, self.plan('max_system_pressure', 3.5), 5)
        self.assertEqual(self.sent(), [(SERIAL, 'setMSP', '350')])
        self.assertEqual((out['verified'], out['device_reports']), (True, 3.5))

    def test_the_remote_control_flag_is_held_and_taken_down(self):
        self.portal.lag = 3
        control.send(self.s, self.plan('degass_1_start_hour', 21), 5)
        flags = [c[2] for c in self.portal.commands if c[1] == 'setRCE']
        self.assertEqual(flags[0], '7')
        self.assertEqual(flags[-1], '0')

    def test_not_seen_is_not_failed_and_not_sent_again(self):
        self.portal.lag = 10 ** 6
        out = control.send(self.s, self.plan('degass_1_start_hour', 21), 0.05)
        self.assertFalse(out['verified'])
        self.assertIn('not yet', out['note'])
        self.assertEqual(len(self.sent()), 1)
        self.assertEqual(self.states(), ['sending', 'accepted', 'not_seen'])
        self.assertEqual([c[2] for c in self.portal.commands if c[1] == 'setRCE'][-1], '0')

    def test_wait_zero_does_not_watch(self):
        out = control.send(self.s, self.plan('degass_1_start_hour', 21), 0)
        self.assertEqual(self.portal.commands, [(SERIAL, 'setDH1', '21')])
        self.assertNotIn('verified', out)

    def test_a_refusal_is_said_and_logged(self):
        self.portal.spoil = 'refuse'
        with self.assertRaisesRegex(SpirotechError, 'did not take the command'):
            control.send(self.s, self.plan('degass_1_start_hour', 21), 5)
        self.assertEqual(self.states(), ['sending', 'refused'])

    def test_a_lost_answer_is_unknown_and_never_repeated(self):
        plan = self.plan('degass_1_start_hour', 21)
        self.portal.spoil = 'drop'
        with self.assertRaisesRegex(control.Unconfirmed, 'may or may not'):
            control.send(self.s, plan, 5)
        self.assertEqual(self.states(), ['sending', 'unknown'])
        self.assertEqual(len([r for r in self.portal.requests if r == ('POST', f'/api/devices/{SERIAL}/set')]), 1)

    def test_no_log_no_send(self):
        os.makedirs(self.log)                          # a directory where the log should be
        with self.assertRaisesRegex(SpirotechError, 'nothing was sent'):
            control.send(self.s, self.plan('degass_1_start_hour', 21), 5)
        self.assertEqual(self.portal.commands, [])

    def test_a_forgotten_session_is_renewed_before_the_send_not_by_repeating_it(self):
        plan = self.plan('degass_1_start_hour', 21)
        self.portal.forget_sessions()
        control.send(self.s, plan, 5)
        self.assertEqual(len(self.sent()), 1)

    def test_a_command_is_sent_and_the_state_watched(self):
        plan = control.plan_command(self.dev, self.s.live(SERIAL), 'start_degassing')
        out = control.send(self.s, plan, 5)
        self.assertEqual(self.sent(), [(SERIAL, 'setMDE', '1')])
        self.assertEqual((out['state_before'], out['state_after']), ('Standby', 'Degassing'))

    def test_the_wait_has_limits(self):
        with self.assertRaisesRegex(SpirotechError, 'verify_wait'):
            control.send(self.s, self.plan('degass_1_start_hour', 21), 10 ** 6)
        self.assertEqual(self.portal.commands, [])


class Pages(Base):
    def test_another_page_is_asked_for_read_and_turned_back(self):
        self.portal.lag = 1
        live = control.turn_page(self.s, self.dev, 'events', 3, 5)
        self.assertEqual(live['getWHP_page'], 3)
        self.assertEqual(self.sent(), [(SERIAL, 'setWHP', '3'), (SERIAL, 'setWHP', '1')])

    def test_page_one_asks_nothing_of_the_device(self):
        control.turn_page(self.s, self.dev, 'events', 1, 5)
        self.assertEqual(self.portal.commands, [])

    def test_a_page_that_does_not_exist_is_refused(self):
        for page in (0, 13, '2', True):
            with self.assertRaisesRegex(SpirotechError, 'from 1 to 12'):
                control.turn_page(self.s, self.dev, 'events', page, 5)
        self.assertEqual(self.portal.commands, [])

    def test_a_device_that_does_not_turn_is_said_so(self):
        self.portal.lag = 10 ** 6
        with self.assertRaisesRegex(SpirotechError, 'did not turn to page 2'):
            control.turn_page(self.s, self.dev, 'events', 2, 0.05)


class SwitchedOff(Base):
    writes = '0'

    def test_nothing_is_sent_while_the_switch_is_off(self):
        with self.assertRaisesRegex(SpirotechError, 'switched off'):
            control.send(self.s, self.plan('degass_1_start_hour', 21), 5)
        with self.assertRaisesRegex(SpirotechError, 'switched off'):
            control.mark_alerts_seen(self.s)
        self.assertEqual(self.portal.commands, [])
        self.assertFalse(os.path.exists(self.log))

    def test_a_history_page_is_a_command_too(self):
        with self.assertRaisesRegex(SpirotechError, 'switched off'):
            control.turn_page(self.s, self.dev, 'events', 2, 5)
        self.assertEqual(control.turn_page(self.s, self.dev, 'events', 1, 5)['getWHP_page'], 1)
        self.assertEqual(self.portal.commands, [])

    def test_the_environment_cannot_switch_it_on(self):
        with mock.patch.dict(os.environ, {'SPIROTECH_WRITES': '1'}):
            self.assertFalse(control.writes_enabled(load_config()))

    def test_the_server_previews_without_a_token(self):
        out, failed = self.call('spirotech_set', device=SERIAL, setting='degass_1_start_hour', value=21)
        self.assertFalse(failed)
        self.assertNotIn('confirm_token', out)
        self.assertIn('switched off', out['note'])


class Tools(Base):
    def test_a_change_takes_a_preview_and_a_token(self):
        args = {'device': SERIAL, 'setting': 'degass_1_start_hour', 'value': 21}
        preview, failed = self.call('spirotech_set', **args)
        self.assertFalse(failed)
        self.assertEqual((preview['preview']['from'], preview['preview']['to'], preview['sent']), (22, 21, False))
        self.assertEqual(self.portal.commands, [])
        out, failed = self.call('spirotech_set', **args, confirm_token=preview['confirm_token'], verify_wait=5)
        self.assertFalse(failed, out)
        self.assertTrue(out['verified'])
        self.assertEqual(self.sent(), [(SERIAL, 'setDH1', '21')])

    def test_a_token_is_good_once_and_only_for_its_change(self):
        args = {'device': SERIAL, 'setting': 'degass_1_start_hour', 'value': 21}
        token = self.call('spirotech_set', **args)[0]['confirm_token']
        out, failed = self.call('spirotech_set', **{**args, 'value': 20}, confirm_token=token)
        self.assertTrue(failed)
        out, failed = self.call('spirotech_set', **args, confirm_token=token)
        self.assertTrue(failed)                         # the wrong use above spent it
        out, failed = self.call('spirotech_set', **args, confirm_token='made-up')
        self.assertTrue(failed)
        self.assertEqual(self.portal.commands, [])

    def test_a_newer_preview_retires_the_older_token(self):
        args = {'device': SERIAL, 'setting': 'degass_1_start_hour'}
        old = self.call('spirotech_set', **args, value=21)[0]['confirm_token']
        self.call('spirotech_set', **args, value=20)
        out, failed = self.call('spirotech_set', **args, value=21, confirm_token=old)
        self.assertTrue(failed)
        self.assertEqual(self.portal.commands, [])

    def test_a_setting_that_moved_since_the_preview_is_not_sent(self):
        args = {'device': SERIAL, 'setting': 'degass_1_start_hour', 'value': 21}
        token = self.call('spirotech_set', **args)[0]['confirm_token']
        self.portal.shown[SERIAL] = {'getDH1': '19'}
        out, failed = self.call('spirotech_set', **args, confirm_token=token)
        self.assertTrue(failed)
        self.assertIn('changed since the preview', out)
        self.assertEqual(self.portal.commands, [])

    def test_a_command_takes_a_preview_and_a_token(self):
        preview, _ = self.call('spirotech_command', device=SERIAL, command='start_degassing')
        self.assertEqual(preview['preview']['state_now_text'], 'Standby')
        self.assertEqual(self.portal.commands, [])
        out, failed = self.call('spirotech_command', device=SERIAL, command='start_degassing',
                                confirm_token=preview['confirm_token'], verify_wait=5)
        self.assertFalse(failed, out)
        self.assertEqual(out['state_after'], 'Degassing')

    def test_alerts_are_marked_seen_after_a_token(self):
        preview, _ = self.call('spirotech_mark_alerts_seen')
        self.assertEqual(self.portal.seen_marked, 0)
        out, failed = self.call('spirotech_mark_alerts_seen', confirm_token=preview['confirm_token'])
        self.assertFalse(failed, out)
        self.assertEqual(self.portal.seen_marked, 1)

    def test_history_pages_through_the_tool(self):
        out, failed = self.call('spirotech_events', device=SERIAL, page=2, wait=5)
        self.assertFalse(failed, out)
        self.assertEqual(out['page'], 2)

    def test_the_log_is_read_back(self):
        token = self.call('spirotech_set', device=SERIAL, setting='degass_1_start_hour', value=21)[0]['confirm_token']
        self.call('spirotech_set', device=SERIAL, setting='degass_1_start_hour', value=21, confirm_token=token, verify_wait=5)
        out, _ = self.call('spirotech_write_log')
        self.assertEqual([e['state'] for e in out['entries']], ['sending', 'accepted', 'seen'])
        self.assertEqual(out['entries'][0]['who'], site_data.USER)

    def test_the_changing_tools_are_marked_as_such(self):
        tools = {t['name']: t['annotations'] for t in server.handle({'id': 1, 'method': 'tools/list'})['tools']}
        self.assertEqual(sorted(n for n, a in tools.items() if a['destructiveHint']),
                         ['spirotech_command', 'spirotech_mark_alerts_seen', 'spirotech_set'])


if __name__ == '__main__':
    unittest.main()
