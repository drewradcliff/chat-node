# chat-node bring-up gateway (test stub)

> **This is a bring-up stub, not the production gateway.** It has no OpenAI or
> other AI integration, it never asks for or handles an API key, and it has no
> household integrations. It speaks [`../firmware/PROTOCOL.md`](../firmware/PROTOCOL.md)
> so a chat-node device can be tested before the real gateway on the Mac mini
> exists.

What it does (protocol 2):

- checks the device's `Authorization: Bearer <token>` header before accepting
  the WebSocket (wrong token → HTTP 401); refuses protocol-1 devices
  (`unsupported_protocol`)
- logs every control message in both directions
- **turns:** the device starts a turn itself (`wake`, from the wake word or a
  tap) and is already streaming 16 kHz echo-cancelled audio; the stub confirms
  `listening` and records. A crude energy VAD (`--vad-dbfs`,
  `--end-silence-ms`) stands in for the speech model's server-side VAD: after
  speech and 0.8 s of quiet the turn ends → `thinking` → `speaking` → the
  reply. After the device's `playback_done` with `follow_up` the stub keeps
  listening for a follow-up turn; otherwise it goes `idle`.
- **echo** mode (default): the reply is your own recording, resampled from
  16 kHz to the playback rate. **tone** mode: a 1 s 440 Hz tone at −12 dBFS.
- **interrupts:** `interrupt` (tap or wake word during the reply) cancels the
  reply and goes `listening` or `idle` as the device says; `cancel` goes
  `idle`; `listen_end` is accepted (a `silence` / `max_length` turn with
  speech in it is still answered). With `--barge-in` (default on) and the
  device's `full_duplex` on, speech on the uplink while `speaking`
  (`--barge-in-ms`, default 300 ms) stops the reply with `audio_clear` and
  goes `listening`, as a real gateway would.
- accepts the device's `volume` messages (volume changed on the touch pads or
  the console) and logs the new level
- `state` and `audio_start` carry the `turn`, so the device drops replies for
  turns it has already left
- optional TLS (`wss://`) with a self-signed certificate
- optional WAV dump of each user turn as the device sent it (`--record-dir`,
  16 kHz), handy for judging mic level, echo cancellation and noise
  suppression on a computer

## Setup

Python 3.9 or newer, one dependency (`websockets`), in a virtual environment:

```sh
cd gateway
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
```

Make a token for the device (keep it out of git; any printable string with no
spaces works):

```sh
python3 -c "import secrets; print(secrets.token_urlsafe(32))"
```

## Run

Plain `ws://` for first bring-up (the device must be told to allow it with
`gateway insecure on`):

```sh
CHATNODE_TOKEN=<token> .venv/bin/python gateway.py --mode echo --record-dir recordings
```

On the device console:

```
gateway insecure on
gateway set ws://<mac-ip>:8765/ <token>
```

### With TLS (recommended, and what a deployed device should use)

Make a self-signed certificate whose names include the address the device
connects to (hostname and/or IP):

```sh
openssl req -x509 -newkey rsa:2048 -sha256 -days 3650 -nodes \
  -keyout gateway-key.pem -out gateway-cert.pem \
  -subj "/CN=chat-gateway.local" \
  -addext "subjectAltName=DNS:chat-gateway.local,IP:192.168.1.50"
```

(Replace the IP with the gateway machine's address; `-addext` needs OpenSSL
1.1.1+ or a recent LibreSSL, as shipped with macOS.)

```sh
CHATNODE_TOKEN=<token> .venv/bin/python gateway.py --cert gateway-cert.pem --key gateway-key.pem
```

Pin the certificate on the device: run `gateway cert` on the console, paste
the contents of `gateway-cert.pem` (never the key), then press Enter on an
empty line. Then:

```
gateway insecure off
gateway set wss://192.168.1.50:8765/ <token>
```

The `.pem` files are git-ignored. The key stays on the gateway machine.

## Options

| option | meaning |
|---|---|
| `--token` / `CHATNODE_TOKEN` | the device token (required) |
| `--mode echo\|tone` | reply with the recording or a test tone |
| `--host`, `--port` | listen address (default `0.0.0.0:8765`) |
| `--cert`, `--key` | enable `wss://` |
| `--sample-rate 16000\|24000\|48000` | override the device's playback rate (sent in `welcome.config`); the uplink is always 16 kHz |
| `--jitter-ms N` | override the device's playback jitter target |
| `--volume N` | send a `volume` message on connect |
| `--full-duplex on\|off` | set the device's open-mic streaming during replies (default: leave the device's setting, which is on) |
| `--follow-up-ms N` | set the device's follow-up window (0 = off; device default 8000) |
| `--barge-in` / `--no-barge-in` | stop the reply when speech is heard on the uplink while speaking (default on) |
| `--barge-in-ms N` | speech needed to barge in (default 300) |
| `--vad-dbfs X` | uplink frame level the stub counts as speech (default −45) |
| `--end-silence-ms N` | silence after speech that ends the user's turn (default 800) |
| `--pace realtime\|burst` | stream playback at ~real time (default) or all at once (tests the device's buffer) |
| `--record-dir DIR` | save each user turn as a 16 kHz WAV |
| `-v` | debug logging, including the `websockets` library |

Recordings are capped at 8 s so a burst always fits the device's playback
buffer (≈10.9 s at 24 kHz).

## Self-test (no hardware)

`selftest.py` starts the stub in-process and drives it with a fake protocol-2
device: wrong token rejected, hello/welcome, ping/pong, a wake + VAD-ended
echo turn (checks the reply length after resampling 16 → 24 kHz), the
follow-up window, wake-word and tap interrupts, open-mic barge-in, cancel,
and a protocol-1 device being refused.

```sh
.venv/bin/python selftest.py
```
