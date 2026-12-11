"""Changing a device through the portal: its settings, its manual commands, the page of a history.

The portal takes a command as POST /api/devices/<serial>/set {deviceid, command, value} and
answers {"info": "Command set"}: the command is queued. The device fetches it the next time it
reports, which is every few minutes, or every half minute while the "remote control" flag
(setRCE) is held, the way the portal's own device page holds it while it is open.

Rules of this module:
  - nothing is sent unless SPIROTECH_WRITES=1 stands in the settings FILE (the environment does
    not count); that holds for turning the page of a history too, since it is a command;
  - a change is planned first (plan_setting, plan_command) and sent from the plan (send);
  - a line goes into the log before every send; no line, no send;
  - a setting is offered only when the device reports a current value that fits the table
    below, so a table that does not fit a device refuses instead of guessing;
  - a send is never repeated here: an answer that got lost is reported as unknown.
"""
import collections
import json
import os
import time

from .client import SpirotechError, _int, _number, fold

LOG_DEFAULT = os.path.join('~', '.local', 'state', 'spirotech-mcp', 'writes.jsonl')
DEFAULT_VERIFY = 120.0
MAX_VERIFY = 600.0
RCE_EVERY = 10.0                # the portal's page repeats the flag every ten seconds
POLL_EVERY = 3.0
WEEKDAYS = ('Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday')

Setting = collections.namedtuple('Setting', 'key code label group kind unit low high step scale choices')


def _n(key, code, label, group, low, high, step=1, unit=None, scale=1):
    return Setting(key, code, label, group, 'number', unit, low, high, step, scale, None)


def _switch(key, code, label, group='user'):
    return Setting(key, code, label, group, 'switch', None, 0, 1, 1, 1, ('off', 'on'))


def _choice(key, code, label, choices, group='user'):
    return Setting(key, code, label, group, 'choice', None, 0, len(choices) - 1, 1, 1, choices)


def _degass(n):
    return [_switch(f'degass_{n}_start_enabled', f'DE{n}', f'Auto degass time {n}: start enabled'),
            _n(f'degass_{n}_start_hour', f'DH{n}', f'Auto degass time {n}: start hour', 'user', 0, 23),
            _n(f'degass_{n}_start_minute', f'DM{n}', f'Auto degass time {n}: start minute', 'user', 0, 59),
            _switch(f'degass_{n}_stop_enabled', f'PE{n}', f'Auto degass time {n}: stop enabled'),
            _n(f'degass_{n}_stop_hour', f'PH{n}', f'Auto degass time {n}: stop hour', 'user', 0, 23),
            _n(f'degass_{n}_stop_minute', f'PM{n}', f'Auto degass time {n}: stop minute', 'user', 0, 59)]


def _block(n):
    return [_switch(f'block_{n}_enabled', f'BE{n}', f'Block period {n}: enabled'),
            _n(f'block_{n}_start_day', f'BD{n}', f'Block period {n}: start day', 'user', 1, 31),
            _n(f'block_{n}_start_month', f'BM{n}', f'Block period {n}: start month', 'user', 1, 12),
            _n(f'block_{n}_stop_day', f'KD{n}', f'Block period {n}: stop day', 'user', 1, 31),
            _n(f'block_{n}_stop_month', f'KM{n}', f'Block period {n}: stop month', 'user', 1, 12)]


