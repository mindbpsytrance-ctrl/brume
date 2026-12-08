// Reference renderer: runs Mutable Instruments' original Clouds DSP (MIT, Emilie Gillet)
// on the desktop, from an input WAV (or a built-in test signal) to a 32-bit float WAV, so a
// Nitro port can be compared sample by sample against the original.
//
// Everything runs at the module's 32 kHz, in blocks of 32 frames, as the codec interrupt
// does. Parameters go straight into clouds::Parameters (the CvScaler, i.e. the module's
// knob/CV smoothing and the BLEND knob's 4-way mode, is the hardware UI: not modelled).
// Prepare() (the module's main loop) runs once after every block, as clouds/test does.
//
// usage: clouds_render [options] out.wav
//  --unit U            processor (default) | diffuser | reverb | pitch_shifter | mu_law | src
//
//  input (all units):
//  --input FILE.wav    16-bit PCM or 32-bit float, mono or stereo, taken as 32 kHz
//  --synth KIND        built-in signal when no --input: melody (default), sine, noise, clicks
//  --write-input F.wav also write the exact input used (int16 / 32768, float WAV, stereo):
//                      feed this file to the Nitro bench
//  --seconds S         (4)
//
//  processor:
//  --mode M            granular | stretch | looping | spectral  (or 0..3)   (granular)
//  --quality Q         0..3: bit 0 = mono, bit 1 = low fidelity (8-bit mu-law, 16 kHz)  (0)
//  --position --size --density --texture --dry-wet --spread --feedback --reverb   0..1
//  --pitch SEMITONES   -48..48                                                       (0)
//  --freeze T0:T1      freeze between T0 and T1 seconds (repeatable)
//  --gate T0:T1        the gate (TRIG held) high between T0 and T1 (repeatable; also high
//                      during a trigger's block, as before)
//  --trigger T         a one-block trigger at T seconds (repeatable)
//  defaults: position 0.5 size 0.5 density 0.6 texture 0.5 dry-wet 1 others 0
//
//  diffuser:       --amount A (0.5)               float in -> float out
//  reverb:         --amount --time --diffusion --gain --lp   (as GranularProcessor sets them
//                  for reverb knob 0.5: 0.257 0.649 0.7 0.2 0.6)
//  pitch_shifter:  --pitch SEMITONES --size S
//  mu_law:         int16 -> Lin2MuLaw -> MuLaw2Lin, out = value / 32768
//  src:            the low-fidelity path: 2x down then 2x up (45-tap filter)
//
// Output: processor = the codec's int16 output / 32768; other units = their float output.

#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <string>
#include <vector>

#include "clouds/dsp/granular_processor.h"
#include "clouds/dsp/mu_law.h"
#include "clouds/resources.h"

using namespace clouds;

static const int kSampleRate = 32000;
static const int kBlock = 32;

static void WriteWav(const char* path, const std::vector<float>& interleaved, int channels, int rate) {
  FILE* f = fopen(path, "wb");
  if (!f) { perror(path); exit(1); }
  uint32_t data_bytes = interleaved.size() * 4;
  auto u32 = [&](uint32_t v) { fwrite(&v, 4, 1, f); };
  auto u16 = [&](uint16_t v) { fwrite(&v, 2, 1, f); };
  fwrite("RIFF", 1, 4, f); u32(36 + data_bytes); fwrite("WAVE", 1, 4, f);
  fwrite("fmt ", 1, 4, f); u32(16); u16(3); u16(channels); u32(rate);
  u32(rate * channels * 4); u16(channels * 4); u16(32);
  fwrite("data", 1, 4, f); u32(data_bytes);
  fwrite(interleaved.data(), 4, interleaved.size(), f);
  fclose(f);
}

