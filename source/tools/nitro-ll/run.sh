#!/bin/sh
# usage: run.sh OUTDIR file.nitro...  -> Bitwig's Nitro front end; writes OUTDIR/<name>.ll
# Needs your own Bitwig Studio 6.1.7 install (BITWIG_HOME, default /opt/bitwig-studio) and a JDK
# (javac) to compile NitroLL.java once; it only calls into Bitwig's jars at run time.
OUT=$1; shift
BW=${BITWIG_HOME:-/opt/bitwig-studio}
mkdir -p "$OUT"
cd "$(dirname "$0")" || exit 1
[ -f NitroLL.class ] || javac -cp "$BW/bin/bitwig.jar:$BW/bin/libs.jar" NitroLL.java || exit 1
"$BW/lib/jre/bin/java" -Dtextsrc=EwK -DinstallationRoot="$BW" \
  -Dnitro.llvm.output="$OUT" -Dsr=${SR:-48000} -Dchunk=${CHUNK:-32} -Dblock=${BLOCK:-32} -cp .:"$BW/bin/bitwig.jar":"$BW/bin/libs.jar" NitroLL "$@" 2>&1 \
  | grep -v "^\s*at \|nitro warning"
