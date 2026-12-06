# Copyright (c) 2026 the Tumaloop authors. Licensed under the Business Source License 1.1: see LICENSE.
"""Explicitly started ElevenLabs audio bridge. No dialing or automatic answering.

Phone Link must use CABLE Output as its microphone and the dedicated caller
speaker endpoint as its output. Only that speaker endpoint is captured. Keep
music, videos and other apps on a different endpoint.
"""

import argparse
import asyncio
import base64
import ctypes as C
from ctypes import wintypes as W
import json
import os
from pathlib import Path
import queue
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid

import numpy as np
import sounddevice as sd
from websockets.asyncio.client import connect
import websockets.exceptions

HERE = Path(__file__).resolve().parent
RATE = 16000
CHUNK = 320


class GUID(C.Structure):
    _fields_ = [('a', W.DWORD), ('b', W.WORD), ('c', W.WORD),
                ('d', C.c_ubyte * 8)]


def guid(value):
    return GUID.from_buffer_copy(uuid.UUID(value).bytes_le)


def com(pointer, index, result, args, *values):
    table = C.cast(pointer, C.POINTER(C.POINTER(C.c_void_p))).contents
    return C.WINFUNCTYPE(result, C.c_void_p, *args)(table[index])(pointer, *values)


def checked(result):
    if result < 0:
        raise RuntimeError(f'Windows audio error 0x{result & 0xffffffff:08x}')


def release(pointer):
    if pointer:
        com(pointer, 2, W.ULONG, [])


class PropertyKey(C.Structure):
    _fields_ = [('fmtid', GUID), ('pid', W.DWORD)]


class PropertyValue(C.Structure):
    _fields_ = [('vt', W.WORD), ('r1', W.WORD), ('r2', W.WORD),
                ('r3', W.WORD), ('data', C.c_ubyte * 16)]


class WaveFormat(C.Structure):
    _pack_ = 1
    _fields_ = [('tag', W.WORD), ('channels', W.WORD), ('rate', W.DWORD),
                ('bytes_per_second', W.DWORD), ('align', W.WORD),
                ('bits', W.WORD), ('extra', W.WORD)]


class Resampler:
    """Retain fractional position across capture packets."""

    def __init__(self, source_rate):
        self.step = source_rate / RATE
        self.samples = np.empty(0, dtype=np.float32)
        self.position = 0.0

    def feed(self, samples):
        self.samples = np.concatenate((self.samples, samples))
        positions = np.arange(self.position, len(self.samples) - 1, self.step)
        if not len(positions):
            return b''
        output = np.interp(positions, np.arange(len(self.samples)), self.samples)
        self.position = float(positions[-1] + self.step)
        consumed = min(int(self.position), len(self.samples) - 1)
        self.samples = self.samples[consumed:]
        self.position -= consumed
        return (np.clip(output, -1, 1) * 32767).astype('<i2').tobytes()


