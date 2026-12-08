"""Measures the host <-> 32 kHz resampler (nitro/lib/resampler.nitro.inc) in the device core
built with -D IDENTITY=1 (the processor replaced by a copy): left = wet (down, then up),
right = the dry path delayed by rs_dry_delay. For sines at each host rate: the wet's gain,
its error against the delayed dry (alignment), and what comes out for inputs above 16 kHz
(must be gone: the core only sees up to 16 kHz).

usage: python3 -I check_resampler.py [--rates 44100,48000,96000]
"""
from __future__ import annotations

import argparse
import struct
import subprocess
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
BUILD = HERE / "build"


def run(cmd):
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode:
        sys.exit(f"{' '.join(map(str, cmd))}\n{r.stdout}{r.stderr}")
    return r.stdout.strip()


def write_wav(path, x, sr):
    data = x.astype("<f4").tobytes()
    ch = x.shape[1]
    hdr = b"RIFF" + struct.pack("<I", 36 + len(data)) + b"WAVEfmt " + struct.pack("<IHHIIHH", 16, 3, ch, sr, sr * 4 * ch, 4 * ch, 32)
    path.write_bytes(hdr + b"data" + struct.pack("<I", len(data)) + data)


def read_wav(path):
    d = path.read_bytes()
    pos, ch = 12, 1
    while pos < len(d):
        tag, size = d[pos:pos + 4], struct.unpack("<I", d[pos + 4:pos + 8])[0]
        if tag == b"fmt ":
            ch = struct.unpack("<H", d[pos + 10:pos + 12])[0]
        if tag == b"data":
            return np.frombuffer(d[pos + 8:pos + 8 + size], "<f4").reshape(-1, ch)
        pos += 8 + size + (size & 1)


def amp(x, f, sr):
    n = np.arange(len(x))
    c = np.exp(-2j * np.pi * f * n / sr)
    w = np.hanning(len(x))
    return 2 * abs(np.sum(x * w * c)) / np.sum(w)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--rates", default="44100,48000,96000")
    args = ap.parse_args()
    src = BUILD / "device_looping_1.nitro"
    run([sys.executable, "-I", str(HERE / "build_nitro.py"), str(HERE / "nitro/device.nitro.in"), str(src), "-D", "IDENTITY=1"])
    worst_pass, worst_stop = 0.0, -999.0
    for sr in map(int, args.rates.split(",")):
        binary = run([sys.executable, "-I", str(HERE / "tools/fx_bench.py"), "build", str(src), "--sr", str(sr)]).splitlines()[-1]
        print(f"-- {sr} Hz")
        for f in [100, 1000, 5000, 10000, 12000, 14000, 15500, 17000, 20000]:
            if f >= sr / 2:
                continue
            n = sr
            t = np.arange(n) / sr
            x = 0.5 * np.sin(2 * np.pi * f * t)
            inp = BUILD / "rs_in.wav"
            write_wav(inp, np.stack([x, x], 1), sr)
            out = BUILD / "rs_out.wav"
            run([binary, "--input", str(inp), "--seconds", repr(n / sr), str(out)])
            y = read_wav(out)
            seg = slice(sr // 4, n - sr // 8)
            wet, dry = y[seg, 0], y[seg, 1]
            g = amp(wet, f, sr) / amp(dry, f, sr)
            err = np.sqrt(np.mean((wet - dry) ** 2) / np.mean(dry ** 2))
            line = f"{f:6d} Hz  gain {20 * np.log10(max(g, 1e-12)):7.2f} dB"
            if f < 16000:
                line += f"  wet - dry {20 * np.log10(max(err, 1e-12)):7.1f} dB"
                if f <= 10000:
                    worst_pass = max(worst_pass, abs(20 * np.log10(g)))
            else:
                worst_stop = max(worst_stop, 20 * np.log10(max(np.sqrt(np.mean(wet ** 2)) / np.sqrt(np.mean(dry ** 2)), 1e-12)))
                line += "  (stop band: total wet level)"
            print(line, flush=True)
    print(f"passband (<= 10 kHz) deviation {worst_pass:.3f} dB, worst level above 16 kHz {worst_stop:.1f} dB")


if __name__ == "__main__":
    main()
