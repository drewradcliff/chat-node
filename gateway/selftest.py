#!/usr/bin/env python3
"""Self-test for the bring-up gateway stub: runs it in-process and drives it
with a fake chat-node device speaking PROTOCOL.md (protocol 2). No hardware."""

import asyncio
import json
import math
import struct
import sys

from websockets.asyncio.client import connect
from websockets.exceptions import InvalidStatus

import gateway

TOKEN = "selftest-token"
UPLINK = 16000
FRAME = UPLINK * 20 // 1000     # 320 samples, 20 ms


def loud(i):
    return b"".join(struct.pack("<h", int(8000 * math.sin(2 * math.pi * 440 * (i * FRAME + n) / UPLINK)))
                    for n in range(FRAME))


QUIET = bytes(2 * FRAME)


async def expect(ws, msg_type, timeout=5.0, **fields):
    """Read until a text message of msg_type arrives; return (msg, binary bytes seen)."""
    got_bytes = 0
    while True:
        m = await asyncio.wait_for(ws.recv(), timeout)
        if isinstance(m, bytes):
            got_bytes += len(m)
            continue
        msg = json.loads(m)
        if msg["type"] == msg_type and all(msg.get(k) == v for k, v in fields.items()):
            return msg, got_bytes


async def say(ws, speech_frames=25, silence_frames=45):
    for i in range(speech_frames):
        await ws.send(loud(i))
    for _ in range(silence_frames):
        await ws.send(QUIET)


async def run():
    args = gateway.parse_args(["--host", "127.0.0.1", "--port", "0", "--token", TOKEN, "--pace", "burst"])
    ready = asyncio.get_running_loop().create_future()
    server = asyncio.create_task(gateway.serve_forever(args, ready))
    port = await ready
    uri = f"ws://127.0.0.1:{port}/"

    # 1. wrong token is refused at the upgrade
    try:
        async with connect(uri, additional_headers={"Authorization": "Bearer nope"}):
            raise AssertionError("bad token accepted")
    except InvalidStatus as e:
        assert e.response.status_code == 401, e
    print("ok  bad token -> 401")

    headers = {"Authorization": f"Bearer {TOKEN}", "X-Chat-Node-Id": "cn-selftest"}
    async with connect(uri, additional_headers=headers) as ws:
        await ws.send(json.dumps({"type": "hello", "protocol": 2, "device_id": "cn-selftest", "fw": "test",
                                  "sample_rate": 24000, "uplink_rate": UPLINK, "muted": False, "volume": 70,
                                  "full_duplex": True, "follow_up_ms": 8000, "turn": 0, "mics": 2,
                                  "caps": ["mic", "speaker", "touch", "volume_touch", "led_ring",
                                           "aec", "wake_word"]}))
        await expect(ws, "welcome")
        await expect(ws, "state", state="idle")
        print("ok  hello (protocol 2) -> welcome, idle")

        await ws.send(json.dumps({"type": "ping", "id": 7}))
        await expect(ws, "pong", id=7)
        print("ok  ping -> pong")

        # volume changed on the device (touch pad) is accepted and remembered
        await ws.send(json.dumps({"type": "volume", "level": 55, "muted": False, "source": "touch"}))
        await ws.send(json.dumps({"type": "ping", "id": 9}))
        await expect(ws, "pong", id=9)
        print("ok  device volume event accepted")

        # 2. wake by touch, a turn ended by the stub's VAD, echo at the playback rate
        await ws.send(json.dumps({"type": "wake", "source": "touch", "turn": 1}))
        await expect(ws, "state", state="listening", turn=1)
        # 25 loud + 40 quiet frames end the turn (800 ms silence); 5 more are ignored.
        await say(ws, 25, 45)
        await expect(ws, "state", state="thinking", turn=1)
        await expect(ws, "state", state="speaking", turn=1)
        await expect(ws, "audio_start", turn=1)
        _, nbytes = await expect(ws, "audio_end")
        want = 65 * FRAME * 24000 // UPLINK * 2
        assert nbytes == want, (nbytes, want)
        print(f"ok  wake (touch) -> listening -> end of speech -> reply of {nbytes} bytes at 24 kHz")

        # 3. follow-up window: playback_done with follow_up keeps listening
        await ws.send(json.dumps({"type": "playback_done", "underruns": 0, "follow_up": True, "turn": 1}))
        await expect(ws, "state", state="listening", turn=1)
        await ws.send(json.dumps({"type": "listen_end", "reason": "no_speech", "turn": 2}))
        await ws.send(json.dumps({"type": "ping", "id": 8}))
        await expect(ws, "pong", id=8)
        print("ok  playback_done(follow_up) -> listening; listen_end(no_speech) accepted")

        # 4. wake word while speaking -> interrupt, straight into listening
        await ws.send(json.dumps({"type": "wake", "source": "wake_word", "word": "Jarvis", "turn": 3}))
        await expect(ws, "state", state="listening", turn=3)
        await say(ws, 10, 45)
        await expect(ws, "state", state="speaking", turn=3)
        await ws.send(json.dumps({"type": "interrupt", "source": "wake_word", "then": "listening",
                                  "played_ms": 400, "turn": 4}))
        await expect(ws, "state", state="listening", turn=4)
        print("ok  interrupt (wake word) while speaking -> listening, new turn")

        # 5. open-mic barge-in: speech on the echo-cancelled uplink while speaking
        await say(ws, 10, 45)
        await expect(ws, "state", state="speaking", turn=4)
        for i in range(20):
            await ws.send(loud(i))
        await expect(ws, "audio_clear")
        await expect(ws, "state", state="listening", turn=4)
        print("ok  speech during the reply (full duplex) -> audio_clear, listening")

        # 6. tap while listening cancels
        await ws.send(json.dumps({"type": "cancel", "source": "touch", "turn": 5}))
        await expect(ws, "state", state="idle", turn=5)
        print("ok  cancel (touch) -> idle")

        # 7. tap while speaking: stop, then idle
        await ws.send(json.dumps({"type": "wake", "source": "touch", "turn": 6}))
        await expect(ws, "state", state="listening", turn=6)
        await say(ws, 10, 45)
        await expect(ws, "state", state="speaking", turn=6)
        await ws.send(json.dumps({"type": "interrupt", "source": "touch", "then": "idle",
                                  "played_ms": 120, "turn": 7}))
        await expect(ws, "state", state="idle", turn=7)
        print("ok  interrupt (touch) while speaking -> idle")

    # 8. a protocol-1 device is told to update
    async with connect(uri, additional_headers=headers) as ws:
        await ws.send(json.dumps({"type": "hello", "protocol": 1, "device_id": "cn-old"}))
        await expect(ws, "error", code="unsupported_protocol")
    print("ok  protocol 1 hello -> unsupported_protocol")

    server.cancel()
    print("all passed")


if __name__ == "__main__":
    try:
        asyncio.run(run())
    except AssertionError as e:
        print("FAILED:", e)
        sys.exit(1)
