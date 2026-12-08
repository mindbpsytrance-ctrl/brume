"""Expands a Clouds Nitro template (*.nitro.in) into plain Nitro.

  @INCLUDE f@          the text of f (relative to the including file, recursively, once each)
  @FX_ENGINE p size fmt@  an instance of clouds/dsp/fx/fx_engine.h, its members and functions
                       prefixed `p_` (FxEngine<size, fmt>, fmt = f32 | 12 | 16); see fx_engine()
  @TABLE_DECLS@        the lookup tables the expanded text uses (clouds/resources.cc,
                       stmlib/dsp/units.cc, clouds/dsp/mu_law.cc), as member arrays, plus
                       `void init_tables()` that fills them: call it from the runtime-magic block
  -D KEY=VALUE         replaces @KEY@ (before and after the includes)

usage: python3 -I build_nitro.py TEMPLATE.nitro.in OUT.nitro [-D KEY=VALUE ...]
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT / "tools"))
import extract_tables  # noqa: E402

ER = ROOT / "upstream/eurorack"
SOURCES = [ER / "clouds/resources.cc", ER / "stmlib/dsp/units.cc"]


def all_tables():
    found = {}
    for src in SOURCES:
        for name, ntype, values in extract_tables.tables(src.read_text()):
            found[name] = (ntype, values)
    # mu_law.cc's table is not const: `int16_t lut_ulaw[256] = { ... };`
    m = re.search(r"int16_t (lut_ulaw)\[256\] = \{(.*?)\};", (ER / "clouds/dsp/mu_law.cc").read_text(), re.S)
    found[m.group(1)] = ("i16", [v.strip() for v in m.group(2).split(",") if v.strip()])
    # stmlib/dsp/atan.cc's table has its size in the declaration: `uint16_t atan_lut[513] = {`
    m = re.search(r"const uint16_t (atan_lut)\[513\] = \{(.*?)\};", (ER / "stmlib/dsp/atan.cc").read_text(), re.S)
    found[m.group(1)] = ("i32", [v.strip() for v in m.group(2).split(",") if v.strip()])
    return found


def fx_engine(prefix: str, size: int, fmt: str) -> str:
    """clouds/dsp/fx/fx_engine.h (Emilie Gillet, MIT) for one FxEngine<size, format> instance.

    The Context (accumulator, previous read, LFO values, write pointer copy) becomes members of
    the instance: one context is live at a time per engine, as in every upstream user. Delay
    lines are addressed by (base, length) from the Reserve<> chain. Formats: 12 / 16-bit store
    the clipped int16 (Compress) in an i16 array; f32 stores floats.
    """
    p = prefix
    if size & (size - 1):
        sys.exit(f"FX_ENGINE {p}: size {size} is not a power of two")
    if fmt == "f32":
        cell, decompress, compress = "f32", "v", "v"
    elif fmt in ("12", "16"):
        scale = "4096.0" if fmt == "12" else "32768.0"
        cell = "i16"
        decompress = f"cast(v, f32) / {scale}"
        compress = f"cast(clip16(cast(v * {scale}, i32)), i16)"
    else:
        sys.exit(f"FX_ENGINE {p}: format {fmt} (f32, 12 or 16)")
    mask = size - 1
    return f"""
    // ---- FxEngine<{size}, {'FORMAT_32_BIT' if fmt == 'f32' else 'FORMAT_' + fmt + '_BIT'}> `{p}` (clouds/dsp/fx/fx_engine.h) ----
    {cell}[{size}] {p}_buffer;
    i32 {p}_write_ptr = 0;
    f32 {p}_acc = 0.0;
    f32 {p}_prev = 0.0;
    f32[2] {p}_lfo_value;
    f32[2] {p}_lfo_y1;          // stmlib CosineOscillator (approximate) x2
    f32[2] {p}_lfo_y0;
    f32[2] {p}_lfo_iir;
    f32[2] {p}_lfo_initial;

    void {p}_clear()
    {{
        for (i32 i = 0; (i < {size}); ++i) {p}_buffer[i] = {'0.0' if fmt == 'f32' else 'cast(0, i16)'};
        {p}_write_ptr = 0;
    }}
    void {p}_set_lfo_frequency(i32 k, f32 frequency_in)
    {{
        f32 frequency = frequency_in * 32.0;
        f32 sign = 16.0;
        frequency = frequency - 0.25;
        if (frequency < 0.0) frequency = -frequency;
        else
        {{
            if (frequency > 0.5) frequency = frequency - 0.5;
            else sign = -16.0;
        }}
        {p}_lfo_iir[k] = sign * frequency * (1.0 - 2.0 * frequency);
        {p}_lfo_initial[k] = {p}_lfo_iir[k] * 0.25;
        {p}_lfo_y1[k] = {p}_lfo_initial[k];
        {p}_lfo_y0[k] = 0.5;
    }}
    f32 {p}_lfo_next(i32 k)
    {{
        f32 t = {p}_lfo_y0[k];
        {p}_lfo_y0[k] = {p}_lfo_iir[k] * {p}_lfo_y0[k] - {p}_lfo_y1[k];
        {p}_lfo_y1[k] = t;
        return t + 0.5;
    }}
    void {p}_start()
    {{
        {p}_write_ptr = {p}_write_ptr - 1;
        if ({p}_write_ptr < 0) {p}_write_ptr = {p}_write_ptr + {size};
        {p}_acc = 0.0;
        {p}_prev = 0.0;
        if (({p}_write_ptr & 31) == 0)
        {{
            {p}_lfo_value[0] = {p}_lfo_next(0);
            {p}_lfo_value[1] = {p}_lfo_next(1);
        }}
        else
        {{
            {p}_lfo_value[0] = {p}_lfo_y1[0] + 0.5;
            {p}_lfo_value[1] = {p}_lfo_y1[1] + 0.5;
        }}
    }}
    f32 {p}_decompress({cell} v) {{ return {decompress}; }}
    {cell} {p}_compress(f32 v) {{ return {compress}; }}
    void {p}_load(f32 value) {{ {p}_acc = value; }}
    void {p}_read_value(f32 value, f32 scale) {{ {p}_acc = {p}_acc + value * scale; }}
    // Read(d, offset, scale); a TAIL read is address base + length - 1
    void {p}_read(i32 address, f32 scale)
    {{
        f32 r = {p}_decompress({p}_buffer[({p}_write_ptr + address) & {mask}]);
        {p}_prev = r;
        {p}_acc = {p}_acc + r * scale;
    }}
    void {p}_write(i32 address, f32 scale)
    {{
        {p}_buffer[({p}_write_ptr + address) & {mask}] = {p}_compress({p}_acc);
        {p}_acc = {p}_acc * scale;
    }}
    void {p}_write_all_pass(i32 address, f32 scale)
    {{
        {p}_write(address, scale);
        {p}_acc = {p}_acc + {p}_prev;
    }}
    void {p}_interpolate(i32 base, f32 offset, f32 scale)
    {{
        i32 offset_integral = cast(offset, i32);
        f32 offset_fractional = offset - cast(offset_integral, f32);
        f32 a = {p}_decompress({p}_buffer[({p}_write_ptr + offset_integral + base) & {mask}]);
        f32 b = {p}_decompress({p}_buffer[({p}_write_ptr + offset_integral + base + 1) & {mask}]);
        f32 x = a + (b - a) * offset_fractional;
        {p}_prev = x;
        {p}_acc = {p}_acc + x * scale;
    }}
    void {p}_interpolate_lfo(i32 base, f32 offset, i32 lfo, f32 amplitude, f32 scale)
    {{
        {p}_interpolate(base, offset + amplitude * {p}_lfo_value[lfo], scale);
    }}
