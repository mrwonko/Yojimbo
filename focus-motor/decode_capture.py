"""Decode DUML-over-CAN traffic from a sigrok/PulseView .sr logic capture.

Needs numpy. Usage:

    python decode_capture.py "capture.sr"                 # summary per message type
    python decode_capture.py "capture.sr" --timeline      # state, position and speed
    python decode_capture.py "capture.sr" --dump          # every valid packet
    python decode_capture.py --selftest                   # check the packet encoder

The default channel (3) carries a CANL-like signal in the existing captures.
See protocol.md for what the messages mean.
"""
import argparse
import collections
import re
import struct
import zipfile

import numpy as np

GIMBAL, MOTOR = 0xE5, 0xBF
BITRATE = 1_000_000


# --- sigrok -----------------------------------------------------------------

def load_sr(path):
    """Return (channel names, sample rate, samples as an integer array)."""
    with zipfile.ZipFile(path) as z:
        meta = z.read("metadata").decode()
        names = {int(n) - 1: s.strip() for n, s in re.findall(r"probe(\d+)=(.*)", meta)}
        value, prefix = re.search(r"samplerate=([\d.]+) ([kMG]?)Hz", meta).groups()
        rate = float(value) * {"": 1, "k": 1e3, "M": 1e6, "G": 1e9}[prefix]
        unit = int(re.search(r"unitsize=(\d+)", meta)[1])
        chunks = [n for n in z.namelist() if re.fullmatch(r"logic-1(-\d+)?", n)]
        chunks.sort(key=lambda n: int(n.rsplit("-", 1)[1]))
        raw = b"".join(z.read(n) for n in chunks)
    return names, rate, np.frombuffer(raw, dtype={1: "u1", 2: "<u2"}[unit])


# --- CAN --------------------------------------------------------------------

def crc15(bits):
    crc = 0
    for b in bits:
        feedback = b ^ (crc >> 14)
        crc = (crc << 1) & 0x7FFF
        if feedback:
            crc ^= 0x4599
    return crc


def to_int(bits):
    return int("".join(map(str, bits)), 2)


def parse_can(bits):
    """Destuff and check one standard (11 bit ID) frame. Returns (id, data) or None."""
    out, run, last, need = [], 0, None, None
    for b in bits:
        if run == 5:  # this must be a stuff bit
            if b == last:
                return None
            run, last = 1, b
            continue
        run = run + 1 if b == last else 1
        last = b
        out.append(b)
        if len(out) == 14 and out[13]:
            return None  # extended frames do not occur on this bus
        if len(out) == 19:
            length = 0 if out[12] else min(to_int(out[15:19]), 8)
            need = 19 + 8 * length + 15
        if len(out) == need:
            break
    if need is None or len(out) < need or crc15(out[:-15]) != to_int(out[-15:]):
        return None
    return to_int(out[1:12]), bytes(to_int(out[i:i + 8]) for i in range(19, need - 15, 8))


def can_frames(samples, channel, rate):
    """Return ([(time, id, data)], number of undecodable frames)."""
    level = ((samples >> channel) & 1).astype("i1")
    bit = rate / BITRATE
    edges = []
    for t in (np.flatnonzero(np.diff(level)) + 1).tolist():
        if edges and t - edges[-1] < 0.4 * bit:
            edges.pop()  # glitch
        else:
            edges.append(t)
    edges = np.array(edges, dtype=np.int64)
    if not len(edges):
        return [], 0
    after = level[np.minimum(edges + int(0.4 * bit), len(level) - 1)].tolist()
    edges = edges.tolist()
    frames, bad, i = [], 0, 0
    while i < len(edges) - 1:
        # A frame starts with a dominant (low) bit after an idle bus.
        if after[i] or (i and edges[i] - edges[i - 1] < 9 * bit):
            i += 1
            continue
        start, bits = edges[i], []
        while i < len(edges) - 1:
            n = round((edges[i + 1] - edges[i]) / bit)
            bits += [after[i]] * min(n, 12)
            i += 1
            if n >= 7:
                break
        frame = parse_can(bits)
        if frame:
            frames.append((start / rate, *frame))
        else:
            bad += 1
    return frames, bad


# --- DUML -------------------------------------------------------------------

def crc_reflected(data, crc, poly):
    for byte in data:
        crc ^= byte
        for _ in range(8):
            crc = (crc >> 1) ^ poly if crc & 1 else crc >> 1
    return crc


def crc8(data):
    return crc_reflected(data, 0x77, 0x8C)


def crc16(data):
    return crc_reflected(data, 0x3692, 0x8408)


def build_packet(sender, receiver, seq, flags, cmd_set, cmd_id, payload):
    size = 13 + len(payload)
    head = struct.pack("<BH", 0x55, size | 1 << 10)
    body = head + bytes([crc8(head), sender, receiver]) + struct.pack("<H", seq)
    body += bytes([flags, cmd_set, cmd_id]) + payload
    return body + struct.pack("<H", crc16(body))