# Ranges, steps and the scale of the value on the wire are the ones the portal's own page uses for
# a Superior. `scale` is what the shown value is multiplied by before it is sent.
SETTINGS = (
    _degass(1) + _degass(2)
    + [Setting('block_weekdays', 'DBW', 'Weekdays without degassing', 'user', 'weekdays', None, 0, 127, 1, 1, None)]
    + _block(1) + _block(2) + _block(3) + _block(4) + _block(5)
    + [_n('max_system_pressure', 'MSP', 'Max. system pressure', 'user', 0, 25, 0.1, 'bar', 100),
       _n('desired_system_pressure', 'DSP', 'Desired system pressure', 'user', 0, 25, 0.1, 'bar', 100),
       _n('refill_pressure', 'REP', 'Refill pressure', 'user', 0, 25, 0.1, 'bar', 100),
       _n('refill_volume_alarm', 'RAV', 'Refill volume alarm after', 'user', 0, 255, 1, 'l'),
       _n('refill_time_alarm', 'RAT', 'Refill time alarm', 'user', 0, 255, 1, 'min'),
       _n('refill_frequency_alarm', 'RAP', 'Refill frequency alarm', 'user', 0, 10, 1, '/24h'),
       _choice('system_fluid', 'MED', 'System fluid', ('water', 'water_glycol')),
       _choice('common_fault_contact', 'CFM', 'Common fault contact', ('normally_open', 'normally_closed')),
       _n('min_refill_interval', 'MRI', 'Min. refill interval', 'installer', 0, 300, 5),
       _n('flush_phase', 'RT9', 'Flush phase', 'installer', 5, 99, 1, 's'),
       _n('vacuum_phase', 'VT9', 'Vacuum phase', 'installer', 5, 99, 1, 's'),
       _n('smart_switch_off_delay', 'SSD', 'Smart Switch off delay', 'installer', 1, 99, 1, 'min'),
       _n('alternative_degassing_duration', 'ADD', 'Alternative degassing duration', 'installer', 30, 1440, 30, 'min'),
       _n('max_pressure_difference', 'MPD', 'Max. allowable pressure diff. (overshoot)', 'installer', 0, 2.5, 0.1, 'bar', 100),
       _n('min_shortened_vacuum_time', 'MSV', 'Min. shortened vacuum time', 'installer', 0, 300, 1, 's'),
       _n('flush_period_compare_start', 'FPC', 'Flush Period compare start', 'installer', 0, 5, 1, 's'),
       _n('flush_period_start', 'FPS', 'Flush Period start', 'installer', 0, 1, 0.1, 'bar', 100),
       _n('lower_delta_pressure', 'LDP', 'Psystem - Pflush pressure, lower', 'installer', 0, 2, 0.05, 'bar', 100),
       _n('upper_delta_pressure', 'UDP', 'Psystem - Pflush pressure, upper', 'installer', 0, 2, 0.05, 'bar', 100),
       _n('pump_test_period', 'PTP', 'Pump test times: period', 'installer', 0, 168),
       _n('pump_test_time', 'PTT', 'Pump test times: time', 'installer', 5, 60),
       _n('min_refill_flow', 'MRF', 'Min refill flow', 'installer', 0, 10, 0.1),
       _n('normal_refill_time', 'CRF', 'Normal refill times, first', 'installer', 1, 300),
       _n('low_pressure_refill_time', 'CRS', 'Normal refill times, second', 'installer', 1, 300),
       _n('contact_delay', 'CRD', 'Boiler interlock contact delay', 'installer', 0, 300)])
SETTING_MAP = {s.key: s for s in SETTINGS}

# The manual commands of the page: each is sent as the value 1.
COMMANDS = {
    'start_degassing': ('MDE', 'Start degassing now'),
    'manual_stop': ('MST', 'Manual stop: the device stops and stays stopped until the stop is reset'),
    'reset_manual_stop': ('MSR', 'Reset a manual stop: the device goes back to automatic'),
    'restart': ('RST', 'Restart the device'),
    'power': ('PWR', 'The power button of the page: switches a running device off, a switched-off one on'),
}
PAGERS = {'events': 'WHP', 'faults': 'EHP'}


class Unconfirmed(SpirotechError):
    """A command left this machine and no answer came back: it may or may not have been queued."""


# ---------------------------------------------------------------- switch and log
def writes_enabled(cfg):
    return str(cfg.get('_file_writes') or '').strip() == '1'


def log_path(cfg):
    return os.path.expanduser(cfg.get('SPIROTECH_LOG') or LOG_DEFAULT)


def log(cfg, **entry):
    """One line into the log, whole and on disk, or an error: a send depends on it."""
    path = log_path(cfg)
    entry = {'time': time.strftime('%Y-%m-%d %H:%M:%S%z'), **entry}
    try:
        os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
        if os.path.lexists(path) and (os.path.islink(path) or not os.path.isfile(path)):
            raise OSError('the log is not a plain file')
        fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
        try:
            line = (json.dumps(entry, ensure_ascii=False) + '\n').encode()
            if os.write(fd, line) != len(line):
                raise OSError('the log line did not go in whole')
            os.fsync(fd)
        finally:
            os.close(fd)
    except OSError as e:
        raise SpirotechError(f'cannot write the log of changes ({path}): {e}; nothing was sent') from None


def read_log(cfg, limit=20):
    limit = max(1, min(_int(limit, 20), 200))
    rows = collections.deque(maxlen=limit)
    try:
        with open(log_path(cfg), encoding='utf-8', errors='replace') as f:
            for line in f:
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                if isinstance(row, dict):
                    rows.append(row)
    except FileNotFoundError:
        pass
    return {'log': log_path(cfg), 'entries': list(rows)}


