"""Checks Brume's tempo sync (nitro/device.nitro.in, ours: the module has none) by measuring
times in the rendered output at 48 kHz, 120 BPM (beat_per_frame = 2 / 48000). SYNC on, the
knobs step through 14 divisions (knob k / 13 = DIVS[k]):

  loop_echo       looping, POSITION 1/8: a click comes back 0.25 s later (once the delay has
                  glided there)
  loop_too_long   looping, POSITION 1/1 (2 s): halved until it fits the 1 s buffer -> 1 s
  loop_frozen     looping frozen, SIZE 1/8: the loop repeats every 0.25 s (autocorrelation)
  gran_grid       granular, DENSITY 1/16: a grain every 0.125 s (none of DENSITY's own)
  gran_aligned    granular, DENSITY 1/4, transport playing from beat 0.3: grains on the beats
                  (t = 0.35 s, 0.85 s, ...), not 0.5 s after the start
  gran_size       granular, SIZE 1/8: each grain lasts 0.25 s
  gran_position   granular, POSITION 1/4: a click comes back 0.5 s later
Times include the device's 3.75 ms latency and up to a 1 ms block; the tolerance is 6 ms.

usage: python3 -I check_sync.py
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from check_resampler import read_wav, write_wav  # noqa: E402

FS = 48000
BPF = 2.0 / FS            # 120 BPM
LATENCY = 180 / FS        # the resampler's (48 kHz)
TOL = 0.006
DIVS = ("1/64", "1/32", "1/16T", "1/16", "1/8T", "1/16D", "1/8", "1/4T", "1/8D", "1/4", "1/4D",
        "1/2", "1/1", "2/1")


def knob(div):
    return DIVS.index(div) / 13.0
OUT = HERE / "build" / "check_sync"


def run(cmd):
    r = subprocess.run([str(c) for c in cmd], capture_output=True, text=True)
    if r.returncode:
        sys.exit(f"{' '.join(map(str, cmd))}\n{r.stdout}{r.stderr}")
    return r.stdout.strip()


def render(binary, name, x, seconds, sets, extra=()):
    inp, out = OUT / f"{name}_in.wav", OUT / f"{name}_out.wav"
    write_wav(inp, x.astype(np.float32), FS)
    args = [x for k, v in sets.items() for x in ("--set", f"{k}={v}")]
    run([binary, "--input", inp, "--seconds", repr(seconds), *args, *extra, out])
    return read_wav(out).astype(np.float64)


def click_at(t, seconds):
    x = np.zeros((int(seconds * FS), 2))
    x[int(t * FS)] = 0.5
    return x


def onsets(y, threshold=0.1, floor=0.02):
    """Start times of the bursts in y (envelope above threshold * max after being below floor)."""
    a = np.abs(y).max(axis=1)
    w = int(0.005 * FS)                 # a 5 ms moving maximum: the envelope, not the waveform
    env = np.array([a[max(0, i - w):i + 1].max() for i in range(len(a))])
    level = threshold * env.max()
    out, armed = [], True
    for i, e in enumerate(env):
        if armed and e > level:
            out.append(i / FS)
            armed = False
        elif not armed and e < floor * env.max():
            armed = True
    return np.array(out)


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    src = HERE / "build" / "device_0.nitro"
    run([sys.executable, "-I", HERE / "build_nitro.py", HERE / "nitro/device.nitro.in", src, "-D", "IDENTITY=0"])
    binary = run([sys.executable, "-I", HERE / "tools/fx_bench.py", "build", src, "--sr", str(FS)]).splitlines()[-1]
    base = {"blend": 1.0, "density": 0.0, "beat_per_frame": BPF, "mode": 1, "texture": 0.5, "sync": 1}
    ok = True

    def report(name, good, text):
        nonlocal ok
        ok = ok and good
        print(f"  {name:14s} {'ok  ' if good else 'FAIL'} {text}")

    # looping, unfrozen: the echo of a click at 4 s (the delay glides from 0 at the start)
    for name, div, expect in (("loop_echo", "1/8", 0.25), ("loop_too_long", "1/1", 1.0)):
        y = render(binary, name, click_at(4.0, 6.0), 6.0, {**base, "position": knob(div)})
        env = np.abs(y).max(axis=1)
        k = int(np.argmax(env[int(4.0 * FS):])) / FS + 4.0
        delay = k - 4.0 - LATENCY
        report(name, abs(delay - expect) < TOL, f"echo after {delay * 1000:.1f} ms (expected {expect * 1000:.0f})")

    # looping, frozen at 1 s on noise: the loop's period
    rng = np.random.default_rng(1)
    noise = rng.uniform(-0.3, 0.3, (int(4.0 * FS), 2))
    y = render(binary, "loop_frozen", noise, 4.0, {**base, "size": knob("1/8")}, ["--at", "1.0:freeze=1"])
    seg = y[int(2.0 * FS):int(3.8 * FS), 0]
    seg = seg - seg.mean()
    n = int(1.2 * FS)
    lags = range(int(0.05 * FS), int(0.5 * FS))
    ac = [np.dot(seg[:n], seg[k:k + n]) for k in lags]
    lag = lags[int(np.argmax(ac))] / FS
    report("loop_frozen", abs(lag - 0.25) < TOL, f"loop period {lag * 1000:.1f} ms (expected 250)")

    # granular: a sine, short sharp grains (SIZE 1/64, texture 0), read 1/32 back
    t = np.arange(int(3.0 * FS)) / FS
    sine = np.stack([0.3 * np.sin(2 * np.pi * 220 * t)] * 2, axis=1)
    gran = {**base, "mode": 0, "size": knob("1/64"), "texture": 0.0, "position": knob("1/32")}
    y = render(binary, "gran_grid", sine, 3.0, {**gran, "density": knob("1/16")})
    on = onsets(y)
    on = on[on > 0.5]
    spacing = np.diff(on)
    report("gran_grid", len(on) > 10 and np.all(np.abs(spacing - 0.125) < TOL),
           f"{len(on)} grains after 0.5 s, spacing {spacing.min() * 1000:.1f}..{spacing.max() * 1000:.1f} ms (expected 125)")

    y = render(binary, "gran_aligned", sine, 3.0, {**gran, "density": knob("1/4"), "transport_playing": 1}, ["--beat0", "0.3"])
    on = onsets(y) - LATENCY
    expect = 0.35 + 0.5 * np.arange(len(on))
    good = len(on) >= 4 and np.all(np.abs(on - expect) < TOL)
    report("gran_aligned", good, "grains at " + ", ".join(f"{v * 1000:.0f}" for v in on[:6]) + " ms (expected 350, 850, 1350, ...)")

    # a grain's length: one grain a second, each SIZE 1/8 long (from first to last sample over
    # a thousandth of the peak; the window starts and ends at 0, hence the looser tolerance)
    y = render(binary, "gran_size", sine, 3.0, {**gran, "density": knob("1/2"), "size": knob("1/8")})
    a = np.abs(y).max(axis=1)
    lengths = []
    for t0 in (1.0, 2.0):
        seg = a[int((t0 - 0.05) * FS):int((t0 + 0.6) * FS)]
        loud = np.nonzero(seg > 0.001 * seg.max())[0]
        lengths.append((loud[-1] - loud[0]) / FS)
    report("gran_size", all(abs(v - 0.25) < 0.012 for v in lengths),
           "grains last " + ", ".join(f"{v * 1000:.1f}" for v in lengths) + " ms (expected 250)")

    # how far back: grains every 1/16, 1/8 long (always one playing), POSITION 1/4 -> a click at
    # 1.0 s comes back at 1.5 s (each grain plays it there: speed 1)
    y = render(binary, "gran_position", click_at(1.0, 2.5), 2.5,
               {**gran, "density": knob("1/16"), "size": knob("1/8"), "position": knob("1/4"), "texture": 0.5})
    env = np.abs(y).max(axis=1)
    k = int(np.argmax(env[int(1.1 * FS):])) / FS + 1.1
    delay = k - 1.0 - LATENCY
    report("gran_position", abs(delay - 0.5) < TOL, f"click back after {delay * 1000:.1f} ms (expected 500)")
    print("all ok" if ok else "FAILED")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
