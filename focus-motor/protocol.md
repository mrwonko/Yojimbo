# Focus motor protocol

How the DJI RS 3 gimbal talks to its focus motor, a DJI RS Focus Motor (2022), model FM03, over the USB-C cable, as far as it could be decoded from logic analyzer captures. Nothing here has been tested by driving a motor yet.

Each finding is marked as **confirmed** (checksums or measurements back it up), **likely** (fits the data, but not proven) or **unknown**.

## Summary

- The link is a CAN bus at 1 Mbit/s with 11-bit IDs, not USB. (confirmed)
- The CAN frames carry DUML, DJI's internal packet format. (confirmed)
- The gimbal sends a speed every 10 ms. The motor reports its position about every 100 ms. (confirmed)
- The motor calibrates itself after a single command. (likely)
- DJI documents a setup that runs the motor without a gimbal, see [Running without the gimbal](#running-without-the-gimbal).

## Electrical

CAN is differential, but neither line gets near 0 V:

| Line | Idle   | Active | Seen by a logic analyzer |
|------|--------|--------|--------------------------|
| CANH | ~2.5 V | ~3.5 V | always high              |
| CANL | ~2.5 V | ~1.5 V | a normal signal          |

This is why only one half of each "differential pair" seemed to change. (likely; the voltages are standard CAN values and have not been measured here)

With the threshold at 0.4 V, the CAN signal disappears: no frame can be decoded. The low level is therefore above 0.4 V, which fits CANL and rules out ordinary 0 V logic.

### Pins

Unknown. Measure these before connecting anything. What the captures show, using the corrected channel names:

| Channel | Label   | Behaviour                                                                |
|---------|---------|--------------------------------------------------------------------------|
| CH3     | A7 D-   | CAN signal, decodes cleanly. Probably CANL                               |
| CH10    | B5 CC2  | Same traffic. The motor's frames decode, most of the gimbal's do not     |
| CH11    | B6 D+   | Goes high together with CH3 and stays there. Candidate for CANH          |
| CH2     | A8 SBU1 | Goes high together with CH3 and stays there. Candidate for CANH          |

The captures in `mislabeled/` use the wrong names "B D+" for CH3 and "A8 SBU1" for CH10.

A cable with only VBUS, GND, D+/D- and one of the CC/SBU pairs does not work (see the [log](../log.md)), so the motor needs more than D+/D- and power.

### Power

The voltage that the RS 3 supplies is unknown. A logic capture cannot show it, so it has to be measured. What DJI says about the motor ([store page](https://store.dji.com/product/dji-rs-focus-motor-2022)):

| Property          | Value             |
|-------------------|-------------------|
| Operating voltage | 6-17.6 V          |
| Quiescent current | 50 mA at 5 V      |
| Holding current   | 2.8 A at 8 V      |
| Maximum torque    | 1.0 N·m at 8 V    |
| Maximum speed     | 180 rpm at 8 V    |

The RS 3 has a 7.2 V battery with two cells (about 6-8.4 V), so it may pass on the battery voltage. The quiescent current at 5 V hints that it may start at 5 V and only raise the voltage for the motor. Both are guesses.

A normal 5 V USB port lights the motor's LED, so at least part of its electronics runs on 5 V. The motor therefore does not show up on a PC because it does not speak USB, not because it lacks power. (likely)

**Treat these ports as 7-16 V ports that happen to use a USB-C connector:**

- Do not connect a PC, phone or other USB device to the gimbal's focus motor port, or to the motor while it is powered by the gimbal or an external supply.
- The motor has two USB-C ports. In the setup below, it passes power on from one port to the other, so the free port may carry the full supply voltage.

### Status LED

According to [DJI's support page](https://repair.dji.com/help/content?customId=01700007796&spaceId=17&re=US&lang=en&paperDocType=ARTICLE):

| LED          | Meaning                             | Seen when connected to |
|--------------|-------------------------------------|------------------------|
| Solid green  | Working properly                    | Gimbal                 |
| Solid red    | Problem with the motor's connection | PC                     |
| Blinking red | Abnormal motor status               |                        |

Red on a PC therefore fits a motor that is running but has nobody to talk to. (likely)

### Running without the gimbal

The [manual of the DJI LiDAR Range Finder (RS)](https://www.adorama.com/col/productManuals/DJILIDARRFRS.pdf) (page 9, "Using LiDAR Range Finder Only") describes using the motor without an RS 3 Pro:

1. Calibrate the lens with the gimbal. The lens parameters are stored in the motor.
2. Connect the LiDAR to one USB-C port of the motor.
3. Connect an external 7-16 V supply to the motor's other USB-C port. It powers both devices.
4. Press the LiDAR's function button twice to calibrate the motor.

So the motor can start, calibrate and move without a gimbal, as long as another device sends the commands. Whether the LiDAR uses the same messages as the gimbal is unknown.

## Packet format

One DUML packet is split across consecutive CAN frames with the same ID, up to 8 bytes each. Every packet starts in a new frame. Multi-byte values are little-endian.

| Offset | Size | Field                                                                             |
|--------|------|-----------------------------------------------------------------------------------|
| 0      | 1    | `55`                                                                              |
| 1      | 2    | Low 10 bits: total packet length. Upper 6 bits: version, always 1                 |
| 3      | 1    | CRC-8 of bytes 0-2 (reflected, polynomial `8c`, initial value `77`)               |
| 4      | 1    | Sender                                                                            |
| 5      | 1    | Receiver                                                                          |
| 6      | 2    | Sequence number                                                                   |
| 8      | 1    | Flags: `00` no reply wanted, `40` request, `80` reply (likely)                    |
| 9      | 1    | Command set                                                                       |
| 10     | 1    | Command                                                                           |
| 11     | n    | Payload                                                                           |
| 11+n   | 2    | CRC-16 of everything before it (reflected, polynomial `8408`, initial value `3692`) |

The gimbal's focus control is device `e5`, the motor is `bf`.

## CAN IDs

| ID      | Sender | Content                                                                        |
|---------|--------|--------------------------------------------------------------------------------|
| `0x503` | Gimbal | Everything addressed to the motor, including speed and calibration              |
| `0x504` | Motor  | Status for the gimbal and other devices                                         |
| `0x404` | Motor  | Similar status for device `3c`. First thing sent after power-on                 |
| `0x232` | Motor  | Similar status for devices `32` and `52`                                        |
| `0x201` | Gimbal | Version request to device `32`                                                  |
| `0x2e1` | Gimbal | Diagnostic logs from devices `24` and `44` to `1d`, see below                  |

## Messages

### Set speed (gimbal to motor, `0x503`, command `04/69`)

Payload: `0f 04 08 32`, then a signed 16-bit speed. Sent every 10 ms, including when the speed is 0.

Example with speed 0:

```txt
55 13 04 03 e5 bf 51 00 00 04 69 0f 04 08 32 00 00 27 95
```

Confirmed: the running sum of all speeds predicts the reported position with a correlation of 0.99998. A speed of 1 for one 10 ms step moves the position by about 0.195. Positive speeds increase the position. Speeds between -90 and 77 occur in the capture; the allowed range is unknown.

No command for moving to an absolute position was seen. A controller can do that using the reported position.

The motor may have such a command anyway. The R SDK, which talks to the gimbal, has one with ID `01` and a 16-bit position. Since its calibration payload is identical to the one seen here, the position payload might work in a `04/2f` packet too. (untested)

### Start calibration (gimbal to motor, `0x503`, command `04/2f`)

Payload: `02 00 01`. Seen once.

```txt
55 10 04 56 e5 bf 0c 0d 00 04 2f 02 00 01 4e 69
```

The meaning of `01` as "automatic calibration" is likely: it matches the value listed in [notes on DJI's R SDK](https://neoguer-github-io.pages.dev/build-notes/ronin.html). [Another project](https://github.com/NewDayNaz/DJI-RS-Control) uses the same three bytes `02 00 01` to calibrate the motor through the gimbal.

### Motor status (motor to gimbal, `0x504`, command `04/2f`)

Payload: `09 00`, one byte state, signed 32-bit position, then zeros (15 bytes in total). Sent about every 100 ms.

| State | Meaning (likely)                                |
|-------|-------------------------------------------------|
| 0     | Not ready or not calibrated                     |
| 1     | Calibrating, first phase                        |
| 2     | Calibrating, second phase                       |
| 3     | Calibrated, position is valid                   |

A position of `7fffffff` means it is not known. The R SDK notes give a position range of 0-4095. The captures only cover 2694-3344 after calibration.

### Diagnostic logs (gimbal, `0x2e1`, command `00/f0`)

Three log records every 100 ms, addressed to device `1d`, not to the motor. They are obfuscated, but not encrypted: all 1063 records from the two main captures have a valid checksum. (confirmed)

The payload is `04` followed by one record:

| Offset | Size | Field                                                                  |
|--------|------|------------------------------------------------------------------------|
| 0      | 1    | `55`                                                                   |
| 1      | 1    | Record length                                                          |
| 2      | 2    | Not decoded                                                            |
| 4      | 2    | Record type: `1ff9`, `1ffa` or `1ffb`                                  |
| 6      | 4    | Timestamp, about 10000 per second                                      |
| 10     | n    | Content, each byte XORed with the lowest byte of the timestamp         |
| 10+n   | 2    | CRC-16 as above, calculated over the obfuscated bytes                  |

The content has not been decoded further. It seems to include a millisecond counter and microcontroller memory addresses, so it is probably internal diagnostics that the motor does not need. (likely)

## Sequences

### Power-on

1. The motor repeats the CAN frame `55 12 04 c7 bf 3c 00 00` on `0x404` every 125 µs. Nobody acknowledges it yet, so its CAN controller keeps retrying. This takes 0.2 s in the captures.
2. The gimbal joins the bus, which ends the repetition.
3. The gimbal and motor request each other's version (command `00/01`) and reply.
4. The gimbal starts sending speed 0 every 10 ms, about 30 ms after joining.
5. After about 1.5 s the motor reports state 3 without a new calibration, so it seems to remember the previous one.

### Automatic calibration

| Time    | Event                                                                  |
|---------|------------------------------------------------------------------------|
| 19.55 s | Gimbal sends the calibration command                                   |
| 19.56 s | Motor reports state 1                                                  |
| 22.36 s | Motor reports state 2                                                  |
| 26.28 s | Motor reports state 3                                                  |

All 680 speed commands in that window are 0. So the motor seems to run the sweep and detect the lens limits itself. The only other regular gimbal traffic is the diagnostic logging on `0x2e1`.

## Open questions

- Does the motor accept the gimbal's messages from another device? It does work with DJI's LiDAR instead of a gimbal.
- Does it need the version exchange, or sequential sequence numbers? The `0x2e1` logs are probably not needed.
- Who stops a normal move at the calibrated limits, gimbal or motor? Until this is known, a controller should enforce them itself.
- What happens when speed commands stop arriving? Assume that the motor might keep moving.
- Which pins carry CAN, what does the gimbal supply on VBUS, and does it depend on the connected device?
- Are both of the motor's USB-C ports equivalent?

## Reproducing this

[`decode_capture.py`](decode_capture.py) decodes sigrok `.sr` files and prints a summary, a position timeline or every packet. The captures are in the private submodule `captures/`, because they contain what looks like a device serial number. Its README describes each file. The results above come from these two, both recorded at 10 MHz:

- `10 MHz 16 Chan Boot.sr`: 3932 CAN frames decoded, none bad.
- `mislabeled/10 MHz Boot Calibrate Move Shutdown.sr`: 53658 CAN frames decoded, 46 bad.

About 1500 DUML checksum errors per file are expected. They come from the repeated first frame at power-on.
