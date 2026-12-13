# Next steps

Goal: control the focus motor from an Android phone, without the gimbal.

```txt
Android app -> Bluetooth LE -> ESP32 -> CAN transceiver -> focus motor
```

See [protocol.md](protocol.md) for what is already known.

## Test at home: motor on a PC

The motor's LED turns red when it is connected to a PC, so 5 V is enough to power at least part of it. This test shows whether it also starts its CAN bus without the gimbal. It only needs the logic analyzer and the USB-C breakout.

**Keep the gimbal disconnected.** It may put out more than 5 V.

- [ ] Take the motor off the lens.
- [ ] Connect the analyzer's ground, CH3 and CH10 as in the earlier captures, and preferably CH2 and CH11.
- [ ] Use the same threshold as for `10 MHz 16 Chan Boot.sr`, not 0.4 V, and at least 10 MHz.
- [ ] Start recording, then connect the motor to the PC through the breakout. Record a few seconds.

| Result                                     | Meaning                                                                                     |
|--------------------------------------------|---------------------------------------------------------------------------------------------|
| A burst every 125 µs that does not stop    | The motor starts without the gimbal and waits for another device to acknowledge its frame   |
| Other activity                             | It is running, but the signal may be distorted                                              |
| Nothing                                    | Inconclusive. It may need a signal from the gimbal, or the PC's USB port disturbs the lines |

The decoder may fail even if the motor works, because the gimbal might provide part of the bus termination. The 125 µs rhythm is still a strong sign.

If it works, the first ESP32 tests can run on 5 V: acknowledging frames and reading the status. Moving the motor may still need a higher voltage.

## Workshop session

### Bring

- Gimbal (charged), focus motor and original cable
- USB-C probe or breakout
- Lens or other mount with hard stops, not an expensive lens
- Laptop with this repository

### Buy or borrow

- ESP32 board with Bluetooth LE
- 3.3 V CAN transceiver board, for example with an SN65HVD230
- 120 Ω resistor, if the transceiver board has none
- Multimeter and oscilloscope
- Bench power supply with adjustable current limit, at least 3 A

### 1. Gimbal and motor connected, gimbal on

- [ ] Measure VBUS to GND on the gimbal's focus motor port with nothing connected: ______ V
- [ ] Measure VBUS to GND with the motor connected: ______ V
- [ ] Find CANH and CANL with the oscilloscope. They are mirror images around roughly 2.5 V.
- [ ] CANH pin: ______ CANL pin: ______
- [ ] Note the voltage on the other pins, especially CC1, CC2, SBU1 and SBU2.
- [ ] Turn the plug around and check whether the pins change.

### 2. Everything off and disconnected

- [ ] Measure the resistance between CANH and CANL on the motor: ______ Ω

About 120 Ω means the motor has its own termination, so only the ESP32 end needs a 120 Ω resistor. If it is much higher, the bus needs a resistor at both ends.

### 3. Motor alone on the bench supply

- [ ] Set 8 V (DJI documents 7-16 V for use without a gimbal), start with a low current limit, and check polarity.
- [ ] Check CANL with the oscilloscope. A working motor repeats a frame every 125 µs.

If the bus stays silent, the motor may need a signal on one of the other pins noted in step 1.

- [ ] Measure VBUS on the motor's second USB-C port. It probably carries the supply voltage.

DJI's LiDAR manual shows that the motor runs without a gimbal, so this mainly checks the wiring. It does not need an ESP32.

### 4. Motor and ESP32

Connect the grounds of the ESP32 and motor supply. Power the ESP32 from USB, not from the motor supply, and **do not connect the motor's VBUS to the ESP32**. Take the motor off the lens until calibration.

- [ ] Listen at 1 Mbit/s in normal mode, so that the ESP32 acknowledges frames. Expect `55 12 04 c7 bf 3c 00 00` on ID `0x404`.
- [ ] Send speed 0 every 10 ms and check that the motor reports its status on `0x504`.
- [ ] Send a speed of 10 for a short time, then 0. Check the direction and the reported position.
- [ ] Stop sending during a slow move. Does the motor stop by itself? Be ready to cut the power.
- [ ] Try the R SDK's absolute position payload (ID `01`), see [protocol.md](protocol.md#set-speed-gimbal-to-motor-0x503-command-0469).
- [ ] Mount the motor on the lens, then send the calibration command.
- [ ] Move slowly towards a limit. Does the motor stop at the calibrated position?

If the motor ignores commands, add the version exchange first. Replaying the `0x2e1` logs is a last resort, as the motor probably ignores them.

## Can be done before that

- [ ] Export the KingstVIS `.kvdat` captures, especially "boot and zoom", to a format that can be decoded. If the wheel was turned past a limit, they show whether the gimbal keeps sending speed there.
- [ ] Write the ESP32 test firmware for step 4.

## Later

- [ ] ESP32: move to a position using the reported position, with limits and a timeout that stops the motor when the phone disconnects
- [ ] ESP32: Bluetooth LE interface
- [ ] Android app: focus slider, calibration button, stored focus marks
- [ ] Portable power: a USB PD power bank with a trigger board set to 9 V, at least 3 A, feeding one of the motor's USB-C ports. The ESP32 needs its own 5 V.

## Fallbacks

- DJI Focus Pro Grip: users reportedly run this motor from it without a gimbal (from a search summary of [this thread](https://forum.dji.com/thread-305573-1-1.html), not verified).
- DJI LiDAR Range Finder (RS): officially runs this motor without a gimbal. It offers autofocus rather than phone control, but capturing its traffic would show how to replace the gimbal.
- Firmware updates: only worth a look if the motor refuses to respond without the gimbal. They may be encrypted.
