#!/usr/bin/env python3
"""chat-node BRING-UP gateway stub (protocol 2).

This is NOT the production gateway. It has no OpenAI (or any other AI)
integration, never asks for or reads an API key, and exists only so a chat-node
device can be brought up and tested against firmware/PROTOCOL.md.

Turn flow (both modes):
  wake (wake word or tap) -> listening: records the 16 kHz uplink. A crude
  energy VAD stands in for the speech model's server-side VAD: after speech
  followed by --end-silence-ms of quiet, the user's turn ends -> thinking ->
  speaking (the reply) -> the device reports playback_done; with follow_up the
  device keeps listening and the stub records the next turn.

Modes:
  echo  the reply is the user's own recording (resampled to the playback rate)
  tone  the reply is a 1 s 440 Hz tone

Interrupts: the device's `interrupt` (tap / wake word while speaking) cancels
the reply. With --barge-in (default on) and the device's full_duplex on, the
stub also stops its own reply when it hears speech on the echo-cancelled
uplink (`audio_clear`, then listening), like a real gateway would.
"""

import argparse
import array
import asyncio
import hmac
import json
import logging
import math
import os
import ssl
import struct
import sys
import time
import wave
from http import HTTPStatus
from typing import Optional

from websockets.asyncio.server import serve
from websockets.exceptions import ConnectionClosed

PROTOCOL_VERSION = 2
FRAME_MS = 20
UPLINK_RATE = 16000
SUPPORTED_RATES = (16000, 24000, 48000)
MAX_RECORD_S = 8.0          # the reply stays well inside the device's ~10 s playback buffer
SEND_CHUNK_MS = 40

log = logging.getLogger("gateway")