"""


def expand(text: str, base: Path, seen: set, depth: int = 0) -> str:
    if depth > 8:
        sys.exit("@INCLUDE nested too deep")

    def include(m):
        path = (base / m.group(1)).resolve()
        if path in seen:
            return f"// (already included: {path.name})"
        seen.add(path)
        return expand(path.read_text(), path.parent, seen, depth + 1)

    text = re.sub(r"@INCLUDE ([\w.\-/]+)@", include, text)
    return re.sub(r"@FX_ENGINE (\w+) (\d+) (\w+)@", lambda m: fx_engine(m.group(1), int(m.group(2)), m.group(3)), text)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("template", type=Path)
    ap.add_argument("out", type=Path)
    ap.add_argument("-D", dest="defines", action="append", default=[], metavar="KEY=VALUE")
    args = ap.parse_args()
    defines = dict(d.split("=", 1) for d in args.defines)

    def define(t):
        for key, val in defines.items():
            t = t.replace(f"@{key}@", val)
        return t

    text = define(expand(define(args.template.read_text()), args.template.parent, set()))
    code = re.sub(r"//[^\n]*", "", text.replace("@TABLE_DECLS@", ""))
    tables = all_tables()
    used = [name for name in tables if re.search(rf"\b{name}\b", code)]
    decls, fills = [], []
    for name in used:
        ntype, values = tables[name]
        body = ", ".join(extract_tables.nitro_value(v, ntype) for v in values)
        # Not `const`: a const array indexed at run time compiles to invalid LLVM.
        decls.append(f"    {ntype}[{len(values)}] {name};")
        fills.append(f"        {name} = [{body}];")
    decls.append("    void init_tables()\n    {\n" + "\n".join(fills) + "\n    }")
    text = text.replace("@TABLE_DECLS@", "\n".join(decls))
    leftover = re.findall(r"@[A-Z0-9_]+@", text)
    if leftover:
        sys.exit(f"unexpanded placeholders: {leftover}")
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(text)
    print(f"{args.out}: tables {', '.join(used) or '-'}")


if __name__ == "__main__":
    main()
