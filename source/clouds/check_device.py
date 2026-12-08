"""End-to-end check of the device core (nitro/device.nitro.in) at host rates against
the C++ reference at 32 kHz. Not a bit-exact test (the resampler band-limits everything to
~14 kHz): it checks the plumbing, i.e. levels, latency, the dry/wet mix, freeze and TAP
timing and the qualities, through the resampler.

For each case: the reference renders at 32 kHz; its exact input is resampled (FFT, ideal)
to the host rate and fed to the device; the device's output, advanced by its latency
(rs_dry_delay host frames), is resampled back to 32 kHz, and both are low-passed at 12 kHz
and compared. Levels: reference = SoftLimit(x / 2) (module), device = 2 SoftLimit(x / 2).
Freeze windows and triggers become value changes (`--at`) on the device's freeze and
tap_count ports, placed so they reach the same 32-frame block as in the reference (a value
change is seen from the start of the host chunk it falls in: see event_time).

usage: python3 -I check_device.py [--rates 44100,48000] [--only name,...]
"""
from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from check_resampler import read_wav, write_wav  # noqa: E402

REF = HERE / "reference/build/clouds_render"
BUILD = HERE / "build"
W = 40
LATENCY32 = 120

# name: (signal, reference options, device-only port values)
CASES = {
    "default": ("melody", {"density": 0.5}, {}),
    "texture_pitch": ("melody", {"position": 0.3, "texture": 0.25, "pitch": 7.0, "size": 0.3}, {}),
    "feedback_reverb": ("clicks", {"feedback": 0.6, "reverb": 0.5, "position": 0.15}, {}),
    "blend_half": ("melody", {"dry_wet": 0.5, "reverb": 0.3}, {}),
    "freeze": ("melody", {"freeze": ["1.0:2.5"], "size": 0.4, "pitch": -5.0}, {}),
    "tap_freeze": ("melody", {"trigger": ["0.3", "0.8"], "freeze": ["1.2:2.8"], "pitch": 3.0}, {}),
    # the same taps through the modulatable Tap gate (rising edges, each held 40 ms)
    "tap_gate": ("melody", {"trigger": ["0.3", "0.8"], "freeze": ["1.2:2.8"], "pitch": 3.0}, {"gate": True}),
    "mono": ("melody", {"quality": 1, "position": 0.3, "freeze": ["1.5:2.5"]}, {}),
    "lofi": ("melody", {"quality": 2, "position": 0.2, "feedback": 0.4, "reverb": 0.3}, {}),
    # granular (mode 0): grains seeded by the shared LCG, as the module
    "gran_det": ("melody", {"mode": 0, "density": 0.25, "size": 0.4}, {}),
    "gran_rand": ("melody", {"mode": 0, "density": 0.85, "spread": 0.6, "texture": 0.4}, {}),
    "gran_pitch": ("melody", {"mode": 0, "density": 0.8, "pitch": 7.0, "position": 0.7, "reverb": 0.3}, {}),
    "gran_tap_freeze": ("melody", {"mode": 0, "density": 0.5, "trigger": ["0.4", "1.1", "1.9"], "freeze": ["1.5:3.0"]}, {}),
    "gran_lofi_mono": ("melody", {"mode": 0, "quality": 3, "density": 0.9, "spread": 1.0}, {}),
    # pitch shifter / time stretcher (module mode 1, the device's 2)
    "str_pitch": ("melody", {"mode": 1, "pitch": 5.0, "size": 0.6, "position": 0.3}, {"chaotic": True}),
    "str_tap_lofi": ("melody", {"mode": 1, "quality": 2, "trigger": ["0.6", "1.8"], "pitch": -7.0}, {}),
    # spectral (module mode 3)
    "spec_default": ("melody", {"mode": 3, "density": 0.4, "texture": 0.3}, {}),
    "spec_freeze_mono": ("melody", {"mode": 3, "quality": 1, "freeze": ["1.2:3.0"], "pitch": 7.0, "size": 0.7}, {"chaotic": True}),
    "spec_lofi": ("melody", {"mode": 3, "quality": 2, "size": 0.9, "texture": 0.6}, {}),
    "spec_lofi_mono": ("melody", {"mode": 3, "quality": 3, "density": 0.7}, {}),
    "spec_mono_nofz": ("melody", {"mode": 3, "quality": 1, "pitch": 7.0, "size": 0.7}, {"chaotic": True}),
}


