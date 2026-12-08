"""Offline Nitro test bench: runs a Nitro component outside Bitwig and writes a float WAV.

Bitwig's own Nitro front end (via tools/nitro-ll) turns the component into LLVM IR, clang
compiles that IR with a generated C driver, and the driver feeds it notes and port values
chunk by chunk, the way the host does, then writes every audio output to a 32-bit float WAV.

usage:
  python3 -I nitro_harness.py build COMPONENT.nitro [--sr 48000] [--chunk 32] [--exact] -> prints the binary path
  BINARY [--seconds 2] [--set port=value ...] [--note t:key:vel:dur ...] out.wav

  --set    an audio_inport or value_inport held at a constant value (default: its Nitro default)
  --note   on the first NoteEvent port: NOTE_ON at t seconds, NOTE_OFF dur seconds later
  --bend   t:semitones, a PARAMETER_TRANSPOSE event (pitch expression) on that port
  --at     t:port=value, an audio input's value from t seconds on (in time order; chunk resolution)
"""
from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
NITRO_LL = HERE / "nitro-ll" / "run.sh"

C_DRIVER = r"""
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

typedef struct { void* data; void* fn; void* aux; int32_t count; int32_t unk; int32_t stride; int32_t pad; } EvPort;
typedef struct { int32_t type, channel, key; float v; int32_t a, b, c; uint8_t rest[16]; } NoteEvent;
typedef struct { int32_t index; NoteEvent e; } NoteEntry;
typedef struct { int32_t index; int32_t v; } I32Entry;
typedef struct { int32_t index; float v; } F32Entry;

extern int64_t @P@_sizeof(void);
extern void @P@_ctor(void*, void*, void*);
extern void @P@_init_value_outports(void*, EvPort*);
extern int32_t @P@_process(void*, void*, int64_t, void*, int64_t*, EvPort*, EvPort*);
__attribute__((weak)) void @P@_start(void*, int32_t);

#define CHUNK @CHUNK@
#define SR @SR@
enum { A_IN = @N_AUDIO_IN@, A_OUT = @N_AUDIO_OUT@, EV_IN = @N_EV_IN@ };
/* audio inputs: name, width (floats per frame), default */
static const char* a_in_name[] = { @A_IN_NAMES@ };
static const int a_in_width[] = { @A_IN_WIDTHS@ };
static float a_in_value[] = { @A_IN_DEFAULTS@ };
static const int a_out_width[] = { @A_OUT_WIDTHS@ };
/* event inputs, in the order of __evInputs: kind 0 = NoteEvent, 1 = i32 value, 2 = f32 value */
static const char* ev_name[] = { @EV_NAMES@ };
static const int ev_kind[] = { @EV_KINDS@ };
static double ev_value[] = { @EV_DEFAULTS@ };

static void ev_out_grow(void* port) { ((EvPort*)port)->count = 0; }
typedef struct { double t; int key; float vel; int on; } Note;  /* on: 1 note on, 0 note off, 2 transpose (vel = semitones) */

int main(int argc, char** argv) {
  double seconds = 2.0;
  const char* out_path = NULL;
  Note notes[1024]; int n_notes = 0;
  struct { double t; int port; float v; } at_q[256]; int n_at = 0, next_at = 0;
  for (int i = 1; i < argc; ++i) {
    if (!strcmp(argv[i], "--seconds") && i + 1 < argc) seconds = atof(argv[++i]);
    else if (!strcmp(argv[i], "--set") && i + 1 < argc) {
      char* kv = argv[++i]; char* eq = strchr(kv, '=');
      if (!eq) { fprintf(stderr, "--set needs port=value\n"); return 2; }
      *eq = 0; int found = 0;
      for (int k = 0; k < A_IN; ++k) if (!strcmp(a_in_name[k], kv)) { a_in_value[k] = atof(eq + 1); found = 1; }
      for (int k = 0; k < EV_IN; ++k) if (!strcmp(ev_name[k], kv)) { ev_value[k] = atof(eq + 1); found = 1; }
      if (!found) { fprintf(stderr, "no input port named %s\n", kv); return 2; }
    } else if (!strcmp(argv[i], "--note") && i + 1 < argc) {
      double t, dur; int key; float vel;
      if (sscanf(argv[++i], "%lf:%d:%f:%lf", &t, &key, &vel, &dur) != 4 || n_notes > 1020) { fprintf(stderr, "--note t:key:vel:dur\n"); return 2; }
      notes[n_notes++] = (Note){ t, key, vel, 1 };
      notes[n_notes++] = (Note){ t + dur, key, 0.0f, 0 };
    } else if (!strcmp(argv[i], "--bend") && i + 1 < argc) {
      double t; float st;
      if (sscanf(argv[++i], "%lf:%f", &t, &st) != 2 || n_notes > 1020) { fprintf(stderr, "--bend t:semitones\n"); return 2; }
      notes[n_notes++] = (Note){ t, 0, st, 2 };
    } else if (!strcmp(argv[i], "--at") && i + 1 < argc) {
      /* t:port=value: an audio input's value from t seconds on (chunk resolution) */
      char* spec = argv[++i]; char* colon = strchr(spec, ':'); char* eq = colon ? strchr(colon, '=') : NULL;
      if (!colon || !eq || n_at > 250) { fprintf(stderr, "--at t:port=value\n"); return 2; }
      *colon = 0; *eq = 0; int found = -1;
      for (int k = 0; k < A_IN; ++k) if (!strcmp(a_in_name[k], colon + 1)) found = k;
      if (found < 0) { fprintf(stderr, "no audio input named %s\n", colon + 1); return 2; }
      at_q[n_at].t = atof(spec); at_q[n_at].port = found; at_q[n_at].v = (float)atof(eq + 1); ++n_at;
    } else out_path = argv[i];
  }
  if (!out_path) { fprintf(stderr, "usage: %s [--seconds S] [--set port=v] [--note t:key:vel:dur] out.wav\n", argv[0]); return 2; }

  void* self = aligned_alloc(64, ((size_t)@P@_sizeof() + 63) / 64 * 64);
  memset(self, 0, (size_t)@P@_sizeof());
  static uint8_t mono_ctx[4096], shm[4096];
  @P@_ctor(self, mono_ctx, shm);
  /* value outports (send PORT VALUE): each gets a buffer of 64 entries; the core calls fn when
     count reaches the capacity (field after count), which here just empties it */
  EvPort ev_out[16]; memset(ev_out, 0, sizeof ev_out);
  static uint8_t ev_out_buf[16][64 * 16];
  for (int k = 0; k < 16; ++k) { ev_out[k].data = ev_out_buf[k]; ev_out[k].fn = (void*)ev_out_grow; ev_out[k].unk = 64; }
  @P@_init_value_outports(self, ev_out);
  if (@P@_start) @P@_start(self, 0);

  float* in_buf[A_IN > 0 ? A_IN : 1];
  float* out_buf[A_OUT > 0 ? A_OUT : 1];
  for (int k = 0; k < A_IN; ++k) in_buf[k] = aligned_alloc(64, CHUNK * a_in_width[k] * sizeof(float));
  int out_channels = 0;
  for (int k = 0; k < A_OUT; ++k) { out_buf[k] = aligned_alloc(64, CHUNK * a_out_width[k] * sizeof(float)); out_channels += a_out_width[k]; }

  EvPort ev_in[EV_IN > 0 ? EV_IN : 1]; memset(ev_in, 0, sizeof ev_in);
  static NoteEntry note_q[2048]; static I32Entry i32_q[EV_IN > 0 ? EV_IN : 1]; static F32Entry f32_q[EV_IN > 0 ? EV_IN : 1];

  const long total = (long)(seconds * SR);
  float* wav = calloc((size_t)total * (out_channels ? out_channels : 1), sizeof(float));
  int sorted_notes = 0;
  /* sort notes by time */
  for (int a = 0; a < n_notes; ++a) for (int b = a + 1; b < n_notes; ++b)
    if (notes[b].t < notes[a].t || (notes[b].t == notes[a].t && notes[b].on == 0 && notes[a].on == 1)) { Note x = notes[a]; notes[a] = notes[b]; notes[b] = x; }
  (void)sorted_notes;
  int next_note = 0;
  for (long pos = 0; pos < total; pos += CHUNK) {
    while (next_at < n_at && (long)(at_q[next_at].t * SR) < pos + CHUNK) { a_in_value[at_q[next_at].port] = at_q[next_at].v; ++next_at; }
    for (int k = 0; k < A_IN; ++k) for (int j = 0; j < CHUNK * a_in_width[k]; ++j) in_buf[k][j] = a_in_value[k];
    for (int k = 0; k < EV_IN; ++k) {
      ev_in[k].count = 0;
      if (ev_kind[k] == 0) {
        int n = 0;
        while (next_note < n_notes && (long)(notes[next_note].t * SR) < pos + CHUNK) {
          Note* nt = &notes[next_note++];
          long at = (long)(nt->t * SR) - pos; if (at < 0) at = 0;
          NoteEntry* q = &note_q[n++]; memset(q, 0, sizeof *q);
          q->index = (int32_t)at; q->e.type = nt->on == 2 ? 2 : (nt->on ? 0 : 1); q->e.channel = 0; q->e.key = nt->key; q->e.v = nt->vel;
        }
        ev_in[k].data = note_q; ev_in[k].count = n; ev_in[k].stride = sizeof(NoteEntry);
      } else if (pos == 0) {
        /* a value port's initial value: index INT32_MIN, delivered at the start of the chunk */
        if (ev_kind[k] == 1) { i32_q[k].index = INT32_MIN; i32_q[k].v = (int32_t)ev_value[k]; ev_in[k].data = &i32_q[k]; ev_in[k].stride = sizeof(I32Entry); }
        else { f32_q[k].index = INT32_MIN; f32_q[k].v = (float)ev_value[k]; ev_in[k].data = &f32_q[k]; ev_in[k].stride = sizeof(F32Entry); }
        ev_in[k].count = 1;
      }
    }
    int64_t out_compressed = 0;
    for (int k = 0; k < 16; ++k) ev_out[k].count = 0;
    @P@_process(self, in_buf, 0, out_buf, &out_compressed, ev_in, ev_out);
    long n = total - pos < CHUNK ? total - pos : CHUNK;
    for (long j = 0; j < n; ++j) {
      int c = 0;
      for (int k = 0; k < A_OUT; ++k) for (int w = 0; w < a_out_width[k]; ++w, ++c) {
        long src = (out_compressed >> k) & 1 ? w : j * a_out_width[k] + w;
        wav[(pos + j) * out_channels + c] = out_buf[k][src];
      }
    }
  }
  FILE* f = fopen(out_path, "wb"); if (!f) { perror(out_path); return 1; }
  uint32_t bytes = (uint32_t)(total * out_channels * 4), u; uint16_t s;
  fwrite("RIFF", 1, 4, f); u = 36 + bytes; fwrite(&u, 4, 1, f); fwrite("WAVEfmt ", 1, 8, f);
  u = 16; fwrite(&u, 4, 1, f); s = 3; fwrite(&s, 2, 1, f); s = (uint16_t)out_channels; fwrite(&s, 2, 1, f);
  u = SR; fwrite(&u, 4, 1, f); u = SR * out_channels * 4; fwrite(&u, 4, 1, f); s = (uint16_t)(out_channels * 4); fwrite(&s, 2, 1, f);
  s = 32; fwrite(&s, 2, 1, f); fwrite("data", 1, 4, f); fwrite(&bytes, 4, 1, f);
  fwrite(wav, 4, (size_t)total * out_channels, f); fclose(f);
  return 0;
}
"""

