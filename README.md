# chat-node

A small USB-C-powered Wi-Fi voice puck for the kitchen or living room: two microphones, one speaker, a ring
of light and three touch spots on top, no moving parts. It wakes on a spoken wake word (a small local model
on the device), streams microphone audio to a gateway on a Mac mini over a WebSocket and plays what the
gateway streams back. No speech recognition, no AI assistant and no third-party keys live on the device.

| Folder | What is in it |
|---|---|
| `boards/chat-node/` | KiCad project of the round main board (schematic, layout, project library with its own 3D models); `scripts/` holds the export script and the retired generator |
| `mfg/chat-node/` | Generated manufacturing set: Gerbers, drill, BOM, placement, schematic PDF, check reports. Never edit by hand |
| `mech/` | 3D-printed enclosure: FreeCAD scripts, STEP files, renders, fit-check log (`build/assembly.log`) |
| `firmware/` | ESP-IDF firmware and the wire protocol (`PROTOCOL.md`). Compiles; not yet run on hardware |
| `gateway/` | Small Python bring-up server. Not the real gateway, no AI |

## How it is used

- Say the wake word (default "Jarvis"; others are listed in `firmware/README.md`), then talk. The gateway
  decides when you have finished. After an answer the device keeps listening for a follow-up for a few seconds.
- Tap the centre dish: wake without the wake word, or stop the assistant while it is listening or speaking.
- Hold the centre 1.5 s and let go: microphone mute on or off (ring red). While muted the wake word is off too.
- Hold the centre 10 s, then let go while the ring strobes red: erase the stored Wi-Fi and gateway settings.
- Tap or hold "-" and "+": volume. The ring shows the level as an arc.
- Interrupting an answer: tap, say the wake word over it, or (if the echo cancellation is good enough on
  the real unit) just start talking.

## Hardware in brief

- ESP32-S3-WROOM-1U-N16R8 (16 MB flash, 8 MB PSRAM), the external-antenna version: a stick-on 2.4 GHz
  antenna plugs into the module. Native USB for flashing and console.
- Two TDK T3902 PDM microphones, 49 mm apart, on one clock and one data line (MK1 SELECT low, MK2 SELECT high).
- MAX98357A I2S Class-D amplifier into a 40 mm, 4 ohm, 3 W speaker. There is no hardware loopback of the
  speaker signal: the firmware builds the echo reference from the audio it plays.
- Twelve SK6812MINI-E RGB LEDs, reverse mounted on a 56 mm circle, shining up through the board into a
  translucent ring. One 100 nF beside each LED; data through a 74AHCT1G125 level shifter.
- Three capacitive touch pads, bare copper on the BACK of the board under solder mask: 11 mm in the centre,
  10 mm for volume down and up, 16 mm apart. Each has a 1 k series resistor next to the module pin.
- USB-C, 5 V only: 5.1k on each CC pin, 2 A resettable fuse, ESD array on the data lines, 22 ohm series
  resistors at the module's USB pins, 3.3 V LDO. Capacitance on the 5 V rail is 8.3 uF nominal, under the
  10 uF a USB device may present at plug-in.
- Board: a 64 mm disc, 2 layers, all assembled parts on one side. A flat at the back carries the USB-C
  socket; three notches in the rim take the clamp screws (there are no mounting holes). 5 V runs round the
  board as a ring on the back.

The board lies directly under the lid with its component side facing DOWN and its bare back against the lid:
the microphones listen up through holes in the board, the LEDs shine up through slots, and the touch pads
sense a finger through the lid.

| Function | GPIO |
|---|---|
| Mic data / clock (I2S0, PDM, both mics) | 4 / 5 |
| Amp LRCLK / BCLK / DIN / SD_MODE (I2S1) | 38 / 39 / 40 / 41 |
| LED ring data | 16 |
| Touch: centre / volume down / volume up | 12 / 8 / 1 |
| USB D- / D+ | 19 / 20 |
| BOOT button | 0 |

Pins were chosen by where they sit on the round board, to keep clocks and amplifier lines away from the touch
pads. Test pads on the component side: 5V, 3V3, GND, EN, mic data, mic clock, amp DIN.

Seen from above with the USB socket at the back: volume down is left, volume up is right; microphone MK1 is
on the right, MK2 on the left; LED 1 is just right of the socket and the chain runs clockwise.

## Enclosure in brief

A round puck, 71.6 mm in diameter and 29.3 mm tall (33.8 mm standing on its printed feet, about 35.5 mm with
rubber bumpers). Three printed parts, nothing moves:

