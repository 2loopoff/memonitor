#!/usr/bin/env python3
"""Loopback-only storage viewer, daily scheduler and bounded refresh worker."""
import datetime as dt
import fcntl
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from storage_app import DATA_DIR, TZ, ensure_runtime

APP = Path(__file__).resolve().parent
PORT = 8767
ORIGIN = f'http://127.0.0.1:{PORT}'
STATE = DATA_DIR / 'service-state.json'

def read_json(path, default=None):
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return default

def stamp():
    return dt.datetime.now(TZ).isoformat(timespec='seconds')

def due(now, latest, state):
    if now.hour * 60 + now.minute < 570:
        return False
    try:
        if dt.datetime.fromisoformat(latest['time']).astimezone(TZ).date() >= now.date():
            return False
    except (KeyError, TypeError, ValueError):
        pass
    try:
        if (now - dt.datetime.fromisoformat(state['attempt'])).total_seconds() < 3600:
            return False
    except (KeyError, TypeError, ValueError):
        pass
    return True

class Controller:
    def __init__(self):
        self.lock = threading.Lock()
        self.state = read_json(STATE, {})
        if self.state.get('running'):
            self.state.update(running=False, error='The previous scan was interrupted. It will be retried automatically.')
        self.process = None
        self.stopping = False
        self.save()

    def save(self):
        temp = STATE.with_suffix('.new')
        temp.write_text(json.dumps(self.state, ensure_ascii=False))
        temp.replace(STATE)

    def status(self):
        with self.lock:
            latest = read_json(DATA_DIR / 'latest.json', {})
            return {**self.state, 'latest': latest.get('time'), 'coverage': latest.get('status'),
                    'warnings': latest.get('warnings', []), 'limitations': latest.get('limitations'),
                    'schedule': 'Daily at 09:30 MSK; missed scans run after wake'}

    def start(self, reason):
        with self.lock:
            if self.state.get('running') or self.stopping:
                return False
            self.state.update(running=True, attempt=stamp(), reason=reason, error=None)
            self.save()
            threading.Thread(target=self.run, daemon=True).start()
            return True

    def run(self):
        error = None
        try:
            with self.lock:
                if self.stopping:
                    raise RuntimeError('stopping')
                self.process = subprocess.Popen([sys.executable, str(APP / 'storage_app.py'), '--refresh'],
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
                process = self.process
            try:
                code = process.wait(timeout=900)
            except subprocess.TimeoutExpired:
                os.killpg(process.pid, signal.SIGTERM)
                process.wait(timeout=10)
                raise RuntimeError('timeout')
            latest = read_json(DATA_DIR / 'latest.json', {})
            if code != 0 or latest.get('time', '') < self.state['attempt']:
                raise RuntimeError('refresh failed')
        except Exception:
            error = 'Scan failed. The last saved snapshot is displayed. Retry automatically or select Scan now.'
        finally:
            with self.lock:
                self.process = None
                self.state.update(running=False, finished=stamp(), error=error)
                if not error:
                    self.state['success'] = stamp()
                self.save()

    def schedule(self):
        while not self.stopping:
            if due(dt.datetime.now(TZ), read_json(DATA_DIR / 'latest.json', {}), self.state):
                self.start('daily')
            time.sleep(30)

class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def reply(self, code, value, mime='application/json; charset=utf-8'):
        body = value if isinstance(value, bytes) else json.dumps(value, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header('Content-Type', mime)
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Content-Security-Policy', "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; frame-ancestors 'none'; base-uri 'none'")
        self.end_headers()
        self.wfile.write(body)

    def allowed(self):
        return self.headers.get('Host') == f'127.0.0.1:{PORT}'

    def do_GET(self):
        if not self.allowed():
            return self.reply(403, {'error': 'Forbidden'})
        if self.path == '/api/status':
            return self.reply(200, self.server.controller.status())
        if self.path in ('/', '/index.html'):
            try:
                return self.reply(200, (DATA_DIR / 'index.html').read_bytes(), 'text/html; charset=utf-8')
            except OSError:
                return self.reply(200, (APP/'template.html').read_text().replace('__STORAGE_DATA__', '{"snapshots":[]}').encode(), 'text/html; charset=utf-8')
        self.reply(404, {'error': 'Not found'})

    def do_POST(self):
        if (not self.allowed() or self.headers.get('Origin') != ORIGIN
                or self.headers.get('X-Storage-Action') != 'refresh'):
            return self.reply(403, {'error': 'Forbidden'})
        if self.path != '/api/refresh':
            return self.reply(404, {'error': 'Not found'})
        started = self.server.controller.start('manual')
        self.reply(202 if started else 409, {'started': started})

def main():
    ensure_runtime()
    lockfile = (DATA_DIR / 'service.lock').open('a')
    fcntl.flock(lockfile, fcntl.LOCK_EX | fcntl.LOCK_NB)
    server = ThreadingHTTPServer(('127.0.0.1', PORT), Handler)
    server.controller = Controller()
    if not (DATA_DIR/'latest.json').exists():server.controller.start('initial')
    def stop(*_):
        c = server.controller
        with c.lock:
            c.stopping = True
            if c.process and c.process.poll() is None:
                os.killpg(c.process.pid, signal.SIGTERM)
        threading.Thread(target=server.shutdown, daemon=True).start()
    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    threading.Thread(target=server.controller.schedule, daemon=True).start()
    server.serve_forever()
    server.server_close()

if __name__ == '__main__':
    main()