class Loopback:
    """Shared-mode WASAPI capture of an explicitly selected render endpoint."""

    def __init__(self, name):
        self.name = name
        self.ole = C.WinDLL('ole32')
        self.enumerator = C.c_void_p()
        self.device = C.c_void_p()
        self.client = C.c_void_p()
        self.capture = C.c_void_p()
        self.format_pointer = C.c_void_p()
        self.initialized = False
        self.started = False

    def __enter__(self):
        result = self.ole.CoInitializeEx(None, 0)
        # sounddevice may already have initialized the main thread as STA.
        if result != -2147417850:  # RPC_E_CHANGED_MODE
            checked(result)
            self.initialized = True
        try:
            checked(self.ole.CoCreateInstance(
                C.byref(guid('BCDE0395-E52F-467C-8E3D-C4579291692E')),
                None, 23, C.byref(guid('A95664D2-9614-4F35-A746-DE8DB63617E6')),
                C.byref(self.enumerator)))
            self._select_device()
            checked(com(self.device, 3, W.LONG,
                        [C.POINTER(GUID), W.DWORD, C.c_void_p, C.POINTER(C.c_void_p)],
                        C.byref(guid('1CB9AD4C-DBFA-4c32-B178-C2F568A703B2')),
                        23, None, C.byref(self.client)))
            checked(com(self.client, 8, W.LONG, [C.POINTER(C.c_void_p)],
                        C.byref(self.format_pointer)))
            self.format = C.cast(self.format_pointer, C.POINTER(WaveFormat)).contents
            tag = self.format.tag
            if tag == 0xfffe and self.format.extra >= 22:
                tag = W.DWORD.from_address(self.format_pointer.value + 24).value
            if tag == 3 and self.format.bits == 32:
                self.dtype, self.scale = '<f4', 1
            elif tag == 1 and self.format.bits in (16, 32):
                self.dtype = '<i2' if self.format.bits == 16 else '<i4'
                self.scale = 2 ** (self.format.bits - 1)
            else:
                raise RuntimeError('Unsupported Windows speaker audio format')
            checked(com(self.client, 3, W.LONG,
                        [W.INT, W.DWORD, C.c_longlong, C.c_longlong,
                         C.c_void_p, C.c_void_p],
                        0, 0x20000, 10000000, 0, self.format_pointer, None))
            checked(com(self.client, 14, W.LONG,
                        [C.POINTER(GUID), C.POINTER(C.c_void_p)],
                        C.byref(guid('C8ADBD64-E71E-48a0-A4DE-185C395CD317')),
                        C.byref(self.capture)))
            self.resampler = Resampler(self.format.rate)
            checked(com(self.client, 10, W.LONG, []))
            self.started = True
            return self
        except BaseException:
            self.__exit__(None, None, None)
            raise

    def _select_device(self):
        collection = C.c_void_p()
        checked(com(self.enumerator, 3, W.LONG,
                    [W.INT, W.DWORD, C.POINTER(C.c_void_p)],
                    0, 1, C.byref(collection)))
        matches = []
        try:
            count = W.UINT()
            checked(com(collection, 3, W.LONG, [C.POINTER(W.UINT)], C.byref(count)))
            for index in range(count.value):
                device, props = C.c_void_p(), C.c_void_p()
                value = PropertyValue()
                try:
                    checked(com(collection, 4, W.LONG,
                                [W.UINT, C.POINTER(C.c_void_p)], index, C.byref(device)))
                    checked(com(device, 4, W.LONG,
                                [W.DWORD, C.POINTER(C.c_void_p)], 0, C.byref(props)))
                    key = PropertyKey(guid('a45c254e-df1c-4efd-8020-67d146a850e0'), 14)
                    checked(com(props, 5, W.LONG,
                                [C.POINTER(PropertyKey), C.POINTER(PropertyValue)],
                                C.byref(key), C.byref(value)))
                    name = C.wstring_at(C.c_void_p.from_buffer(value, 8).value) if value.vt == 31 else ''
                    if name == self.name:
                        matches.append(device)
                        device = C.c_void_p()
                finally:
                    self.ole.PropVariantClear(C.byref(value))
                    release(props)
                    release(device)
        finally:
            release(collection)
        if len(matches) != 1:
            for device in matches:
                release(device)
            raise RuntimeError('Caller speaker must match exactly one active endpoint')
        self.device = matches[0]

    def read(self):
        packet = W.UINT()
        checked(com(self.capture, 5, W.LONG, [C.POINTER(W.UINT)], C.byref(packet)))
        if not packet.value:
            return b''
        data, frames, flags = C.c_void_p(), W.UINT(), W.DWORD()
        checked(com(self.capture, 3, W.LONG,
                    [C.POINTER(C.c_void_p), C.POINTER(W.UINT), C.POINTER(W.DWORD),
                     C.c_void_p, C.c_void_p],
                    C.byref(data), C.byref(frames), C.byref(flags), None, None))
        try:
            if flags.value & 2:
                samples = np.zeros(frames.value, dtype=np.float32)
            else:
                raw = C.string_at(data, frames.value * self.format.align)
                samples = np.frombuffer(raw, dtype=self.dtype).astype(np.float32)
                samples = samples.reshape(-1, self.format.channels).mean(axis=1) / self.scale
            return self.resampler.feed(samples)
        finally:
            checked(com(self.capture, 4, W.LONG, [W.UINT], frames.value))

    def __exit__(self, *_):
        if self.started:
            com(self.client, 11, W.LONG, [])
        for pointer in (self.capture, self.client, self.device, self.enumerator):
            release(pointer)
        if self.format_pointer:
            self.ole.CoTaskMemFree(self.format_pointer)
        if self.initialized:
            self.ole.CoUninitialize()


def output_device(name):
    devices = sd.query_devices()
    matches = [i for i, d in enumerate(devices)
               if d['name'] == name and d['max_output_channels'] > 0
               and sd.query_hostapis(d['hostapi'])['name'] == 'Windows WASAPI']
    if len(matches) != 1:
        raise RuntimeError('AI output must match exactly one WASAPI endpoint')
    return matches[0]


def api(path):
    key = (HERE / 'elevenlabs_key.txt').read_text().strip()
    request = urllib.request.Request('https://api.elevenlabs.io/v1/' + path,
                                     headers={'xi-api-key': key})
    with urllib.request.urlopen(request, timeout=20) as response:
        return json.load(response)