def run(cmd):
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode:
        sys.exit(f"{' '.join(map(str, cmd))}\n{r.stdout}{r.stderr}")
    return r.stdout.strip()


def resample(x, n_out):
    """Ideal band-limited resampling of each column (FFT), keeping the amplitude."""
    n = x.shape[0]
    spec = np.fft.rfft(x, axis=0)
    out = np.zeros((n_out // 2 + 1, x.shape[1]), complex)
    k = min(spec.shape[0], out.shape[0])
    out[:k] = spec[:k]
    return np.fft.irfft(out, n_out, axis=0) * (n_out / n)


def lowpass(x, sr, fc=12000.0):
    spec = np.fft.rfft(x, axis=0)
    f = np.fft.rfftfreq(x.shape[0], 1 / sr)
    spec[f > fc] = 0
    return np.fft.irfft(spec, x.shape[0], axis=0)


def ref_block(t, trigger=False):
    """The first 32-frame block the renderer applies a freeze edge (or a trigger) at t to:
    block j starts at float(32 j) / 32000 (float32 tests, as the renderer)."""
    t = np.float32(t)
    j = 0
    while True:
        start = np.float32(32 * j) / np.float32(32000)
        end = np.float32(32 * j + 32) / np.float32(32000)
        if (trigger and start <= t < end) or (not trigger and start >= t):
            return j
        j += 1


def event_time(j, fs):
    """A host time for a value change that block j sees and block j - 1 does not. The device
    runs block j when its last 32 kHz frame (32 j + 31) is produced, at host frame
    floor(m fs / 32000) + kd; a value inport change is seen from the start of the host
    chunk (32 frames) it falls in, so it goes on the first chunk start after block j - 1."""
    kd = (W * fs + 31999) // 32000
    run = lambda b: (32 * b + 31) * fs // 32000 + kd  # noqa: E731
    c = (run(j - 1) // 32 + 1) * 32
    assert c <= run(j), (j, fs)
    return (c + 0.25) / fs


def loose_error(a, b, fs=32000):
    """Mean absolute dB difference of the 50 ms RMS envelopes (windows above -50 dBFS), and of
    the long-term spectra in third-octave bands from 100 Hz to 10 kHz."""
    w = fs // 20
    ra = np.sqrt(np.mean(a[:len(a) // w * w].reshape(-1, w) ** 2, axis=1))
    rb = np.sqrt(np.mean(b[:len(b) // w * w].reshape(-1, w) ** 2, axis=1))
    keep = ra > 10 ** (-50 / 20)
    env = np.mean(np.abs(20 * np.log10((rb[keep] + 1e-9) / ra[keep])))
    n = 4096
    def spectrum(x):
        frames = x[:len(x) // n * n].reshape(-1, n) * np.hanning(n)
        return np.mean(np.abs(np.fft.rfft(frames, axis=1)) ** 2, axis=0)
    sa, sb, f = spectrum(a), spectrum(b), np.fft.rfftfreq(n, 1 / fs)
    edges = 100 * 2 ** (np.arange(0, 21) / 3)
    bands = [(f >= lo) & (f < hi) for lo, hi in zip(edges[:-1], edges[1:])]
    spec = np.mean([abs(10 * np.log10((sb[m].sum() + 1e-12) / (sa[m].sum() + 1e-12))) for m in bands])
    return env, spec


def device_ports(opts, fs, gate=False):
    """Reference options -> device --set / --at arguments (gate: taps on the tap_gate port)."""
    sets, ats, tap = [], [], 1
    names = {"position", "size", "pitch", "density", "texture", "feedback", "reverb", "quality", "spread"}
    for key, v in opts.items():
        if key == "freeze":
            for w in v:
                t0, t1 = map(float, w.split(":"))
                ats += ["--at", f"{event_time(ref_block(t0), fs):.9f}:freeze=1",
                        "--at", f"{event_time(ref_block(t1), fs):.9f}:freeze=0"]
        elif key == "trigger":
            for t in v:
                tap += 1
                at = event_time(ref_block(float(t), True), fs)
                if gate:
                    ats += ["--at", f"{at:.9f}:tap_gate=1", "--at", f"{at + 0.04:.9f}:tap_gate=0"]
                else:
                    ats += ["--at", f"{at:.9f}:tap_count={tap}"]
        elif key == "dry_wet":
            sets += ["--set", f"blend={(v + 0.025) / 1.05}"]
        elif key in names:
            sets += ["--set", f"{key}={v}"]
    # the device's Mode: 0 granular, 1 looping (the reference's 2)
    # the device's MODE (0 granular, 1 looping, 2 stretch, 3 spectral) from the module's
    sets += ["--set", f"mode={ {0: 0, 1: 2, 2: 1, 3: 3}[opts.get('mode', 2)] }"]
    if "dry_wet" not in opts:
        sets += ["--set", "blend=1.0"]
    # the renderer's defaults where they differ from the device's
    if "density" not in opts:
        sets += ["--set", "density=0.6"]
    return sets + ats


def ref_options(opts):
    out = []
    for key, v in opts.items():
        if key == "freeze":
            for w in v:
                out += ["--freeze", w]
        elif key == "trigger":
            for t in v:
                out += ["--trigger", t]
        elif key == "mode":
            continue
        else:
            out += [f"--{key.replace('_', '-')}", str(v)]
    return out + ["--mode", str(opts.get("mode", 2))]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--rates", default="44100,48000")
    ap.add_argument("--only", default="")
    ap.add_argument("--seconds", type=float, default=4.0)
    args = ap.parse_args()
    out = BUILD / "check_device"
    out.mkdir(parents=True, exist_ok=True)
    src = BUILD / "device_0.nitro"
    run([sys.executable, "-I", str(HERE / "build_nitro.py"), str(HERE / "nitro/device.nitro.in"), str(src), "-D", "IDENTITY=0"])
    n32 = int(args.seconds * 32000) // 320 * 320
    for fs in map(int, args.rates.split(",")):
        binary = run([sys.executable, "-I", str(HERE / "tools/fx_bench.py"), "build", str(src), "--sr", str(fs)]).splitlines()[-1]
        delay = (LATENCY32 * fs + 31999) // 32000
        nh = n32 * fs // 32000
        print(f"-- {fs} Hz (latency {delay} frames, {1000 * delay / fs:.2f} ms)")
        for name, (sig, opts, extra) in CASES.items():
            if args.only and name not in args.only.split(","):
                continue
            ref_wav, in32 = out / f"{name}_ref.wav", out / f"{name}_in32.wav"
            run([str(REF), "--unit", "processor", "--synth", sig, "--seconds", repr(n32 / 32000),
                 "--write-input", str(in32), *ref_options(opts), str(ref_wav)])
            x = read_wav(in32).astype(np.float64)
            inh = out / f"{name}_in{fs}.wav"
            write_wav(inh, resample(x, nh), fs)
            dev_wav = out / f"{name}_dev{fs}.wav"
            run([binary, "--input", str(inh), "--seconds", repr((nh + delay + 0.5) / fs), *device_ports(opts, fs, extra.get("gate", False)), str(dev_wav)])
            y = read_wav(dev_wav).astype(np.float64)[delay:delay + nh] * 0.5
            y32 = resample(y, n32)
            ref = read_wav(ref_wav).astype(np.float64)
            a, b = lowpass(ref, 32000), lowpass(y32, 32000)
            seg = slice(3200, n32 - 3200)
            err = np.sqrt(np.mean((a[seg] - b[seg]) ** 2) / np.mean(a[seg] ** 2))
            level = 10 * np.log10(np.mean(a[seg] ** 2))
            # per 0.25 s, the worst window (timing slips show up here)
            win = 8000
            # (windows quieter than -60 dBFS skipped: a granular start is silence, where a ratio means nothing)
            worst = max((np.sqrt(np.mean((a[i:i + win] - b[i:i + win]) ** 2) / np.mean(a[i:i + win] ** 2))
                         for i in range(3200, n32 - win - 3200, win) if np.mean(a[i:i + win] ** 2) > 1e-6), default=0.0)
            if extra.get("chaotic"):
                # upstream itself diverges here from a -90 dB input change (WSOLA's correlator
                # choices, the phase vocoder's quantized phases): compare loudness and spectrum
                env, spec = loose_error(a[seg], b[seg])
                print(f"  {name:16s} chaotic: envelope {env:4.1f} dB  spectrum {spec:4.1f} dB  (sample error {20 * np.log10(err):.1f} dB, level {level:.0f} dBFS)", flush=True)
                continue
            print(f"  {name:16s} error {20 * np.log10(err):6.1f} dB  worst 0.25 s {20 * np.log10(worst):6.1f} dB  (level {level:.0f} dBFS)", flush=True)


if __name__ == "__main__":
    main()
