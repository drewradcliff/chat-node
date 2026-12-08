# chat-node device ↔ gateway protocol (version 2)

One WebSocket per device, opened by the device to the gateway on the home LAN.

- **Binary frames** carry raw audio: mono, signed 16-bit little-endian PCM. No
  header. The two directions have **independent sample rates**:
  - device → gateway (uplink): always **16 kHz**, one frame per 20 ms
    (320 samples = 640 bytes). This is the output of the device's audio front
    end (echo-cancelled, noise-suppressed), the only rate esp-sr's front end
    produces. `hello.uplink_rate` states it; it is not configurable.
  - gateway → device (downlink, playback): at the **playback rate**
    (`sample_rate`: 16000, 24000 or 48000; 24000 by default), any length (even
    byte count). 20–100 ms per frame is a good size. The device buffers it
    (several seconds) and plays it through a jitter buffer.
- **Text frames** carry one JSON object each, always with a string `"type"`.
  Keep them small (device → gateway ≤ 512 bytes, gateway → device ≤ 2 KB) and
  unfragmented (one WebSocket frame per message). Unknown types are logged and
  ignored; unknown fields are ignored.

The **gateway is the authority on the conversation**: it decides when the
user's turn ends (with its speech model's server-side voice activity
detection), what to answer, and when to stop. The device makes a few
**local transitions** itself because they must be instant or private, and
tells the gateway at once:

- starting a turn on the wake word or a tap (`wake`),
- stopping playback on a tap or the wake word (`interrupt`),
- cancelling on a tap (`cancel`),
- listening for a follow-up after a reply (`playback_done` with `follow_up`),
- giving up listening on a local timeout (`listen_end`),
- **local mic mute**: when the user mutes, the device stops audio leaving at
  once, whatever the gateway says, and the gateway cannot unmute it.

## Turns

Every local transition increments the device's **turn** counter and carries
the new value. The gateway adopts the highest `turn` it has seen and puts it
on its `state` and `audio_start` messages. The device ignores a `state`, and
drops a whole reply stream (`audio_start` … `audio_end`), whose `turn` is lower
than its own: those were sent before the gateway learnt about the user's
interrupt or cancel. Messages without `turn` are always applied (but then a
reply already in flight can start playing after a cancel). `hello` reports the
current turn (0 after boot).

## Connection and authentication

```
GET /<path> HTTP/1.1
Upgrade: websocket
Authorization: Bearer <per-device token>
X-Chat-Node-Id: cn-a1b2c3d4e5f6
User-Agent: chat-node/0.3.0
```

- `wss://` is the default. The device verifies the gateway's certificate
  against a PEM pinned on the device (the gateway's self-signed certificate or
  the CA that issued it); with none pinned it falls back to the public CA
  bundle. `ws://` is refused unless enabled on the device for development.
- The gateway must check the token before accepting the upgrade and answer
  `401` if it is wrong. The device shows the error LED and keeps retrying with
  backoff.
- WebSocket ping/pong runs underneath (device pings every 5 s). The JSON
  `ping`/`pong` below is the application keepalive.

## Session start

```
device                                   gateway
  |--- (upgrade, Bearer token) ------------>|
  |--- hello ------------------------------>|
  |<-- welcome (optional config) -----------|
  |<-- state {"state":"idle"} --------------|
```

The device sends no mic audio until it has received `welcome` (it shows the
"connecting to gateway" LED until then, and reconnects if no `welcome` arrives
within 10 s).

## Device → gateway

