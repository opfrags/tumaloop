# Copyright (c) 2026 the Tumaloop authors. Licensed under the Business Source License 1.1: see LICENSE.
"""Private localhost controls for the PC voice bridge; reached over SSH only."""

import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import threading
import time
import uuid

HERE = Path(__file__).resolve().parent
TOKEN = (HERE / 'voice_control_token.txt').read_text().strip()
LOCK = threading.Lock()
PROCESS = None
STARTED = None
MONITOR = None
LAST_STOP_REASON = None
LOG_OFFSET = 0
LOG = HERE / 'logs' / 'voice-bridge.log'


def read_json(name):
    try:
        return json.loads((HERE / name).read_text(encoding='utf-8-sig'))
    except (OSError, ValueError):
        return {}


def write_json(name, value):
    path = HERE / name
    temporary = path.with_suffix(path.suffix + '.writing')
    temporary.write_text(json.dumps(value), encoding='utf-8')
    os.replace(temporary, path)


def call_status():
    state = read_json('call-state.json')
    monitor_alive = MONITOR is not None and MONITOR.poll() is None
    fresh = time.time() - state.get('updated_at', 0) < 15
    return {**state, 'ready': bool(state.get('ready') and fresh and monitor_alive),
            'monitor_running': monitor_alive, 'settings': read_json('call-settings.json')}


def configure_calls(body):
    enabled = body.get('enabled')
    if type(enabled) is not bool:
        raise ValueError('enabled must be a boolean')
    settings = read_json('call-settings.json')
    settings.update({'enabled': enabled, 'phone': body.get('phone', settings.get('phone', True)),
                     'whatsapp': body.get('whatsapp', settings.get('whatsapp', True)),
                     'answer_delay_seconds': body.get('answer_delay_seconds', settings.get('answer_delay_seconds', 5)),
                     'max_call_seconds': body.get('max_call_seconds', settings.get('max_call_seconds', 600))})
    if any(type(settings[key]) is not bool for key in ('phone', 'whatsapp')):
        raise ValueError('Invalid calling providers')
    if type(settings['answer_delay_seconds']) is not int or not 3 <= settings['answer_delay_seconds'] <= 30:
        raise ValueError('Invalid answer delay')
    if type(settings['max_call_seconds']) is not int or not 30 <= settings['max_call_seconds'] <= 600:
        raise ValueError('Invalid maximum call duration')
    current = call_status()
    if enabled and (not current['ready'] or
                    any(settings[key] and key not in current.get('providers', []) for key in ('phone', 'whatsapp'))):
        raise ValueError('Requested call providers are not ready')
    write_json('call-settings.json', settings)
    return call_status()


DIAL_LIMITS = ((600, 6), (86400, 30))  # (window seconds, max dials): caps abuse if the MCP link or the agent is misused


def check_dial_rate():
    now = time.time()
    log = [t for t in read_json('dial-log.json').get('dials', []) if isinstance(t, (int, float)) and now - t < 86400]
    for window, limit in DIAL_LIMITS:
        if sum(1 for t in log if now - t < window) >= limit:
            raise ValueError(f'Dial limit reached: at most {limit} calls per {window // 60} minutes')
    write_json('dial-log.json', {'dials': log + [now]})


def call_command(body, action):
    current = call_status()
    if not current['ready']:
        raise ValueError('Native call monitor is not ready')
    old_command = read_json('call-command.json')
    if old_command.get('id') and old_command['id'] != current.get('last_command_id'):
        raise ValueError('A call command is pending')
    command = {'action': action, 'id': str(uuid.uuid4())}
    if action == 'dial':
        number, provider, goal = body.get('number'), body.get('provider', 'phone'), body.get('goal')
        person = body.get('other_person', 'Call recipient')
        if not isinstance(number, str) or not re.fullmatch(r'\+[1-9][0-9]{6,14}', number):
            raise ValueError('An international phone number is required')
        if provider not in ('phone', 'whatsapp') or provider not in current.get('providers', []):
            raise ValueError('Calling provider is unavailable')
        if not isinstance(goal, str) or not goal.strip() or len(goal) > 2000:
            raise ValueError('A call purpose is required')
        if not isinstance(person, str) or len(person) > 200:
            raise ValueError('Invalid recipient name')
        check_dial_rate()
        command.update({'number': number, 'provider': provider, 'goal': goal, 'other_person': person})
    write_json('call-command.json', command)
    return {'queued': True, 'command_id': command['id'], 'action': action}


def status():
    running = PROCESS is not None and PROCESS.poll() is None
    connection_log = ''
    if running and LOG.exists():
        with LOG.open(errors='replace') as log:
            log.seek(LOG_OFFSET)
            connection_log = log.read()[-4096:]
    connected = running and 'Voice connection started.' in connection_log
    calls = call_status()
    return {'state': 'connected' if connected else 'starting' if running else 'idle',
            'running': running, 'started_at': STARTED,
            'last_exit_code': PROCESS.returncode if PROCESS is not None else None,
            'last_stop_reason': LAST_STOP_REASON,
            'voice_metrics': read_json('voice-metrics.json') if STARTED is not None else {},
            'automatic_handoff': bool(calls['ready'] and calls['settings'].get('enabled')),
            'cellular_call_control': calls['ready'] and 'phone' in calls.get('providers', []),
            'calls': calls}


