#!/bin/bash
# Build the resident X helper (hotkeys over games, status dot, toasts). Output: build/nfua-overlay-x
set -e
cd "$(dirname "$(realpath "$0")")"
mkdir -p build
cc -O2 -Wall -Wextra -o build/nfua-overlay-x.tmp$$ src/overlayx.c $(pkg-config --cflags xft) \
   -lX11 -lXi -lXext -lXrandr -lXft -lfontconfig
mv -f build/nfua-overlay-x.tmp$$ build/nfua-overlay-x      # rename: a running copy keeps its file