| type | fields | when |
|---|---|---|
| `hello` | `protocol` (2), `device_id`, `fw`, `mics` (1 or 2), `sample_rate` (playback), `uplink_rate` (16000), `audio{format,channels,frame_ms,rates}` (`rates` = playback rates), `caps[]`, `wake_word` (if any), `muted`, `volume`, `full_duplex`, `follow_up_ms`, `turn`, `reset_reason` | first message after connect |
| `wake` | `source`: `wake_word` \| `touch`; `word` (wake word only); `turn` | the device left idle and is **already listening and streaming** |
| `interrupt` | `source`: `touch` \| `wake_word`; `then`: `listening` \| `idle`; `played_ms`; `turn` | the device **already stopped playback** and dropped its buffer while thinking/speaking |
| `cancel` | `source`: `touch`; `turn` | tap while listening or thinking; the device is idle |
| `listen_end` | `reason`: `no_speech` \| `silence` \| `max_length` \| `muted`; `turn` | the device stopped listening on its own (local fallback) and is idle |
| `mic_mute` | `muted` (bool), `source`: `touch` \| `console` | when local mute changes |
| `volume` | `level` 0–100, `muted` (the gateway's speaker mute, unchanged), `source`: `touch` \| `console` | the user changed the speaker volume on the device (one per step; while a volume pad is held, one every 150 ms) |
| `playback_done` | `underruns` (count since boot), `follow_up` (bool), `turn` | the stream closed by `audio_end` has finished playing out of the speaker |
| `config_ack` | effective `sample_rate`, `uplink_rate`, `jitter_ms`, `full_duplex`, `led_brightness`, `mic_gain_shift`, `follow_up_ms` | after every `config` (and a `welcome` with config) |
| `ping` | `id` | every 15 s |
| `pong` | `id` (echoed) | reply to a gateway `ping` |
| `error` | `code`, `message` | the device rejected something (`bad_message`, `bad_state`, `unsupported_rate`) |

`caps` lists `mic`, `speaker`, `touch` (centre pad: wake / stop / mute),
`volume_touch` (volume pads: the device changes its own volume and reports
it with `volume`), `led_ring`, `mic_mute`, `volume`, and also
`aec` and `wake_word` when the device's audio front end is running. Without
`aec` (front end failed to start, e.g. model partition not flashed) the uplink
is the plain mic signal, there is no wake word, and the gateway should turn
`full_duplex` off.

Details:

- **`wake`** — the gateway should start a user turn now. Mic audio for the turn
  follows the message. Answer with `state listening` (with the same `turn`).
- **`interrupt`** — the user stopped the reply. The gateway must cancel the
  response it is generating and should truncate the conversation history to
  what was heard (`played_ms` of the current stream). `then: listening` (the
  wake word was said): the device is streaming the user's next turn; answer
  `state listening`. `then: idle` (a tap): the user just wants silence; answer
  `state idle`. Any reply audio for the old turn that still arrives is dropped
  by the device (see Turns); the gateway does not need to send `audio_clear`.
- **`cancel`** — drop the turn in progress (listening or thinking) and any
  reply being prepared.
- **`listen_end`** — a fallback; normally the gateway ends the turn first.
  `no_speech`: nothing was said within the no-speech window (6 s after a wake,
  `follow_up_ms` after a reply). `silence`: speech then no state change from
  the gateway for 4 s of silence. `max_length`: 30 s. The gateway may still
  answer a `silence` / `max_length` turn: it sends `state thinking` with the
  new `turn` and the device follows.
- **`playback_done` with `follow_up: true`** — the reply finished while the
  device was `speaking`, and it is now **listening for a follow-up** (for
  `follow_up_ms`, LED breathing blue) without the wake word. The next mic audio
  is a possible follow-up turn; the gateway runs its VAD on it as usual and
  should confirm with `state listening`. If nobody speaks, the device sends
  `listen_end` `no_speech` and goes idle. To end the conversation instead
  (e.g. after "goodbye"), send `state idle` at any time.
- Touch gestures on the device: tap → `wake` / `cancel` / `interrupt` by state;
  hold 1.5 s and release → `mic_mute`; hold 10 s and release within 5 s →
  factory reset of stored credentials (the socket simply closes). Holds are
  not otherwise reported.

- **`volume`** (device → gateway) — informational: the device has already
  applied and saved the level. The gateway should treat it as the user's
  choice (e.g. not override it with its own default on the next connect) and
  may announce it. A gateway `volume` message still sets the level, and is
  not echoed back.

Example `hello`:

```json
{"type":"hello","protocol":2,"device_id":"cn-a1b2c3d4e5f6","fw":"0.3.0","mics":2,
 "sample_rate":24000,"uplink_rate":16000,
 "audio":{"format":"pcm_s16le","channels":1,"frame_ms":20,"rates":[16000,24000,48000]},
 "caps":["mic","speaker","touch","volume_touch","led_ring","mic_mute","volume","aec","wake_word"],
 "wake_word":"Jarvis","muted":false,"volume":70,"full_duplex":true,
 "follow_up_ms":8000,"turn":0,"reset_reason":"poweron"}
```

## Gateway → device

| type | fields | effect |
|---|---|---|
| `welcome` | `session` (optional, informational), `config` (optional, same fields as `config`) | session accepted; device becomes ready |
| `state` | `state`: `idle` \| `listening` \| `thinking` \| `speaking` \| `error`; `turn` (recommended) | sets the conversation state (LED, mic gating, local timers); clears a previous `error` message. Ignored if `turn` is stale |
| `audio_start` | `turn` (recommended) | a playback stream begins (device wakes the amp and prebuffers). A stale `turn` drops the whole stream |
| `audio_end` | — | no more audio for this stream; play what is buffered, then send `playback_done` |
| `audio_clear` | — | drop all buffered playback now (gateway-side barge-in). No `playback_done` follows |
| `volume` | `level` 0–100 (optional), `muted` bool (optional) | speaker volume / speaker mute (not the mic) |
| `config` | `sample_rate` (playback: 16000 \| 24000 \| 48000), `jitter_ms` (20–1000), `full_duplex` (bool), `led_brightness` (0–255), `mic_gain_shift` (0–8), `follow_up_ms` (0–30000, 0 = off); all optional | applied at once, answered with `config_ack` |
| `ping` / `pong` | `id` | keepalive |
| `error` | `code`, `message` | logged; LED shows error until the next `state` |

Audio markers are applied in order with the binary frames around them: an
`audio_clear` drops exactly the audio received before it, so audio sent right
after it is kept. Send `config` with a new `sample_rate` only while idle; it
also clears buffered playback. The uplink rate never changes.

Example turn (wake word, one follow-up window that times out):

```json
                                   <- {"type":"wake","source":"wake_word","word":"Jarvis","turn":1}
                                   <- <binary 16 kHz PCM> ...
{"type":"state","state":"listening","turn":1}
                                   <- <binary 16 kHz PCM> ...   (gateway VAD: end of speech)
{"type":"state","state":"thinking","turn":1}
{"type":"state","state":"speaking","turn":1}
{"type":"audio_start","turn":1}
<binary 24 kHz PCM> <binary 24 kHz PCM> ...
{"type":"audio_end"}
                                   <- {"type":"playback_done","underruns":0,"follow_up":true,"turn":1}
{"type":"state","state":"listening","turn":1}
                                   <- <binary 16 kHz PCM> ...   (nobody speaks for 8 s)
                                   <- {"type":"listen_end","reason":"no_speech","turn":2}
```

## Conversation states and mic audio

| state | LED ring | mic audio sent | `full_duplex` on (default) |
|---|---|---|---|
| `idle` | off (or a faint green glow, build option) | **no** | no |
| `listening` | blue (breathing slowly in a follow-up window) | yes | yes |
| `thinking` | two purple comets circling | no | yes |
| `speaking` | cyan, brightness following the voice | no | yes |
| `error` | red, fast blink | no | no |

In every state: if the mic is muted locally (LED solid red), nothing is sent
and the wake word is off. Mic frames captured just before a mute that are still
queued are discarded too. While idle the device runs the wake word detector
on the device only; no audio leaves it.

## Interrupting the assistant

Three ways, in order of certainty. (1) and (2) are decided on the device and
work whatever `full_duplex` is set to:

1. **Tap** while speaking: playback stops at once, the buffered reply is
   dropped, `interrupt` `then: idle`.
2. **Wake word** while thinking or speaking (detected on the echo-cancelled
   signal): playback stops at once, `interrupt` `then: listening`, and the mic
   streams the user's new turn.
3. **Open-mic barge-in** (`full_duplex`, default on): the echo-cancelled mic
   keeps streaming while thinking/speaking; when the gateway's VAD hears the
   user talking over the reply it stops generating, sends `audio_clear` and
   `state listening`. The echo canceller is software-only (the speaker
   reference is rebuilt from the samples sent to the amp; there is no hardware
   loopback), so residual echo of the assistant's own voice can trigger the
   gateway's VAD. If it does on a unit, send `config` `full_duplex: false`.

```
                 wake / tap (wake)
          +-------------------------------+
          |                               v
       +------+  cancel / listen_end  +-----------+
  ---> | idle |<----------------------| listening |<---------------------------+
       +------+                       +-----------+                            |
          ^  ^                            | gateway VAD: end of speech         | interrupt (wake word)
          |  | cancel (tap)               v                                    | audio_clear (gateway barge-in)
          |  +-------------------- +----------+                                | playback_done (follow_up)
          |                        | thinking |                                |
          |                        +----------+                                |
          | interrupt (tap)             | first reply audio                    |
          | playback_done, no follow-up v                                      |
          +------------------------ +----------+ ------------------------------+
                                    | speaking |
                                    +----------+
       any state --(gateway fault)--> error --(next state message)--> ...
       socket lost: device flushes playback, amp off, state = idle, LED "connecting"
```

## Device link states (local, not sent)

booting → (no credentials: provisioning needed) → connecting to Wi-Fi →
connecting to gateway → ready. On any loss the device goes back to the matching
"connecting" state and retries forever with exponential backoff (1 s doubling to
60 s, half of each delay randomised), reset after a session that reached
`welcome`.

## Keepalive and timeouts

- Device sends `{"type":"ping","id":n}` every 15 s; the gateway should answer
  `pong` with the same id.
- If the device receives nothing at all for 45 s, or the WebSocket ping/pong
  fails for 20 s, it drops the socket and reconnects.
- A gateway should consider a device gone if it receives nothing (mic audio,
  ping, WebSocket ping) for 30 s.

## Versioning

`hello.protocol` is 2. Additive changes (new optional fields or message types)
keep the number; anything else increments it, and a gateway that does not
support the device's version should send `error` with code
`unsupported_protocol` and close.

Changes from version 1: the `button` message and capability are gone (no
mechanical button); new `wake`, `interrupt`, `cancel`, `listen_end`;
`playback_done` gained `follow_up` and `turn`; `state` and `audio_start` take
an optional `turn`; uplink audio is always 16 kHz and independent of the
playback `sample_rate`; `hello` gained `uplink_rate`, `wake_word`,
`follow_up_ms`, `turn`; `config` gained `follow_up_ms`; `full_duplex` now
defaults to on; device → gateway text limit raised from 384 to 512 bytes;
`mic_mute.source` is `touch` instead of `button`.

Additive changes since (still version 2, round board): device → gateway
`volume` message; `hello.mics`; capabilities `volume_touch` and `led_ring`
(`led` is gone: the single status LED became a 12-LED ring).