# ---------------------------------------------------------------- values
def _steps(value, setting):
    """How many steps above the lowest value: an integer when the value sits on the grid."""
    steps = (value - setting.low) / setting.step
    return round(steps) if abs(steps - round(steps)) < 1e-6 else None


def current(setting, live):
    """The value the device reports for a setting, or None when it reports none that fits the table."""
    raw = live.get('get' + setting.code)
    value = _number(raw)
    if value == 0 and setting.code[:2] in ('BD', 'BM', 'KD', 'KM'):
        return 0                                    # a block period that was never set has day and month 0
    if value is None or not setting.low - 1e-9 <= value <= setting.high + 1e-9 or _steps(value, setting) is None:
        return None
    return int(round(value)) if float(setting.step).is_integer() else round(value, 2)


def shown(setting, value):
    if value is None:
        return None
    if setting.kind in ('switch', 'choice'):
        return setting.choices[int(value)]
    if setting.kind == 'weekdays':
        return [day for bit, day in enumerate(WEEKDAYS) if int(value) >> bit & 1]
    return value


def _parse(setting, value):
    """What the caller gave, as the number the table speaks of."""
    if setting.kind in ('switch', 'choice'):
        if isinstance(value, bool) and setting.kind == 'switch':
            return int(value)
        if isinstance(value, str) and fold(value).strip() in [fold(c) for c in setting.choices]:
            return [fold(c) for c in setting.choices].index(fold(value).strip())
        raise SpirotechError(f'{setting.key} is one of: {", ".join(setting.choices)}'
                             + (' (or true / false)' if setting.kind == 'switch' else ''))
    if setting.kind == 'weekdays':
        if isinstance(value, str):
            names = [fold(part).strip() for part in value.replace(';', ',').split(',') if part.strip()]
            known = [fold(day) for day in WEEKDAYS]
            if names == ['none']:
                return 0
            if names and all(name in known for name in names):
                return sum(1 << known.index(name) for name in set(names))
        raise SpirotechError(f'{setting.key} is a list of weekdays ("Saturday, Sunday") or "none"')
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise SpirotechError(f'{setting.key} is a number')
    if value != value or abs(value) == float('inf'):
        raise SpirotechError(f'{setting.key} is a number')
    if not setting.low - 1e-9 <= value <= setting.high + 1e-9:
        raise SpirotechError(f'{setting.key} goes from {setting.low:g} to {setting.high:g}{" " + setting.unit if setting.unit else ""}')
    if _steps(value, setting) is None:
        raise SpirotechError(f'{setting.key} goes in steps of {setting.step:g}')
    return int(round(value)) if float(setting.step).is_integer() else round(float(value), 2)


def wire(setting, value):
    """The value as the portal's page sends it: whole numbers as digits, scaled where the page scales."""
    scaled = value * setting.scale
    if abs(scaled - round(scaled)) < 1e-6:
        return str(int(round(scaled)))
    return f'{scaled:.2f}'.rstrip('0').rstrip('.')


def _pressure_notes(setting, value, live):
    """The pressures have an order: refill below desired below max, all above the minimum the device states."""
    if setting.code not in ('MSP', 'DSP', 'REP'):
        return
    now = {code: _number(live.get('get' + code)) for code in ('REP', 'DSP', 'MSP', 'MOP', 'MMP')}
    now[setting.code] = value
    if now['MMP'] is not None and value > now['MMP'] + 1e-9:
        raise SpirotechError(f'{setting.key} cannot be above the maximum the device states ({now["MMP"]:g} bar)')
    if now['MOP'] is not None and value < now['MOP'] - 1e-9:
        raise SpirotechError(f'{setting.key} cannot be below the minimum the device states ({now["MOP"]:g} bar)')
    order = [(code, now[code]) for code in ('REP', 'DSP', 'MSP') if now[code] is not None]
    for (low_code, low), (high_code, high) in zip(order, order[1:]):
        if not low < high:
            raise SpirotechError('the pressures must stay in order: refill below desired below max '
                                 f'(this would give {low_code} {low:g}, {high_code} {high:g} bar)')


