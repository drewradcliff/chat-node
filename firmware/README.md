# chat-node firmware

Firmware for the chat-node voice puck: an audio client on an
ESP32-S3-WROOM-1-N16R8. It listens for a wake word **on the device**, streams
the echo-cancelled microphone over one WebSocket to the gateway on the home
LAN, and plays the audio the gateway streams back. The only model on the device
is Espressif's small pre-trained wake word detector (WakeNet) plus the audio
front end (echo cancellation, noise suppression, voice activity detection)
from the esp-sr component. **No speech recognition, cloud model or third-party
API key lives on the device.** The gateway owns the AI connection, tools,
household integrations, device authentication and sessions.

The wire protocol (version 2) is in [PROTOCOL.md](PROTOCOL.md). A bring-up
gateway stub (echo / tone, no AI) is in [`../gateway`](../gateway).

> Status: written against ESP-IDF v5.3 and esp-sr 2.6.2 APIs but **never
> compiled or run on hardware**. Expect fixes at the first build. The touch
> pad, the echo canceller with its software reference, the wake word and the
> conversation flow are all untested; the numbers below (thresholds, delays,
> CPU load) are starting points or Espressif's figures, not measurements on
> this board. What could not be checked is listed under
> [Unverified](#unverified).

## Hardware summary

All pins are defined in one place, [`main/board_pins.h`](main/board_pins.h).

| function | part | port / pins |
|---|---|---|
| Microphone | TDK T3902 (PDM), SELECT = GND | I2S0 PDM RX: clock GPIO11, data GPIO14 |
| Amplifier | MAX98357A → 4 Ω 3 W speaker, 5 V | I2S1 TX: DIN GPIO5, BCLK GPIO6, LRCLK GPIO7; SD_MODE GPIO4 |
| Touch pad | 11 mm round copper pad on the back of the PCB, under the 2.0 mm plastic lid; ground plane behind it | GPIO8 = touch channel 8 |
| Status LED | SK6812MINI-E via 74AHCT1G125 | GPIO16 (RMT) |
| USB | native USB-Serial-JTAG | GPIO19 D-, GPIO20 D+ (only console and programming port) |
| BOOT / RESET | development buttons | GPIO0 / EN |
| Spare, unconnected | | GPIO9, 10, 12, 13, 15, 17, 18 |

GPIO35/36/37 belong to the octal PSRAM. UART0 (GPIO43/44) is not brought out:
the native USB port is the only console. GPIO15 carried the mechanical key
switch, which was removed from the board on 2026-12-06; it is now spare.

Notes that affect firmware and bring-up:

- **Amplifier supply:** the MAX98357A has one 10 µF + 100 nF at its supply and
  sits behind a 2 A resettable fuse on USB 5 V. A 3 W peak into 4 Ω can pull
  close to 1 A from 5 V, more than a 500 mA USB port can give, so the
  firmware caps output at **−6 dBFS peak** at volume 100
  (`CONFIG_CHAT_NODE_OUTPUT_CEILING_DB`). After a brown-out reset it lowers the
  cap another 6 dB until the next normal boot and reports
  `reset_reason: "brownout"` to the gateway. With little bulk capacitance at
  the amp, check loud low-frequency content on the weakest supply you intend
  to support before raising the ceiling.
- **Amplifier gain** is set in hardware: 9 dB as built. Fitting R6 gives
  15 dB. If you fit R6, lower the ceiling by 6 dB to keep the same maximum
  speaker power. Volume is digital (0–100, 40 dB range).
- **SD_MODE (GPIO4)** has the amp's internal 100 kΩ pull-down, so the amp stays
  off through reset and boot. Firmware drives it high only while audio is
  playing (and during the jitter-buffer prebuffer), and low again after 500 ms
  of silence.
- **GPIO0 (BOOT)** has no external pull-up, only the chip's own (as on
  Espressif's ESP32-S3-DevKitC-1). Firmware never touches GPIO0.
- **RESET and BOOT buttons** are on the component side of the board and can be
  reached once the enclosure base is removed.
- **Microphone:** the T3902 is a PDM microphone: one clock line, one data
  line. The ESP32-S3 can receive PDM only on I2S0 and converts it to 16-bit
  PCM itself. The firmware clocks the mic at 3.072 MHz (48 kHz × 64, inside
  its 1.0–3.3 MHz standard mode) and decimates to 16 kHz, the rate of the
  audio front end. The first 100 ms after the clock starts are discarded. The
  data line has no pull resistor, as the datasheet asks.
- **One microphone, no hardware echo loopback.** The echo canceller's
  reference is rebuilt in software from the samples sent to the amp (see
  [Echo cancellation](#echo-cancellation-software-reference)).
- **Touch pad:** read with the ESP32-S3 touch sensor. The Class-D amp and the
  speaker leads sit under the board, so the firmware filters (hardware denoise
  channel and smoothing, a 5-sample median, hysteresis, 40 ms debounce) and
  re-baselines a "touch" that lasts 30 s (wet lid, object resting on it).

## Build

Requires ESP-IDF **v5.3 or newer** (`idf.py --version`). The managed components
download on the first build: `espressif/esp_websocket_client`,
`espressif/led_strip` 2.x and `espressif/esp-sr` 2.6.x (which brings
`espressif/esp-dl`, `dl_fft` and `cjson`).

```sh
cd firmware
idf.py set-target esp32s3      # once; sdkconfig.defaults already selects it
idf.py build
```

Settings are under `idf.py menuconfig` → **chat-node**: audio (playback rate,
mic gain, jitter buffer, volume and ceiling, open-mic barge-in), **Audio front
end** (wake word, AEC type, NS, echo reference delay), **Conversation**
(follow-up window, local timeouts), **Touch pad** (threshold, debounce,
gesture times), LED brightness, network. Models are chosen with the wake word
setting; esp-sr's own menu (**ESP Speech Recognition**) holds the VAD and NS
model choice, set in `sdkconfig.defaults` (vadnet1_medium, WebRTC NS, no
MultiNet).

### Wake words

The default is **"Jarvis"** (`wn9_jarvis_tts`). esp-sr 2.6.2 has no "Hi,
Jarvis" model. The chat-node menu offers these:

| menu entry | model | notes |
|---|---|---|
| Jarvis (default) | `wn9_jarvis_tts` | WakeNet9l, trained on synthetic speech |
| Computer | `wn9_computer_tts` | synthetic speech; a common word, expect more false wakes in conversation |
| Hi,ESP | `wn9_hiesp` | WakeNet9 trained on recorded speech: Espressif's best-tested English word |
| Hi,ESP (wn10) | `wn10_hiesp` | newer WakeNet10, larger (≈1 MB) |
| Hey,Willow | `wn9_heywillow_tts` | synthetic speech |
| Other | any name below | enable the model yourself under ESP Speech Recognition → Load Multiple Wake Words |

Every English (Latin-script) WakeNet9/9l/10 model esp-sr 2.6.2 ships for the
S3 (from its `wakeword_list.md` and `Kconfig.projbuild`): Alexa (`wn9_alexa`,
`wn10_alexa`), Astrolabe, BlueChip, Computer, Hey Ily, Hey Ivy, Hey Kira,
Hey Printer, Hey Wanda, Hey Willow, Hi Andy, Hi ESP (`wn9_hiesp`,
`wn10_hiesp`), Hi Fairy, Hi Jason, Hi Jolly, Hi Joy, Hi M Five, Hi Stack Chan
(`wn9l_histackchan_tts3`), Hi Telly, Jarvis, Mycroft, Sophia (`wn9_sophia_tts`,
`wn10_sophia`), Hey Gigi (`wn9l_heygigi`), Hey Buddy, Hey Hermes, Hey Nova,
Hey Pamet, Hi/Hey Muse, Mosaico, DeepSeek; and "ESP" greetings in other
languages (Hallo, Hola, Bonjour, Olá, Привет). Espressif notes that models
trained on synthetic speech (`_tts` names) are not guaranteed to generalise:
try the word in the real room before settling on it. Custom words need
Espressif's paid training service.

### Flash layout

`partitions.csv` (16 MB): NVS, `nvs_keys`, two 6 MB OTA app slots, core dump,
and a 3.8 MB `model` partition (type data/spiffs, label `model`) at 0xC30000
that esp-sr's build packs (`srmodels.bin`) and `idf.py flash` writes. The
default models (one WakeNet9 + vadnet1_medium) take well under 1 MB.
`idf.py app-flash` skips the model partition: after changing the wake word,
run `idf.py flash`. Without the model partition the firmware still runs, with
no wake word and no echo cancellation (`status` says so, and `hello` omits the
`aec` and `wake_word` capabilities). **OTA updating is not implemented yet**;
when it is, model changes will need their own update path, because OTA only
replaces the app slot.

## Flash over the native USB port

Connect USB-C. The board enumerates as "USB JTAG/serial debug unit"
(`/dev/cu.usbmodem*` on macOS, `/dev/ttyACM*` on Linux, a COM port on Windows).

```sh
idf.py -p /dev/cu.usbmodemXXXX flash monitor
```

esptool resets the S3 into the bootloader over USB on its own. If that fails
(the firmware crashed early, the port disappeared, or the chip is in a reset
loop), enter the ROM bootloader by hand. With the enclosure base removed:

1. hold **BOOT**,
2. press and release **RESET**,
3. release **BOOT**,
4. run `idf.py -p <port> flash` (the port name can change in download mode),
5. press **RESET** to start the new firmware if it does not start by itself.

`idf.py monitor` (exit with Ctrl-]) shows logs and the `chat-node>` console
prompt. Logs and the console share the port, so log lines can land in the
middle of what you type; that does not affect the command.


## Provisioning (USB console)

Credentials, the gateway URL, the token and the pinned certificate are stored
in NVS on the device, never in this source tree.

```
chat-node> wifi set "My Network" "my wifi password"
chat-node> gateway set wss://192.168.1.50:8765/ <device-token>
chat-node> gateway cert
Paste the PEM certificate (gateway cert or its CA), then an empty line:
-----BEGIN CERTIFICATE-----
...
-----END CERTIFICATE-----

chat-node> status
```

| command | what it does |
|---|---|
| `wifi set <ssid> <pass>` | save Wi-Fi credentials and connect (use `""` for an open network) |
| `gateway set <url> <token>` | save gateway URL and per-device token, reconnect |
| `gateway cert` / `gateway cert clear` | pin the gateway's certificate (or its CA) by pasting the PEM / remove it |
| `gateway insecure on\|off` | allow `ws://` (development only; off by default) |
| `status` | firmware, link and conversation state, audio, front end, echo reference, touch, Wi-Fi, gateway, heap |
| `volume [0-100]` | show or set speaker volume (saved) |
| `mute [on\|off]` | show or set local mic mute (saved) |
| `duplex [on\|off]` | open-mic barge-in streaming (not saved; the gateway can set it too) |
| `tap` | simulate a tap on the touch pad |
| `touch [seconds]` | touch readings 10 times a second, for tuning |
| `touch thresh <per-mille>\|default [save]` | touch threshold above the baseline (2–500 ‰) |
| `touch rebaseline` | take the current reading as the untouched baseline |
| `wake` / `wake threshold <0.4-0.9999>\|default` | wake word status / detection threshold (not saved) |
| `aec` | echo reference status (locked, offset, trim, re-locks, gaps) |
| `aec delay <us>\|default [save]` | echo reference delay trim |
| `aec cal` | play a noise burst, measure the echo delay and the echo reduction |
| `factory-reset yes` | erase all stored credentials and settings, reboot |
| `reboot` | restart |
| `tone <hz> <ms>` | speaker test |
| `miclevel [seconds]` | raw mic RMS/peak and AFE output level, 10 lines per second |
| `loopback <seconds>` | record then play back locally, no network |

- The token is sent only in the `Authorization: Bearer` header of the
  WebSocket upgrade and is never printed by `status`.
- `wss://` is required unless `gateway insecure on` is set. With a pinned
  certificate the device trusts only that certificate (or CA). Without one, it
  falls back to the public CA bundle, which only suits a gateway with a
  publicly issued certificate.
- The certificate's subjectAltName must match the host in the URL (IP or
  name). [`../gateway/README.md`](../gateway/README.md) has the `openssl`
  command.

BLE provisioning is **not implemented**; the USB console is the provisioning
method.

## Using it

| you do | idle | listening | thinking | speaking |
|---|---|---|---|---|
| say the wake word | start a turn (`wake`) | — | interrupt, listen (`interrupt`) | stop the reply at once, listen (`interrupt`) |
| tap | start a turn (`wake`) | cancel → idle (`cancel`) | cancel → idle (`cancel`) | stop the reply at once → idle (`interrupt`) |
| talk over the reply | — | — | — | the gateway may stop it (open-mic barge-in, `full_duplex`) |
| hold 1.5 s, release | toggle mic mute (LED turns white at 1.5 s: release now) | same | same | same |
| hold 10 s, release within 5 s | factory reset of stored credentials | same | same | same |

- A tap is a touch shorter than 0.6 s, reported on release. Touches between
  0.6 and 1.5 s do nothing.
- **Mute** (LED solid red): the wake word is off and no audio leaves the
  device. Taps are ignored too, until you unmute (hold 1.5 s again).
- After a reply, the LED breathes blue for 8 s: just speak to follow up,
  without the wake word.
- **Factory reset:** keep touching; at 5 s the LED strobes white, at 10 s it
  strobes red. Release within the next 5 s to erase Wi-Fi, gateway, token,
  certificate and settings; the device reboots into provisioning (orange
  blink). Releasing before 10 s cancels. Unlike the old button (which reset
  while still held at 10 s), the reset happens **on release**, so a cup or a
  wet cloth resting on the lid can never erase the device; a touch that lasts
  30 s is treated as an object and the pad re-baselines.

## Bring-up tests, in order

Each step uses only what the steps before it proved. Steps 1–8 need no network.

1. **USB and boot.** `idf.py monitor`, press RESET. Expect the boot log, then
   `chat-node 0.2.0, reset reason: ...`, the device id, the esp-sr model list
   (`model in flash: wn9_jarvis_tts`, `vadnet1_medium`), the AFE configuration
   and pipeline (see step 7), `AFE ready: feed ... fetch ...`, and the
   `chat-node>` prompt. `status` should show PSRAM free ≈ 8 MB minus about
   1.5 MB (playback buffer and the AFE).
2. **LED.** At boot the LED is white, then blinks orange (no Wi-Fi stored).
   `mute on` → solid red; `mute off` → orange blink again. Check the colours
   read correctly through the cap (red is not green: GRB order) and the
   brightness is comfortable (`CONFIG_CHAT_NODE_LED_BRIGHTNESS`, default
   48/255). The full table is in `main/led.c`.
3. **Touch pad.** See [Touch tuning](#touch-tuning) first. Then each gesture
   logs a line: a tap logs `touch down` and `touch tap 150 ms`; holding logs
   `hold_armed` at 1.5 s (LED white) and `hold` on release (mute toggles,
   LED red / back); holding 5 s logs `reset_warning` (LED strobes white) and
   10 s `reset_armed` (LED strobes red): **lift your finger before 10 s**
   unless you want a factory reset. Check that one tap never logs two taps,
   and that playing `tone 150 3000` at volume 100 logs no touches.
4. **Speaker.** `volume 30`, then `tone 440 1000`, `tone 1000 500`,
   `tone 200 2000`. Expect a clean tone with no click when the amp switches on
   or off (it switches off 0.5 s after the tone). Then `volume 100` and
   `tone 150 3000` on the weakest USB supply you have: the device must not
   reset. If `status` later shows `last reset: brownout`, the supply is too weak.
5. **Microphone.** `miclevel 10`. A quiet room should read around −70 to −55 dBFS
   RMS; talking at 30 cm, around −35 to −20 dBFS; a clap near the mic peaks
   near 0 dBFS. Silence reading −96 dBFS means no data (check the clock and data
   lines and that the T3902 is powered). Silence, noise or a steady reading
   near full scale with the wiring good means the wrong clock half: change
   `MIC_PDM_SLOT` in `main/board_pins.h` to `I2S_PDM_SLOT_LEFT` and rebuild.
   The level out of the chip's PDM filter is not known yet, so expect to tune
   the gain (`CONFIG_CHAT_NODE_MIC_GAIN_SHIFT`, 6 dB per step; the gateway can
   also set `mic_gain_shift`). Speech should peak around −10 dBFS at 1 m for
   the wake word to work well. The `afe` column is the front end's output and
   should follow the raw level; `speech` shows its VAD.
6. **Local loopback.** `loopback 3`, speak during the 3 s, then hear it back.
   It should be clear, at the right pitch (a wrong pitch means a sample-rate
   mismatch) and without crackle.
7. **Echo canceller.** `aec` should say `locked` a second after boot, with
   no growing `gaps` or `re-locks` (one re-lock after a playback rate change is
   normal). Then follow [AEC delay calibration](#aec-delay-calibration). Check
   at boot that the printed pipeline includes `AEC(FD_LOW_COST)`, `VAD` and
   `WakeNet(wn9_jarvis_tts)`, and note whether `NS` is there.
8. **Wake word, local.** `wake` shows the word. Say it from 1 m and 3 m, a few
   times each: every detection logs `wake word "Jarvis"` (and `wake ...
   ignored: not connected` until there is a gateway). Then play `tone 300 5000`
   at volume 70 and say the word over it: it should still be detected
   (that is the echo-cancelled path). Count false wakes over an hour of
   normal talk or TV; raise `wake threshold` if there are any.
9. **Wi-Fi.** `wifi set ...`. The LED blinks blue while connecting and turns
   yellow-blinking (connecting to the gateway) or orange (no gateway stored)
   once it has an IP. `status` shows the IP and RSSI.
10. **Gateway stub, echo.** Start `../gateway/gateway.py` (see its README),
    then `gateway set ...`. The LED turns dim green (idle). Say the wake word
    (or tap) and speak: blue (listening). Stop talking: after the stub's
    0.8 s of silence, purple (thinking), then cyan (speaking) while your words
    play back, then breathing blue for 8 s (follow-up), then green. With
    `--record-dir` the stub saves each turn (16 kHz, echo-cancelled) as a WAV.
11. **Interruptions.** During the echo playback: (a) tap: playback stops at
    once, LED green, the stub logs `interrupt` `then: idle`; (b) say the wake
    word: playback stops, LED blue, `interrupt` `then: listening`; (c) just
    talk over it: the stub (barge-in on by default) logs `barge-in`, sends
    `audio_clear`, LED blue. If (c) fires on its own, without anyone talking,
    the residual echo is too loud: re-run the AEC calibration, lower the
    volume or run the stub with `--full-duplex off`; (a) and (b) must work
    either way.
12. **Resilience.** Stop the stub during playback: the audio stops, the amp
    switches off, the LED blinks yellow, and the device reconnects when the
    stub is back (retries 1 s, 2 s, 4 s ... up to 60 s, with jitter). Turn the
    access point off and on: same, with blue blinking. Hold the pad 1.5 s and
    release while listening: the LED turns red, the stub logs `mic_mute` and
    `listen_end` `muted`; no more audio arrives until you unmute.
13. **TLS.** Switch the stub to `--cert/--key`, pin the cert with
    `gateway cert`, `gateway insecure off`, `gateway set wss://...`.

### Touch tuning

Through 2 mm of plastic the change from a finger is small, and nobody has
measured it on this board yet. Do this with the device in its enclosure, lid
on, on the USB supply it will use:

1. `touch 20` and don't touch anything for 5 s. Note `base` and the `noise`
   column (peak-to-peak over 1 s, in per mille of the baseline).
2. Keep printing and rest a fingertip lightly on the lid over the pad, then
   press normally, then hover 5 mm above it. Note `d` (change from baseline,
   per mille) for each.
3. `volume 100`, `tone 150 8000`, then at once `touch 6` (`tone` returns
   while the tone plays) and watch `noise` and `d`: this is the amp's
   interference.
4. Pick a threshold about halfway between the worst noise (with the amp
   playing) and a light touch, at least 3× the noise. `touch thresh <n>` to
   try it, `touch thresh <n> save` to keep it on this unit;
   `CONFIG_CHAT_NODE_TOUCH_THRESHOLD_PERMILLE` (default 20 = 2 %) for all
   units. Release happens at 60 % of the threshold (hysteresis).
5. If a light touch is below 3× the noise, the pad needs hardware attention
   (pad size, lid thickness, ground plane, distance to the amp leads) more
   than firmware.

The baseline follows slow changes (20 s time constant upward, fast downward)
only while untouched. `touch rebaseline` takes a new one by hand.

### AEC delay calibration

The firmware works out most of the reference delay itself (see
[Echo cancellation](#echo-cancellation-software-reference)); what's left is a
fixed trim for the parts it can't see (the chip's PDM filter, the amp's
filter, the 1–2 cm of air). To measure it, in a quiet room, idle, enclosure
closed:

1. `volume 70`, `aec cal`. The device plays 1.5 s of white noise and prints:
   - the mic and reference levels during the burst (the mic should be well
     above the room noise),
   - `echo arrives N us after the aligned reference` and a correlation
     (above ~0.5 is a clean measurement; below 0.2 the result is ignored),
   - the echo reduction from raw mic to AFE output.
2. Apply the suggested `aec delay <us> save` (it aims for the reference
   leading the echo by 0.5 ms: the canceller's filter is causal, so a
   reference that arrives after the echo cannot be cancelled) and run
   `aec cal` again: the lag should now be about +500 us.
3. Repeat at each playback rate the gateway uses (`config sample_rate`), since
   the DMA queue differs: if the trims differ by more than ~0.5 ms, note it
   (the trim is one value for all rates today).
4. A good echo reduction on white noise right after silence is 15–25 dB (the
   adaptive filter has only 1.5 s to converge, so speech in a real turn
   should do better). Under 10 dB after calibration: check `aec` for gaps,
   try `CONFIG_CHAT_NODE_AFE_HIGH_PERF`, and lower the volume ceiling; and
   keep open-mic barge-in off for this unit (`--full-duplex off` on the stub,
   `config full_duplex:false` on the real gateway).

The default trim (`CONFIG_CHAT_NODE_AEC_REF_DELAY_US`) is 1000 us, a guess.

## Software structure

All sources are in `main/`. Each module owns its tasks and buffers:

| module | owns | role |
|---|---|---|
| `audio_in` | I2S0, task `audio_in` (core 1, prio 18, 8 KB), uplink message buffer (PSRAM) | 48 kHz capture → DC-blocking high-pass → FIR decimation to 16 kHz → gain; fetches the echo reference; feeds the AFE (the AEC runs here); level meter; local captures |
| `aec_ref` | reference ring (16 k samples, PSRAM) | rebuilds the speaker signal at 16 kHz from what `audio_out` writes, and lines it up with the mic |
| `front_end` | esp-sr AFE instance, task `afe` (core 1, prio 17) | VAD and WakeNet on the AEC output; wake word events; re-blocks the output into 20 ms uplink frames |
| `audio_out` | I2S1, amp SD pin, task `audio_out` (core 1, prio 19), playback ring buffer (PSRAM, 512 KiB) | jitter buffer, underrun fades, volume and ceiling, start/end/clear markers, local interrupt (drop the rest of a stream), amp power, echo-reference tap |
| `conversation` | task `conv` (core 0, prio 9), event queue | the only writer of the conversation state: gateway `state`, wake word, tap, end of playback, follow-up window, local timeouts, turn counter |
| `ws_client` | task `ws_sup` (connect / keepalive / backoff), task `ws_tx` (only sender), control queue | one WebSocket; received binary → `audio_out`, text → `protocol` |
| `net` | Wi-Fi station, retry timer | connect and reconnect forever with backoff and jitter |
| `protocol` | — | JSON parse/build per PROTOCOL.md |
| `app_state` | atomics | link state, conversation state, mute, full duplex, playback rate, turn; decides when mic audio may leave and which LED state shows |
| `touch` | touch sensor (legacy driver), task `touch` (10 ms poll) | filtering, baseline, debounce, tap / hold / factory-reset gestures |
| `led` | RMT LED strip, task `led` (50 Hz) | one table of colours and animations |
| `storage` | NVS namespace `chatnode` | credentials, gateway, cert, volume, mute, touch threshold, AEC trim |
| `console_cmds` | esp_console REPL on USB-Serial-JTAG | provisioning, bring-up and tuning commands |
| `pcm_capture` | — | one-shot local recordings for `loopback` and `aec cal` |
| `main.c` | — | start-up order, touch gestures, mute and factory reset |

Audio paths never wait on the network. Uplink frames are posted to a message
buffer without blocking (a frame is dropped and counted if it is full). The
playback task only reads from its ring buffer. Nothing allocates memory per
frame. The tasks that must keep running (`audio_in`, `afe`, `audio_out`,
`ws_tx`) are on the task watchdog (5 s, then reboot). Wi-Fi power save is off
(`WIFI_PS_NONE`) for latency.

**Privacy / mic gating:** uplink audio leaves the device only when the link is
ready, the mic is not muted, and the conversation is `listening` (or, with
`full_duplex`, `thinking`/`speaking`). While idle the AFE and the wake word run
locally and every output frame is dropped at `audio_in_send_uplink()`.
Muting bumps an epoch, so frames already queued are dropped too, and turns the
wake word off.

### Audio front end

esp-sr's AFE (`afe_config_init("MR", ...)`: one mic channel, one reference
channel) runs, by default, as `AFE_TYPE_FD` (full-duplex AEC: linear filter
plus non-linear echo suppression) in `AFE_MODE_LOW_COST`, with vadnet1_medium
VAD and the chosen WakeNet. Noise suppression is requested
(`CONFIG_CHAT_NODE_AFE_NS`), but Espressif's documented one-mic pipelines with
WakeNet (types SR and FD) contain no NS stage; only the voice-communication
type has NS, and it has no WakeNet. The AFE may therefore drop NS: the pipeline
line printed at boot shows what runs. AGC is off (the gateway's speech model
gets unprocessed levels).

Feed and fetch: `audio_in` collects 20 ms blocks of interleaved mic +
reference and calls `feed()` whenever an AFE chunk is full (the AEC runs in
that call). The `afe` task calls `fetch()`, which runs VAD and WakeNet, and
splits the output into 320-sample (20 ms) uplink frames.

**Uplink rate:** always 16 kHz, the AFE's output; the gateway's speech model
takes 16 kHz or resamples. Playback stays at the gateway's `sample_rate`
(24 kHz by default). Protocol 2 makes the two independent.

### Echo cancellation: software reference

There is no hardware loopback, so `aec_ref` rebuilds the reference:

- **Source:** after volume, ceiling and fades, each 20 ms frame `audio_out`
  hands to I2S1 (silence included, so the stream is continuous) is
  resampled to 16 kHz (48 kHz: low-pass and ÷3; 24 kHz: ×2, low-pass, ÷3;
  16 kHz: as is) into a 1 s ring.
- **No drift:** I2S0 (mic) and I2S1 (amp) both run from the chip's default
  I2S clock source, derived from the one 40 MHz crystal, so the two sample
  streams cannot drift apart the way two separate clocks would. The fractional
  clock dividers may still leave a fixed rate difference of a few ppm between
  the ports; that is tracked (below).
- **Alignment:** `i2s_channel_write()` blocks until a TX DMA descriptor is
  free (ESP-IDF v5.3 `i2s_common.c`), so when it returns after waiting, the
  frame just written leaves the port one full DMA queue later
  (8 descriptors × 160 frames; 160 divides a 20 ms frame at every playback
  rate, so writes end on descriptor boundaries). Likewise a blocking
  `i2s_channel_read()` returns as the RX descriptor holding its last sample
  fills (6 × 240 frames, 4 per 20 ms read). Each mic block therefore gives an
  estimate of "which reference sample was leaving the speaker when this mic
  sample was taken". The median of 31 estimates (~0.6 s) is locked as the
  offset between the two sample counters; estimates continue, and two
  consecutive medians more than 0.5 ms away re-lock (counted in `aec`).
  A playback rate change or a failed write restarts the lock.
- **Trim:** a fixed delay for what the estimate can't see, measured with
  `aec cal` (above).

### CPU and memory budget

From Espressif's esp-sr benchmark for the ESP32-S3 (one mic + one reference,
vadnet1_medium, wn9_hilexin; 240 MHz; not measured on this board):

| AFE config | internal RAM | PSRAM | feed CPU (1 core) | fetch CPU (1 core) |
|---|---|---|---|---|
| MR, FD, LOW_COST (default) | 60 KB | 778 KB | 12.1 % | 9.8 % |
| MR, FD, HIGH_PERF | 49 KB | 814 KB | 12.5 % | 9.8 % |
| MR, SR, LOW_COST | 60 KB | 740 KB | 8.8 % | 9.8 % |

The default wake word is a WakeNet9**l** model, which Espressif puts at about
1.3× WakeNet9's CPU and memory, so expect the fetch side nearer 13 %. Both
AFE halves run on core 1 (feed inside `audio_in`, fetch in `afe`) with
`audio_out`: roughly 25–30 % of core 1 in total, plus the firmware's own
decimator and reference resampler (two 47-tap FIRs on 320 outputs per 20 ms,
under 1 %). Core 0 keeps Wi-Fi, TLS, the WebSocket, touch and the console.
PSRAM: about 0.8 MB AFE, 512 KiB playback ring, 32 KiB reference ring, ~13 KiB
uplink queue: under 1.5 MB of 8 MB. Internal RAM is the tighter one (AFE
≈60 KB plus Wi-Fi and TLS); `status` prints what's left. Measure on the
device with FreeRTOS run-time stats before adding anything heavy.

## Unverified

ESP-IDF and esp-sr are not installed on the machine this was written on and
nothing has been compiled. What was checked, and how:

- **Checked against source:** the esp-sr 2.6.2 public headers (AFE config
  fields, `afe_config_init`, `esp_afe_handle_from_config`, the
  `esp_afe_sr_iface_t` function table, `afe_fetch_result_t`, `esp_srmodel_*`,
  model prefixes, `AEC_MODE_FD_*`), its `Kconfig.projbuild` (the `SR_WN_*`
  symbols the wake word choice selects, VAD/NS/MultiNet choices), its
  `wakeword_list.md`, its CMake (`model` partition name) and its docs; the
  ESP-IDF v5.3 legacy touch headers for the S3 and the fact that
  `esp_driver_touch_sens` in v5.3 only builds for touch version 3 (ESP32-P4);
  `i2s_channel_write()` in v5.3 `i2s_common.c`. The changed C files pass a host
  `clang -fsyntax-only -Wall` against the real esp-sr and touch headers with
  stubbed ESP-IDF/FreeRTOS headers; that proves the syntax and the esp-sr
  names, not the build.
- **Not verified:**
  - that esp-sr 2.6.2 and its esp-dl 3.3.13 build with ESP-IDF v5.3 (the
    component accepts IDF ≥ 5.0; Espressif's esp-skainet example's defaults
    were generated with v5.3.1; esp-sr's own CI results are for v5.4);
  - that a `select` in chat-node's Kconfig turns on the esp-sr `SR_WN_*`
    model symbols (normal Kconfig behaviour across components);
  - whether `AFE_TYPE_FD` + WakeNet + `ns_init` keeps NS, and whether
    `afe_config_free()` frees the model-name strings (the firmware passes
    copies either way);
  - thread safety of `enable_wakenet` / `set_wakenet_threshold` from the fetch
    task while `feed()` runs in another task (Espressif's examples do the same);
  - the RX side of the I2S timing model, the PDM filter's delay, and the actual
    reference delay; the default trim is a guess;
  - every touch number (threshold, noise, the hardware filter settings, which
    are the driver example's defaults);
  - CPU/RAM figures, which are Espressif's for a different wake word model.

## What to measure first on hardware

1. Boot log: the model list, the AFE pipeline line (is NS in it?), `AFE ready`
   and the free internal RAM in `status` with Wi-Fi and TLS up.
2. Touch: `touch` noise with the amp off and at full volume, and the change
   for a light touch through the lid (Touch tuning).
3. Mic level and gain for the wake word at 1–3 m (`miclevel`).
4. `aec` lock stability over an hour (re-locks, gaps), then `aec cal` lag and
   echo reduction at 24 kHz and 16 kHz playback.
5. Wake word: hit rate at 1 m / 3 m, during playback, and false wakes per
   hour; try Hi,ESP against Jarvis.
6. Whether open-mic barge-in self-triggers on the assistant's own voice with
   a real gateway VAD at normal volume.
7. CPU load per task (FreeRTOS run-time stats) and watchdog margin.

## Securing a deployed unit (not enabled by default)

Flash encryption and NVS encryption are **off** in `sdkconfig.defaults` on
purpose: enabling flash encryption burns eFuses and **cannot be undone**. Do
this only on units that leave your bench, and try the whole procedure on one
sacrificial board first.

**NVS encryption** keeps the Wi-Fi password, token and certificate unreadable
if someone dumps the flash. ESP-IDF v5.x offers two schemes on the S3:

- *Flash-encryption based* (`CONFIG_NVS_ENCRYPTION=y` with
  `CONFIG_NVS_SEC_KEY_PROTECT_USING_FLASH_ENC=y`): the XTS keys live in the
  `nvs_keys` partition, which is already in `partitions.csv` and marked
  `encrypted`. Requires flash encryption.
- *HMAC based* (`CONFIG_NVS_SEC_KEY_PROTECT_USING_HMAC=y` with an eFuse key
  block that has the HMAC_UP purpose): no flash encryption needed, but the
  firmware image itself stays readable.

The firmware needs no code changes: `nvs_flash_init()` sets up encrypted NVS
when these options are on. Existing plaintext NVS becomes unreadable, so
provision the unit again afterwards.

**Flash encryption** (menuconfig → Security features → Enable flash
encryption on boot):

1. Start in **Development** mode. The first boot encrypts the flash in place
   (this takes a while; don't unplug it). Later builds are flashed with
   `idf.py encrypted-flash`.
2. Only when the firmware is final, use **Release** mode. It permanently stops
   plaintext reflashing over USB and may disable JTAG; the device can then only
   be updated by OTA, **which this firmware does not implement yet**. Don't
   use Release mode until OTA exists.
3. Consider Secure Boot v2 as well, so only your signed images run. It is
   also one-way: keep the signing key safe and backed up.

Check the ESP-IDF v5.3 *Security → Flash Encryption* and *NVS Encryption*
guides for the exact eFuses each mode burns before running it on a unit.
