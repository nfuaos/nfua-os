#!/bin/bash
# tests/scale.sh [workdir]: the 100 % theme (NFUA-100) on a private Xvfb with a 1x GTK session,
# next to the 200 % theme on a 2x session; checks sizes against 200 % / 2 and keeps pictures.
# Then the fractional themes NFUA-125 / -150 / -175 (audit H-23: the sign-in step asks for these names)
# on 1x sessions: frame extents, title text, buttons against the 200 % buttons scaled to their size.
# Never uses :0.
cd "$(dirname "$(realpath "$0")")/.." || exit 1
TMPW=; W=$1; [ -n "$W" ] || { W=$(mktemp -d); TMPW=1; }; mkdir -p "$W"; ROOT=$PWD; P=0; F=0
ok(){ if eval "$2"; then P=$((P+1)); echo "ok   $1"; else F=$((F+1)); echo "FAIL $1"; fi; }
source tests/isolate.sh
for T in NFUA NFUA-100 NFUA-125 NFUA-150 NFUA-175; do
  S=${T#NFUA}; S=${S#-}; S=${S:-200}
  NFUA_FRAMES_SETTINGS=/nonexistent python3 make_theme.py --scale $S build/$T/xfwm4 >/dev/null || exit 1
done
shoot(){  # theme gdkscale tag
  ( D="$W/$3"; source tests/env.sh "$D" "$1" >/dev/null || exit 1
    k=$2
    python3 "$ROOT/tests/win.py" "Second window" 750 150 225 150 folder 2>/dev/null & echo $! >> "$D/pids"
    sleep 1
    python3 "$ROOT/tests/win.py" "Calculator" 200 150 340 200 accessories-calculator 2>/dev/null & echo $! >> "$D/pids"
    sleep 1.5
    for t in Calculator "Second window"; do
      id=$(xdotool search --name "^$t\$" | tail -1)
      echo "$t $(xprop -id $id _NET_FRAME_EXTENTS | cut -d= -f2 | tr -d ' ') $(xwininfo -id $id | awk '/Absolute upper-left X/{x=$4} /Absolute upper-left Y/{y=$4} /Width/{w=$2} END{print x, y, w}')"
    done > "$D/frames.txt"
    python3 "$ROOT/tests/shot.py" "$D/shot.png"
    "$ROOT/tests/stop.sh" "$D" )
}
FRAMES_SCALE=2 shoot NFUA 2 s200
FRAMES_SCALE=1 shoot NFUA-100 1 s100
cat "$W/s200/frames.txt" "$W/s100/frames.txt"
ok "200 %: extents 2,2,62,2" 'grep -q "^Calculator 2,2,62,2 " "$W/s200/frames.txt"'
ok "100 %: extents 1,1,31,1" 'grep -q "^Calculator 1,1,31,1 " "$W/s100/frames.txt"'
python3 - "$W" > "$W/compare.txt" <<'PY'
import sys
from PIL import Image
W = sys.argv[1]
def crop(tag):
    f = open(f'{W}/{tag}/frames.txt').read().splitlines()[0].split()
    l, r, t, b = map(int, f[1].split(',')); x, y, w = map(int, f[2:5])
    im = Image.open(f'{W}/{tag}/shot.png').convert('RGB')
    return im.crop((x - l, y - t, x + w + r, y)), im
a, A = crop('s200'); b, B = crop('s100')
print('title strip 200:', a.size, '100:', b.size)
def cols(im, bg=(0, 0, 0)):        # columns of the last 3 buttons (non-background in row 2..)
    return [x for x in range(im.width) if any(im.getpixel((x, y)) not in (bg,) for y in range(im.height // 3, im.height - 1))]
def text_cols(im, x0, x1, bg=(0, 0, 0)):
    return [x for x in range(x0, x1) if any(im.getpixel((x, y))[0] > 128 for y in range(im.height))]
tb = text_cols(b, 1 + 27, b.width - 3 * 46 - 1)
ta = text_cols(a, 2 + 54, a.width - 3 * 92 - 2)
print('title text columns 200:', (ta[0], ta[-1]) if ta else None, '100:', (tb[0], tb[-1]) if tb else None)
# buttons: 100 % right block vs 200 % right block halved
ra = a.crop((a.width - 2 - 276, 2, a.width - 2, a.height)).resize((138, (a.height - 2) // 2), Image.BOX)
rb = b.crop((b.width - 1 - 138, 1, b.width - 1, b.height))
d = sum(abs(p - q) for x in range(138) for y in range(min(ra.height, rb.height))
        for p, q in zip(ra.getpixel((x, y)), rb.getpixel((x, y)))) / (138 * min(ra.height, rb.height) * 3)
print('button block mean abs diff vs halved 200 %%: %.1f' % d)
side = Image.new('RGB', (a.width + 20 + b.width, a.height), (40, 40, 40))
side.paste(a, (0, 0)); side.paste(b, (a.width + 20, 0)); side.save(f'{W}/compare.png')
open(f'{W}/vals', 'w').write(f'{len(tb)} {d:.1f}\n')
PY
cat "$W/compare.txt"; read NT D < "$W/vals"
ok "100 %: Calculator title shows more than a few columns of text ($NT)" '[ "$NT" -gt 30 ]'
ok "100 %: buttons match the halved 200 % buttons (mean diff $D < 12)" 'python3 -c "import sys; sys.exit(0 if $D < 12 else 1)"'
# fractional scales: each theme on its own 1x session (xfwm4 draws pixmaps 1:1; GTK's text size follows
# Xft/DPI in a real session, not tested here)
for S in 125 150 175; do FRAMES_SCALE=1 shoot NFUA-$S 1 s$S; cat "$W/s$S/frames.txt"; done
ok "125 %: extents 1,1,39,1" 'grep -q "^Calculator 1,1,39,1 " "$W/s125/frames.txt"'
ok "150 %: extents 2,2,47,2" 'grep -q "^Calculator 2,2,47,2 " "$W/s150/frames.txt"'
ok "175 %: extents 2,2,55,2" 'grep -q "^Calculator 2,2,55,2 " "$W/s175/frames.txt"'
python3 - "$W" "$ROOT/build" > "$W/compare-frac.txt" <<'PY'
import sys
from PIL import Image
W, B = sys.argv[1], sys.argv[2]
def strip(tag):
    f = open(f'{W}/{tag}/frames.txt').read().splitlines()[0].split()
    l, r, t, b = map(int, f[1].split(',')); x, y, w = map(int, f[2:5])
    im = Image.open(f'{W}/{tag}/shot.png').convert('RGB')
    return im.crop((x - l, y - t, x + w + r, y)), l
a, _ = strip('s200')
big = a.crop((a.width - 2 - 276, 2, a.width - 2, a.height))           # 200 %: 3 x 92 buttons, 60 high
out = []
for s in (125, 150, 175):
    im, bd = strip(f's{s}')
    bw = Image.open(f'{B}/NFUA-{s}/xfwm4/close-active.png').width
    blk = im.crop((im.width - bd - 3 * bw, bd, im.width - bd, im.height))
    ref = big.resize(blk.size, Image.BOX)
    d = sum(abs(p - q) for x in range(blk.width) for y in range(blk.height)
            for p, q in zip(ref.getpixel((x, y)), blk.getpixel((x, y)))) / (blk.width * blk.height * 3)
    tx = [x for x in range(bd + 1, im.width - 3 * bw - bd) if any(im.getpixel((x, y))[0] > 128 for y in range(im.height))]
    print(f'{s} %: button block {blk.size}, mean abs diff vs scaled 200 % {d:.1f}, title text columns {len(tx)}')
    out.append(f'{s} {d:.1f} {len(tx)}')
open(f'{W}/vals-frac', 'w').write('\n'.join(out) + '\n')
PY
cat "$W/compare-frac.txt"
while read -r S D NT; do
  ok "$S %: Calculator title shows more than a few columns of text ($NT)" '[ "$NT" -gt 30 ]'
  ok "$S %: buttons match the 200 % buttons scaled to $S % (mean diff $D < 12)" 'python3 -c "import sys; sys.exit(0 if $D < 12 else 1)"'
done < "$W/vals-frac"
# install.sh --copy into a private HOME (never the real themes folder; no bus, so nothing is selected):
# the installed 200 % theme and its old-name copy are byte-identical to the build
IH=$W/insthome; mkdir -p "$IH"
( export HOME=$IH XDG_DATA_HOME=$IH/.local/share DBUS_SESSION_BUS_ADDRESS=disabled: NFUA_FRAMES_BUILD=$W/instbuild; unset DISPLAY
  ./install.sh --copy ) > "$W/install.log" 2>&1
INST=$IH/.local/share/themes/NFUA/xfwm4
ok "install.sh --copy: 200 % theme byte-identical to the build (private HOME)" 'diff -r -I "^# .* generated by " build/NFUA/xfwm4 "$INST" >/dev/null'
ok "install.sh --copy: no old-name copy (Windows10-Toss) installed" '[ ! -e "$IH/.local/share/themes/Windows10-Toss" ]'
for T in NFUA-100 NFUA-125 NFUA-150 NFUA-175; do
  ok "install.sh --copy: $T installed (default scales)" '[ -f "$IH/.local/share/themes/$T/xfwm4/themerc" ]'
done
# the library's sign-in step finds the exact theme for every fractional scale (names agree; no fallback)
LIB=${NFUA_COMMON:-$(dirname "$ROOT")/nfua-common}
for S in 1.25 1.5 1.75; do
  got=$(HOME=$IH XDG_DATA_HOME=$IH/.local/share XDG_DATA_DIRS=/nonexistent python3 -c "import sys; sys.path.insert(0, sys.argv[1]); from nfua_common import signin; print(*signin.theme_choice(float(sys.argv[2]), 'NFUA'))" "$LIB" "$S" 2>&1)
  ok "sign-in at $S: the library picks its own theme ($got)" '[ "$got" = "NFUA-$(python3 -c "print(round($S * 100))") exact" ]'
done
# the package stage (tests/system_stage.py) is its own apps.toml step: frames:stage
ok "$ISO_LABEL" 'isolate_unchanged || { isolate_diff; false; }'
echo "$P passed, $F failed"
if [ "$F" = 0 ] && [ -n "$TMPW" ]; then python3 -c "import shutil,sys,tempfile; p=sys.argv[1]; assert p.startswith(tempfile.gettempdir()+'/tmp.'); shutil.rmtree(p)" "$W"
else echo "pictures in $W"; fi
[ "$F" = 0 ]
