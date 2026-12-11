import hashlib
import os
import shutil
import ssl
import subprocess
import tempfile
import unittest

from spirotech import client
from spirotech.client import Spirotech, SpirotechError

from . import site_data
from .stub_portal import Portal


def config(portal, **more):
    return {'SPIROTECH_URL': portal.url, 'SPIROTECH_USER': site_data.USER, 'SPIROTECH_PASSWORD': site_data.PASSWORD, **more}


class Reads(unittest.TestCase):
    def setUp(self):
        self.portal = Portal()
        self.addCleanup(self.portal.close)
        self.s = Spirotech(config(self.portal))

    def test_devices_are_listed_with_what_matters(self):
        out = self.s.devices()
        self.assertEqual([d['serial'] for d in out['devices']], ['S990000001', 'S990000002'])
        self.assertEqual(out['devices'][0], {
            'serial': 'S990000001', 'name': 'Källare värme', 'type': 'S400', 'family': 'superior', 'address': 'Exempelgatan 1',
            'firmware': 'SPR0', 'online': True, 'alarm_mails': True, 'installer': site_data.USER, 'end_user': None})
        self.assertFalse(out['devices'][1]['online'])
        self.assertEqual((out['online'], out['offline']), (1, 1))

    def test_a_device_list_in_pages_is_read_to_its_end(self):
        self.portal.page_limit = 1
        self.assertEqual(len(self.s.devices()['devices']), 2)

    def test_a_device_goes_by_serial_or_a_part_of_its_name(self):
        self.assertEqual(self.s.resolve('s990000002')['name'], 'Källare kyla')
        self.assertEqual(self.s.resolve('varme')['serial'], 'S990000001')
        with self.assertRaisesRegex(SpirotechError, 'several'):
            self.s.resolve('källare')
        with self.assertRaisesRegex(SpirotechError, 'say which'):
            self.s.resolve()
        with self.assertRaisesRegex(SpirotechError, 'no device matches'):
            self.s.resolve('vind')

    def test_status_reads_as_a_person_would_want_it(self):
        out = self.s.status('S990000001')
        self.assertEqual(out['state'], 'Standby')
        self.assertEqual(out['mode'], 'Automatic mode')
        self.assertIsNone(out['error'])
        self.assertIsNone(out['warning'])
        self.assertEqual(out['system_pressure_bar'], 1.8)
        self.assertEqual(out['pressure_settings_bar'], {'max': 3.0, 'desired': 1.5, 'refill': 1.2})
        self.assertEqual(out['totals'], {'degass_time': '120h 5min', 'refill_time': '1h 2min', 'refill_volume': '17 L'})
        self.assertEqual(out['auto_degass'], ['22:00 - --:--'])
        self.assertEqual(out['device_clock'], '2026-01-01 12:00:30')
        self.assertEqual(out['reported_at_utc'], '2026-01-01 12:00:00Z')
        self.assertEqual(out['latest_events'][0], {'time': '2026-01-01 10:10', 'event': 'Degassing stop'})
        self.assertEqual(len(out['latest_events']), 3)
        self.assertEqual(out['latest_fault']['code'], 'W33')

    def test_a_current_error_is_shown_with_its_text(self):
        live = site_data.live('S990000001')
        live.update(getALM='19', getALM_full='problems_dictionary_19_sup')
        out = self.s.status('S990000001', live)
        self.assertEqual(out['error'], {'number': '19', 'text': 'Pressure sensor fault'})

    def test_history_is_newest_first_with_the_portals_codes(self):
        events = self.s.events('S990000001')
        self.assertEqual((events['page'], events['pages'], len(events['rows'])), (1, 12, 4))
        self.assertIn('note', events)
        faults = self.s.faults('S990000001')
        self.assertEqual(faults['rows'], [
            {'time': '2025-03-05 22:00', 'kind': 'warning', 'code': 'W33', 'text': 'Pressure drop inlet too low'},
            {'time': '2024-10-09 10:12', 'kind': 'error', 'code': 'E19', 'text': 'Pressure sensor fault'}])
        self.assertNotIn('note', faults)

    def test_values_carry_labels_where_known_and_texts_for_keys(self):
        out = self.s.values('S990000001')['values']
        self.assertEqual(out['getSPR'], {'value': '1.8', 'label': 'System pressure (bar)'})
        self.assertEqual(out['getXYZ'], {'value': '7'})
        self.assertEqual(out['getWST']['value'], 'Standby')
        narrowed = self.s.values('S990000001', 'PRESSURE')['values']
        self.assertEqual(sorted(narrowed), ['getDSP', 'getMSP', 'getREP', 'getSPR'])

    def test_statistics_name_their_period(self):
        out = self.s.statistics('S990000001')
        self.assertEqual(out['week'], {'week': 9, 'year': 2026, 'values': [0, 3, 0, 5, 0, 0, 0]})
        self.assertEqual((out['month']['month'], len(out['month']['values'])), (2, 31))
        self.assertEqual(out['year']['year'], 2026)

    def test_a_row_of_another_length_is_not_guessed_at(self):
        live = site_data.live('S990000001')
        live['getWDS'] = [1, 2, 3]
        self.assertIsNone(self.s.statistics('S990000001', live)['week'])

    def test_alerts_come_with_their_counters(self):
        self.portal.alerts = [{'id': 1, 'message': 'x'}]
        out = self.s.alerts()
        self.assertEqual((out['total'], len(out['alerts']), out['counts']['unread-alert-count']), (1, 1, 1))

    def test_whoami(self):
        out = self.s.whoami()
        self.assertEqual((out['email'], out['company'], out['devices']), (site_data.USER, 'Brf Exempel', 2))

    def test_an_unknown_serial_is_said_plainly(self):
        with self.assertRaisesRegex(SpirotechError, 'no reading for S123'):
            self.s.live('S123')

    def test_a_forgotten_session_is_renewed_once(self):
        self.s.devices()
        self.portal.forget_sessions()
        self.assertEqual(self.s.status('S990000001')['state'], 'Standby')
        self.assertEqual(self.portal.logins, 2)

    def test_a_wrong_password_is_refused_and_not_printed(self):
        cfg = config(self.portal, SPIROTECH_PASSWORD='not-the-one')
        with self.assertRaisesRegex(SpirotechError, 'refused the login') as caught:
            Spirotech(cfg).devices()
        self.assertNotIn('not-the-one', str(caught.exception))
        self.assertEqual(client.scrub('x not-the-one y', cfg), 'x *** y')

    def test_without_the_texts_a_key_stands_for_itself(self):
        self.s._messages = {}
        self.assertEqual(self.s.status('S990000001')['state'], 'superior_states_dictionary_1_sup')

    def test_nothing_but_reads_and_the_login_is_ever_sent(self):
        for call in (self.s.devices, self.s.whoami, self.s.alerts, self.s.status, self.s.events, self.s.faults,
                     self.s.values, self.s.statistics):
            call(*(() if call in (self.s.devices, self.s.whoami, self.s.alerts) else ('S990000001',)))
        self.assertEqual([r for r in self.portal.requests if r[0] != 'GET'], [('POST', '/login')])


