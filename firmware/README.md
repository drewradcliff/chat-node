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

> Status: compiles cleanly with ESP-IDF v5.3.6 and esp-sr 2.6.2 (first build
> 2026-12-09, no warnings in the project's own code; versions pinned in
> `dependencies.lock`) but has **never run on hardware**. The two
> microphones, the three touch pads, the LED ring and its current cap, the
> echo canceller with its software reference, the wake word and the
> conversation flow are all untested; the numbers below (thresholds, delays,
> CPU load) are starting points or Espressif's figures, not measurements on
> this board. What could not be checked is listed under
> [Unverified](#unverified).

## Hardware summary

All pins are defined in one place, [`main/board_pins.h`](main/board_pins.h).

| function | part | port / pins |
|---|---|---|
| Microphones | 2 × TDK T3902 (PDM) on one clock and one data line: MK1 SELECT low, MK2 SELECT high | I2S0 PDM RX stereo: data GPIO4, clock GPIO5 |
| Amplifier | MAX98357A → 4 Ω 3 W speaker, 5 V | I2S1 TX: LRCLK GPIO38, BCLK GPIO39, DIN GPIO40; SD_MODE GPIO41 |
| Touch pads | bare copper under 2.4 mm of black nylon: centre, volume down (left), volume up (right) | GPIO12 / GPIO8 / GPIO1 = touch channels 12 / 8 / 1 |
| LED ring | 12 × SK6812MINI-E in one chain via 74AHCT1G125, 56 mm circle | GPIO16 (RMT) |
| USB | native USB-Serial-JTAG | GPIO19 D-, GPIO20 D+ (only console and programming port) |
| BOOT / RESET | development buttons | GPIO0 / EN |

Round board, module ESP32-S3-WROOM-1U-N16R8 (external antenna; same chip and
memory as before, nothing changes for firmware). Every other GPIO is
unconnected. GPIO35/36/37 belong to the octal PSRAM. UART0 (GPIO43/44) is not
brought out: the native USB port is the only console.

Geometry (seen from above, USB socket at the back = 12 o'clock):

- **MK1 is on the right, MK2 on the left**, 49 mm apart.
- **LED ring**, chain index → angle clockwise from the socket: 0 → 18°, then
  45, 75, 105, 135, 165, 195, 225, 255, 285, 315, 342°. The table lives only in
  `board_pins.h` (`LED_RING_ANGLES_DEG`); animations use the real angles
  (the gap across the socket is 36°, elsewhere 30°).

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
- **SD_MODE (GPIO41)** has the amp's internal 100 kΩ pull-down, so the amp stays
  off through reset and boot. Firmware drives it high only while audio is
  playing (and during the jitter-buffer prebuffer), and low again after 500 ms
  of silence.
- **GPIO0 (BOOT)** has no external pull-up, only the chip's own (as on
  Espressif's ESP32-S3-DevKitC-1). Firmware never touches GPIO0.
- **RESET and BOOT buttons** are on the component side of the board and can be
  reached once the enclosure base is removed.
- **Microphones:** two PDM mics share one clock and one data line, each
  driving the line on its own half of the clock. ESP-IDF names the halves by
  the SELECT pin: `I2S_PDM_SLOT_LEFT` = SELECT low = MK1,
  `I2S_PDM_SLOT_RIGHT` = SELECT high = MK2. (The previous single-mic code
  used `I2S_PDM_SLOT_RIGHT` for a SELECT-low mic, which by this naming was the
  wrong half.) In stereo mode the S3 delivers the right slot first, so the
  buffer reads MK2, MK1, MK2, ... (`MIC_STEREO_IDX_*` in `board_pins.h`). The
  firmware clocks the mics at 3.072 MHz (48 kHz × 64, inside the T3902's
  1.0–3.3 MHz standard mode) and decimates each to 16 kHz, the rate of the
  audio front end. Both are always captured; the one-microphone build
  (`CONFIG_CHAT_NODE_MICS_1`) simply feeds MK1 only. The first 100 ms after
  the clock starts are discarded.
- **No hardware echo loopback.** The echo canceller's reference is rebuilt in
  software from the samples sent to the amp (see
  [Echo cancellation](#echo-cancellation-software-reference)).
- **Touch pads:** read with the ESP32-S3 touch sensor, each with its own
  baseline and threshold. Noise sources are close: the Class-D amp and speaker
  leads, **the left mic's data line and a 3.3 V trace run under the volume
  pads on the other copper layer, and I2S lines pass 1 mm from the pad
  edges.** The firmware filters (hardware denoise channel and smoothing, a
  5-sample median, hysteresis, 40 ms debounce), lets only the strongest pad
  count when two read touched, and re-baselines a pad "touched" for 30 s (wet
  lid, object resting on it). Measure touch noise with the mic clock running
  (it always is) **and during playback**: see [Touch tuning](#touch-tuning).
- **LED ring power:** 12 LEDs at full white draw about 430 mA, nearly all of a
  500 mA USB port. The firmware estimates each frame's current (12 mA per
  colour channel at full) and scales the frame down to stay under
  **120 mA** (`CONFIG_CHAT_NODE_LED_MAX_MA`), and under **60 mA** while the
  amp is on (`CONFIG_CHAT_NODE_LED_MAX_MA_PLAYING`): the radio's transmit
  bursts (~350 mA peak at 3.3 V) and loud low notes from the amp (a few
  hundred mA peak at 5 V at the −6 dBFS ceiling) already come close to the
  port's limit on their own. The global brightness (48/255) keeps normal
  animations well under the cap; the cap is the guarantee. The LEDs' own idle
  current (not controllable) is not in the estimate. `status` shows the
  estimate and the cap in force.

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
(follow-up window, local timeouts), **Touch pads** (thresholds, debounce,
gesture times, volume step and repeat), **LED ring** (brightness, idle glow,
current caps), network. **Audio front end** also selects two microphones
(default) or one. Models are chosen with the wake word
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
| `volume [0-100]` | show or set speaker volume (saved, reported to the gateway) |
| `mute [on\|off]` | show or set local mic mute (saved) |
| `duplex [on\|off]` | open-mic barge-in streaming (not saved; the gateway can set it too) |
| `tap` | simulate a tap on the centre pad |
| `touch [seconds]` | all three pads, 10 times a second: change from baseline and noise (‰) |
| `touch <centre\|vol-\|vol+> [seconds]` | one pad in detail: raw, smoothed, filtered, baseline, thresholds |
| `touch thresh <pad> <per-mille>\|default [save]` | that pad's threshold above its baseline (2–500 ‰) |
| `touch rebaseline` | take the current readings as the untouched baselines |
| `wake` / `wake threshold <0.4-0.9999>\|default` | wake word status / detection threshold (not saved) |
| `aec` | echo reference status (locked, offset, trim, re-locks, gaps) |
| `aec delay <us>\|default [save]` | echo reference delay trim |
| `aec cal` | play a noise burst, measure the echo delay and the echo reduction |
| `factory-reset yes` | erase all stored credentials and settings, reboot |
| `reboot` | restart |
| `tone <hz> <ms>` | speaker test |
| `miclevel [seconds]` | MK1 and MK2 raw RMS/peak and the AFE output level, 10 lines per second |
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
| tap the centre | start a turn (`wake`) | cancel → idle (`cancel`) | cancel → idle (`cancel`) | stop the reply at once → idle (`interrupt`) |
| talk over the reply | — | — | — | the gateway may stop it (open-mic barge-in, `full_duplex`) |
| hold the centre 1.5 s, release | toggle mic mute (ring turns white at 1.5 s: release now) | same | same | same |
| hold the centre 10 s, release within 5 s | factory reset of stored credentials | same | same | same |
| tap left / right pad | volume −5 / +5 (`volume` to the gateway), arc on the ring | same | same | same |
| hold left / right pad | after 0.5 s, a step every 150 ms | same | same | same |

- A tap is a touch shorter than 0.6 s, reported on release. Touches between
  0.6 and 1.5 s do nothing.
- The volume pads are ignored while the centre pad is touched. If a finger
  covers two pads, only the one reading the stronger touch counts.
- While a volume pad is used, and 1.5 s after, the ring shows the volume as a
  white arc starting at the front (opposite the USB socket) and running
  clockwise; a full ring is 100. The new level is saved when you let go.
- **Ring colours:** idle off; listening blue; follow-up window breathing blue;
  thinking two purple comets; speaking cyan, following the voice; muted red;
  error red blinking; connecting to Wi-Fi a blue comet, to the gateway a
  yellow comet; no credentials orange blinking.
- **Mute** (ring solid red): the wake word is off and no audio leaves the
  device. Taps are ignored too, until you unmute (hold 1.5 s again).
- After a reply, the ring breathes blue for 8 s: just speak to follow up,
  without the wake word.
- **Factory reset:** keep touching the centre; at 5 s the ring strobes white,
  at 10 s it strobes red. Release within the next 5 s to erase Wi-Fi, gateway, token,
  certificate and settings; the device reboots into provisioning (orange
  blink). Releasing before 10 s cancels. Unlike the old button (which reset
  while still held at 10 s), the reset happens **on release**, so a cup or a
  wet cloth resting on the lid can never erase the device; a touch that lasts
  30 s is treated as an object and the pad re-baselines.

## Bring-up tests, in order

Each step uses only what the steps before it proved. Steps 1–8 need no network.

1. **USB and boot.** `idf.py monitor`, press RESET. Expect the boot log, then
   `chat-node 0.3.0, reset reason: ...`, the device id, the esp-sr model list
   (`model in flash: wn9_jarvis_tts`, `vadnet1_medium`), the AFE configuration
   and pipeline (see step 7), `AFE ready (MMR): feed ... x 3 ch ...`, and the
   `chat-node>` prompt. `status` should show PSRAM free ≈ 8 MB minus about
   2 MB (playback buffer and the two-mic AFE).
2. **LED ring.** At boot the ring is white, then blinks orange (no Wi-Fi
   stored). `mute on` → solid red ring; `mute off` → orange blink again.
   Check: all 12 LEDs light (a dead one breaks the chain after it), colours
   read right through the nylon (red is not green: GRB order), and the
   comets (step 9) travel **clockwise** seen from above, starting near the
   socket: if not, the index → angle table in `board_pins.h` is wrong. Check
   brightness (`CONFIG_CHAT_NODE_LED_BRIGHTNESS`, default 48/255) and that
   `status` shows the LED current estimate under the cap. The colour table is
   in `main/led.c`.
3. **Touch pads.** See [Touch tuning](#touch-tuning) first. Then each gesture
   logs a line: a centre tap logs `touch centre down` and `touch centre tap
   150 ms`; holding logs `hold_armed` at 1.5 s (ring white) and `hold` on
   release (mute toggles, ring red / back); holding 5 s logs `reset_warning`
   (ring strobes white) and 10 s `reset_armed` (ring strobes red): **lift your
   finger before 10 s** unless you want a factory reset. Left / right pad
   taps log `vol- vol_step` / `vol+ vol_step` and show the arc; holding
   repeats. Check that one tap never logs two, that touching the centre and
   then sliding onto a volume pad does nothing until you lift and touch
   again, and that `tone 150 3000` at volume 100 logs no touches on any pad.
4. **Speaker.** `volume 30`, then `tone 440 1000`, `tone 1000 500`,
   `tone 200 2000`. Expect a clean tone with no click when the amp switches on
   or off (it switches off 0.5 s after the tone). Then `volume 100` and
   `tone 150 3000` on the weakest USB supply you have: the device must not
   reset. If `status` later shows `last reset: brownout`, the supply is too weak.
5. **Microphones.** `miclevel 10`. Both MK1 and MK2 should read: a quiet room
   around −70 to −55 dBFS RMS; talking at 30 cm, around −35 to −20 dBFS; a
   clap peaks near 0 dBFS. Then **check which is which**: scratch lightly next
   to the right-hand mic port (USB socket at the back) and MK1 should jump
   by 10 dB or more over MK2; then the left one for MK2. If they are swapped,
   swap `MIC_STEREO_IDX_MK1` / `_MK2` in `main/board_pins.h`. One mic at
   −96 dBFS means no data in its half of the clock (its SELECT strap or its
   power); both at −96 dBFS means no data at all (clock or data line). The
   two should read within a few dB of each other in a diffuse sound; a big
   difference means a blocked port or a bad part.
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
   at boot that the printed pipeline includes `AEC(FD_LOW_COST)`, `SE(BSS)`,
   `VAD` and `WakeNet(wn9_jarvis_tts)` (one-mic build: no `SE`; note whether
   `NS` is there).
8. **Wake word, local.** `wake` shows the word. Say it from 1 m and 3 m, a few
   times each: every detection logs `wake word "Jarvis"` (and `wake ...
   ignored: not connected` until there is a gateway). Then play `tone 300 5000`
   at volume 70 and say the word over it: it should still be detected
   (that is the echo-cancelled path). Count false wakes over an hour of
   normal talk or TV; raise `wake threshold` if there are any. `status`
   shows which separated AFE channel heard the last wake word. Compare hit
   rates against a one-mic build (`CONFIG_CHAT_NODE_MICS_1`) in the same
   spots to see what the second mic is worth.
9. **Wi-Fi.** `wifi set ...`. A blue comet circles while connecting; then a
   yellow comet (connecting to the gateway) or orange blinking (no gateway
   stored) once it has an IP. `status` shows the IP and RSSI.
10. **Gateway stub, echo.** Start `../gateway/gateway.py` (see its README),
    then `gateway set ...`. The ring goes dark (idle). Say the wake word
    (or tap) and speak: blue (listening). Stop talking: after the stub's
    0.8 s of silence, purple comets (thinking), then cyan pulsing with the
    voice (speaking) while your words play back, then breathing blue for 8 s
    (follow-up), then dark. Tap the volume pads: the stub logs
    `device volume now ...`. With
    `--record-dir` the stub saves each turn (16 kHz, echo-cancelled) as a WAV.
11. **Interruptions.** During the echo playback: (a) tap: playback stops at
    once, ring dark, the stub logs `interrupt` `then: idle`; (b) say the wake
    word: playback stops, ring blue, `interrupt` `then: listening`; (c) just
    talk over it: the stub (barge-in on by default) logs `barge-in`, sends
    `audio_clear`, ring blue. If (c) fires on its own, without anyone talking,
    the residual echo is too loud: re-run the AEC calibration, lower the
    volume or run the stub with `--full-duplex off`; (a) and (b) must work
    either way.
12. **Resilience.** Stop the stub during playback: the audio stops, the amp
    switches off, a yellow comet circles, and the device reconnects when the
    stub is back (retries 1 s, 2 s, 4 s ... up to 60 s, with jitter). Turn the
    access point off and on: same, with a blue comet. Hold the centre pad
    1.5 s and release while listening: the ring turns red, the stub logs `mic_mute` and
    `listen_end` `muted`; no more audio arrives until you unmute.
13. **TLS.** Switch the stub to `--cert/--key`, pin the cert with
    `gateway cert`, `gateway insecure off`, `gateway set wss://...`.

### Touch tuning

Through 2.4 mm of nylon the change from a finger is small, and nobody has
measured it on this board yet. The volume pads have the left mic's data line
and a 3.3 V trace under them on the other layer, and I2S lines run 1 mm from
the pad edges, so their noise has to be measured with the mic clock running
(it always is, from boot) **and during playback**. Do this with the device in
its enclosure, lid on, on the USB supply it will use:

1. `touch 20` and don't touch anything for 5 s. Each pad prints
   `d/noise`: change from baseline and peak-to-peak noise over 1 s, both in
   per mille of the baseline.
2. Keep printing and rest a fingertip lightly on each pad in turn, then press
   normally, then hover 5 mm above it. Note `d` for the touched pad **and for
   its neighbours** (a finger on the centre raises the volume pads a little).
3. `volume 100`, `tone 150 8000`, then at once `touch 6` (`tone` returns
   while the tone plays) and watch `noise` and `d` on all three: this is the
   amp's and the I2S lines' interference. Repeat with `loopback 5` while
   talking (both mics and the amp busy).
4. For each pad, pick a threshold about halfway between its worst noise (with
   the amp playing) and a light touch, at least 3× the noise, and above what
   a touch on a neighbouring pad causes. `touch thresh <pad> <n>` to try it
   (`centre`, `vol-`, `vol+`), add `save` to keep it on this unit;
   `CONFIG_CHAT_NODE_TOUCH_THRESHOLD_PERMILLE` (centre) and
   `CONFIG_CHAT_NODE_TOUCH_VOL_THRESHOLD_PERMILLE` (both volume pads), default
   20 = 2 %, for all units. Release happens at 60 % of the threshold.
5. `touch vol- 10` shows one pad in full detail (raw, hardware-smoothed,
   filtered, baseline, on/off thresholds).
6. If a light touch is below 3× the noise on a pad, that pad needs hardware
   attention (the trace under it, distance to the I2S lines, nylon thickness)
   more than firmware.

The baselines follow slow changes (20 s time constant upward, fast downward)
only while a pad is untouched. `touch rebaseline` takes new ones by hand.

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
| `audio_in` | I2S0, task `audio_in` (core 1, prio 18, 8 KB), uplink message buffer (PSRAM) | 48 kHz stereo capture (MK1 + MK2) → DC-blocking high-pass → FIR decimation to 16 kHz → gain, per mic; fetches the echo reference; feeds the AFE (the AEC runs here); level meter; local captures |
| `aec_ref` | reference ring (16 k samples, PSRAM) | rebuilds the speaker signal at 16 kHz from what `audio_out` writes, and lines it up with the mic |
| `front_end` | esp-sr AFE instance, task `afe` (core 1, prio 17) | VAD and WakeNet on the AEC output; wake word events; re-blocks the output into 20 ms uplink frames |
| `audio_out` | I2S1, amp SD pin, task `audio_out` (core 1, prio 19), playback ring buffer (PSRAM, 512 KiB) | jitter buffer, underrun fades, volume and ceiling, start/end/clear markers, local interrupt (drop the rest of a stream), amp power, echo-reference tap |
| `conversation` | task `conv` (core 0, prio 9), event queue | the only writer of the conversation state: gateway `state`, wake word, tap, end of playback, follow-up window, local timeouts, turn counter |
| `ws_client` | task `ws_sup` (connect / keepalive / backoff), task `ws_tx` (only sender), control queue | one WebSocket; received binary → `audio_out`, text → `protocol` |
| `net` | Wi-Fi station, retry timer | connect and reconnect forever with backoff and jitter |
| `protocol` | — | JSON parse/build per PROTOCOL.md |
| `app_state` | atomics | link state, conversation state, mute, full duplex, playback rate, turn; decides when mic audio may leave and which LED state shows |
| `touch` | touch sensor (legacy driver), task `touch` (10 ms poll) | three pads: filtering, per-pad baseline, arbitration, debounce, tap / hold / factory-reset and volume-step gestures |
| `led` | RMT LED strip (12 LEDs), task `led` (50 Hz) | one table of colours and ring animations (by LED angle), volume arc, current cap |
| `storage` | NVS namespace `chatnode` | credentials, gateway, cert, volume, mute, touch thresholds (per pad), AEC trim |
| `console_cmds` | esp_console REPL on USB-Serial-JTAG | provisioning, bring-up and tuning commands |
| `pcm_capture` | — | one-shot local recordings for `loopback` and `aec cal` |
| `main.c` | — | start-up order, touch gestures, volume steps (reported to the gateway), mute and factory reset |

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

esp-sr's AFE takes both mics and the reference: `afe_config_init("MMR", ...)`
(MK1, MK2, playback reference; `"MR"` in the one-mic build). Espressif's
documented pipeline for that input is **AEC (on each mic) → SE (BSS, blind
source separation) → VAD → WakeNet**, with WakeNet watching both separated
channels (`DET_MODE_2CH_95`). The AFE then outputs the channel the wake word
(or the VAD) picked; `status` shows which channel heard the last wake word.
By default it runs as `AFE_TYPE_FD` (full-duplex AEC: linear filter plus
non-linear echo suppression) in `AFE_MODE_LOW_COST`, with vadnet1_medium.
BSS runs in a task esp-sr creates itself; the firmware puts it on core 0
(`CONFIG_CHAT_NODE_AFE_SE_CORE`).

BSS does not need the geometry (it is blind), so the 49 mm spacing and the
left/right placement matter only for interpreting which channel won. Noise
suppression: with two mics, esp-sr's `afe_config_check()` gives BSS priority
over NS (its header says so), so NS is only requested in the one-mic build,
and even there Espressif's one-mic SR/FD pipelines show no NS stage; the
pipeline line printed at boot shows what runs. AGC is off (the gateway's
speech model gets unprocessed levels).

Feed and fetch: `audio_in` collects 20 ms blocks of interleaved mics +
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

From Espressif's esp-sr benchmark for the ESP32-S3 (vadnet1_medium,
wn9_hilexin; 240 MHz; not measured on this board). "MMNR" in their table is
two mics + one reference with an unused channel, the same pipeline as "MMR":

| AFE config | internal RAM | PSRAM | feed CPU (1 core) | fetch CPU (1 core) |
|---|---|---|---|---|
| **MMNR, FD, LOW_COST (default, 2 mics)** | 79 KB | 1192 KB | 29.4 % | 22.9 % |
| MMNR, FD, HIGH_PERF | 68 KB | 1239 KB | 30.4 % | 22.9 % |
| MMNR, SR, LOW_COST | 79 KB | 1154 KB | 23.7 % | 22.9 % |
| MR, FD, LOW_COST (1-mic build) | 60 KB | 778 KB | 12.1 % | 9.8 % |
| MR, SR, LOW_COST | 60 KB | 740 KB | 8.8 % | 9.8 % |

**Two mics cost about +19 KB internal RAM, +0.4 MB PSRAM and +30 % of one
core** (≈52 % against ≈22 %). The default wake word is a WakeNet9**l** model,
which Espressif puts at about 1.3× WakeNet9's cost, so add a few percent to
the fetch side. Placement: feed (the AEC on both mics) runs inside `audio_in`
on core 1, fetch (VAD, WakeNet) in `afe` on core 1, BSS in esp-sr's own task
on core 0. Espressif does not say how the feed/fetch percentages split
between BSS and the rest, so whether core 1 stays comfortably under ~60 %
(with `audio_out` and the firmware's own two-mic decimator, about 1 %) and
core 0 copes with BSS next to Wi-Fi, TLS and the WebSocket must be measured.
If it doesn't fit, `CONFIG_CHAT_NODE_MICS_1` returns to the one-mic load.
PSRAM: about 1.2 MB AFE, 512 KiB playback ring, 32 KiB reference ring, ~13 KiB
uplink queue: under 2 MB of 8 MB. Internal RAM is the tighter one (AFE
≈80 KB plus Wi-Fi and TLS); `status` prints what's left.

## Unverified

The firmware was written without ESP-IDF or esp-sr installed, then compiled
once (ESP-IDF v5.3.6, 2026-12-09): it builds, which proves the API names and
types only. Nothing has run on a board. What was checked before that, and how:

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
  stubbed ESP-IDF/FreeRTOS headers, in both the two-mic and one-mic builds;
  that proves the syntax and the esp-sr names, not the build. Also checked:
  the v5.3 S3 stereo PDM RX slot order and SELECT naming (I2S guide and
  `i2s_types.h`), and that `touch_pad_config()` adds channels to the scan
  mask rather than replacing it (`touch_ll_set_channel_mask` ORs).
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
  - CPU/RAM figures, which are Espressif's for a different wake word model,
    and where esp-sr's BSS task load actually lands;
  - that `"MMR"` is accepted as an input format (the docs and benchmark use
    `"MMNR"`; the parser documents M/R/N per character in any order), that
    `DET_MODE_2CH_95` is right for a WakeNet9l model behind BSS, and that
    esp-sr honours `afe_perferred_core` for the BSS task;
  - the stereo PDM slot order (taken from the ESP-IDF v5.3 I2S guide's S3
    table: right slot first) and which physical mic each slot is;
  - the touch arbitration constants (1.5× hold bonus, 60 % release) and
    whether neighbouring pads couple enough to confuse it;
  - the LED current model (12 mA per channel at 255, linear; idle current not
    counted) and the 60 mA cap during playback, chosen from rough budgets,
    not measurements;
  - that led_strip 2.x drives 12 LEDs over RMT without DMA cleanly next to the
    I2S and touch interrupts.

## What to measure first on hardware

1. Boot log: the model list, the AFE pipeline line (is NS in it?), `AFE ready`
   and the free internal RAM in `status` with Wi-Fi and TLS up.
2. Touch, all three pads: noise with the amp off and at full volume, the
   change for a light touch through 2.4 mm of nylon, and the cross-talk from
   one pad to its neighbours (Touch tuning). The volume pads are the
   suspects (mic data and 3.3 V under them, I2S 1 mm away).
3. Mics: which slot is which (`miclevel` + scratching), both levels, and the
   gain for the wake word at 1–3 m.
4. CPU per task with two mics (FreeRTOS run-time stats), internal RAM left,
   and watchdog margin; fall back to one mic if it's tight.
5. LED ring: actual current at the cap (USB meter, white ring at brightness
   255, then during loud playback) against the firmware's estimate, and
   whether the ring flickers or browns out with the amp at full.
6. `aec` lock stability over an hour (re-locks, gaps), then `aec cal` lag and
   echo reduction at 24 kHz and 16 kHz playback.
7. Wake word: hit rate at 1 m / 3 m, during playback, and false wakes per
   hour, two mics against one; try Hi,ESP against Jarvis.
8. Whether open-mic barge-in self-triggers on the assistant's own voice with
   a real gateway VAD at normal volume.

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
