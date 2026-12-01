#!/bin/sh
# Builds the journal reader helper (needs gcc; no systemd headers needed).
set -e
cd "$(dirname "$0")"
gcc -O2 -Wall -Wextra -o evtread.tmp evtread.c -l:libsystemd.so.0
mv evtread.tmp evtread