def tone_pcm(rate: int, hz: float = 440.0, ms: int = 1000, dbfs: float = -12.0) -> bytes:
    n = rate * ms // 1000
    amp = 32767 * 10 ** (dbfs / 20)
    ramp = max(1, rate // 200)
    out = bytearray()
    for i in range(n):
        env = min(1.0, i / ramp, (n - i) / ramp)
        out += struct.pack("<h", int(amp * env * math.sin(2 * math.pi * hz * i / rate)))
    return bytes(out)


def resample_linear(pcm: bytes, src_rate: int, dst_rate: int) -> bytes:
    """16-bit mono PCM, linear interpolation. Good enough for an echo test."""
    if src_rate == dst_rate or not pcm:
        return pcm
    src = array.array("h")
    src.frombytes(pcm[: len(pcm) // 2 * 2])
    if sys.byteorder != "little":
        src.byteswap()
    n_out = len(src) * dst_rate // src_rate
    out = array.array("h", bytes(2 * n_out))
    for i in range(n_out):
        pos = i * src_rate / dst_rate
        k = int(pos)
        frac = pos - k
        a = src[k]
        b = src[k + 1] if k + 1 < len(src) else a
        out[i] = int(a + (b - a) * frac)
    if sys.byteorder != "little":
        out.byteswap()
    return out.tobytes()


def frame_rms_dbfs(data: bytes) -> float:
    samples = array.array("h")
    samples.frombytes(data[: len(data) // 2 * 2])
    if sys.byteorder != "little":
        samples.byteswap()
    if not samples:
        return -96.0
    acc = sum(s * s for s in samples) / len(samples)
    return 20 * math.log10(math.sqrt(acc) / 32768) if acc > 0 else -96.0


class DeviceSession:
    def __init__(self, ws, args):
        self.ws = ws
        self.args = args
        self.device_id = ws.request.headers.get("X-Chat-Node-Id", "?")
        self.rate = 24000                   # playback (downlink)
        self.uplink_rate = UPLINK_RATE
        self.state = "idle"
        self.turn = 0
        self.recording = bytearray()
        self.heard_speech = False
        self.silence_ms = 0
        self.barge_ms = 0
        self.full_duplex = True
        self.play_task: Optional[asyncio.Task] = None
        self.playback_done = asyncio.Event()
        self.follow_up = False
        self.mic_muted = False
        self.volume = 70

    async def send(self, msg_type: str, **fields):
        msg = {"type": msg_type, **fields}
        log.info("[%s] -> %s", self.device_id, json.dumps(msg))
        await self.ws.send(json.dumps(msg))

    async def set_state(self, state: str):
        self.state = state
        if state == "listening":
            self.start_recording()
        await self.send("state", state=state, turn=self.turn)

    def start_recording(self):
        self.recording.clear()
        self.heard_speech = False
        self.silence_ms = 0

    def adopt_turn(self, msg):
        t = msg.get("turn")
        if isinstance(t, int) and t > self.turn:
            self.turn = t

    # ---- inbound -----------------------------------------------------------

    async def run(self):
        async for message in self.ws:
            if isinstance(message, bytes):
                await self.on_audio(message)
            else:
                await self.on_text(message)

    async def on_audio(self, data: bytes):
        loud = frame_rms_dbfs(data) > self.args.vad_dbfs
        if self.state == "speaking":
            # Echo-cancelled uplink during our own reply (device full_duplex on).
            if self.args.barge_in and loud:
                self.barge_ms += FRAME_MS
                if self.barge_ms >= self.args.barge_in_ms:
                    log.info("[%s] barge-in: user speech during the reply", self.device_id)
                    self.barge_ms = 0
                    await self.cancel_playback()
                    await self.send("audio_clear")
                    await self.set_state("listening")
            else:
                self.barge_ms = 0
            return
        if self.state != "listening":
            return
        if len(self.recording) < MAX_RECORD_S * self.uplink_rate * 2:
            self.recording += data
        # Crude stand-in for the speech model's server-side VAD.
        if loud:
            self.heard_speech = True
            self.silence_ms = 0
        elif self.heard_speech:
            self.silence_ms += FRAME_MS
            if self.silence_ms >= self.args.end_silence_ms:
                self.end_user_turn()
        if len(self.recording) >= MAX_RECORD_S * self.uplink_rate * 2:
            self.end_user_turn()

    def end_user_turn(self):
        if self.state != "listening":
            return
        self.state = "thinking"     # set_state is sent by respond()
        if self.args.mode == "echo":
            pcm = resample_linear(bytes(self.recording), self.uplink_rate, self.rate)
            if self.args.record_dir:
                self.save_wav(bytes(self.recording), self.uplink_rate)
        else:
            pcm = tone_pcm(self.rate)
        self.recording.clear()
        self.play_task = asyncio.create_task(self.respond(pcm))

    async def on_text(self, text: str):
        try:
            msg = json.loads(text)
            t = msg["type"]
        except (ValueError, KeyError, TypeError):
            log.warning("[%s] bad control message: %r", self.device_id, text[:200])
            await self.send("error", code="bad_message", message="expected JSON with a type")
            return
        if t != "ping":
            log.info("[%s] <- %s", self.device_id, text)
        self.adopt_turn(msg)

        if t == "hello":
            await self.on_hello(msg)
        elif t == "wake":
            # The device is already listening and streaming; confirm.
            await self.cancel_playback()
            await self.set_state("listening")
        elif t == "interrupt":
            # The device already stopped playback and dropped its buffer.
            await self.cancel_playback()
            if msg.get("then") == "listening":
                await self.set_state("listening")
            else:
                await self.set_state("idle")
        elif t == "cancel":
            await self.cancel_playback()
            await self.set_state("idle")
        elif t == "listen_end":
            reason = msg.get("reason")
            if reason in ("silence", "max_length") and self.heard_speech and self.state == "listening":
                self.end_user_turn()        # answer what was said
            else:
                self.recording.clear()
                self.state = "idle"         # the device is idle already
        elif t == "mic_mute":
            self.mic_muted = bool(msg.get("muted"))
        elif t == "volume":
            # The user changed the volume on the device (touch pads or console).
            # A real gateway might keep it per device or say it back; the stub
            # just remembers it.
            self.volume = msg.get("level", self.volume)
            log.info("[%s] device volume now %s (%s)", self.device_id, self.volume, msg.get("source"))
        elif t == "playback_done":
            self.follow_up = bool(msg.get("follow_up"))
            if self.follow_up and self.state == "speaking":
                # The device is listening from now on; its next frames are the
                # follow-up turn, so switch before reading them.
                self.state = "listening"
                self.start_recording()
            self.playback_done.set()
        elif t == "ping":
            await self.ws.send(json.dumps({"type": "pong", "id": msg.get("id")}))
        elif t == "config_ack":
            if msg.get("sample_rate") in SUPPORTED_RATES:
                self.rate = msg["sample_rate"]
            self.uplink_rate = msg.get("uplink_rate", self.uplink_rate)
            self.full_duplex = bool(msg.get("full_duplex", self.full_duplex))
        elif t in ("pong", "error"):
            pass
        else:
            log.warning("[%s] unknown type %r", self.device_id, t)

    async def on_hello(self, msg):
        if msg.get("protocol") != PROTOCOL_VERSION:
            await self.send("error", code="unsupported_protocol",
                            message=f"stub speaks protocol {PROTOCOL_VERSION}")
            await self.ws.close()
            return
        self.rate = msg.get("sample_rate", 24000)
        self.uplink_rate = msg.get("uplink_rate", UPLINK_RATE)
        self.mic_muted = bool(msg.get("muted"))
        self.volume = msg.get("volume", self.volume)
        self.full_duplex = bool(msg.get("full_duplex"))
        log.info("[%s] %s mic(s), caps %s", self.device_id, msg.get("mics", 1), msg.get("caps"))
        self.turn = msg.get("turn", 0)
        config = {}
        if self.args.sample_rate:
            config["sample_rate"] = self.args.sample_rate
            self.rate = self.args.sample_rate
        if self.args.jitter_ms:
            config["jitter_ms"] = self.args.jitter_ms
        if self.args.full_duplex is not None:
            config["full_duplex"] = self.args.full_duplex == "on"
            self.full_duplex = config["full_duplex"]
        if self.args.follow_up_ms is not None:
            config["follow_up_ms"] = self.args.follow_up_ms
        welcome = {"session": f"stub-{int(time.time())}"}
        if config:
            welcome["config"] = config
        await self.send("welcome", **welcome)
        if self.args.volume is not None:
            await self.send("volume", level=self.args.volume)
        await self.set_state("idle")

    # ---- outbound audio ----------------------------------------------------

    async def cancel_playback(self):
        if self.play_task and not self.play_task.done() and self.play_task is not asyncio.current_task():
            self.play_task.cancel()
            try:
                await self.play_task
            except asyncio.CancelledError:
                pass
        self.play_task = None

    async def respond(self, pcm: bytes):
        turn = self.turn
        await self.set_state("thinking")
        await asyncio.sleep(0.3)
        if not pcm:
            log.info("[%s] nothing recorded", self.device_id)
            await self.set_state("idle")
            return
        await self.set_state("speaking")
        self.barge_ms = 0
        self.playback_done.clear()
        await self.send("audio_start", turn=turn)
        chunk = self.rate * 2 * SEND_CHUNK_MS // 1000
        start = time.monotonic()
        for i, off in enumerate(range(0, len(pcm), chunk)):
            await self.ws.send(pcm[off:off + chunk])
            if self.args.pace == "realtime":
                # Run ~100 ms ahead of real time, like a streaming TTS would.
                due = start + (i + 1) * SEND_CHUNK_MS / 1000 - 0.1
                delay = due - time.monotonic()
                if delay > 0:
                    await asyncio.sleep(delay)
        await self.send("audio_end")
        duration = len(pcm) / (2 * self.rate)
        try:
            await asyncio.wait_for(self.playback_done.wait(), timeout=duration + 3)
        except asyncio.TimeoutError:
            log.warning("[%s] no playback_done, going idle anyway", self.device_id)
            self.follow_up = False
        if self.follow_up:
            # Already listening (see playback_done); confirm without
            # restarting the recording.
            await self.send("state", state="listening", turn=self.turn)
        else:
            await self.set_state("idle")

    def save_wav(self, pcm: bytes, rate: int):
        os.makedirs(self.args.record_dir, exist_ok=True)
        path = os.path.join(self.args.record_dir,
                            f"{self.device_id}-{time.strftime('%Y%m%d-%H%M%S')}.wav")
        with wave.open(path, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(rate)
            w.writeframes(pcm)
        log.info("[%s] saved %s (%.1f s)", self.device_id, path, len(pcm) / (2 * rate))


def make_process_request(token: str):
    expected = ("Bearer " + token).encode()

    def process_request(connection, request):
        got = request.headers.get("Authorization", "").encode()
        if not hmac.compare_digest(got, expected):
            log.warning("rejected connection from %s: bad or missing token",
                        connection.remote_address)
            return connection.respond(HTTPStatus.UNAUTHORIZED, "unauthorized\n")
        return None

    return process_request


def make_handler(args):
    async def handler(ws):
        session = DeviceSession(ws, args)
        log.info("device %s connected from %s", session.device_id, ws.remote_address)
        try:
            await session.run()
        except ConnectionClosed:
            pass
        finally:
            await session.cancel_playback()
            log.info("device %s disconnected", session.device_id)

    return handler


def build_ssl(args) -> Optional[ssl.SSLContext]:
    if not args.cert:
        return None
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(args.cert, args.key)
    return ctx


async def serve_forever(args, ready: Optional[asyncio.Future] = None):
    ctx = build_ssl(args)
    async with serve(make_handler(args), args.host, args.port,
                     process_request=make_process_request(args.token),
                     ssl=ctx, compression=None, max_size=2 ** 20) as server:
        port = server.sockets[0].getsockname()[1] if server.sockets else args.port
        log.info("bring-up gateway (%s mode) on %s://%s:%d/ - NOT the production gateway",
                 args.mode, "wss" if ctx else "ws", args.host, port)
        if ready is not None:
            ready.set_result(port)
        await asyncio.Future()


def parse_args(argv=None):
    p = argparse.ArgumentParser(description="chat-node bring-up gateway stub (no AI, no API keys)")
    p.add_argument("--host", default="0.0.0.0")
    p.add_argument("--port", type=int, default=8765)
    p.add_argument("--token", default=os.environ.get("CHATNODE_TOKEN"),
                   help="device token (or env CHATNODE_TOKEN)")
    p.add_argument("--mode", choices=("echo", "tone"), default="echo")
    p.add_argument("--cert", help="TLS certificate (PEM); enables wss://")
    p.add_argument("--key", help="TLS private key (PEM)")
    p.add_argument("--sample-rate", type=int, choices=SUPPORTED_RATES,
                   help="override the device's playback rate via config")
    p.add_argument("--jitter-ms", type=int, help="override the device's jitter buffer target")
    p.add_argument("--volume", type=int, help="send this speaker volume (0-100) on connect")
    p.add_argument("--full-duplex", choices=("on", "off"),
                   help="set the device's open-mic barge-in streaming (default: leave as is)")
    p.add_argument("--follow-up-ms", type=int, help="set the device's follow-up window (0 = off)")
    p.add_argument("--barge-in", action=argparse.BooleanOptionalAction, default=True,
                   help="stop the reply on speech heard on the uplink while speaking")
    p.add_argument("--barge-in-ms", type=int, default=300,
                   help="speech needed on the uplink to barge in (ms)")
    p.add_argument("--vad-dbfs", type=float, default=-45.0,
                   help="uplink frame level counted as speech by the stub's crude VAD")
    p.add_argument("--end-silence-ms", type=int, default=800,
                   help="silence after speech that ends the user's turn")
    p.add_argument("--pace", choices=("realtime", "burst"), default="realtime",
                   help="send playback at ~real time or all at once")
    p.add_argument("--record-dir", help="save each user turn (16 kHz uplink) as a WAV file here")
    p.add_argument("-v", "--verbose", action="store_true")
    args = p.parse_args(argv)
    if not args.token:
        p.error("a token is required: --token or CHATNODE_TOKEN")
    if bool(args.cert) != bool(args.key):
        p.error("--cert and --key go together")
    return args


def main():
    args = parse_args()
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(asctime)s %(levelname)s %(message)s")
    if not args.verbose:
        logging.getLogger("websockets").setLevel(logging.WARNING)
    try:
        asyncio.run(serve_forever(args))
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
