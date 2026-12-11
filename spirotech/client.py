"""Client (stdlib only) for the Spirotech i-connect portal, the web service a SpiroVent Superior
vacuum degasser reports to: devices, live values, work and fault history, alerts. This module
reads; changing a device is control.py.

Library:  Spirotech(load_config()).status()
CLI:      spirotech devices | status | events | faults | alerts | values | stats | whoami | cert
          spirotech settings | set | command | log        (changes: see control.py)

Config: ~/.config/spirotech-mcp/secrets.env (SPIROTECH_USER, SPIROTECH_PASSWORD) and settings.env
(SPIROTECH_URL, SPIROTECH_CERT_SHA256, SPIROTECH_CACHE, SPIROTECH_WRITES); SPIROTECH_SECRETS /
SPIROTECH_SETTINGS name other files, and a SPIROTECH_* variable in the environment wins over both,
except SPIROTECH_WRITES, which counts only in the settings file.

TLS: the certificate is verified as usual. The portal has served an expired certificate for long
stretches; for that case alone SPIROTECH_CERT_SHA256 names the one certificate to accept instead,
and the login is sent only after the server has shown exactly that certificate.
"""
import argparse
import datetime
import hashlib
import http.client
import json
import os
import re
import ssl
import sys
import unicodedata
import urllib.parse

from . import __version__

DEFAULT_URL = 'https://i-connect.spirotech.com'
CONFIG_DIR = os.path.join('~', '.config', 'spirotech-mcp')
USER_AGENT = f'spirotech-mcp/{__version__}'
TIMEOUT = 30
MAX_BODY = 8 * 1024 * 1024
LOCAL_HOSTS = ('127.0.0.1', 'localhost', '::1')
PAGE_SIZE = 50
MAX_PAGES = 20

# What the codes of a live reading mean, where the portal's own pages make it plain (the label a
# value is shown under). The other codes are given as they are.
LABELS = {
    'getSPR': 'System pressure (bar)',
    'getWST': 'State',
    'getMAW_full': 'Operating mode',
    'getALM': 'Current error number (0: none)',
    'getWRN': 'Current warning number (0: none)',
    'getTDT': 'Total degass time',
    'getTRT': 'Total refill time',
    'getRVO': 'Total refill volume',
    'getMSP': 'Max. system pressure (bar)',
    'getDSP': 'Desired system pressure (bar)',
    'getREP': 'Refill pressure (bar)',
    'getRAV': 'Refill volume alarm after',
    'getRAT': 'Refill time alarm',
    'getRAP': 'Refill frequency alarm',
    'getDT1_full': 'Auto degass time 1',
    'getDT2_full': 'Auto degass time 2',
    'getBK1_full': 'Block time 1',
    'getBK2_full': 'Block time 2',
    'getBK3_full': 'Block time 3',
    'getBK4_full': 'Block time 4',
    'getBK5_full': 'Block time 5',
    'getSRN': 'Serial number',
    'getMAC': 'MAC address',
    'getDTY': 'Device type',
    'getFIR': 'Firmware',
    'getDAT': 'Clock of the device',
    'getWHP_py3': 'Work history, the page the device reports',
    'getEHP_py3': 'Fault history, the page the device reports',
    'getWDS': 'Degassing statistics, one week',
    'getMDS': 'Degassing statistics, one month',
    'getYDS': 'Degassing statistics, one year',
}


class SpirotechError(Exception):
    """Something the caller can be told as it is: a refused login, an unknown device, a portal
    that does not answer, a certificate that is not the expected one."""


# ---------------------------------------------------------------- configuration
def _read_env(path):
    out = {}
    try:
        with open(os.path.expanduser(path), encoding='utf-8') as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith('#') and '=' in line:
                    key, _, value = line.partition('=')
                    out[key.strip()] = value.strip().strip('"\'')
    except FileNotFoundError:
        pass
    return out


