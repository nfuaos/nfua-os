#!/bin/sh
# Builds the Meta+V launcher with run.py of THIS folder baked in. Usage: ./build-client.sh [OUTPUT]
# (default OUTPUT: ~/.local/bin/nfua-clipboard). Without -DRUN_PY client.c fails to compile.
set -e
HERE=$(cd "$(dirname "$0")" && pwd)
OUT=${1:-$HOME/.local/bin/nfua-clipboard}
cc -O2 -o "$OUT" "$HERE/client.c" -DRUN_PY="\"$HERE/run.py\""