def list_settings(dev, live):
    rows = []
    for s in SETTINGS:
        value = current(s, live)
        row = {'setting': s.key, 'label': s.label, 'group': s.group, 'value': shown(s, value)}
        if s.kind == 'number':
            row.update(unit=s.unit, min=s.low, max=s.high, step=s.step)
        elif s.kind == 'weekdays':
            row['choices'] = list(WEEKDAYS)
        else:
            row['choices'] = list(s.choices)
        if value is None:
            row['settable'] = False
            row['reason'] = f'the device reports no value that fits ({live.get("get" + s.code)!r})'
        rows.append(row)
    return {'device': dev.get('name'), 'serial': dev['serial'], 'settings': rows,
            'note': 'Groups are the menus of the device: user settings and installer settings. Factory settings, unit and '
                    'sensor type, error detection, the warning and error timers, language and the clock are not offered.'}


# ---------------------------------------------------------------- plans
def plan_setting(dev, live, key, value):
    setting = SETTING_MAP.get(str(key or '').strip().lower()) or next(
        (s for s in SETTINGS if s.code == str(key or '').strip().upper().replace('SET', '', 1)), None)
    if setting is None:
        raise SpirotechError(f'no setting "{key}". spirotech_settings lists them.')
    now = current(setting, live)
    if now is None:
        raise SpirotechError(f'{setting.key} cannot be set on this device: it reports no value that fits what is known '
                             f'of the setting ({live.get("get" + setting.code)!r})')
    new = _parse(setting, value)
    _pressure_notes(setting, new, live)
    plan = {'kind': 'setting', 'serial': dev['serial'], 'device': dev.get('name'), 'setting': setting.key,
            'label': setting.label, 'group': setting.group, 'unit': setting.unit, 'from': shown(setting, now),
            'to': shown(setting, new), 'command': 'set' + setting.code, 'value': wire(setting, new), 'notes': []}
    if new == now:
        plan['notes'].append('The device already reports this value.')
    if setting.group == 'installer':
        plan['notes'].append('An installer setting: it changes how the machine runs its cycle.')
    return plan


def plan_command(dev, live, name):
    key = str(name or '').strip().lower()
    if key not in COMMANDS:
        raise SpirotechError(f'no command "{name}". There is: {", ".join(COMMANDS)}')
    code, about = COMMANDS[key]
    return {'kind': 'command', 'serial': dev['serial'], 'device': dev.get('name'), 'action': key, 'does': about,
            'state_now': live.get('getWST'), 'command': 'set' + code, 'value': '1', 'notes': []}


# ---------------------------------------------------------------- sending
def _post(s, serial, command, value):
    """One POST of one command. Returns the portal's answer; raises Unconfirmed when none came."""
    path = f'/api/devices/{serial}/set'
    try:
        status, kind, raw = s._http('POST', path, {'deviceid': serial, 'command': command, 'value': value})
    except SpirotechError as e:
        raise Unconfirmed(f'{e}. The command may or may not have reached the portal: do not send it again, read the '
                          'device in a while.') from None
    try:
        answer = json.loads(raw) if 'json' in kind else None
    except ValueError:
        answer = None
    return status == 200 and isinstance(answer, dict) and answer.get('info') == 'Command set', status, answer


def _fresh_session(s):
    """A session the portal still knows, proven by a read, so that the send itself needs no retry."""
    s.get('/api/users/priviliges')


def hold(s, serial, done, wait, sleep=time.sleep):
    """Keep the remote control flag up, as the portal's page does while it is open, and read the
    device until done(live) or the wait is over. The flag is taken down again at the end."""
    deadline = time.monotonic() + wait
    flagged, live, seen = None, None, False
    try:
        while True:
            now = time.monotonic()
            if flagged is None or now - flagged >= RCE_EVERY:
                _post(s, serial, 'setRCE', str(s.me.get('id')))
                flagged = now
            live = s.live(serial)
            if done(live):
                seen = True
                break
            if time.monotonic() + POLL_EVERY > deadline:
                break
            sleep(POLL_EVERY)
    finally:
        try:
            _post(s, serial, 'setRCE', '0')
        except SpirotechError:
            pass
    return seen, live


def _wait(value):
    wait = DEFAULT_VERIFY if value is None else _number(value)
    if wait is None or not 0 <= wait <= MAX_VERIFY:
        raise SpirotechError(f'verify_wait is a number of seconds from 0 to {MAX_VERIFY:g}')
    return wait


