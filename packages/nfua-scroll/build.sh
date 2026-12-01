#!/bin/sh
# Builds the resident helper and the self-test window. Needs libx11-dev and libxi-dev (installed).
# The patched X driver has its own script: driver/build.sh
cd "$(dirname "$0")" && cc -O2 -Wall -Wextra -o nfua-scroll-watch nfua-scroll.c -lX11 -lXi -lm
