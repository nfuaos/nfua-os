#!/bin/sh
# Builds the resident helper. Needs libx11-dev, libxi-dev, libxft-dev, libxrandr-dev, libxres-dev, libfontconfig-dev
# (all installed).
cd "$(dirname "$0")" && cc -O2 -Wall -Wextra $(pkg-config --cflags xft) -o nfua-keys-watch nfua-keys.c cadmenu.c \
    -lX11 -lXi -lXft -lfontconfig -lXrandr -lXRes -lm