// Reads a WAV as stereo int16 frames (mono is duplicated, float is scaled and clipped).
static std::vector<ShortFrame> ReadWav(const char* path) {
  FILE* f = fopen(path, "rb");
  if (!f) { perror(path); exit(1); }
  std::vector<uint8_t> d;
  uint8_t buf[65536]; size_t n;
  while ((n = fread(buf, 1, sizeof buf, f)) > 0) d.insert(d.end(), buf, buf + n);
  fclose(f);
  if (d.size() < 12 || memcmp(&d[0], "RIFF", 4) || memcmp(&d[8], "WAVE", 4)) { fprintf(stderr, "%s: not a WAV\n", path); exit(1); }
  int fmt = 0, channels = 0, bits = 0; uint32_t rate = 0;
  std::vector<ShortFrame> out;
  size_t pos = 12;
  while (pos + 8 <= d.size()) {
    uint32_t size; memcpy(&size, &d[pos + 4], 4);
    const uint8_t* body = &d[pos + 8];
    if (!memcmp(&d[pos], "fmt ", 4)) {
      uint16_t v; memcpy(&v, body, 2); fmt = v; memcpy(&v, body + 2, 2); channels = v;
      memcpy(&rate, body + 4, 4); memcpy(&v, body + 14, 2); bits = v;
      if (fmt == 0xfffe) { memcpy(&v, body + 24, 2); fmt = v; }
    } else if (!memcmp(&d[pos], "data", 4)) {
      size = std::min<size_t>(size, d.size() - pos - 8);
      int bytes = bits / 8;
      size_t frames = size / (bytes * channels);
      for (size_t i = 0; i < frames; ++i) {
        float s[2] = { 0, 0 };
        for (int c = 0; c < std::min(channels, 2); ++c) {
          const uint8_t* p = body + (i * channels + c) * bytes;
          if (fmt == 1 && bits == 16) { int16_t x; memcpy(&x, p, 2); s[c] = x; }
          else if (fmt == 3 && bits == 32) { float x; memcpy(&x, p, 4); s[c] = x * 32768.0f; }
          else { fprintf(stderr, "%s: only 16-bit PCM or 32-bit float\n", path); exit(1); }
        }
        if (channels == 1) s[1] = s[0];
        ShortFrame fr;
        fr.l = stmlib::Clip16(static_cast<int32_t>(s[0]));
        fr.r = stmlib::Clip16(static_cast<int32_t>(s[1]));
        out.push_back(fr);
      }
    }
    pos += 8 + size + (size & 1);
  }
  if (rate != (uint32_t)kSampleRate) fprintf(stderr, "warning: %s is %u Hz, played as 32000 Hz\n", path, rate);
  return out;
}

// Deterministic test signals, as int16 stereo frames.
static std::vector<ShortFrame> Synth(const std::string& kind, size_t total) {
  std::vector<ShortFrame> out(total);
  uint32_t rng = 1;
  auto noise = [&]() { rng = rng * 1664525u + 1013904223u; return (int32_t)(rng >> 16) - 32768; };
  // melody: plucked saw-ish notes, a different pattern on each side.
  static const int kNotes[8] = { 57, 60, 64, 67, 69, 67, 64, 62 };
  double phase_l = 0, phase_r = 0;
  for (size_t i = 0; i < total; ++i) {
    double t = (double)i / kSampleRate;
    double l = 0, r = 0;
    if (kind == "sine") {
      l = r = 0.5 * sin(2 * M_PI * 400.0 * t);
    } else if (kind == "noise") {
      l = noise() / 65536.0; r = noise() / 65536.0;
    } else if (kind == "clicks") {
      size_t k = i % (kSampleRate / 4);
      l = r = k < 64 ? (k & 8 ? 0.8 : -0.8) * (1.0 - k / 64.0) : 0.0;
    } else {  // melody
      size_t step = (size_t)(t * 4.0);
      double since = t - step / 4.0;
      double env = exp(-since * 6.0);
      double fl = 440.0 * pow(2.0, (kNotes[step % 8] - 69) / 12.0);
      double fr = 440.0 * pow(2.0, (kNotes[(step * 3 + 2) % 8] - 57) / 12.0);
      phase_l += fl / kSampleRate; phase_l -= floor(phase_l);
      phase_r += fr / kSampleRate; phase_r -= floor(phase_r);
      double sl = sin(2 * M_PI * phase_l) + 0.3 * sin(4 * M_PI * phase_l) + 0.15 * sin(6 * M_PI * phase_l);
      double sr = sin(2 * M_PI * phase_r) + 0.4 * sin(6 * M_PI * phase_r);
      l = 0.45 * env * sl;
      r = 0.35 * env * sr;
    }
    out[i].l = stmlib::Clip16((int32_t)(l * 32767.0));
    out[i].r = stmlib::Clip16((int32_t)(r * 32767.0));
  }
  return out;
}