def load_config(environ=None):
    environ = os.environ if environ is None else environ
    cfg = {}
    settings = _read_env(environ.get('SPIROTECH_SETTINGS') or os.path.join(CONFIG_DIR, 'settings.env'))
    cfg.update(settings)
    cfg.update(_read_env(environ.get('SPIROTECH_SECRETS') or os.path.join(CONFIG_DIR, 'secrets.env')))
    cfg.update({k: v for k, v in environ.items() if k.startswith('SPIROTECH_')})
    cfg['_file_writes'] = settings.get('SPIROTECH_WRITES', '')      # the switch for changes counts only in the file
    return cfg


def scrub(text, cfg):
    """The text without the password, should an error ever carry it."""
    password = (cfg or {}).get('SPIROTECH_PASSWORD')
    return text.replace(password, '***') if password and len(password) >= 4 else text


def _pin(cfg):
    pin = re.sub(r'[^0-9a-f]', '', (cfg.get('SPIROTECH_CERT_SHA256') or '').lower())
    if pin and len(pin) != 64:
        raise SpirotechError('SPIROTECH_CERT_SHA256 must be a SHA-256 fingerprint: 64 hex digits')
    return pin


# ---------------------------------------------------------------- transport
class _PinnedConnection(http.client.HTTPSConnection):
    """A connection that goes on only when the server showed the one expected certificate. The
    check sits in connect(), so nothing of a request has been written when it fails."""

    def __init__(self, host, port, pin, timeout):
        context = ssl.create_default_context()
        context.check_hostname = False
        context.verify_mode = ssl.CERT_NONE
        super().__init__(host, port, context=context, timeout=timeout)
        self.pin = pin

    def connect(self):
        super().connect()
        shown = hashlib.sha256(self.sock.getpeercert(True)).hexdigest()
        if shown != self.pin:
            self.close()
            raise SpirotechError('the portal showed another certificate than the one SPIROTECH_CERT_SHA256 names '
                                 f'(it showed {shown}); nothing was sent')


def fold(text):
    text = unicodedata.normalize('NFKD', str(text or '')).casefold()
    return ''.join(c for c in text if not unicodedata.combining(c))