def agent_preflight():
    agent_id = (HERE / 'elevenlabs_agent_id.txt').read_text().strip()
    agent = api('convai/agents/' + urllib.parse.quote(agent_id, safe=''))
    config = agent['conversation_config']
    if config['asr']['user_input_audio_format'] != 'pcm_16000' or config['tts']['agent_output_audio_format'] != 'pcm_16000':
        raise RuntimeError('Agent audio must be PCM16 at 16 kHz')
    if config['agent']['first_message'] != os.getenv("TUMALOOP_AI_INTRO", "Hi, this is an AI calling assistant for the phone owner."):
        raise RuntimeError('Agent introduction changed; review it before connecting calls')
    signed = api('convai/conversation/get-signed-url?agent_id=' + urllib.parse.quote(agent_id, safe=''))
    url = signed['signed_url']
    if urllib.parse.urlsplit(url).hostname != 'api.elevenlabs.io' or not url.startswith('wss://'):
        raise RuntimeError('Unexpected conversation endpoint')
    return url


def offer_latest(buffer, pcm):
    """Bound latency without killing capture when the network is still starting."""
    discarded = 0
    try:
        buffer.put_nowait(pcm)
    except queue.Full:
        try:
            discarded = len(buffer.get_nowait())
        except queue.Empty:
            pass
        buffer.put_nowait(pcm)
    return discarded