Packet = collections.namedtuple("Packet", "time can_id sender receiver seq flags cmd payload raw")


def duml_packets(frames):
    """Reassemble packets per CAN ID. Returns (packets, number of checksum errors)."""
    buffers, started = collections.defaultdict(bytearray), {}
    packets, bad = [], 0
    for time, can_id, data in frames:
        buf = buffers[can_id]
        if not buf:
            started[can_id] = time
        buf += data
        while buf:
            if buf[0] != 0x55:
                del buf[0]
                continue
            if len(buf) < 4:
                break
            size = (buf[1] | buf[2] << 8) & 0x3FF
            if size < 13 or crc8(buf[:3]) != buf[3]:
                del buf[0]
                continue
            if len(buf) < size:
                break
            raw = bytes(buf[:size])
            if crc16(raw[:-2]) == raw[-2] | raw[-1] << 8:
                packets.append(Packet(started[can_id], can_id, raw[4], raw[5],
                                      raw[6] | raw[7] << 8, raw[8], raw[9:11], raw[11:-2], raw))
                del buf[:size]
            else:
                bad += 1
                del buf[0]  # resynchronise on the next header
            started[can_id] = time
    return packets, bad


# --- output -----------------------------------------------------------------

def print_summary(packets):
    groups = collections.defaultdict(list)
    for p in packets:
        groups[p.can_id, p.sender, p.receiver, p.flags, p.cmd, len(p.payload)].append(p)
    for (can_id, snd, rcv, flags, cmd, _), ps in groups.items():
        print(f"{can_id:03x} {snd:02x}>{rcv:02x} flags={flags:02x} cmd={cmd.hex('/')} "
              f"n={len(ps)} t={ps[0].time:.3f}..{ps[-1].time:.3f} "
              f"variants={len({p.payload for p in ps})} first={ps[0].payload.hex(' ')}")


def print_timeline(packets):
    last, total = None, 0
    print("time      state position    sum of speed commands so far")
    for p in packets:
        if (p.sender, p.receiver) == (GIMBAL, MOTOR):
            if p.cmd == b"\x04\x69" and p.payload[:4] == b"\x0f\x04\x08\x32":
                total += struct.unpack("<h", p.payload[4:6])[0]
            elif p.cmd == b"\x04\x2f" and p.payload[:1] == b"\x02":
                print(f"{p.time:8.3f}  calibration command {p.payload.hex(' ')}")
        elif (p.sender, p.receiver) == (MOTOR, GIMBAL):
            if p.cmd == b"\x04\x2f" and p.payload[:2] == b"\x09\x00" and len(p.payload) == 15:
                status = p.payload[2], struct.unpack("<i", p.payload[3:7])[0]
                if status != last:
                    last = status
                    pos = "invalid" if status[1] == 0x7FFFFFFF else status[1]
                    print(f"{p.time:8.3f}  {status[0]:5} {pos!s:>8}    {total}")


def selftest():
    """Rebuild packets that were captured from the real gimbal."""
    move = build_packet(GIMBAL, MOTOR, 0x51, 0, 0x04, 0x69, bytes.fromhex("0f0408320000"))
    assert move == bytes.fromhex("55130403e5bf51000004690f04083200002795"), move.hex(" ")
    calibrate = build_packet(GIMBAL, MOTOR, 0x0D0C, 0, 0x04, 0x2F, bytes.fromhex("020001"))
    assert calibrate == bytes.fromhex("55100456e5bf0c0d00042f0200014e69"), calibrate.hex(" ")
    print("selftest ok")


def main():
    ap = argparse.ArgumentParser(description="Decode DUML-over-CAN from a sigrok .sr capture")
    ap.add_argument("capture", nargs="?")
    ap.add_argument("--channel", type=int, default=3, help="logic analyzer channel (default: 3)")
    ap.add_argument("--timeline", action="store_true", help="motor state, position and speed")
    ap.add_argument("--dump", action="store_true", help="print every valid packet")
    ap.add_argument("--selftest", action="store_true", help="check the packet encoder")
    args = ap.parse_args()
    if args.selftest:
        return selftest()
    if not args.capture:
        ap.error("need a capture file")
    names, rate, samples = load_sr(args.capture)
    frames, bad = can_frames(samples, args.channel, rate)
    packets, bad_packets = duml_packets(frames)
    print(f"channel {args.channel} ({names.get(args.channel)}): {len(frames)} CAN frames ok, {bad} bad; "
          f"{len(packets)} DUML packets ok, {bad_packets} checksum errors")
    if args.timeline:
        print_timeline(packets)
    elif args.dump:
        for p in packets:
            print(f"{p.time:.4f} {p.can_id:03x} {p.raw.hex(' ')}")
    else:
        print_summary(packets)


if __name__ == "__main__":
    main()
