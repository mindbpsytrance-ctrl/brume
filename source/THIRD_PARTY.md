# Third-party notices

## Mutable Instruments Clouds and stmlib (MIT)

The DSP in `clouds/nitro/lib/` is a port to Nitro of the DSP of **Clouds**, the granular processor
module by Mutable Instruments, written by Emilie Gillet (<https://github.com/pichenettes/eurorack>,
with its `stmlib` library, <https://github.com/pichenettes/stmlib>). The ports follow the C++ line
by line (granular, WSOLA, looping delay and spectral processors, the reverb, the diffuser, the pitch
shifter, mu-law and sample-rate conversion, the Fx engine, the SVF and other stmlib helpers).
`clouds/build_nitro.py` and `tools/extract_tables.py` read the lookup tables from your own clone of the
upstream sources when the device is built, so no upstream table is stored in this repository. The two
patches in `clouds/reference/patches/` contain a few lines of upstream context.

Upstream copyright and license (the header of the upstream files, which carry "Copyright 2012", "2014", "2015", "2017" or "2019 Emilie Gillet"; the permission text is the same in each):

```
Copyright (year) Emilie Gillet.

Author: Emilie Gillet (emilie.o.gillet@gmail.com)

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in
all copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN
THE SOFTWARE.
```

The upstream sources are not part of this repository. To run the reference build (`clouds/reference/build.sh`)
and to build the device, clone them next to `clouds/`:

```bash
cd source
mkdir -p upstream
git clone --recurse-submodules https://github.com/pichenettes/eurorack upstream/eurorack
```

Mutable Instruments' panel artwork, logo and the name "Clouds" belong to Mutable Instruments (the panel
design is under a Creative Commons license). Brume's panel is drawn from scratch and uses none of them.

## Other tools used at build time (not included)

- [polarity/bitwig-devices-blueprint](https://github.com/polarity/bitwig-devices-blueprint): the Python
  environment, document codec and Nitro bridge that `clouds/build_device.py` imports. Not included;
  see its own license.
- Bitwig Studio 6.1.7 (your own installation): its Nitro compiler and front end. `tools/nitro-ll/NitroLL.java`
  contains no Bitwig code; it calls into `bitwig.jar` by reflection when you run it.
- Blender (panel renders), the Inter font, Pillow, NumPy, pycairo (panel art).
