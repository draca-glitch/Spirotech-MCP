"""An in-process imitation of the i-connect portal, as far as the client reads it: the JSON login
with its session cookie, the device list in pages, a device by serial, live readings, alerts, and
the page that carries the texts. It also answers wrongly on request, the way the real one can."""
import http.server
import json
import ssl
import threading
import urllib.parse

from . import site_data


class Portal:
    def __init__(self, tls=None):
        self.requests = []             # (method, path) of everything that arrived
        self.logins = 0
        self.sessions = set()
        self.page_limit = None         # rows a page of the device list holds at most
        self.alerts = []
        self.commands = []             # (serial, command, value) as they arrived
        self.shown = {}                # serial -> the values a device shows instead of the ones of site_data
        self.lag = 0                   # readings a device needs before it shows a command
        self.waiting = []              # [readings left, serial, command, value]
        self.spoil = None              # 'refuse': answer a command with an error; 'drop': hang up without an answer
        self.seen_marked = 0
        portal = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _send(self, status, body, kind='application/json; charset=utf-8', cookie=None):
                raw = body.encode() if isinstance(body, str) else json.dumps(body).encode()
                self.send_response(status)
                self.send_header('Content-Type', kind)
                self.send_header('Content-Length', str(len(raw)))
                if cookie:
                    self.send_header('Set-Cookie', f'JSESSION={cookie}; Path=/; HttpOnly')
                    self.send_header('Set-Cookie', 'lang=en_GB; Path=/')
                self.end_headers()
                self.wfile.write(raw)

            def _page(self, status=200):
                app = {'state': {'intl': {'locale': 'en-GB', 'messages': {'en-GB': site_data.MESSAGES}}}}
                self._send(status, f'<!doctype html><script>window.App={json.dumps(app)};</script>', 'text/html; charset=utf-8')

            def do_POST(self):
                body = self.rfile.read(int(self.headers.get('Content-Length') or 0))
                portal.requests.append(('POST', self.path))
                parts = self.path.split('?')[0].split('/')
                cookies = dict(c.strip().split('=', 1) for c in (self.headers.get('Cookie') or '').split(';') if '=' in c)
                if self.path != '/login' and cookies.get('JSESSION') not in portal.sessions:
                    return self._page()
                if parts[1:3] == ['api', 'devices'] and parts[4:] == ['set']:
                    sent = json.loads(body)
                    if portal.spoil == 'drop':
                        self.connection.close()
                        return None
                    if portal.spoil == 'refuse' and sent['command'] != 'setRCE':
                        return self._send(500, {'error': 'no'})
                    portal.commands.append((parts[3], sent['command'], sent['value']))
                    portal.waiting.append([portal.lag, parts[3], sent['command'], str(sent['value'])])
                    return self._send(200, {'info': 'Command set'})
                if parts[1:] == ['api', 'alerts']:
                    portal.seen_marked += 1
                    return self._send(200, {'info': 'ok'})
                if self.path != '/login':
                    return self._page(404)
                sent = json.loads(body)
                portal.logins += 1
                if sent != {'username': site_data.USER, 'password': site_data.PASSWORD}:
                    return self._send(401, {'error': 'wrong'})
                session = f's{portal.logins}'
                portal.sessions.add(session)
                self._send(200, {'redirect': '/'}, cookie=session)

            def do_GET(self):
                portal.requests.append(('GET', self.path))
                url = urllib.parse.urlsplit(self.path)
                query = dict(urllib.parse.parse_qsl(url.query))
                if url.path == '/login':
                    return self._page()
                cookies = dict(c.strip().split('=', 1) for c in (self.headers.get('Cookie') or '').split(';') if '=' in c)
                if not url.path.startswith('/api/') or cookies.get('JSESSION') not in portal.sessions:
                    return self._page(200 if cookies.get('JSESSION') not in portal.sessions else 404)
                parts = url.path.split('/')[2:]
                serials = {d['serial']: d for d in site_data.DEVICES}
                if parts == ['users', 'priviliges']:
                    return self._send(200, {'id': 7, 'roleid_fk': 3, 'email': site_data.USER, 'ownership_count': len(serials)})
                if parts == ['users', 'config']:
                    return self._send(200, {'old_contact_data': {'company': 'Brf Exempel'}})
                if parts == ['devices']:
                    size = min(int(query.get('page_size', 10)), portal.page_limit or 10 ** 6)
                    start = (int(query.get('page', 1)) - 1) * size
                    rows = site_data.DEVICES[start:start + size]
                    return self._send(200, {'results': rows, 'count': len(serials), 'online': 1, 'offline': 1})
                if parts[0] == 'devices' and len(parts) == 2:
                    return self._send(200, serials[parts[1]]) if parts[1] in serials else self._send(500, '"Corrupted database"')
                if parts[0] == 'devices' and parts[2:] == ['live']:
                    return self._send(200, portal.live(parts[1]) if parts[1] in serials else {})
                if parts == ['alerts']:
                    return self._send(200, {'results': portal.alerts, 'count': len(portal.alerts)})
                if parts == ['alerts', 'count']:
                    return self._send(200, {'unread-alert-count': len(portal.alerts), 'unseen-alert-count': 0})
                self._page(404)

        self.httpd = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self.httpd.handle_error = lambda *a: None      # a client that hangs up after seeing the certificate
        if tls:
            context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            context.load_cert_chain(*tls)
            self.httpd.socket = context.wrap_socket(self.httpd.socket, server_side=True)
        self.url = f'{"https" if tls else "http"}://127.0.0.1:{self.httpd.server_address[1]}'
        threading.Thread(target=self.httpd.serve_forever, args=(0.02,), daemon=True).start()

    def live(self, serial):
        """What the device shows now. A command shows once the device has been read `lag` more times."""
        for item in list(self.waiting):
            if item[1] != serial:
                continue
            if item[0] > 0:
                item[0] -= 1
                continue
            self.waiting.remove(item)
            code, value = item[2][3:], item[3]
            if code in ('WHP', 'EHP'):
                self.shown.setdefault(serial, {})[f'get{code}_page'] = int(value)
            elif code == 'MDE':
                self.shown.setdefault(serial, {})['getWST'] = 'superior_states_dictionary_2_sup'
            elif code != 'RCE':
                scaled = code in ('MSP', 'DSP', 'REP', 'LDP', 'UDP', 'MOP', 'MPD', 'FPS')
                self.shown.setdefault(serial, {})['get' + code] = f'{int(value) / 100:.1f}' if scaled else value
        return {**site_data.live(serial), **self.shown.get(serial, {})}

    def forget_sessions(self):
        self.sessions.clear()

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()
