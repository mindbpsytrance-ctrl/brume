"""Compares two 32-bit float WAVs channel by channel.

usage: python3 -I compare_wav.py REFERENCE.wav TEST.wav [--limit-db -80] [--exact]
Prints, per channel, the peak and RMS of the reference, the peak error, and the
error-to-signal ratio in dB (RMS of the difference over RMS of the reference).
Exit status 1 if any channel's error ratio is above --limit-db, or with --exact if any sample
differs at all (a tiny error can stay far below any dB limit).
"""
from __future__ import annotations

import argparse
import math
import struct
import sys


def read_wav(path):
    data = open(path, "rb").read()
    if data[:4] != b"RIFF" or data[8:12] != b"WAVE":
        sys.exit(f"{path}: not a WAV file")
    pos, channels, fmt, rate, samples = 12, 0, 0, 0, None
    while pos + 8 <= len(data):
        cid, size = data[pos:pos + 4], struct.unpack("<I", data[pos + 4:pos + 8])[0]
        body = data[pos + 8:pos + 8 + size]
        if cid == b"fmt ":
            fmt, channels, rate = struct.unpack("<HHI", body[:8])
        elif cid == b"data":
            if fmt != 3:
                sys.exit(f"{path}: not 32-bit float")
            samples = struct.unpack(f"<{len(body) // 4}f", body)
        pos += 8 + size + (size & 1)
    return rate, [samples[c::channels] for c in range(channels)]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("reference")
    ap.add_argument("test")
    ap.add_argument("--limit-db", type=float, default=-80.0)
    ap.add_argument("--exact", action="store_true")
    args = ap.parse_args()
    rate_a, ref = read_wav(args.reference)
    rate_b, test = read_wav(args.test)
    if rate_a != rate_b or len(ref) != len(test):
        sys.exit(f"format differs: {rate_a} Hz x{len(ref)} vs {rate_b} Hz x{len(test)}")
    worst = -math.inf
    differing = 0
    for c, (a, b) in enumerate(zip(ref, test)):
        n = min(len(a), len(b))
        diff = [a[i] - b[i] for i in range(n)]
        ndiff = sum(1 for i in range(n) if a[i] != b[i])
        differing += ndiff
        peak_err = max((abs(d) for d in diff), default=0.0)
        rms_ref = math.sqrt(sum(v * v for v in a[:n]) / n) if n else 0.0
        rms_err = math.sqrt(sum(d * d for d in diff) / n) if n else 0.0
        ratio = 20 * math.log10(rms_err / rms_ref) if rms_err > 0 and rms_ref > 0 else (-math.inf if rms_err == 0 else math.inf)
        first = next((i for i, d in enumerate(diff) if abs(d) > 1e-4), None)
        worst = max(worst, ratio)
        print(f"  ch{c}: ref peak {max(map(abs, a[:n])):.3f} rms {rms_ref:.3f} | err peak {peak_err:.2e} "
              f"ratio {ratio:7.1f} dB | first >1e-4 at {first} | {ndiff} differ")
    sys.exit(1 if (differing if args.exact else worst > args.limit_db) else 0)


if __name__ == "__main__":
    main()