class Spirotech:
    def __init__(self, cfg=None):
        self.cfg = load_config() if cfg is None else cfg
        url = urllib.parse.urlsplit(self.cfg.get('SPIROTECH_URL') or DEFAULT_URL)
        if url.scheme not in ('https', 'http') or not url.hostname:
            raise SpirotechError('SPIROTECH_URL must be an https address')
        if url.scheme == 'http' and url.hostname not in LOCAL_HOSTS:
            raise SpirotechError('SPIROTECH_URL must be https: over http the login would travel unprotected')
        self.scheme, self.host = url.scheme, url.hostname
        self.port = url.port or (443 if url.scheme == 'https' else 80)
        self.pin = _pin(self.cfg)
        self.tls = None                 # 'verified' or 'pinned' once a connection has shown which holds
        self.cookies = {}
        self.logged_in = False
        self.me = None
        self._messages = None
        self._devices = None

    # -- connection
    def _connect(self):
        if self.scheme == 'http':
            return http.client.HTTPConnection(self.host, self.port, timeout=TIMEOUT)
        if self.tls != 'pinned':
            conn = http.client.HTTPSConnection(self.host, self.port, timeout=TIMEOUT, context=ssl.create_default_context())
            try:
                conn.connect()
                self.tls = 'verified'
                return conn
            except ssl.SSLCertVerificationError as e:
                conn.close()
                if not self.pin:
                    raise SpirotechError(
                        f'the certificate of {self.host} does not verify ({e.verify_message}). If the portal is serving '
                        'an expired certificate, "spirotech cert" prints the fingerprint of the one on offer; check it '
                        'and set SPIROTECH_CERT_SHA256 to accept exactly that certificate.') from None
        conn = _PinnedConnection(self.host, self.port, self.pin, TIMEOUT)
        conn.connect()
        self.tls = 'pinned'
        return conn

    def _http(self, method, path, body=None):
        headers = {'Accept': 'application/json', 'User-Agent': USER_AGENT}
        if self.cookies:
            headers['Cookie'] = '; '.join(f'{k}={v}' for k, v in self.cookies.items())
        data = None
        if body is not None:
            data = json.dumps(body).encode()
            headers['Content-Type'] = 'application/json'
        conn = None
        try:
            conn = self._connect()
            conn.request(method, path, body=data, headers=headers)
            answer = conn.getresponse()
            raw = answer.read(MAX_BODY + 1)
            set_cookies = answer.msg.get_all('Set-Cookie') or []
            status, kind = answer.status, answer.getheader('Content-Type') or ''
        except (OSError, http.client.HTTPException) as e:
            raise SpirotechError(f'no answer from the portal: {type(e).__name__}: {e}') from None
        finally:
            if conn is not None:
                conn.close()
        if len(raw) > MAX_BODY:
            raise SpirotechError('the portal answered with more than this client reads')
        for line in set_cookies:
            name, _, value = line.split(';', 1)[0].partition('=')
            if name.strip():
                self.cookies[name.strip()] = value.strip()
        return status, kind, raw

    def login(self):
        user, password = self.cfg.get('SPIROTECH_USER'), self.cfg.get('SPIROTECH_PASSWORD')
        if not user or not password:
            raise SpirotechError('no login: set SPIROTECH_USER and SPIROTECH_PASSWORD in '
                                 f'{os.path.join(CONFIG_DIR, "secrets.env")}')
        self.cookies, self.logged_in = {}, False
        status, kind, raw = self._http('POST', '/login', {'username': user, 'password': password})
        answer = _json(raw) if 'json' in kind else None
        if status != 200 or not isinstance(answer, dict) or 'redirect' not in answer or not self.cookies:
            raise SpirotechError(f'the portal refused the login (HTTP {status})')
        status, kind, raw = self._http('GET', '/api/users/priviliges')       # the portal's own spelling
        me = _json(raw) if status == 200 and 'json' in kind else None
        if not isinstance(me, dict) or 'id' not in me:
            raise SpirotechError('the portal took the login but does not say who is logged in')
        self.me, self.logged_in = me, True

    def get(self, path):
        """One GET of the API as JSON. A session the portal no longer knows is renewed once."""
        for attempt in (0, 1):
            if not self.logged_in:
                self.login()
            status, kind, raw = self._http('GET', path)
            lost = status in (401, 403) or 300 <= status < 400 or (status == 200 and 'json' not in kind)
            if not lost:
                break
            self.logged_in = False
            if attempt:
                raise SpirotechError(f'the portal does not answer {path} for this login (HTTP {status})')
        if 'json' not in kind:
            raise SpirotechError(f'the portal has no {path} (HTTP {status})')
        data = _json(raw)
        if status >= 400:
            raise SpirotechError(f'the portal answered HTTP {status} for {path}: {str(data)[:200]}')
        return data

    # -- the portal's texts
    def messages(self):
        """The portal's own English texts for the keys a reading carries (states, events, faults),
        taken from the page it serves. Without them a key stands for itself."""
        if self._messages is None:
            self._messages = {}
            try:
                status, _, raw = self._http('GET', '/login')
                if status == 200:
                    self._messages = parse_messages(raw.decode('utf-8', 'replace'))
            except SpirotechError:
                pass
        return self._messages

    def text(self, key):
        if not key or not isinstance(key, str):
            return None
        return self.messages().get(key, key)

    # -- reads
    def whoami(self):
        if not self.logged_in:
            self.login()
        out = {'user_id': self.me.get('id'), 'email': self.me.get('email'), 'role_id': self.me.get('roleid_fk'),
               'devices': self.me.get('ownership_count'), 'portal': f'{self.scheme}://{self.host}', 'certificate': self.tls}
        config = self.get('/api/users/config')
        contact = config.get('old_contact_data') if isinstance(config, dict) else None
        if isinstance(contact, dict):
            out['company'] = contact.get('company')
        return out

    def devices(self, refresh=False):
        if self._devices is None or refresh:
            rows, summary = [], {}
            for page in range(1, MAX_PAGES + 1):
                data = self.get(f'/api/devices?page={page}&page_size={PAGE_SIZE}')
                got = data.get('results') if isinstance(data, dict) else None
                if not isinstance(got, list):
                    raise SpirotechError('the portal did not answer with a list of devices')
                summary = data
                new = [d for d in got if isinstance(d, dict) and d.get('serial') not in {r['serial'] for r in rows}]
                rows += [shape_device(d) for d in new]
                if not new or len(rows) >= _int(data.get('count'), 0):
                    break
            self._devices = {'devices': rows, 'online': summary.get('online'), 'offline': summary.get('offline')}
        return self._devices

    def resolve(self, device=None):
        """The one device meant: by serial number, or by a part of its name or address."""
        rows = self.devices()['devices']
        if not rows:
            raise SpirotechError('this login has no devices in the portal')
        if device is None or not str(device).strip():
            if len(rows) == 1:
                return rows[0]
            raise SpirotechError('several devices, say which: ' + ', '.join(_called(r) for r in rows))
        want = fold(device).strip()
        exact = [r for r in rows if fold(r['serial']) == want]
        hits = exact or [r for r in rows if any(want in fold(r.get(k)) for k in ('serial', 'name', 'address'))]
        if len(hits) == 1:
            return hits[0]
        if not hits:
            raise SpirotechError(f'no device matches "{device}". There is: ' + ', '.join(_called(r) for r in rows))
        raise SpirotechError(f'"{device}" matches several devices: ' + ', '.join(_called(r) for r in hits))

    def live(self, serial):
        data = self.get(f'/api/devices/{urllib.parse.quote(str(serial), safe="")}/live')
        if not isinstance(data, dict) or not data:
            raise SpirotechError(f'the portal has no reading for {serial}: no such device, or it has not reported')
        return data

    def status(self, device=None, live=None):
        dev = self.resolve(device)
        return shape_status(dev, live or self.live(dev['serial']), self.text)

    def events(self, device=None, live=None):
        dev = self.resolve(device)
        return shape_events(dev, live or self.live(dev['serial']), self.text)

    def faults(self, device=None, live=None):
        dev = self.resolve(device)
        return shape_faults(dev, live or self.live(dev['serial']), self.text)

    def values(self, device=None, match=None, live=None):
        dev = self.resolve(device)
        return shape_values(dev, live or self.live(dev['serial']), self.text, match)

    def statistics(self, device=None, live=None):
        dev = self.resolve(device)
        return shape_statistics(dev, live or self.live(dev['serial']))

    def alerts(self, limit=25):
        limit = max(1, min(_int(limit, 25), 200))
        data = self.get(f'/api/alerts?page=1&page_size={limit}')
        counts = self.get('/api/alerts/count')
        rows = data.get('results') if isinstance(data, dict) else None
        return {'counts': counts if isinstance(counts, dict) else {},
                'total': data.get('count') if isinstance(data, dict) else None,
                'alerts': rows[:limit] if isinstance(rows, list) else []}

    def certificate(self):
        """The certificate the portal shows right now: fingerprint and whether it verifies. Sends no request."""
        if self.scheme != 'https':
            raise SpirotechError('the portal address is not https')
        context = ssl.create_default_context()
        context.check_hostname = False
        context.verify_mode = ssl.CERT_NONE
        conn = http.client.HTTPSConnection(self.host, self.port, timeout=TIMEOUT, context=context)
        try:
            conn.connect()
            shown = hashlib.sha256(conn.sock.getpeercert(True)).hexdigest()
        except OSError as e:
            raise SpirotechError(f'no answer from the portal: {type(e).__name__}: {e}') from None
        finally:
            conn.close()
        verifies, why = True, None
        conn = http.client.HTTPSConnection(self.host, self.port, timeout=TIMEOUT, context=ssl.create_default_context())
        try:
            conn.connect()
        except ssl.SSLCertVerificationError as e:
            verifies, why = False, e.verify_message
        except OSError as e:
            verifies, why = False, f'{type(e).__name__}: {e}'
        finally:
            conn.close()
        out = {'host': self.host, 'sha256': shown, 'verifies': verifies}
        if why:
            out['reason'] = why
        if self.pin:
            out['matches_SPIROTECH_CERT_SHA256'] = shown == self.pin
        return out