PORT_RE = re.compile(
    r"^\s*(audio_inport|audio_outport|value_inport|event_inport)\s+(\w+)(?:<(\d+)>)?\s+(\w+)\s*(?:=\s*([^;{]+))?",
    re.M,
)


def parse_ports(source: str):
    ports = []
    for kind, ntype, width, name, default in PORT_RE.findall(_strip_comments(source)):
        ports.append((kind, ntype, int(width) if width else 1, name, (default or "").strip()))
    return ports


def _strip_comments(s: str) -> str:
    return re.sub(r"//[^\n]*", "", s)


def ev_port_order(ir: str):
    """Event-port names in __evInputs order, from process_0's bitcasts."""
    order = {}
    for idx, name in re.findall(r"getelementptr %InternalEventPort, %InternalEventPort\* %__evInputs, i64 (\d+)\n%\d+ = bitcast %InternalEventPort\* %\d+ to %InternalEventPort_(\w+)\*", ir):
        order.setdefault(int(idx), name)
    return [order[i] for i in sorted(order)]


def c_list(items):
    return ", ".join(items) if items else "0"


def build(nitro: Path, sr: int, chunk: int, exact: bool = False) -> Path:
    out_dir = nitro.parent / "build" / nitro.stem
    out_dir.mkdir(parents=True, exist_ok=True)
    log = subprocess.run(
        ["sh", str(NITRO_LL), str(out_dir), str(nitro)],
        capture_output=True, text=True, env={"PATH": "/usr/bin:/bin", "SR": str(sr), "CHUNK": str(chunk), "BLOCK": str(chunk)},
    )
    ll = out_dir / (nitro.stem + ".ll")
    if "OK\t" not in log.stdout or not ll.exists():
        sys.exit(f"Nitro front end failed:\n{log.stdout}{log.stderr}")
    ir = ll.read_text()
    m = re.search(r"; sr=(\d+),bs=(\d+),osf=[\d.]+,cs=(\d+)", ir)
    if not m or (int(m.group(1)), int(m.group(2)), int(m.group(3))) != (sr, chunk, chunk):
        sys.exit(f"IR header {m and m.group(0)} does not match sr={sr} bs=cs={chunk}")

    pm = re.search(r"define external i64 @(__NC\w+?)_sizeof\(", ir)
    if not pm:
        sys.exit("no component found in the IR")
    ports = parse_ports(nitro.read_text())
    a_in = [p for p in ports if p[0] == "audio_inport"]
    a_out = [p for p in ports if p[0] == "audio_outport"]
    ev_ports = {p[3]: p for p in ports if p[0] in ("value_inport", "event_inport")}
    ev_names = ev_port_order(ir)
    missing = set(ev_ports) - set(ev_names)
    if missing:
        sys.exit(f"event ports not found in the IR: {missing}")

    def num(default, fallback="0.0"):
        d = default.rstrip("f") if default else fallback
        return d if re.fullmatch(r"-?[\d.]+", d) else fallback

    kinds = []
    for name in ev_names:
        kind, ntype = ev_ports[name][0], ev_ports[name][1]
        kinds.append("0" if kind == "event_inport" else ("1" if ntype in ("i32", "bool") else "2"))
    driver = C_DRIVER
    for key, val in {
        "P": pm.group(1), "CHUNK": str(chunk), "SR": str(sr),
        "N_AUDIO_IN": str(len(a_in)), "N_AUDIO_OUT": str(len(a_out)), "N_EV_IN": str(len(ev_names)),
        "A_IN_NAMES": c_list([f'"{p[3]}"' for p in a_in]),
        "A_IN_WIDTHS": c_list([str(p[2]) for p in a_in]),
        "A_IN_DEFAULTS": c_list([num(p[4]) for p in a_in]),
        "A_OUT_WIDTHS": c_list([str(p[2]) for p in a_out]),
        "EV_NAMES": c_list([f'"{n}"' for n in ev_names]),
        "EV_KINDS": c_list(kinds),
        "EV_DEFAULTS": c_list([num(ev_ports[n][4]) for n in ev_names]),
    }.items():
        driver = driver.replace(f"@{key}@", val)
    (out_dir / "driver.c").write_text(driver)
    binary = out_dir / (nitro.stem + ("_exact" if exact else ""))
    source_ll = ll
    if exact:
        # Without Nitro's fast-math flags the float operations run exactly as written, in order,
        # as the C++ reference does: a correct port then matches it bit for bit.
        source_ll = out_dir / (nitro.stem + "_exact.ll")
        source_ll.write_text(re.sub(r" fast ", " ", ir))
    cc = subprocess.run(
        ["clang", "-O2", "-w", str(source_ll), str(out_dir / "driver.c"), "-o", str(binary), "-lm"],
        capture_output=True, text=True,
    )
    if cc.returncode:
        sys.exit(cc.stderr)
    return binary


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build")
    b.add_argument("nitro", type=Path)
    b.add_argument("--sr", type=int, default=48000)
    b.add_argument("--chunk", type=int, default=32)
    b.add_argument("--exact", action="store_true", help="drop Nitro's fast-math flags (bit-exact comparisons)")
    args = ap.parse_args()
    print(build(args.nitro.resolve(), args.sr, args.chunk, args.exact))


if __name__ == "__main__":
    main()
