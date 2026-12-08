"""Checks the Nitro GranularProcessor (nitro/processor_test.nitro.in) against the C++ reference
(reference/build/clouds_render --unit processor), sample for sample, over a set of cases.

The Nitro component collects a block of 32 frames before processing it: its output is the
reference's delayed by 32 frames, so frame n of the reference is compared with frame n + 32.
Both outputs are the codec's int16 / 32768: equality means the same int16 output.

usage: python3 -I check_processor.py [--fast] [--seconds 4] [--only name,name] [--list]
"""
from __future__ import annotations

import argparse
import math
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "tools"))
import compare_wav  # noqa: E402

REF = HERE / "reference/build/clouds_render"
BUILD = HERE / "build"
LATENCY = 32

# name: (signal, reference options). Freeze windows / triggers map onto the component's
# fz0_on.. / tr0.. ports (at most 2 windows, 3 triggers).
CASES = {
    "loop_default": ("melody", {}),
    "loop_noise": ("noise", {"position": 0.2, "size": 0.8, "density": 0.3, "texture": 0.3}),
    "loop_pitch": ("melody", {"pitch": 7.0, "size": 0.3, "texture": 0.8}),
    "loop_feedback": ("clicks", {"feedback": 0.7, "reverb": 0.4, "position": 0.1}),
    "loop_reverb_mix": ("melody", {"reverb": 0.8, "dry_wet": 0.6, "texture": 0.2}),
    "loop_freeze": ("melody", {"freeze": ["1.0:2.5"], "size": 0.4, "pitch": -5.0}),
    "loop_freeze_fb": ("melody", {"freeze": ["0.8:1.9", "2.6:3.4"], "feedback": 0.6, "reverb": 0.5}),
    "loop_tap": ("clicks", {"trigger": ["0.5", "1.0"], "position": 0.7}),
    "loop_tap_freeze": ("melody", {"trigger": ["0.3", "0.8"], "freeze": ["1.2:2.8"], "pitch": 3.0}),
    "loop_mono": ("melody", {"quality": 1, "position": 0.3, "freeze": ["1.5:2.5"]}),
    "loop_lofi": ("melody", {"quality": 2, "feedback": 0.4, "reverb": 0.3}),
    "loop_lofi_mono": ("noise", {"quality": 3, "position": 0.1, "freeze": ["1.6:2.4"], "texture": 0.7}),
    "loop_lofi_freeze": ("melody", {"quality": 2, "freeze": ["1.3:2.6"], "pitch": 12.0, "size": 0.2}),
    # granular: DENSITY below 0.5 seeds grains regularly, above at random (the shared LCG)
    "gran_default": ("melody", {"mode": 0}),
    "gran_sparse_det": ("melody", {"mode": 0, "density": 0.2, "size": 0.3}),
    "gran_dense_rand": ("noise", {"mode": 0, "density": 0.9, "texture": 0.3, "spread": 0.7}),
    "gran_pitch_up": ("melody", {"mode": 0, "density": 0.8, "pitch": 12.0, "size": 0.9, "position": 0.8}),
    "gran_pitch_down": ("clicks", {"mode": 0, "density": 0.75, "pitch": -7.0, "texture": 0.9}),
    "gran_trigger": ("melody", {"mode": 0, "density": 0.5, "trigger": ["0.5", "1.2", "2.0"], "size": 0.6}),
    "gran_freeze_fb": ("melody", {"mode": 0, "density": 0.7, "freeze": ["1.2:2.8"], "feedback": 0.5, "reverb": 0.4}),
    "gran_mono": ("melody", {"mode": 0, "quality": 1, "density": 0.85, "spread": 1.0}),
    "gran_lofi": ("noise", {"mode": 0, "quality": 2, "density": 0.3, "texture": 0.6}),
    "gran_lofi_mono": ("melody", {"mode": 0, "quality": 3, "density": 0.95, "spread": 0.5, "pitch": 5.0}),
    "str_default": ("melody", {"mode": 1}),
    "str_pitch_up": ("melody", {"mode": 1, "pitch": 7.0, "size": 0.7, "position": 0.4}),
    "str_pitch_down": ("noise", {"mode": 1, "pitch": -12.0, "size": 0.3, "texture": 0.3, "density": 0.4}),
    "str_trigger": ("clicks", {"mode": 1, "trigger": ["0.4", "1.1", "2.3"], "position": 0.8, "size": 0.9}),
    "str_freeze_fb": ("melody", {"mode": 1, "freeze": ["1.0:2.6"], "feedback": 0.5, "reverb": 0.4, "texture": 0.8}),
    "str_mono": ("melody", {"mode": 1, "quality": 1, "pitch": 3.0, "position": 0.6}),
    "str_lofi": ("noise", {"mode": 1, "quality": 2, "size": 0.1, "pitch": 5.0}),
    "str_lofi_mono": ("melody", {"mode": 1, "quality": 3, "pitch": -5.0, "density": 0.7}),
    "spec_default": ("melody", {"mode": 3}),
    "spec_pitch_up": ("melody", {"mode": 3, "pitch": 7.0, "size": 0.8}),
    "spec_pitch_down": ("noise", {"mode": 3, "pitch": -5.0, "size": 0.2, "texture": 0.3}),
    "spec_quantize": ("melody", {"mode": 3, "texture": 0.9, "density": 0.2, "position": 0.7}),
    "spec_random": ("melody", {"mode": 3, "density": 0.95, "texture": 0.1, "position": 1.0}),
    "spec_freeze": ("melody", {"mode": 3, "freeze": ["1.0:2.8"], "pitch": 12.0, "feedback": 0.4, "reverb": 0.5}),
    "spec_glitch": ("melody", {"mode": 3, "gate": ["0.6:1.4", "2.0:3.2"], "density": 0.7, "pitch": 3.0}),
    "spec_mono": ("melody", {"mode": 3, "quality": 1, "position": 0.4, "density": 0.3, "gate": ["1.5:2.5"]}),
    "spec_lofi": ("noise", {"mode": 3, "quality": 2, "size": 0.9, "texture": 0.6}),
    "spec_lofi_mono": ("melody", {"mode": 3, "quality": 3, "pitch": -12.0, "density": 0.6, "gate": ["0.8:2.0"]}),
}
PORT = {"dry_wet": "dry_wet", "spread": "spread"}


