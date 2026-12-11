"""MCP server (stdio, JSON-RPC, stdlib only) for the Spirotech i-connect portal: the vacuum
degassers of a heating or cooling system, their state, pressure, history and alerts. Read only.

Why it exists: the portal's certificate has been broken since April 2024 and no one seems to be
planning to fix it, so a browser only gets in past a warning page. Here the one certificate that
was checked is accepted by its fingerprint (see client.py), which is the better way in.

Run:  spirotech-mcp      (or python3 -m spirotech.server)
Config: see client.py and settings.env.example.

The login is kept between tool calls. A reading of a device is reused for SPIROTECH_CACHE
seconds (30), so several questions about the same device ask the portal once.
"""
import json
import math
import sys
import time
import traceback

from . import __version__
from .client import Spirotech, SpirotechError, load_config, scrub

SERVER_INFO = {'name': 'spirotech', 'version': __version__}
INSTRUCTIONS = (
    'Spirotech i-connect: the vacuum degassers (SpiroVent Superior) of a heating or cooling system, as the '
    "manufacturer's portal shows them. Everything here reads; nothing changes a device or the portal. "
    'spirotech_status answers "how is the degasser": state, error or warning, system pressure, totals, the latest '
    'events. spirotech_events and spirotech_faults give the history page the device reports, spirotech_values every '
    'value of a reading. A device is named by its serial number or a part of its name; with one device it may be '
    'left out. Times are the clock of the device. A reading is reused for half a minute, pass refresh=true for a new '
    "one. Names, addresses and e-mail addresses are the account's own: keep them as they are.")
DEFAULT_CACHE = 30.0

_client = None
_cache = {}                    # serial -> (monotonic time of the reading, reading)


def client():
    global _client
    if _client is None:
        _client = Spirotech(load_config())
    return _client


def reset():
    global _client
    _client = None
    _cache.clear()


def _cache_seconds(s):
    try:
        seconds = float(s.cfg.get('SPIROTECH_CACHE', DEFAULT_CACHE))
    except ValueError:
        return DEFAULT_CACHE
    return seconds if math.isfinite(seconds) and seconds >= 0 else DEFAULT_CACHE


def reading(a):
    """The device the arguments name and its live reading, from the cache when fresh."""
    s = client()
    dev = s.resolve(a.get('device'))
    kept = _cache.get(dev['serial'])
    if kept and not a.get('refresh') and time.monotonic() - kept[0] < _cache_seconds(s):
        return s, dev, kept[1]
    live = s.live(dev['serial'])
    _cache[dev['serial']] = (time.monotonic(), live)
    return s, dev, live


def t_whoami(a):
    return client().whoami()


def t_devices(a):
    return client().devices(refresh=bool(a.get('refresh')))


def t_status(a):
    s, dev, live = reading(a)
    return s.status(dev['serial'], live)


def t_events(a):
    s, dev, live = reading(a)
    return s.events(dev['serial'], live)


def t_faults(a):
    s, dev, live = reading(a)
    return s.faults(dev['serial'], live)


def t_values(a):
    s, dev, live = reading(a)
    return s.values(dev['serial'], a.get('match'), live)


def t_statistics(a):
    s, dev, live = reading(a)
    return s.statistics(dev['serial'], live)


def t_alerts(a):
    return client().alerts(a.get('limit') or 25)


DEVICE = {'type': 'string', 'description': 'Serial number as spirotech_devices lists it, or a part of the name or address of '
                                           'the device (case and accents do not matter). May be left out when the login has one device.'}
REFRESH = {'type': 'boolean', 'description': 'Ask the portal again even if a reading from the last half minute is at hand.'}
READ = {'device': DEVICE, 'refresh': REFRESH}