async def bridge(args):
    metrics = {'session_started': time.time(), 'stage': 'starting', 'received_audio_bytes': 0,
               'played_audio_bytes': 0, 'captured_audio_bytes': 0, 'transmitted_audio_bytes': 0,
               'dropped_capture_bytes': 0, 'error': None}
    def save_metrics():
        temporary = HERE / 'voice-metrics.writing'
        temporary.write_text(json.dumps(dict(metrics)), encoding='utf-8')
        os.replace(temporary, HERE / 'voice-metrics.json')
    save_metrics()
    if args.caller_speaker == args.ai_output or 'CABLE' in args.caller_speaker.upper():
        raise RuntimeError('Select a separate dedicated caller speaker to prevent feedback')
    device = output_device(args.ai_output)
    settings = sd.WasapiSettings(auto_convert=True)
    sd.check_output_settings(device=device, channels=1, dtype='int16', samplerate=RATE,
                             extra_settings=settings)
    # Open capture on its owning thread, prove readiness before any billable session.
    captured = queue.Queue(maxsize=100)
    ready, stop, streaming = threading.Event(), threading.Event(), threading.Event()
    failure = []

    def capture():
        try:
            with Loopback(args.caller_speaker) as source:
                ready.set()
                while not stop.wait(.005):
                    pcm = source.read()
                    if pcm:
                        metrics['captured_audio_bytes'] += len(pcm)
                        if streaming.is_set():
                            metrics['dropped_capture_bytes'] += offer_latest(captured, pcm)
        except Exception as error:
            metrics['capture_error'] = type(error).__name__
            failure.append(type(error).__name__)
            stop.set()
            ready.set()

    worker = threading.Thread(target=capture, daemon=True)
    worker.start()
    pending = bytearray()
    pending_lock = threading.Lock()

    def playback(outdata, frames, timing, status):
        size = frames * 2
        with pending_lock:
            count = min(size, len(pending))
            outdata[:count] = bytes(pending[:count])
            outdata[count:] = b'\0' * (size - count)
            del pending[:count]
            metrics['played_audio_bytes'] += count

    try:
        if not await asyncio.to_thread(ready.wait, 10) or failure:
            raise RuntimeError('Caller speaker capture failed')
        url = await asyncio.to_thread(agent_preflight)
        with sd.RawOutputStream(device=device, samplerate=RATE, channels=1,
                                dtype='int16', blocksize=CHUNK, callback=playback,
                                extra_settings=settings):
            async with connect(url, max_size=4 * 1024 * 1024) as socket:
                await socket.send(json.dumps({
                    'type': 'conversation_initiation_client_data',
                    'dynamic_variables': {'direction': args.direction,
                                          'other_person': args.other_person,
                                          'call_goal': args.goal,
                                          'opening_line': ''}}))
                print('Voice connection started. Ctrl+C stops it. No transcript is saved.', flush=True)
                streaming.set()
                metrics['stage'] = 'connected'
                save_metrics()

                async def send_audio():
                    buffer = bytearray()
                    # Discard audio captured before the session was established.
                    while not captured.empty():
                        captured.get_nowait()
                    deadline = time.monotonic()
                    last_metrics = deadline
                    while not stop.is_set():
                        while not captured.empty():
                            buffer.extend(captured.get_nowait())
                        if len(buffer) > RATE * 2:
                            discarded = len(buffer) - RATE * 2
                            del buffer[:discarded]
                            metrics['dropped_capture_bytes'] += discarded
                        chunk = bytes(buffer[:CHUNK * 2])
                        del buffer[:len(chunk)]
                        chunk += b'\0' * (CHUNK * 2 - len(chunk))
                        await socket.send(json.dumps({'user_audio_chunk': base64.b64encode(chunk).decode()}))
                        metrics['transmitted_audio_bytes'] += len(chunk)
                        if time.monotonic() - last_metrics >= 1:
                            save_metrics()
                            last_metrics = time.monotonic()
                        deadline = max(deadline + CHUNK / RATE, time.monotonic())
                        await asyncio.sleep(max(0, deadline - time.monotonic()))
                    raise RuntimeError('Caller speaker capture stopped')

                async def receive_audio():
                    async for raw in socket:
                        event = json.loads(raw)
                        kind = event.get('type')
                        if kind == 'conversation_initiation_metadata':
                            metadata = event['conversation_initiation_metadata_event']
                            for key in ('agent_output_audio_format', 'user_input_audio_format'):
                                if metadata[key] != 'pcm_16000':
                                    raise RuntimeError('Unexpected negotiated audio format')
                        elif kind == 'ping':
                            await socket.send(json.dumps({'type': 'pong', 'event_id': event['ping_event']['event_id']}))
                        elif kind == 'audio':
                            audio = base64.b64decode(event['audio_event']['audio_base_64'], validate=True)
                            metrics['received_audio_bytes'] += len(audio)
                            if len(audio) % 2:
                                raise RuntimeError('Malformed PCM audio')
                            with pending_lock:
                                if len(pending) + len(audio) > RATE * 2 * 30:
                                    raise RuntimeError('AI playback backlog exceeded thirty seconds')
                                pending.extend(audio)
                        elif kind == 'interruption':
                            with pending_lock:
                                pending.clear()
                        elif kind in ('error', 'client_error'):
                            raise RuntimeError('Voice service reported an error')

                tasks = [asyncio.create_task(send_audio()), asyncio.create_task(receive_audio())]
                try:
                    done, _ = await asyncio.wait(tasks, timeout=args.max_seconds,
                                                 return_when=asyncio.FIRST_COMPLETED)
                    for task in done:
                        try:
                            task.result()
                        except websockets.exceptions.ConnectionClosedOK:
                            # The agent ended the conversation normally. Let its last words play out.
                            for _ in range(150):
                                with pending_lock:
                                    if not pending:
                                        break
                                await asyncio.sleep(0.1)
                            await asyncio.sleep(1.0)
                finally:
                    for task in tasks:
                        task.cancel()
                    await asyncio.gather(*tasks, return_exceptions=True)
    except BaseException as error:
        metrics['error'] = type(error).__name__
        raise
    finally:
        stop.set()
        worker.join(timeout=3)
        with pending_lock:
            pending.clear()
        metrics['stage'] = 'failed' if metrics['error'] else 'finished'
        save_metrics()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--preflight', action='store_true', help='Check configuration and signed URL without starting a call')
    parser.add_argument('--caller-speaker', default=os.getenv('TUMALOOP_CALLER_SPEAKER', ''))
    parser.add_argument('--ai-output', default='CABLE Input (VB-Audio Virtual Cable)')
    parser.add_argument('--direction', choices=['incoming', 'outgoing'], default='incoming')
    parser.add_argument('--other-person', default='Not yet known')
    parser.add_argument('--goal', default='Take a message for the phone owner and confirm the callback details.')
    parser.add_argument('--max-seconds', type=int, default=600)
    args = parser.parse_args()
    if not args.caller_speaker:
        parser.error('Set --caller-speaker or TUMALOOP_CALLER_SPEAKER to the dedicated call speaker')
    if not 1 <= args.max_seconds <= 600:
        parser.error('--max-seconds must be between 1 and 600')
    try:
        if args.preflight:
            with Loopback(args.caller_speaker):
                pass
            sd.check_output_settings(device=output_device(args.ai_output), channels=1,
                                     dtype='int16', samplerate=RATE,
                                     extra_settings=sd.WasapiSettings(auto_convert=True))
            agent_preflight()
            print('Agent authentication, introduction, PCM format, caller capture and cable output: OK.')
            print('Phone Link pairing and its speaker/microphone routing still require a real call test.')
        else:
            asyncio.run(bridge(args))
    except KeyboardInterrupt:
        print('Voice connection stopped.')
    except urllib.error.HTTPError as error:
        print(f'ElevenLabs HTTP error {error.code}; credentials and response body omitted.')
        raise SystemExit(1)
    except Exception as error:
        # WebSocket exceptions may contain a signed URL. Never log their text.
        print(f'Voice connection failed ({type(error).__name__}); sensitive details omitted.')
        raise SystemExit(1)


if __name__ == '__main__':
    main()
