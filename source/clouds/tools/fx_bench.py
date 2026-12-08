"""Offline bench for audio effects: tools/nitro_harness.py plus an audio file input.

The harness holds every audio inport at a constant; an effect needs a signal. This wrapper
builds the component with the same harness (unchanged, imported), after adding to its C
driver an `--input FILE.wav` option (32-bit float WAV, mono or stereo) that feeds the first
audio inport frame by frame (zeros after the file's end). Everything else is the harness:
`--set port=value`, `--seconds S`, the output WAV. Plus `--at T:port=value`: a value inport
(i32 / f32 value port) changes to value at T seconds (repeatable), for freeze switches and
counters.

The front end only accepts the host rates (44100, 48000, 88200, 96000, 176400, 192000; not
32000): unit ports that do not depend on EC.samplerate are built at 48000 and fed the 32 kHz
reference's input sample for sample (the WAV header then says 48000; only the samples count).

usage:
  python3 -I fx_bench.py build COMPONENT.nitro [--sr 48000] [--chunk 32] [--exact]   -> binary path
  BINARY --input in.wav [--seconds S] [--set port=value ...] [--at T:port=value ...] [--beat0 B] out.wav

An audio inport named beat_time (f64, the transport's beat position) is fed a ramp: --beat0 B
plus beat_per_frame (that port's --set value) per frame.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
import nitro_harness  # noqa: E402

LOADER = r"""
static double at_t[256]; static int at_port[256]; static double at_v[256]; static int n_at = 0;
static float* in_file = NULL; static long in_frames = 0; static int in_channels = 0;
static double beat0 = 0.0;
static void load_input(const char* path) {
  FILE* f = fopen(path, "rb"); if (!f) { perror(path); exit(1); }
  fseek(f, 0, SEEK_END); long n = ftell(f); fseek(f, 0, SEEK_SET);
  unsigned char* d = malloc(n); if (fread(d, 1, n, f) != (size_t)n) { perror(path); exit(1); } fclose(f);
  if (n < 12 || memcmp(d, "RIFF", 4) || memcmp(d + 8, "WAVE", 4)) { fprintf(stderr, "%s: not a WAV\n", path); exit(1); }
  long pos = 12; int fmt = 0;
  while (pos + 8 <= n) {
    uint32_t size; memcpy(&size, d + pos + 4, 4);
    if (!memcmp(d + pos, "fmt ", 4)) { uint16_t v; memcpy(&v, d + pos + 8, 2); fmt = v; memcpy(&v, d + pos + 10, 2); in_channels = v; }
    else if (!memcmp(d + pos, "data", 4)) {
      if (fmt != 3) { fprintf(stderr, "%s: needs 32-bit float\n", path); exit(1); }
      if (pos + 8 + (long)size > n) size = (uint32_t)(n - pos - 8);
      in_frames = size / 4 / in_channels;
      in_file = malloc((size_t)in_frames * in_channels * sizeof(float));
      memcpy(in_file, d + pos + 8, (size_t)in_frames * in_channels * sizeof(float));
    }
    pos += 8 + size + (size & 1);
  }
  free(d);
  if (!in_file) { fprintf(stderr, "%s: no data\n", path); exit(1); }
}