class Addresses(unittest.TestCase):
    def test_plain_http_is_refused_away_from_this_machine(self):
        with self.assertRaisesRegex(SpirotechError, 'unprotected'):
            Spirotech({'SPIROTECH_URL': 'http://portal.example.com'})

    def test_a_fingerprint_must_be_one(self):
        with self.assertRaisesRegex(SpirotechError, '64 hex'):
            Spirotech({'SPIROTECH_CERT_SHA256': 'abc'})

    def test_dates(self):
        self.assertEqual(client.when('11.12.2026 10:10'), '2026-12-11 10:10')
        self.assertEqual(client.when('19:15:40 11.12.2026'), '2026-12-11 19:15:40')
        self.assertEqual(client.when('soon'), 'soon')
        self.assertIsNone(client.when(''))


@unittest.skipUnless(shutil.which('openssl'), 'needs the openssl command to make a certificate')
class Certificates(unittest.TestCase):
    """A portal whose certificate does not verify (here: self-signed), as the real one with its expired one."""

    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.mkdtemp()
        cls.cert, cls.key = os.path.join(cls.dir, 'cert.pem'), os.path.join(cls.dir, 'key.pem')
        subprocess.run(['openssl', 'req', '-x509', '-newkey', 'rsa:2048', '-nodes', '-days', '2', '-subj', '/CN=127.0.0.1',
                        '-keyout', cls.key, '-out', cls.cert], check=True, capture_output=True)
        with open(cls.cert) as f:
            cls.pin = hashlib.sha256(ssl.PEM_cert_to_DER_cert(f.read())).hexdigest()

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.dir)

    def setUp(self):
        self.portal = Portal(tls=(self.cert, self.key))
        self.addCleanup(self.portal.close)

    def test_without_a_fingerprint_nothing_is_sent(self):
        with self.assertRaisesRegex(SpirotechError, 'does not verify'):
            Spirotech(config(self.portal)).devices()
        self.assertEqual(self.portal.requests, [])

    def test_the_named_certificate_is_accepted(self):
        s = Spirotech(config(self.portal, SPIROTECH_CERT_SHA256=self.pin.upper()))
        self.assertEqual(len(s.devices()['devices']), 2)
        self.assertEqual(s.whoami()['certificate'], 'pinned')

    def test_another_certificate_is_refused_before_the_login_leaves(self):
        s = Spirotech(config(self.portal, SPIROTECH_CERT_SHA256='0' * 64))
        with self.assertRaisesRegex(SpirotechError, 'another certificate'):
            s.devices()
        self.assertEqual(self.portal.requests, [])

    def test_cert_reports_the_fingerprint_on_offer(self):
        out = Spirotech(config(self.portal)).certificate()
        self.assertEqual((out['sha256'], out['verifies']), (self.pin, False))
        self.assertEqual(self.portal.requests, [])


if __name__ == '__main__':
    unittest.main()