TOOLS = [
    ('spirotech_whoami', 'Who the server is logged in as: user, role, company, number of devices, and whether the '
     "portal's certificate verified normally or was accepted by its pinned fingerprint.", {}, [], t_whoami),
    ('spirotech_devices', 'The devices of the login: serial number, name, type, address, firmware, whether each is online and '
     'whether alarm mails are switched on, plus the count online and offline.', {'refresh': REFRESH}, [], t_devices),
    ('spirotech_status', 'How one degasser is doing now: connection, state (standby, degassing, refill, error...), operating '
     'mode, the current error and warning if any, system pressure with the pressure settings, total degass and refill time and '
     'refill volume, the daily degassing times, the clock of the device (device_clock, which can be off) beside the time the portal answered (read_at_utc), its three latest work events and its latest fault.',
     READ, [], t_status),
    ('spirotech_events', 'Work history of a device, newest first: degassing start and stop, refill, system fill, pump test, '
     'each with its time. One page, the one the device reports (seven rows); pages says how many there are.', READ, [], t_events),
    ('spirotech_faults', 'Fault history of a device, newest first: time, error or warning, the code as the portal prints it '
     '(E19, W33) and its text. One page, the one the device reports.', READ, [], t_faults),
    ('spirotech_values', 'Every value of a live reading by its code (getSPR, getMSP...), with a label for the codes whose '
     'meaning is known: settings, counters, timers. match narrows it to codes or labels holding a text.',
     {'device': DEVICE, 'match': {'type': 'string', 'description': 'Only codes or labels holding this text, e.g. pressure or refill.'},
      'refresh': REFRESH}, [], t_values),
    ('spirotech_statistics', 'Degassing statistics as the device reports them: per weekday of one week, per day of one month, '
     'per month of one year. The period is the one the device was last turned to, and the unit is not documented.',
     READ, [], t_statistics),
    ('spirotech_alerts', "The portal's own alerts for the login (what it would mail) with the unread and unseen counters.",
     {'limit': {'type': 'integer', 'description': 'Rows at most, default 25, never more than 200.'}}, [], t_alerts),
]
TOOL_MAP = {t[0]: t for t in TOOLS}


# ---------------------------------------------------------------- JSON-RPC over stdio
def send(msg):
    sys.stdout.write(json.dumps(msg, ensure_ascii=False) + '\n')
    sys.stdout.flush()


def _scrub(text):
    return scrub(text, _client.cfg if _client is not None else load_config())


def handle(req):
    method, rid = req.get('method'), req.get('id')
    if method == 'initialize':
        ver = (req.get('params') or {}).get('protocolVersion') or '2025-06-18'
        return {'protocolVersion': ver, 'capabilities': {'tools': {}}, 'instructions': INSTRUCTIONS, 'serverInfo': SERVER_INFO}
    if method == 'ping':
        return {}
    if method == 'tools/list':
        return {'tools': [{'name': n, 'description': d,
                           'inputSchema': {'type': 'object', 'properties': p, 'required': r, 'additionalProperties': False},
                           'annotations': {'readOnlyHint': True, 'destructiveHint': False, 'idempotentHint': True,
                                           'openWorldHint': True}}
                          for n, d, p, r, _ in TOOLS]}
    if method == 'tools/call':
        if rid is None:
            return None
        p = req.get('params')
        p = p if isinstance(p, dict) else {}
        name, args = p.get('name'), p.get('arguments')
        if not isinstance(name, str) or name not in TOOL_MAP:
            return _error(f'unknown tool {name}' if isinstance(name, str) or name is None else 'the tool name must be a text')
        if args is None:
            args = {}
        if not isinstance(args, dict):
            return _error(f'the arguments of {name} must be an object')
        try:
            _check_arguments(name, args)
            out = TOOL_MAP[name][4](args)
            return {'content': [{'type': 'text', 'text': _scrub(json.dumps(out, ensure_ascii=False, indent=1))}]}
        except SpirotechError as e:
            return _error(f'Spirotech: {e}')
        except Exception as e:  # noqa: BLE001
            print(_scrub(traceback.format_exc()), file=sys.stderr)
            return _error(f'{type(e).__name__}: {e}')
    if rid is not None:
        raise LookupError(method)
    return None


def _error(text):
    return {'content': [{'type': 'text', 'text': _scrub(text)}], 'isError': True}


JSON_TYPES = {'string': lambda v: isinstance(v, str), 'boolean': lambda v: isinstance(v, bool),
              'integer': lambda v: type(v) is int}


def _check_arguments(name, args):
    """The arguments a tool was called with, against its schema: no names it does not take, and
    each value of the kind it says. null counts as left out."""
    props = TOOL_MAP[name][2]
    unknown = sorted(set(args) - set(props))
    if unknown:
        raise SpirotechError(f'{name} has no argument {", ".join(unknown)} (it takes: {", ".join(props) or "none"})')
    for key, value in list(args.items()):
        kind = props[key]['type']
        if value is None:
            del args[key]
        elif not JSON_TYPES[kind](value):
            raise SpirotechError(f'{key} must be {"an" if kind[0] in "aeiou" else "a"} {kind}, not {json.dumps(value)[:40]}')


def main():
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except (ValueError, RecursionError):
            continue
        if not isinstance(req, dict):
            continue
        rid = req.get('id')
        try:
            res = handle(req)
            if rid is not None:
                send({'jsonrpc': '2.0', 'id': rid, 'result': res})
        except LookupError as e:
            send({'jsonrpc': '2.0', 'id': rid, 'error': {'code': -32601, 'message': f'method not found: {e}'}})
        except Exception as e:  # noqa: BLE001
            if rid is not None:
                send({'jsonrpc': '2.0', 'id': rid, 'error': {'code': -32603, 'message': _scrub(str(e))}})


if __name__ == '__main__':
    main()