def run(cmd):
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode:
        sys.exit(f"{' '.join(map(str, cmd))}\n{r.stdout}{r.stderr}")
    return r.stdout.strip()


def build(fast: bool) -> Path:
    src = BUILD / "processor_test.nitro"
    run([sys.executable, "-I", str(HERE / "build_nitro.py"), str(HERE / "nitro/processor_test.nitro.in"), str(src)])
    cmd = [sys.executable, "-I", str(HERE / "tools/fx_bench.py"), "build", str(src), "--sr", "48000"]
    return Path(run(cmd if fast else cmd + ["--exact"]).splitlines()[-1])


def options(opts: dict):
    ref, sets = [], []
    for key, v in opts.items():
        if key == "freeze":
            for k, w in enumerate(v):
                ref += ["--freeze", w]
                on, off = w.split(":")
                sets += ["--set", f"fz{k}_on={on}", "--set", f"fz{k}_off={off}"]
        elif key == "trigger":
            for k, t in enumerate(v):
                ref += ["--trigger", t]
                sets += ["--set", f"tr{k}={t}"]
        elif key == "gate":
            for k, w in enumerate(v):
                ref += ["--gate", w]
                on, off = w.split(":")
                sets += ["--set", f"gt{k}_on={on}", "--set", f"gt{k}_off={off}"]
        elif key == "mode":
            pass
        else:
            ref += [f"--{key.replace('_', '-')}", str(v)]
            sets += ["--set", f"{PORT.get(key, key)}={v}"]
    mode = opts.get("mode", 2)
    ref += ["--mode", str(mode)]
    sets += ["--set", f"mode={mode}"]
    return ref, sets


def compare(ref_path: Path, test_path: Path):
    _, ref = compare_wav.read_wav(str(ref_path))
    _, test = compare_wav.read_wav(str(test_path))
    differ, worst, first = 0, -math.inf, None
    for a, b in zip(ref, test):
        b = b[LATENCY:]
        n = min(len(a), len(b))
        nd = [i for i in range(n) if a[i] != b[i]]
        differ += len(nd)
        if nd and (first is None or nd[0] < first):
            first = nd[0]
        rr = math.sqrt(sum(v * v for v in a[:n]) / n)
        re_ = math.sqrt(sum((a[i] - b[i]) ** 2 for i in range(n)) / n)
        if re_ > 0 and rr > 0:
            worst = max(worst, 20 * math.log10(re_ / rr))
    return differ, worst, first, n, 20 * math.log10(max(rr, 1e-12))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--fast", action="store_true")
    ap.add_argument("--seconds", type=float, default=4.0)
    ap.add_argument("--only", default="")
    args = ap.parse_args()
    if not REF.exists():
        sys.exit(f"build the reference first: {HERE / 'reference/build.sh'}")
    out = BUILD / "check_processor"
    out.mkdir(parents=True, exist_ok=True)
    binary = build(args.fast)
    frames = int(args.seconds * 32000) // 32 * 32
    total = passed = 0
    for name, (sig, opts) in CASES.items():
        if args.only and name not in args.only.split(","):
            continue
        ref_opts, sets = options(opts)
        ref_wav, in_wav, test_wav = out / f"{name}_ref.wav", out / f"{name}_in.wav", out / f"{name}_nitro.wav"
        run([str(REF), "--unit", "processor", "--synth", sig, "--seconds", repr(frames / 32000),
             "--write-input", str(in_wav), *ref_opts, str(ref_wav)])
        run([str(binary), "--input", str(in_wav), "--seconds", repr((frames + LATENCY + 0.5) / 48000), *sets, str(test_wav)])
        differ, worst, first, n, level = compare(ref_wav, test_wav)
        total += 1
        ok = differ == 0 and n == frames
        passed += ok
        status = f"exact (level {level:.0f} dBFS)" if ok else f"{differ} samples differ, first at frame {first} ({first / 32000 if first is not None else 0:.3f} s), error {worst:.1f} dB, {n} frames"
        print(f"{name:18s} {sig:7s} {status}", flush=True)
    print(f"{passed}/{total} exact" + (" (fast-math)" if args.fast else ""))
    sys.exit(0 if passed == total or args.fast else 1)


if __name__ == "__main__":
    main()
