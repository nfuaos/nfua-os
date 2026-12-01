#!/bin/bash
# NFUA Overlay phase 0: real capture sample. ONLY the user starts this (it records the real screen,
# no sound, no microphone). Start a game first, then run this; play during the 2 x 10 s.
# It measures: CPU of the grabber and of the X server, NVENC / GPU load, frames really captured,
# and keeps the two clips in ~/Videos/nfua-overlay-sample-*.mkv so you can see whether the game shows.
set -u
if env | grep -q '^CLAUDE'; then echo "Refused: a Claude session never records the real screen."; exit 2; fi
DISP=${DISPLAY:-:0}; OUT="$HOME/Videos"; mkdir -p "$OUT"
SIZE=$(xdpyinfo -display "$DISP" | awk '/dimensions:/{print $2}')
XORG=$(pgrep -o -x Xorg || true)
cpu() { [ -n "$1" ] && awk '{print $14+$15}' "/proc/$1/stat" 2>/dev/null || echo 0; }
hz=$(getconf CLK_TCK)
sample() { # $1 fps
  local f="$OUT/nfua-overlay-sample-${1}fps.mkv" log; log=$(mktemp)
  nvidia-smi --query-gpu=utilization.encoder,utilization.gpu --format=csv,noheader,nounits -lms 500 > "$log" & local sp=$!
  local x0; x0=$(cpu "$XORG"); local t0; t0=$(date +%s.%N)
  ffmpeg -hide_banner -loglevel error -y -f x11grab -framerate "$1" -video_size "$SIZE" -i "$DISP" -t 10 \
    -vf hwupload_cuda -init_hw_device cuda -c:v hevc_nvenc -preset p4 -tune ll -b:v 60M "$f" &
  local fp=$!; local a=0 b; sleep 1; a=$(cpu $fp); b=$a; local t1; t1=$(date +%s.%N)
  while kill -0 $fp 2>/dev/null; do b=$(cpu $fp); sleep 0.5; done; wait $fp
  local t2; t2=$(date +%s.%N); local x1; x1=$(cpu "$XORG"); kill $sp 2>/dev/null
  local n; n=$(ffprobe -v error -count_frames -select_streams v -show_entries stream=nb_read_frames -of csv=p=0 "$f")
  printf '%s fps: grabber %.0f%% of a core, X server %.0f%% of a core, NVENC/GPU peak %s, frames %s of %s\n' \
    "$1" "$(echo "($b-$a)*100/$hz/($t2-$t1)" | bc -l)" "$(echo "($x1-$x0)*100/$hz/($t2-$t0)" | bc -l)" \
    "$(sort -t, -n -k1 "$log" | tail -1)" "$n" "$(( $1 * 10 ))"
  rm -f "$log"
}
echo "Screen $SIZE on $DISP. Sample 1 of 2 (60 fps) starts in 3 s..."; sleep 3; sample 60
echo "Sample 2 of 2 (120 fps)..."; sample 120
echo "Clips: $OUT/nfua-overlay-sample-60fps.mkv and -120fps.mkv (delete them when seen)."