def start(body):
    global PROCESS, STARTED, LAST_STOP_REASON, LOG_OFFSET
    if PROCESS is not None and PROCESS.poll() is None:
        return status()
    if body.get('call_connected') is not True:
        raise ValueError('Confirm that the cellular call is connected before starting voice.')
    direction = body.get('direction', 'incoming')
    if direction not in ('incoming', 'outgoing'):
        raise ValueError('Invalid direction')
    recipient = body.get('other_person', 'Not yet known')
    goal = body.get('goal', 'Take a message for the phone owner and confirm the callback details.')
    seconds = body.get('max_seconds', 120)
    if not isinstance(recipient, str) or len(recipient) > 200:
        raise ValueError('Invalid recipient')
    if not isinstance(goal, str) or not goal.strip() or len(goal) > 2000:
        raise ValueError('Invalid call goal')
    if type(seconds) is not int or not 1 <= seconds <= 600:
        raise ValueError('Invalid duration')
    LOG.parent.mkdir(exist_ok=True)
    LOG_OFFSET = LOG.stat().st_size if LOG.exists() else 0
    with LOG.open('a', encoding='utf-8') as log:
        PROCESS = subprocess.Popen(
            [sys.executable, '-u', str(HERE / 'voice_bridge.py'), '--direction', direction,
             '--other-person', recipient, '--goal', goal, '--max-seconds', str(seconds)],
            cwd=HERE, stdin=subprocess.DEVNULL, stdout=log, stderr=log,
            creationflags=subprocess.CREATE_NO_WINDOW)
    STARTED = time.time()
    LAST_STOP_REASON = None
    return status()


def stop(reason='manual'):
    global LAST_STOP_REASON
    LAST_STOP_REASON = reason
    if PROCESS is not None and PROCESS.poll() is None:
        # Only the exact child this service created is terminated.
        PROCESS.terminate()
        try:
            PROCESS.wait(timeout=5)
        except subprocess.TimeoutExpired:
            PROCESS.kill()
            PROCESS.wait(timeout=3)
    return status()


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def respond(self, code, data):
        raw = json.dumps(data).encode()
        self.send_response(code)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Cache-Control', 'no-store')
        self.send_header('Content-Length', str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def allowed(self):
        if hmac.compare_digest(self.headers.get('Authorization', ''), 'Bearer ' + TOKEN):
            return True
        self.respond(401, {'error': 'Authentication required'})
        return False

    def do_GET(self):
        if not self.allowed():
            return
        if self.path not in ('/status', '/calls/status'):
            self.respond(404, {'error': 'Unknown route'})
            return
        with LOCK:
            self.respond(200, status())

    def do_POST(self):
        if not self.allowed():
            return
        try:
            size = int(self.headers.get('Content-Length', '0'))
            if not 0 <= size <= 8192:
                raise ValueError('Invalid request size')
            body = json.loads(self.rfile.read(size) or b'{}')
            if not isinstance(body, dict):
                raise ValueError('Expected an object')
            with LOCK:
                if self.path == '/start':
                    result = start(body)
                elif self.path == '/stop':
                    reason = body.get('reason', 'manual')
                    if reason not in ('manual', 'call_ended', 'monitor_stopped'):
                        raise ValueError('Invalid stop reason')
                    result = stop(reason)
                elif self.path == '/calls/auto':
                    result = configure_calls(body)
                elif self.path == '/calls/dial':
                    result = call_command(body, 'dial')
                elif self.path == '/calls/end':
                    result = call_command(body, 'end')
                elif self.path == '/shutdown':
                    stop()
                    (HERE / 'call-monitor.stop').touch()
                    result = {'stopping': True}
                    threading.Thread(target=self.server.shutdown, daemon=True).start()
                else:
                    self.respond(404, {'error': 'Unknown route'})
                    return
            self.respond(200, result)
        except json.JSONDecodeError:
            self.respond(400, {'error': 'Invalid JSON request.'})
        except ValueError as error:
            self.respond(400, {'error': str(error)[:200]})
        except Exception:
            self.respond(500, {'error': 'Voice control failed; sensitive details omitted.'})


if __name__ == '__main__':
    server = ThreadingHTTPServer(('127.0.0.1', 8767), Handler)
    if not (HERE / 'call-settings.json').exists():
        write_json('call-settings.json', {'enabled': False, 'phone': True, 'whatsapp': True,
                   'answer_delay_seconds': 5, 'max_call_seconds': 600})
    write_json('call-state.json', {'ready': False, 'updated_at': time.time()})
    (HERE / 'call-monitor.stop').unlink(missing_ok=True)
    generation = str(uuid.uuid4())
    (HERE / 'call-monitor-generation.txt').write_text(generation, encoding='ascii')
    with (HERE / 'logs' / 'call-monitor.log').open('a', encoding='utf-8') as log:
        MONITOR = subprocess.Popen([str(HERE / 'NativeCalls.exe'), generation], cwd=HERE,
            stdin=subprocess.DEVNULL, stdout=log, stderr=log,
            creationflags=subprocess.CREATE_NO_WINDOW)
    try:
        server.serve_forever()
    finally:
        stop()
        (HERE / 'call-monitor.stop').touch()
        try:
            MONITOR.wait(timeout=8)
        except subprocess.TimeoutExpired:
            MONITOR.terminate()
        server.server_close()