static int ParseMode(const std::string& s) {
  if (s == "granular" || s == "0") return PLAYBACK_MODE_GRANULAR;
  if (s == "stretch" || s == "1") return PLAYBACK_MODE_STRETCH;
  if (s == "looping" || s == "2") return PLAYBACK_MODE_LOOPING_DELAY;
  if (s == "spectral" || s == "3") return PLAYBACK_MODE_SPECTRAL;
  fprintf(stderr, "unknown mode %s\n", s.c_str()); exit(2);
}

// The module's memory: 116 KB of main RAM and 64 KB of CCM (clouds.cc).
static uint8_t block_mem[118784];
static uint8_t block_ccm[65536 - 128];
static GranularProcessor processor;
static float fx_float_mem[2048];
static uint16_t fx_u16_mem[16384];

int main(int argc, char** argv) {
  std::string unit = "processor", synth = "melody", input_path, write_input;
  int mode = PLAYBACK_MODE_GRANULAR, quality = 0;
  float seconds = 4.0f;
  float position = 0.5f, size = 0.5f, density = 0.6f, texture = 0.5f, dry_wet = 1.0f;
  float spread = 0.0f, feedback = 0.0f, reverb = 0.0f, pitch = 0.0f;
  float amount = -1.0f, time = 0.649f, diffusion = 0.7f, gain = 0.2f, lp = 0.6f;
  std::vector<std::pair<float, float> > freezes;
  std::vector<std::pair<float, float> > gates;
  std::vector<float> triggers;
  const char* out_path = nullptr;
  for (int i = 1; i < argc; ++i) {
    std::string a = argv[i];
    auto next = [&]() -> const char* { if (i + 1 >= argc) { fprintf(stderr, "%s needs a value\n", a.c_str()); exit(2); } return argv[++i]; };
    if (a == "--unit") unit = next();
    else if (a == "--input") input_path = next();
    else if (a == "--synth") synth = next();
    else if (a == "--write-input") write_input = next();
    else if (a == "--seconds") seconds = atof(next());
    else if (a == "--mode") mode = ParseMode(next());
    else if (a == "--quality") quality = atoi(next()) & 3;
    else if (a == "--position") position = atof(next());
    else if (a == "--size") size = atof(next());
    else if (a == "--density") density = atof(next());
    else if (a == "--texture") texture = atof(next());
    else if (a == "--dry-wet") dry_wet = atof(next());
    else if (a == "--spread") spread = atof(next());
    else if (a == "--feedback") feedback = atof(next());
    else if (a == "--reverb") reverb = atof(next());
    else if (a == "--pitch") pitch = atof(next());
    else if (a == "--amount") amount = atof(next());
    else if (a == "--time") time = atof(next());
    else if (a == "--diffusion") diffusion = atof(next());
    else if (a == "--gain") gain = atof(next());
    else if (a == "--lp") lp = atof(next());
    else if (a == "--freeze") {
      float t0, t1;
      if (sscanf(next(), "%f:%f", &t0, &t1) != 2) { fprintf(stderr, "--freeze T0:T1\n"); return 2; }
      freezes.push_back(std::make_pair(t0, t1));
    } else if (a == "--gate") {
      float t0, t1;
      if (sscanf(next(), "%f:%f", &t0, &t1) != 2) { fprintf(stderr, "--gate T0:T1\n"); return 2; }
      gates.push_back(std::make_pair(t0, t1));
    } else if (a == "--trigger") triggers.push_back(atof(next()));
    else if (a[0] == '-') { fprintf(stderr, "unknown option %s\n", a.c_str()); return 2; }
    else out_path = argv[i];
  }
  if (!out_path) {
    fprintf(stderr, "usage: clouds_render [--unit processor|diffuser|reverb|pitch_shifter|mu_law|src] [options] out.wav\n");
    return 2;
  }

  // Input, padded or cut to a whole number of blocks.
  size_t total = (size_t)(seconds * kSampleRate) / kBlock * kBlock;
  std::vector<ShortFrame> input = input_path.empty() ? Synth(synth, total) : ReadWav(input_path.c_str());
  ShortFrame zero = { 0, 0 };
  input.resize(total, zero);
  if (!write_input.empty()) {
    std::vector<float> w;
    for (size_t i = 0; i < total; ++i) { w.push_back(input[i].l / 32768.0f); w.push_back(input[i].r / 32768.0f); }
    WriteWav(write_input.c_str(), w, 2, kSampleRate);
  }

  std::vector<float> wav;
  wav.reserve(total * 2);
  FloatFrame block[kBlock];
  auto load_float = [&](size_t start) {
    for (int j = 0; j < kBlock; ++j) {
      block[j].l = input[start + j].l / 32768.0f;
      block[j].r = input[start + j].r / 32768.0f;
    }
  };
  auto store_float = [&]() {
    for (int j = 0; j < kBlock; ++j) { wav.push_back(block[j].l); wav.push_back(block[j].r); }
  };

  if (unit == "processor") {
    processor.Init(block_mem, sizeof(block_mem), block_ccm, sizeof(block_ccm));
    processor.set_playback_mode(PlaybackMode(mode));
    processor.set_quality(quality);
    Parameters* p = processor.mutable_parameters();
    memset(p, 0, sizeof(*p));
    processor.Prepare();
    for (size_t i = 0; i < total; i += kBlock) {
      float t = (float)i / kSampleRate;
      float t_end = (float)(i + kBlock) / kSampleRate;
      bool freeze = false;
      for (auto& fz : freezes) freeze = freeze || (t >= fz.first && t < fz.second);
      bool trigger = false;
      for (float tt : triggers) trigger = trigger || (tt >= t && tt < t_end);
      p->freeze = freeze;
      p->trigger = trigger;
      bool gate = trigger;
      for (auto& g : gates) gate = gate || (t >= g.first && t < g.second);
      p->gate = gate;
      p->position = position;
      p->size = size;
      p->pitch = pitch;
      p->density = density;
      p->texture = texture;
      p->dry_wet = dry_wet;
      p->stereo_spread = spread;
      p->feedback = feedback;
      p->reverb = reverb;
      ShortFrame out[kBlock];
      processor.Process(&input[i], out, kBlock);
      processor.Prepare();
      for (int j = 0; j < kBlock; ++j) { wav.push_back(out[j].l / 32768.0f); wav.push_back(out[j].r / 32768.0f); }
    }
  } else if (unit == "diffuser") {
    static Diffuser d;
    d.Init(fx_float_mem);
    d.set_amount(amount < 0.0f ? 0.5f : amount);
    for (size_t i = 0; i < total; i += kBlock) { load_float(i); d.Process(block, kBlock); store_float(); }
  } else if (unit == "reverb") {
    static Reverb r;
    r.Init(fx_u16_mem);
    r.set_amount(amount < 0.0f ? 0.257f : amount);
    r.set_diffusion(diffusion);
    r.set_time(time);
    r.set_input_gain(gain);
    r.set_lp(lp);
    for (size_t i = 0; i < total; i += kBlock) { load_float(i); r.Process(block, kBlock); store_float(); }
  } else if (unit == "pitch_shifter") {
    static PitchShifter ps;
    ps.Init(fx_u16_mem);
    for (size_t i = 0; i < total; i += kBlock) {
      // As GranularProcessor::Process: ratio and size are set every block (size is smoothed).
      ps.set_ratio(stmlib::SemitonesToRatio(pitch));
      ps.set_size(size);
      load_float(i); ps.Process(block, kBlock); store_float();
    }
  } else if (unit == "mu_law") {
    for (size_t i = 0; i < total; ++i) {
      wav.push_back(MuLaw2Lin(Lin2MuLaw(input[i].l)) / 32768.0f);
      wav.push_back(MuLaw2Lin(Lin2MuLaw(input[i].r)) / 32768.0f);
    }
  } else if (unit == "src") {
    static SampleRateConverter<-kDownsamplingFactor, 45, src_filter_1x_2_45> down;
    static SampleRateConverter<+kDownsamplingFactor, 45, src_filter_1x_2_45> up;
    down.Init(); up.Init();
    FloatFrame half[kBlock / 2];
    for (size_t i = 0; i < total; i += kBlock) {
      load_float(i);
      down.Process(block, half, kBlock);
      up.Process(half, block, kBlock / 2);
      store_float();
    }
  } else {
    fprintf(stderr, "unknown unit %s\n", unit.c_str());
    return 2;
  }
  WriteWav(out_path, wav, 2, kSampleRate);
  fprintf(stderr, "%s: %s, %zu frames\n", out_path, unit.c_str(), wav.size() / 2);
  return 0;
}
