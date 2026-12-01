#!/bin/sh
cd "$(dirname "$0")" && cc -O2 -Wall -Wextra -o edge-grab edge-grab.c -lX11 -lXi -lXrandr -lXfixes