# ---------------------------------------------------------------- reading what the portal sent
def _json(raw):
    try:
        return json.loads(raw)
    except (ValueError, RecursionError):
        raise SpirotechError('the portal answered with something that is not JSON') from None


def _int(value, default=None):
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return default


def _number(value):
    try:
        number = float(str(value).strip())
    except (TypeError, ValueError):
        return None
    return number if number == number and abs(number) != float('inf') else None


def _called(dev):
    return f'{dev["serial"]} ({dev["name"]})' if dev.get('name') else dev['serial']


def when(text):
    """'11.12.2026 10:10' or '19:15:40 11.12.2026' as '2026-12-11 10:10[:40]'; anything else as it is."""
    if not isinstance(text, str):
        return None
    day = re.search(r'\b(\d{1,2})\.(\d{1,2})\.(\d{4})\b', text)
    if not day:
        return text.strip() or None
    out = f'{day.group(3)}-{int(day.group(2)):02d}-{int(day.group(1)):02d}'
    clock = re.search(r'\b(\d{1,2}):(\d{2})(?::(\d{2}))?\b', text)
    if clock:
        out += f' {int(clock.group(1)):02d}:{clock.group(2)}' + (f':{clock.group(3)}' if clock.group(3) else '')
    return out


def parse_messages(page):
    """The texts of the page's own language out of the state it carries (window.App = {...})."""
    start = page.find('window.App=')
    if start >= 0:
        try:
            app, _ = json.JSONDecoder().raw_decode(page, start + len('window.App='))
            intl = app['state']['intl']
            texts = intl['messages'].get(intl.get('locale')) or next(iter(intl['messages'].values()))
            return {k: v for k, v in texts.items() if isinstance(v, str)}
        except (ValueError, KeyError, TypeError, AttributeError, StopIteration, RecursionError):
            pass
    return {}