def send(s, plan, verify_wait=None, sleep=time.sleep):
    """Send what a plan describes, once, and watch for the device to show it."""
    if not writes_enabled(s.cfg):
        raise SpirotechError('changing a device is switched off. SPIROTECH_WRITES=1 in the settings file switches it on.')
    wait = _wait(verify_wait)
    _fresh_session(s)
    who = s.me.get('email')
    base = {'who': who, 'serial': plan['serial'], 'command': plan['command'], 'value': plan['value'],
            'what': plan.get('setting') or plan.get('action'), 'from': plan.get('from'), 'to': plan.get('to')}
    log(s.cfg, state='sending', **base)
    try:
        accepted, status, answer = _post(s, plan['serial'], plan['command'], plan['value'])
    except Unconfirmed:
        _log_quietly(s.cfg, state='unknown', **base)
        raise
    if not accepted:
        _log_quietly(s.cfg, state='refused', http=status, **base)
        raise SpirotechError(f'the portal did not take the command (HTTP {status}: {str(answer)[:120]}); nothing was changed')
    _log_quietly(s.cfg, state='accepted', **base)
    out = {'sent': {k: plan[k] for k in ('serial', 'device', 'setting', 'action', 'from', 'to') if k in plan},
           'portal': 'queued for the device'}
    if wait == 0:
        out['note'] = 'Not watched. The device fetches a command when it next reports, which can take minutes.'
        return out
    try:
        if plan['kind'] == 'setting':
            setting = SETTING_MAP[plan['setting']]
            seen, live = hold(s, plan['serial'], lambda l: shown(setting, current(setting, l)) == plan['to'], wait, sleep)
            out['verified'] = seen
            out['device_reports'] = shown(setting, current(setting, live)) if live else None
            if not seen:
                out['note'] = (f'Not seen within {wait:g} s. That means "not yet", not "failed": do not send it again, '
                               'read the setting later.')
        else:
            before = plan.get('state_now')
            seen, live = hold(s, plan['serial'], lambda l: l.get('getWST') != before, wait, sleep)
            out['state_before'], out['state_after'] = s.text(before), s.text(live.get('getWST')) if live else None
            if not seen:
                out['note'] = f'The state did not change within {wait:g} s. Do not send it again; read the status later.'
    except SpirotechError as e:
        out['note'] = f'The command was queued, but watching for it failed: {e}. Do not send it again.'
        return out
    _log_quietly(s.cfg, state='seen' if seen else 'not_seen', **base)
    return out


def _log_quietly(cfg, **entry):
    try:
        log(cfg, **entry)
    except SpirotechError:
        pass


def turn_page(s, dev, kind, page, wait=None, sleep=time.sleep):
    """The live reading with a history turned to another page. Sends the page command and holds
    the remote control flag meanwhile; afterwards the history is turned back to page 1."""
    code = PAGERS[kind]
    wait = _wait(wait)
    live = s.live(dev['serial'])
    pages = _int(live.get(f'get{code}_total_pages'), 1)
    if type(page) is not int or not 1 <= page <= max(pages, 1):
        raise SpirotechError(f'page goes from 1 to {pages}')
    if _int(live.get(f'get{code}_page')) == page:
        return live
    if not writes_enabled(s.cfg):
        raise SpirotechError('another page than the one the device reports needs a command to the device, and those are '
                             'switched off. SPIROTECH_WRITES=1 in the settings file switches them on.')
    _fresh_session(s)
    base = {'who': s.me.get('email'), 'serial': dev['serial'], 'command': 'set' + code, 'value': str(page), 'what': f'{kind} page'}
    log(s.cfg, state='sending', **base)
    accepted, status, answer = _post(s, dev['serial'], 'set' + code, str(page))
    if not accepted:
        raise SpirotechError(f'the portal did not take the page command (HTTP {status})')
    try:
        seen, live = hold(s, dev['serial'], lambda l: _int(l.get(f'get{code}_page')) == page, wait, sleep)
    finally:
        if page != 1:
            try:
                _post(s, dev['serial'], 'set' + code, '1')
            except SpirotechError:
                pass
    if not seen:
        raise SpirotechError(f'the device did not turn to page {page} within {wait:g} s. It fetches a command when it '
                             'next reports; ask again with a longer wait.')
    return live


def mark_alerts_seen(s):
    if not writes_enabled(s.cfg):
        raise SpirotechError('changes are switched off. SPIROTECH_WRITES=1 in the settings file switches them on.')
    _fresh_session(s)
    log(s.cfg, state='sending', who=s.me.get('email'), what='alerts seen')
    try:
        status, _, _ = s._http('POST', '/api/alerts?action_type=seen', {})
    except SpirotechError as e:
        raise Unconfirmed(f'{e}. The alerts may or may not have been marked.') from None
    if status != 200:
        raise SpirotechError(f'the portal did not mark the alerts (HTTP {status})')
    return {'marked_seen': True, 'counts': s.get('/api/alerts/count')}
