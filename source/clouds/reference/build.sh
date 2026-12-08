#!/bin/sh
# Builds clouds_render from the upstream Clouds sources, which you clone yourself (not in this repo):
#   cd source && mkdir -p upstream && git clone --recurse-submodules https://github.com/pichenettes/eurorack upstream/eurorack
# (the stmlib submodule must be checked out in upstream/eurorack/stmlib).
# Two small patches (patches/) are applied to copies of two upstream files in build/patched:
# correlator.cc gives a shift by 32 the module's (ARM) result; window.h restores a line a 2023
# upstream merge dropped (stretch mode).
set -e
HERE=$(cd "$(dirname "$0")" && pwd)
ER="${ER:-$HERE/../../upstream/eurorack}"
[ -f "$ER/clouds/dsp/granular_processor.cc" ] || { echo "upstream not found: $ER (see the top of this script)"; exit 1; }
P="$HERE/build/patched"
rm -rf "$P"; mkdir -p "$P/clouds/dsp"
cp "$ER/clouds/dsp/correlator.cc" "$ER/clouds/dsp/window.h" "$P/clouds/dsp/"
(cd "$P" && patch -p1 < "$HERE/patches/correlator-shift.patch" && patch -p1 < "$HERE/patches/window-done.patch")
SRC="$ER/clouds/dsp/granular_processor.cc $ER/clouds/dsp/mu_law.cc \
     $ER/clouds/dsp/pvoc/frame_transformation.cc $ER/clouds/dsp/pvoc/phase_vocoder.cc \
     $ER/clouds/dsp/pvoc/stft.cc $ER/clouds/resources.cc \
     $ER/stmlib/dsp/units.cc $ER/stmlib/dsp/atan.cc $ER/stmlib/utils/random.cc \
     $P/clouds/dsp/correlator.cc"
g++ -O2 -std=c++14 -DTEST -msse2 -mfpmath=sse -ffp-contract=off -w -include cstdio -include algorithm \
    -I"$P" -I"$ER" "$HERE/clouds_render.cc" $SRC -o "$HERE/build/clouds_render" -lm
echo "built $HERE/build/clouds_render"
