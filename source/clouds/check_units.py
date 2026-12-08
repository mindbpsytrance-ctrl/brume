"""Checks the Nitro ports of Clouds' DSP blocks against the C++ reference, sample for sample.

For each block (diffuser, reverb, pitch shifter, mu-law) and a few settings and input signals,
renders reference/build/clouds_render --unit U (which also writes the exact input it used),
feeds that input to the Nitro port (nitro/unit_test.nitro.in, built by build_nitro.py and
tools/fx_bench.py), and requires every output sample to be equal (--fast: with Nitro's
fast-math flags, as Bitwig runs it; then a dB figure is printed instead).

The bench runs at 48 kHz (the Nitro front end refuses 32000) and the reference at 32 kHz:
the blocks do not depend on the sample rate, so the frames are compared one for one.

usage: python3 -I check_units.py [--fast] [--seconds 3] [--only diffuser,reverb,...]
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
UNITS = {"diffuser": 1, "reverb": 2, "pitch_shifter": 3, "mu_law": 4}
SIGNALS = ["melody", "noise", "clicks"]
# (reference options, Nitro --set values)
SETTINGS = {
    "diffuser": [
        {"amount": 0.5}, {"amount": 1.0}, {"amount": 0.13},
    ],
    "reverb": [
        # what GranularProcessor sets for the reverb knob at 0.5, feedback 0
        {"amount": 0.2565, "time": 0.64925, "diffusion": 0.7, "gain": 0.2, "lp": 0.6},
        # knob 1, feedback 1 (frozen): amount 0.54, time 0.98, lp 0.97
        {"amount": 0.54, "time": 0.98, "diffusion": 0.7, "gain": 0.2, "lp": 0.97},
        {"amount": 0.05, "time": 0.4, "diffusion": 0.625, "gain": 0.5, "lp": 0.7},
    ],
    "pitch_shifter": [
        {"pitch": 7.0, "size": 0.5}, {"pitch": -12.0, "size": 1.0}, {"pitch": 0.3, "size": 0.0},
        {"pitch": 24.0, "size": 0.25},
    ],
    "mu_law": [{}],
}


def run(cmd):
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode:
        sys.exit(f"{' '.join(map(str, cmd))}\n{r.stdout}{r.stderr}")
    return r.stdout.strip()


def build(unit: int, fast: bool) -> Path:
    src = BUILD / f"unit_test_{unit}.nitro"
    run([sys.executable, "-I", str(HERE / "build_nitro.py"), str(HERE / "nitro/unit_test.nitro.in"), str(src), "-D", f"UNIT={unit}"])
    cmd = [sys.executable, "-I", str(HERE / "tools/fx_bench.py"), "build", str(src), "--sr", "48000"]
    return Path(run(cmd if fast else cmd + ["--exact"]).splitlines()[-1])


def compare(ref_path: Path, test_path: Path):
    _, ref = compare_wav.read_wav(str(ref_path))
    _, test = compare_wav.read_wav(str(test_path))
    differ, worst, first = 0, -math.inf, None
    for a, b in zip(ref, test):
        n = min(len(a), len(b))
        d = [a[i] - b[i] for i in range(n)]
        nd = [i for i in range(n) if a[i] != b[i]]
        differ += len(nd)
        if nd and (first is None or nd[0] < first):
            first = nd[0]
        rr = math.sqrt(sum(v * v for v in a[:n]) / n)
        re_ = math.sqrt(sum(v * v for v in d) / n)
        if re_ > 0 and rr > 0:
            worst = max(worst, 20 * math.log10(re_ / rr))
    return differ, worst, first


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--fast", action="store_true")
    ap.add_argument("--seconds", type=float, default=3.0)
    ap.add_argument("--only", default="")
    args = ap.parse_args()
    if not REF.exists():
        sys.exit(f"build the reference first: {HERE / 'reference/build.sh'}")
    out = BUILD / "check"
    out.mkdir(parents=True, exist_ok=True)
    frames = int(args.seconds * 32000) // 32 * 32
    total = passed = 0
    for name, unit in UNITS.items():
        if args.only and name not in args.only.split(","):
            continue
        binary = build(unit, args.fast)
        for k, setting in enumerate(SETTINGS[name]):
            for sig in SIGNALS:
                ref_wav, in_wav, test_wav = out / f"{name}_{k}_{sig}_ref.wav", out / f"{name}_{k}_{sig}_in.wav", out / f"{name}_{k}_{sig}_nitro.wav"
                opts = [x for key, v in setting.items() for x in (f"--{key}", str(v))]
                run([str(REF), "--unit", name, "--synth", sig, "--seconds", str(args.seconds), "--write-input", str(in_wav), *opts, str(ref_wav)])
                sets = [x for key, v in setting.items() for x in ("--set", f"{key}={v}")]
                run([str(binary), "--input", str(in_wav), "--seconds", repr(frames / 48000), *sets, str(test_wav)])
                differ, worst, first = compare(ref_wav, test_wav)
                total += 1
                ok = differ == 0
                passed += ok
                label = " ".join(f"{a}={b}" for a, b in setting.items()) or "-"
                status = "exact" if ok else f"{differ} samples differ, first at frame {first}, error {worst:.1f} dB"
                print(f"{name:14s} {label:52s} {sig:7s} {status}")
    print(f"{passed}/{total} exact" + (" (fast-math)" if args.fast else ""))
    sys.exit(0 if passed == total or args.fast else 1)


if __name__ == "__main__":
    main()