def shape_device(d):
    return {'serial': d.get('serial'), 'name': d.get('comment') or None, 'type': d.get('dtype') or None,
            'family': d.get('device_type_name') or None, 'address': d.get('address') or None,
            'firmware': d.get('firmware') or None, 'online': bool(d.get('connected')),
            'alarm_mails': bool(d.get('send_alarms')), 'installer': d.get('installer') or None,
            'end_user': d.get('enduser') or None}


def _problem(number, key, text):
    if str(number or '0').strip() in ('', '0'):
        return None
    return {'number': str(number).strip(), 'text': text(key) if key else None}


def _history(rows, text, fault):
    out = []
    for row in rows if isinstance(rows, list) else []:
        if not isinstance(row, dict):
            continue
        if fault:
            warning = str(row.get('isWarning')) == '1'
            number = _int(row.get('id'))
            code = None if number is None else (f'W{number - 50}' if warning else f'E{number}')   # as the portal prints it
            out.append({'time': when(row.get('date')), 'kind': 'warning' if warning else 'error', 'code': code,
                        'text': text(row.get('error'))})
        else:
            out.append({'time': when(row.get('date')), 'event': text(row.get('event'))})
    return out


def _received(live):
    stamp = _number(live.get('date'))
    if stamp is None or not 0 < stamp < 4102444800:
        return None
    return datetime.datetime.fromtimestamp(stamp, datetime.timezone.utc).strftime('%Y-%m-%d %H:%M:%SZ')