int main(int argc, char** argv) {"""

ARG = r"""    if (!strcmp(argv[i], "--input") && i + 1 < argc) load_input(argv[++i]);
    else if (!strcmp(argv[i], "--at") && i + 1 < argc) {
      char name[64]; double t, val;
      if (sscanf(argv[++i], "%lf:%63[^=]=%lf", &t, name, &val) != 3 || n_at >= 256) { fprintf(stderr, "--at T:port=value\n"); return 2; }
      int found = -1; for (int k = 0; k < EV_IN; ++k) if (!strcmp(ev_name[k], name) && ev_kind[k] != 0) found = k;
      if (found < 0) { fprintf(stderr, "no value inport named %s\n", name); return 2; }
      at_t[n_at] = t; at_port[n_at] = found; at_v[n_at] = val; ++n_at;
    }
    else if (!strcmp(argv[i], "--beat0") && i + 1 < argc) beat0 = atof(argv[++i]);
    else if (!strcmp(argv[i], "--seconds") && i + 1 < argc) seconds = atof(argv[++i]);"""

FILL = r"""    for (int k = 0; k < A_IN; ++k) for (int j = 0; j < CHUNK * a_in_width[k]; ++j) in_buf[k][j] = a_in_value[k];
    if (in_file && A_IN > 0)
      for (int j = 0; j < CHUNK; ++j) for (int w = 0; w < a_in_width[0]; ++w) {
        long fr = pos + j; int c = w < in_channels ? w : in_channels - 1;
        in_buf[0][j * a_in_width[0] + w] = fr < in_frames ? in_file[fr * in_channels + c] : 0.0f;
      }
    for (int k = 0; k < A_IN; ++k) if (!strcmp(a_in_name[k], "beat_time")) {
      /* an f64 port: the transport's beat position, from --beat0 at beat_per_frame per frame */
      double bpf = 0.0;
      for (int q = 0; q < A_IN; ++q) if (!strcmp(a_in_name[q], "beat_per_frame")) bpf = a_in_value[q];
      for (int j = 0; j < CHUNK; ++j) ((double*)in_buf[k])[j] = beat0 + (double)(pos + j) * bpf;
    }"""


EVENTS_OLD = r"""      } else if (pos == 0) {
        /* a value port's initial value: index INT32_MIN, delivered at the start of the chunk */
        if (ev_kind[k] == 1) { i32_q[k].index = INT32_MIN; i32_q[k].v = (int32_t)ev_value[k]; ev_in[k].data = &i32_q[k]; ev_in[k].stride = sizeof(I32Entry); }
        else { f32_q[k].index = INT32_MIN; f32_q[k].v = (float)ev_value[k]; ev_in[k].data = &f32_q[k]; ev_in[k].stride = sizeof(F32Entry); }"""

EVENTS_NEW = r"""      } else {
        /* a value port's initial value (index INT32_MIN), then the --at changes in this chunk */
        int32_t at_index = INT32_MIN; int hit = pos == 0;
        for (int a = 0; a < n_at; ++a) {
          long f = (long)(at_t[a] * SR);
          if (at_port[a] == k && f >= pos && f < pos + CHUNK) { ev_value[k] = at_v[a]; at_index = (int32_t)(f - pos); hit = 1; }
        }
        if (!hit) continue;
        if (ev_kind[k] == 1) { i32_q[k].index = at_index; i32_q[k].v = (int32_t)ev_value[k]; ev_in[k].data = &i32_q[k]; ev_in[k].stride = sizeof(I32Entry); }
        else { f32_q[k].index = at_index; f32_q[k].v = (float)ev_value[k]; ev_in[k].data = &f32_q[k]; ev_in[k].stride = sizeof(F32Entry); }"""


def patch_driver(driver: str) -> str:
    for old, new in [
        ("in_buf[k] = aligned_alloc(64, CHUNK * a_in_width[k] * sizeof(float));",
         "in_buf[k] = aligned_alloc(64, CHUNK * a_in_width[k] * sizeof(double));   /* room for f64 ports */"),
        (EVENTS_OLD, EVENTS_NEW),
        ("int main(int argc, char** argv) {", LOADER),
        ('    if (!strcmp(argv[i], "--seconds") && i + 1 < argc) seconds = atof(argv[++i]);', ARG),
        ("    for (int k = 0; k < A_IN; ++k) for (int j = 0; j < CHUNK * a_in_width[k]; ++j) in_buf[k][j] = a_in_value[k];", FILL),
    ]:
        if driver.count(old) != 1:
            sys.exit(f"nitro_harness's driver changed, cannot patch: {old[:60]!r}")
        driver = driver.replace(old, new)
    return driver


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build")
    b.add_argument("nitro", type=Path)
    b.add_argument("--sr", type=int, default=48000)
    b.add_argument("--chunk", type=int, default=32)
    b.add_argument("--exact", action="store_true", help="drop Nitro's fast-math flags (bit-exact comparisons)")
    args = ap.parse_args()
    nitro_harness.C_DRIVER = patch_driver(nitro_harness.C_DRIVER)
    print(nitro_harness.build(args.nitro.resolve(), args.sr, args.chunk, args.exact))


if __name__ == "__main__":
    main()