| Part | Print | What it does |
|---|---|---|
| `shell` | MJF PA12, black | Wall and lid in one piece: ring groove, centre dish and - / + marks, two microphone ports, board clamps, USB-C opening, antenna seat |
| `base` | MJF PA12, black | Holds the speaker cone-down over a grille (three screws with washers), three feet, clicks onto the shell (no screws) |
| `ring` | SLA clear resin, translucent | Light ring over the twelve LEDs, flush with the lid; twist-locks into the lid and is held by the board |

The speaker fires down through the base and the sound leaves sideways under the rim. The whole cavity is the
speaker's back volume.

## Editing the board

Edit `chat-node.kicad_sch` and `chat-node.kicad_pcb` in Backplane's KiCad. Its file format is newer than stock
KiCad 10.0 can open.

- `scripts/export.sh` writes the manufacturing set to `mfg/chat-node/`. It needs the same KiCad version that
  last saved the files as `kicad-cli` on the PATH.
- The generator scripts (`make_sch.py`, `layout.py`, `make_pcb.py`, `build.sh`) built the first, rectangular
  revision and are kept for reference only. They no longer match anything: do not run them.
- The project library (`lib/`) holds the microphone, touch pad, module, USB-C, speaker connector, button and
  amplifier footprints, a few stock passives, and simple 3D models (`lib/3d/`, made by `make_models.py`) for
  the parts KiCad's own library has no model for.
- The LED cut-outs are part of the LED footprints; a custom rule lets their pads sit 0.2 mm from them.

## Parts to buy besides the board and the prints

| Part | Notes |
|---|---|
| Speaker | Same Sky CMS-4017-34SP (40 mm, 4 ohm, 3 W, solder tabs) |
| Speaker lead | 2-pin JST PH plug on about 80 mm of wire, soldered to the speaker tabs |
| Antenna | MyAntenna AIWF022: flexible 40 x 8 mm stick-on 2.4 GHz antenna with a 110 mm U.FL (IPEX 1) lead |
| Screws | 6x M2 x 4 thread-forming pan head, each with a DIN 9021 M2 washer (2.2 x 6 x 0.5 mm): three hold the board, three hold the speaker |
| Speaker gasket | Foam ring, inner 36 / outer 38.8 mm, 1.0 mm thick |
| Microphone gaskets | 2x adhesive foam ring, inner 1.6 / outer 3.6 mm, 0.5 mm thick |
| Feet | 3x stick-on rubber bumpers, 8 mm, about 2.2 mm tall |

## Assembly

1. Solder the JST PH lead to the speaker tabs.
2. Turn the shell upside down. Drop the light ring into its groove from inside (it fits one way only) and
   turn it 2 degrees anticlockwise until its feet catch under the groove floor.
3. Stick the two foam rings into the recesses around the microphone ports.
4. Lower the board in, component side toward you, USB socket toward its opening, notches over the three
   bosses. Fasten it with the three M2 screws and washers.
5. Stick the antenna into its seat on the inside of the wall and plug its lead into the module.
6. Put the foam gasket in the ring on the base and set the speaker on it, cone toward the grille, turned so
   its solder tabs sit in the widest gap between the screw posts. Fasten it with three M2 screws and washers,
   snug only: each washer laps the speaker's rim. Plug the lead into the speaker connector.
7. Push the base on until it clicks, then stick the three bumpers on the feet.

Flashing, provisioning and the bring-up tests (LED ring, touch pads, speaker tone, both microphones, loopback,
wake word, echo cancellation) are in `firmware/README.md`. Pull the base off to reach the buttons: seen from above, BOOT sits under the "+" mark and RESET near the rim
at the front left. Only BOOT is labelled on the board.

## Check before ordering

- Test-print the enclosure first. The points to look at: how evenly the ring glows (twelve point sources
  through 1.5 mm of resin may show as dots), the ring's twist-lock, the base's click-on and pull-off force,
  how the clamp screws hold, lid flatness over the touch pads, and light leaking from the ring groove into
  the microphone ports.
- The clamp bosses (3.6 mm) sit in the board's 2.0 mm-radius notches with 0.2 mm of clearance all round. That
  passes the fit check but is the tightest fit in the enclosure: try it on the test print before ordering.
- The speaker screws' washers lap the speaker's rim by 1.0 mm and pass 0.5 mm from its basket, by the
  datasheet's dimensions. Try this with the real speaker in a printed base before ordering the nylon parts.
- Untested until a real unit exists: touch through 2.1 to 2.5 mm of nylon (the left microphone's data line and
  a 3.3 V trace pass under the volume pads on the other layer), Wi-Fi with the antenna on the curved wall,
  and whether talking over the assistant works without tripping on its own voice.
- The fab's assembly preview: confirm part rotations, above all the module, regulator, amplifier, USB socket,
  the twelve LEDs (reverse mount) and both microphones.
- The firmware compiles (ESP-IDF v5.3.6) but has never run on a board. `firmware/README.md` lists what is
  unverified and what to measure first.
