"""Listening check of the reverb (and the rest of the wet path) in the device, against the
module's code: the C++ reference at 32 kHz (Clouds' firmware DSP) and the device core at
48 kHz with Nitro's fast-math, as Bitwig runs it, fed the same input.

Cases put the reverb forward: reverb knob 0.5 and 1, dry/wet 1 and 0.5, a frozen loop
(freeze raises the reverb), three input levels, and the input stopping at 1.5 s so the
tail can be heard alone. For each: the error of the device against the reference (both
low-passed at 12 kHz, the resampler's band), over the whole render and over the tail alone,
the tail's level every 250 ms for both, and the octave bands of the tail.

Writes listen/<case>_module.wav (the reference, resampled to 48 kHz, x 2: the device's
level) and listen/<case>_brume.wav (the device, latency removed): 48 kHz float stereo,
to compare by ear.

usage: python3 -I check_reverb.py
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from check_resampler import read_wav, write_wav  # noqa: E402
from check_device import REF, LATENCY32, device_ports, lowpass, ref_options, resample, run  # noqa: E402

BUILD = HERE / "build"
LISTEN = HERE / "listen"
FS = 48000
N32 = 4 * 32000
STOP = int(1.5 * 32000)

# name: (signal, gain in dB, reference options)
CASES = {
    "reverb_half": ("melody", 0, {"reverb": 0.5, "density": 0.3, "position": 0.2}),
    "reverb_full": ("melody", 0, {"reverb": 1.0, "density": 0.3, "position": 0.2}),
    "reverb_full_quiet": ("melody", -20, {"reverb": 1.0, "density": 0.3, "position": 0.2}),
    "reverb_full_hot": ("melody", 6, {"reverb": 1.0, "density": 0.3, "position": 0.2}),
    "reverb_mix": ("melody", 0, {"reverb": 0.8, "dry_wet": 0.5}),
    "reverb_clicks": ("clicks", 0, {"reverb": 1.0, "density": 0.0, "position": 0.05}),
    "reverb_freeze": ("melody", 0, {"reverb": 0.4, "feedback": 0.5, "freeze": ["1.0:3.5"], "size": 0.3}),
}


def main():
    LISTEN.mkdir(exist_ok=True)
    out = BUILD / "check_reverb"
    out.mkdir(parents=True, exist_ok=True)
    src = BUILD / "device_0.nitro"
    run([sys.executable, "-I", str(HERE / "build_nitro.py"), str(HERE / "nitro/device.nitro.in"), str(src), "-D", "IDENTITY=0"])
    binary = run([sys.executable, "-I", str(HERE / "tools/fx_bench.py"), "build", str(src), "--sr", str(FS)]).splitlines()[-1]
    delay = (LATENCY32 * FS + 31999) // 32000
    nh = N32 * FS // 32000
    bands = [(125, 250), (250, 500), (500, 1000), (1000, 2000), (2000, 4000), (4000, 8000), (8000, 12000)]
    for name, (sig, gain_db, opts) in CASES.items():
        raw = out / f"{name}_raw.wav"
        run([str(REF), "--unit", "processor", "--synth", sig, "--seconds", repr(N32 / 32000), "--write-input", str(raw), out / "unused.wav"])
        x = read_wav(raw).astype(np.float64) * 10 ** (gain_db / 20)
        x[STOP:] = 0.0
        x = np.clip(np.round(x * 32768), -32768, 32767) / 32768     # as the codec (int16)
        in32 = out / f"{name}_in32.wav"
        write_wav(in32, x, 32000)
        ref_wav = out / f"{name}_ref.wav"
        run([str(REF), "--unit", "processor", "--mode", "looping", "--input", str(in32), "--seconds", repr(N32 / 32000),
             *ref_options(opts), str(ref_wav)])
        inh = out / f"{name}_in48.wav"
        write_wav(inh, resample(x, nh), FS)
        dev_wav = out / f"{name}_dev.wav"
        run([binary, "--input", str(inh), "--seconds", repr((nh + delay + 0.5) / FS), *device_ports(opts, FS), str(dev_wav)])
        dev = read_wav(dev_wav).astype(np.float64)[delay:delay + nh]
        ref = read_wav(ref_wav).astype(np.float64)
        write_wav(LISTEN / f"{name}_module.wav", resample(ref, nh) * 2.0, FS)
        write_wav(LISTEN / f"{name}_brume.wav", dev, FS)
        a, b = lowpass(ref, 32000), lowpass(resample(dev * 0.5, N32), 32000)

        def err(s):
            return 20 * np.log10(np.sqrt(np.mean((a[s] - b[s]) ** 2) / max(np.mean(a[s] ** 2), 1e-20)))

        whole, tail = slice(3200, N32 - 3200), slice(STOP + 3200, N32 - 3200)
        print(f"{name:18s} input {gain_db:+3d} dB   error whole {err(whole):6.1f} dB   tail {err(tail):6.1f} dB")

        def levels(s):
            return [10 * np.log10(max(np.mean(s[i:i + 8000] ** 2), 1e-20)) for i in range(STOP, N32 - 7999, 8000)]

        print("   tail level / 250 ms  module " + " ".join(f"{v:6.1f}" for v in levels(a)))
        print("                         brume  " + " ".join(f"{v:6.1f}" for v in levels(b)))
        fa, fb = np.fft.rfft(a[tail], axis=0), np.fft.rfft(b[tail], axis=0)
        f = np.fft.rfftfreq(a[tail].shape[0], 1 / 32000)
        diffs = []
        for lo, hi in bands:
            m = (f >= lo) & (f < hi)
            ea, eb = np.sum(abs(fa[m]) ** 2), np.sum(abs(fb[m]) ** 2)
            diffs.append(10 * np.log10(max(eb, 1e-30) / max(ea, 1e-30)))
        print("   tail octave bands, brume - module (dB): " + " ".join(f"{lo}:{d:+.2f}" for (lo, _), d in zip(bands, diffs)))


if __name__ == "__main__":
    main()