def shape_status(dev, live, text):
    out = {'device': dev.get('name'), 'serial': dev['serial'], 'type': live.get('dtype') or dev.get('type'),
           'address': dev.get('address'), 'connection': live.get('status') or ('online' if dev.get('online') else 'offline'),
           'state': text(live.get('getWST')), 'mode': text(live.get('getMAW_full')),
           'error': _problem(live.get('getALM'), live.get('getALM_full'), text),
           'warning': _problem(live.get('getWRN'), live.get('getWRN_full'), text),
           'system_pressure_bar': _number(live.get('getSPR')),
           'pressure_settings_bar': {'max': _number(live.get('getMSP')), 'desired': _number(live.get('getDSP')),
                                     'refill': _number(live.get('getREP'))},
           'totals': {'degass_time': live.get('getTDT') or None, 'refill_time': live.get('getTRT') or None,
                      'refill_volume': live.get('getRVO') or None},
           'auto_degass': [live[k] for k in ('getDT1_full', 'getDT2_full') if live.get(k)],
           'device_clock': when(live.get('getDAT')), 'reported_at_utc': _received(live),
           'firmware': live.get('getFIR') or dev.get('firmware'),
           'latest_events': _history(live.get('getWHP_py3'), text, False)[:3],
           'latest_fault': (_history(live.get('getEHP_py3'), text, True) or [None])[0]}
    return out


def _paged(dev, live, code, rows):
    page, pages = _int(live.get(f'{code}_page')), _int(live.get(f'{code}_total_pages'))
    out = {'device': dev.get('name'), 'serial': dev['serial'], 'page': page, 'pages': pages, 'rows': rows}
    if pages and pages > 1:
        out['note'] = 'Newest first, page 1 is the latest. Another page is fetched by asking the device to turn to it.'
    return out


def shape_events(dev, live, text):
    return _paged(dev, live, 'getWHP', _history(live.get('getWHP_py3'), text, False))


def shape_faults(dev, live, text):
    return _paged(dev, live, 'getEHP', _history(live.get('getEHP_py3'), text, True))


def shape_values(dev, live, text, match=None):
    want = fold(match).strip() if match else ''
    rows = {}
    for code in sorted(live):
        value = live[code]
        label = LABELS.get(code)
        if want and want not in fold(code) and want not in fold(label):
            continue
        if isinstance(value, str) and re.fullmatch(r'[a-z0-9_]+_sup', value):
            value = text(value)
        rows[code] = {'value': value, 'label': label} if label else {'value': value}
    return {'device': dev.get('name'), 'serial': dev['serial'], 'values': rows,
            'note': 'Codes without a label are given as the device sends them; their meaning is not documented.'}


def _period(row, values, names):
    """A statistics row is its values, one number this client cannot name, then the period."""
    if not isinstance(row, list) or len(row) != values + 1 + len(names):
        return None
    out = dict(zip(names, row[values + 1:]))
    out['values'] = row[:values]
    return out


def shape_statistics(dev, live):
    return {'device': dev.get('name'), 'serial': dev['serial'],
            'week': _period(live.get('getWDS'), 7, ('week', 'year')),
            'month': _period(live.get('getMDS'), 31, ('month', 'year')),
            'year': _period(live.get('getYDS'), 12, ('year',)),
            'note': 'Degassing statistics as the device reports them: per weekday (Monday first), per day of the month, '
                    'per month. The period is the one the device was last turned to, not necessarily the current one, '
                    'and the unit is not documented.'}


# ---------------------------------------------------------------- command line
def _history_page(s, control, kind, args):
    dev = s.resolve(args.device)
    live = control.turn_page(s, dev, kind, args.page) if args.page else None
    return s.events(dev['serial'], live) if kind == 'events' else s.faults(dev['serial'], live)


