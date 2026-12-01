#!/bin/bash
# Build the X helper (libnfuacadx.so) and the test stand-ins. Output in build/.
set -e
cd "$(dirname "$(realpath "$0")")"
mkdir -p build
cc -O2 -fPIC -shared -fvisibility=hidden -Wall -Wextra -o build/libnfuacadx.so.tmp$$ src/cadx.c -lX11 -lXi -lXRes
mv -f build/libnfuacadx.so.tmp$$ build/libnfuacadx.so      # rename: a running copy keeps its loaded file
cc -O2 -Wall -Wextra -o build/fakegame tests/fakegame.c -lX11
