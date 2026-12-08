"""Extract Plaits' lookup tables from upstream resources.cc into Nitro const-array declarations.

usage: python3 -I extract_tables.py resources.cc NAME[,NAME...] > tables.nitro.in
Each table becomes:  const <type>[N] NAME = [v0, v1, ...];
"""
import re
from decimal import Decimal
import sys

TYPES = {"float": "f32", "int16_t": "i16", "int8_t": "i8", "uint8_t": "u8", "uint16_t": "u16", "uint32_t": "u32"}


def tables(text):
    for m in re.finditer(r"const (float|int16_t|int8_t|uint8_t|uint16_t|uint32_t) (\w+)\[\] = \{(.*?)\};", text, re.S):
        ctype, name, body = m.groups()
        body = re.sub(r"//.*", "", body)
        values = [v.strip() for v in body.split(",") if v.strip()]
        yield name, TYPES[ctype], values


def nitro_value(v, ntype):
    if ntype == "f32":
        # Nitro has no exponent notation: plain decimals, enough digits to round-trip an f32.
        out = format(Decimal(v.rstrip("fF")), "f")
        if "." in out:
            out = out.rstrip("0")
        return out + "0" if out.endswith(".") else (out if "." in out else out + ".0")
    return str(int(v, 0))


def main():
    src, wanted = sys.argv[1], sys.argv[2].split(",")
    found = {name: (t, vals) for name, t, vals in tables(open(src).read())}
    for name in wanted:
        t, vals = found[name]
        print(f"    const {t}[{len(vals)}] {name} = [{', '.join(nitro_value(v, t) for v in vals)}];")


if __name__ == "__main__":
    main()