def _settings(s, control, args):
    dev = s.resolve(args.device)
    return control.list_settings(dev, s.live(dev['serial']))


def _change(s, control, args):
    """A change from the command line: the plan is shown, and sent only after a typed yes on a terminal."""
    dev = s.resolve(args.device)
    live = s.live(dev['serial'])
    if args.command == 'set':
        try:
            value = json.loads(args.value)
        except ValueError:
            value = args.value
        plan = control.plan_setting(dev, live, args.what, value)
    else:
        plan = control.plan_command(dev, live, args.what)
    print(json.dumps({k: v for k, v in plan.items() if k not in ('command', 'value', 'kind')}, ensure_ascii=False, indent=1))
    if not control.writes_enabled(s.cfg):
        raise SpirotechError('changing a device is switched off. SPIROTECH_WRITES=1 in the settings file switches it on.')
    if not sys.stdin.isatty():
        raise SpirotechError('not sent: a change from the command line needs a person at a terminal to say yes')
    if input('Send this to the device? Type yes: ').strip().lower() != 'yes':
        raise SpirotechError('not sent')
    return control.send(s, plan, args.wait)


def main(argv=None):
    parser = argparse.ArgumentParser(prog='spirotech', description='Read a Spirotech i-connect account (read only).')
    parser.add_argument('--version', action='version', version=__version__)
    sub = parser.add_subparsers(dest='command', required=True)
    for name, about in (('devices', 'the devices of the login'), ('status', 'how a device is doing now'),
                        ('events', 'work history: degassing, refill, pump test'), ('faults', 'fault history'),
                        ('values', 'every value of a live reading'), ('stats', 'degassing statistics'),
                        ('alerts', "the portal's alerts"), ('whoami', 'who is logged in'),
                        ('cert', 'the certificate the portal shows (sends no login)'),
                        ('settings', 'the settings that can be changed, with value and range'),
                        ('set', 'change one setting (asks before it sends)'),
                        ('command', 'start degassing, manual stop, restart... (asks before it sends)'),
                        ('log', 'the log of changes sent from here')):
        p = sub.add_parser(name, help=about)
        if name in ('set', 'command'):
            p.add_argument('what', help='the setting, or the command' if name == 'set' else 'the command')
        if name == 'set':
            p.add_argument('value', help='the new value')
        if name in ('status', 'events', 'faults', 'values', 'stats', 'settings'):
            p.add_argument('device', nargs='?', help='serial number, or part of the name or address')
        if name in ('set', 'command'):
            p.add_argument('--device', help='serial number, or part of the name or address')
            p.add_argument('--wait', type=float, help='seconds to watch for the device to show the change')
        if name in ('events', 'faults'):
            p.add_argument('--page', type=int, help='page of the history, 1 is the latest')
        if name == 'values':
            p.add_argument('--match', help='only codes or labels holding this text')
    args = parser.parse_args(argv)
    cfg = load_config()
    from . import control
    try:
        s = Spirotech(cfg)
        out = {'devices': s.devices, 'whoami': s.whoami, 'alerts': s.alerts, 'cert': s.certificate,
               'status': lambda: s.status(args.device), 'stats': lambda: s.statistics(args.device),
               'events': lambda: _history_page(s, control, 'events', args),
               'faults': lambda: _history_page(s, control, 'faults', args),
               'values': lambda: s.values(args.device, args.match),
               'settings': lambda: _settings(s, control, args), 'log': lambda: control.read_log(cfg),
               'set': lambda: _change(s, control, args), 'command': lambda: _change(s, control, args)}[args.command]()
    except SpirotechError as e:
        print(scrub(f'spirotech: {e}', cfg), file=sys.stderr)
        return 1
    print(scrub(json.dumps(out, ensure_ascii=False, indent=1), cfg))
    return 0


if __name__ == '__main__':
    sys.exit(main())
