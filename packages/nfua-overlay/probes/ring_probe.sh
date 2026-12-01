#!/bin/bash
# NFUA Overlay phase 0 probe: replay ring as MPEG-TS segments in a RAM folder, saved by a concat copy.
# Stand-in sources only (test pattern + two sine tones as "desktop" and "microphone" tracks).
# Usage: ring_probe.sh <empty scratch folder>
set -eu
R=${1:?scratch folder}; mkdir -p "$R"
ffmpeg -hide_banner -loglevel error -y -re -f lavfi -i testsrc2=size=1920x1080:rate=60 \
  -re -f lavfi -i sine=f=440:sample_rate=48000 -re -f lavfi -i sine=f=880:sample_rate=48000 -t 24 \
  -map 0:v -map 1:a -map 2:a -vf hwupload_cuda -init_hw_device cuda -c:v hevc_nvenc -preset p4 -g 120 -b:v 30M \
  -c:a aac -b:a 160k -metadata:s:a:0 title=Desktop -metadata:s:a:1 title=Microphone \
  -f segment -segment_time 2 -segment_wrap 8 -segment_list "$R/list.csv" -segment_list_type csv \
  -segment_list_size 8 -reset_timestamps 0 "$R/seg%03d.ts"
tail -5 "$R/list.csv" | cut -d, -f1 | sed "s|^|file '$R/|; s|$|'|" > "$R/concat.txt"
ffmpeg -hide_banner -loglevel error -y -f concat -safe 0 -i "$R/concat.txt" -map 0 -c copy "$R/replay.mkv"
ffprobe -v error -show_entries stream=index,codec_name,codec_type -show_entries format=duration -of compact "$R/replay.mkv"
