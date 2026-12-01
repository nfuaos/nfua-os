#!/bin/bash
# tests/cli.sh [workdir]: --status/--get/--set on a private 4K Xvfb with its own xfwm4, plus tests/style.sh
# (title bar styles + rounded corners, its own private display). Never uses :0.
cd "$(dirname "$(realpath "$0")")/.." || exit 1
W=${1:-$(mktemp -d)}; mkdir -p "$W"; ROOT=$PWD; P=0; F=0
ok(){ if eval "$2"; then P=$((P+1)); echo "ok   $1"; else F=$((F+1)); echo "FAIL $1"; fi; }
CLI="python3 $ROOT/make_theme.py"
source tests/isolate.sh
export NFUA_FRAMES_SETTINGS=$W/settings.json NFUA_FRAMES_BUILD=$W/build
# app "not running" = no test session at all: status still answers, fast, read-only
s=$( (unset DBUS_SESSION_BUS_ADDRESS DISPLAY; HOME=$W/nohome XDG_DATA_HOME=$W/nohome timeout 1 $CLI --status) ); rc=$?
ok "installed command nfua-frames --status runs by name" '(cd /; env -u DISPLAY -u DBUS_SESSION_BUS_ADDRESS PATH=$HOME/.local/bin:/usr/bin:/bin timeout 2 nfua-frames --status >/dev/null)'
ok "status without a session: exit 0 under 1 s" '[ $rc = 0 ]'
ok "status JSON valid, not installed, nothing written" 'echo "$s" | python3 -c "import json,sys; d=json.load(sys.stdin); assert d[\"installed\"] is False and d[\"settings\"][\"border\"]==2" && [ ! -e $W/settings.json ] && [ ! -e $W/nohome ]'
# title bar styles + rounded corners first, before this script's own display (style.sh makes its own; its counts are added here until it has its own
# [[app.test]] entry in nfua-shell's apps.toml)
out=$(env -u NFUA_FRAMES_SETTINGS -u NFUA_FRAMES_BUILD -u WIN10FRAMES_SETTINGS -u WIN10FRAMES_BUILD "$ROOT/tests/style.sh" "$W/style" 2>&1); src=$?; echo "$out"
read sp sf < <(echo "$out" | awk '/^[0-9]+ passed, [0-9]+ failed/{p+=$1; f+=$3} END{print p+0, f+0}')
P=$((P+sp)); F=$((F+sf)); [ $src = 0 ] || [ $sf != 0 ] || F=$((F+1))
python3 make_theme.py >/dev/null || exit 1
source tests/env.sh "$W" || exit 1
python3 "$ROOT/tests/win.py" "Task Manager" 400 300 1400 400 utilities-system-monitor 2>/dev/null & echo $! >> "$W/pids"; sleep 2
id=$(xdotool search --name '^Task Manager$' | head -1)
ext(){ xprop -id $id _NET_FRAME_EXTENTS | cut -d= -f2 | tr -d ' '; }
px(){ python3 "$ROOT/tests/shot.py" $W/s.png; python3 -c "from PIL import Image; import sys; print('#%02x%02x%02x' % Image.open('$W/s.png').convert('RGB').getpixel(($1,$2)))"; }
pos(){ xwininfo -id $id | awk '/Absolute upper-left X/{x=$4} /Absolute upper-left Y/{y=$4} END{print x, y}'; }
read X Y < <(pos)
s=$($CLI --status)
ok "status in session: selected + installed + matches settings" 'echo "$s" | python3 -c "import json,sys; d=json.load(sys.stdin); assert d[\"selected\"] and d[\"installed_matches_settings\"] and d[\"xfwm4_pids\"]"'
ok "get title_height = 60" '[ "$($CLI --get title_height)" = 60 ]'
ok "get show_app_icon = true" '[ "$($CLI --get show_app_icon)" = true ]'
ok "get unknown key fails" '! $CLI --get nope 2>/dev/null'
for bad in "border 0" "border 9" "border x" "title_height 200" "title_active red" "title_alignment middle" \
           "show_app_icon maybe" "button_layout O|H|C" "button_layout OO|C" "button_layout X|C" "nokey 1"; do
  ok "set rejects: $bad" "! $CLI --set ${bad%% *} '${bad#* }' 2>/dev/null"
done
ok "rejections wrote nothing" '[ ! -e $W/settings.json ]'
ok "default title pixel #000000" '[ "$(px $((X+700)) $((Y-30)))" = "#000000" ]'
ok "set title_active=#203040 (KEY=VALUE form)" '$CLI --set title_active=#203040'
sleep 1.5
ok "xfwm4 shows #203040 at once" '[ "$(px $((X+700)) $((Y-30)))" = "#203040" ]'
ok "settings file holds only that key" '[ "$(python3 -c "import json; print(json.load(open(\"$W/settings.json\")))")" = "{'"'"'title_active'"'"': '"'"'#203040'"'"'}" ]'
ok "set title_height 40 + border 4" '$CLI --set title_height 40 && $CLI --set border 4'
sleep 1.5
ok "frame extents now 4,4,44,4" '[ "$(ext)" = 4,4,44,4 ]'
ok "get title_height = 40" '[ "$($CLI --get title_height)" = 40 ]'
ok "set border_color #ff0000" '$CLI --set border_color ff0000'
sleep 1.5; read X Y < <(pos)
ok "left border red" '[ "$(px $((X-1)) $((Y+100)))" = "#ff0000" ]'
for k in title_active title_height border border_color; do $CLI --set $k default; done; sleep 1.5
ok "all back to default: settings file empty" '[ "$(cat $W/settings.json | tr -d " \n")" = "{}" ]'
ok "default output byte-identical to the project build" 'diff -r "$W/build/NFUA/xfwm4" "$ROOT/build/NFUA/xfwm4" >/dev/null'
ok "frame extents back to 2,2,62,2" '[ "$(ext)" = 2,2,62,2 ]'
# NFUA OS phase 4 (2026-11-21): the old "Windows10-Toss" names are no longer installed; a selection of an old
# name (a leftover copy) moves to its NFUA name on --apply; the old settings folder is renamed once the new exists
ok "theme names: NFUA first, the old names listed for the clean-up" '[ "$($CLI --theme-names | head -1)" = NFUA ] && [ "$($CLI --alias-names | head -1)" = Windows10-Toss ] && [ "$($CLI --theme-names | wc -l)" = "$($CLI --alias-names | wc -l)" ]'
TH=$XDG_DATA_HOME/themes
old_copies() { local a; for a in $($CLI --alias-names); do [ -e "$TH/$a" ] && echo "$a"; done; }
ok "--apply installs no old-name copy ($(old_copies | tr '\n' ' '))" '[ -z "$(old_copies)" ]'
s=$($CLI --status)
ok "status: theme NFUA installed, old name not installed" 'echo "$s" | python3 -c "import json,sys; d=json.load(sys.stdin); assert d[\"theme\"]==\"NFUA\" and d[\"alias\"]==\"Windows10-Toss\" and d[\"scales\"][\"200\"][\"installed\"] and not d[\"scales\"][\"200\"][\"alias_installed\"]"'
mkdir -p "$TH/Windows10-Toss"; cp -a "$TH/NFUA/xfwm4" "$TH/Windows10-Toss/"       # a leftover old copy
xfconf-query -c xfwm4 -p /general/theme -s Windows10-Toss; sleep 1
ok "--apply with the old name selected moves the selection to NFUA" '$CLI --apply >/dev/null && [ "$(xfconf-query -c xfwm4 -p /general/theme)" = NFUA ]'
s=$($CLI --status)
ok "status: NFUA selected, not the old name" 'echo "$s" | python3 -c "import json,sys; d=json.load(sys.stdin); assert d[\"selected\"] and d[\"scales\"][\"200\"][\"selected\"] and not d[\"scales\"][\"200\"][\"alias_selected\"]"'
sleep 1
ok "NFUA draws the theme after the move (extents 2,2,62,2)" '[ "$(ext)" = 2,2,62,2 ]'
# old settings folder (private HOME): renamed by install.sh once the new one exists, put back by --undo
mkdir -p "$XDG_CONFIG_HOME/win10frames" "$XDG_CONFIG_HOME/nfua/frames"; echo '{}' > "$XDG_CONFIG_HOME/win10frames/settings.json"
(cd "$ROOT" && ./install.sh >/dev/null 2>&1)
ok "install.sh: command nfua-frames -> this repo's make_theme.py" '[ "$(readlink -f "$HOME/.local/bin/nfua-frames")" = "$(readlink -f "$ROOT/make_theme.py")" ]'
ok "install.sh makes no old command link (win10frames)" '[ ! -e "$HOME/.local/bin/win10frames" ] && [ ! -L "$HOME/.local/bin/win10frames" ]'
ok "nfua-frames --status runs by name (test HOME)" '(cd /; env -u DISPLAY PATH=$HOME/.local/bin:/usr/bin:/bin timeout 3 nfua-frames --status >/dev/null)'
ok "install.sh renames the old settings folder to win10frames.migrated-<date>" '[ ! -e "$XDG_CONFIG_HOME/win10frames" ] && ls -d "$XDG_CONFIG_HOME"/win10frames.migrated-* >/dev/null 2>&1'
(cd "$ROOT" && ./install.sh --undo >/dev/null 2>&1)
ok "install.sh --undo removes nfua-frames" '[ ! -e "$HOME/.local/bin/nfua-frames" ]'
ok "install.sh --undo puts the old settings folder back" '[ -f "$XDG_CONFIG_HOME/win10frames/settings.json" ] && ! ls -d "$XDG_CONFIG_HOME"/win10frames.migrated-* >/dev/null 2>&1'
# audit H-12: the old theme copies (backup/) and the reference snips (ref/) left the repository for a private
# archive outside it; --undo takes the old theme from there ($NFUA_FRAMES_ARCHIVE) and says so when it is missing
tracked_assets() {   # backup/ or ref/ files the repository would ship (git when this is the repo, else the tree)
  if [ "$(git -C "$ROOT" rev-parse --show-toplevel 2>/dev/null)" = "$ROOT" ]; then git -C "$ROOT" ls-files backup ref
  else find "$ROOT/backup" "$ROOT/ref" -type f ! -name previous-theme.txt 2>/dev/null; fi
}
ok "repository ships no old theme copies or reference snips (backup/, ref/)" '[ -z "$(tracked_assets)" ]'
ok "backup/ and ref/ are ignored by git" 'grep -qx "backup/" "$ROOT/.gitignore" && grep -qx "ref/" "$ROOT/.gitignore"'
xfconf-query -c xfwm4 -p /general/theme -s NFUA; sleep 0.5
u=$(cd "$ROOT" && NFUA_FRAMES_ARCHIVE=$W/no-archive ./install.sh --undo 2>&1); urc=$?
ok "install.sh --undo without the private archive: exit 1, a clear message, theme left as it is" \
   '[ $urc = 1 ] && echo "$u" | grep -q "not part of this repository" && echo "$u" | grep -q "NFUA_FRAMES_ARCHIVE" && [ "$(xfconf-query -c xfwm4 -p /general/theme)" = NFUA ]'
mkdir -p "$W/archive/backup/Oldlook-theme-before-2026-11-13"; cp -a "$TH/NFUA/xfwm4" "$W/archive/backup/Oldlook-theme-before-2026-11-13/"   # stand-in old theme
u=$(cd "$ROOT" && NFUA_FRAMES_ARCHIVE=$W/archive ./install.sh --undo 2>&1); urc=$?
ok "install.sh --undo with the archive: copies the old theme back and selects it" \
   '[ $urc = 0 ] && [ -f "$TH/Oldlook/xfwm4/themerc" ] && [ "$(xfconf-query -c xfwm4 -p /general/theme)" = Oldlook ]'
ok "check.py without reference snips: NOT TESTED, not a failure" \
   'NFUA_FRAMES_REF=$W/no-ref python3 "$ROOT/tests/check.py" --refs | grep -q "^NOT TESTED reference snips not found"'
mkdir -p "$W/ref"; python3 -c "from PIL import Image; import sys; [Image.new('RGB', (8, 8)).save(sys.argv[1] + '/' + n) for n in ('active-2026-11-09.png', 'inactive-2026-11-09.png')]" "$W/ref"
ok "check.py reads the reference snips from NFUA_FRAMES_REF" \
   '[ "$(NFUA_FRAMES_REF=$W/ref python3 "$ROOT/tests/check.py" --refs)" = "reference snips: $W/ref" ]'
echo "not a link" > "$HOME/.local/bin/nfua-frames"
(cd "$ROOT" && ./install.sh >/dev/null 2>&1)
ok "install.sh leaves a nfua-frames file that is not a link alone" '[ ! -L "$HOME/.local/bin/nfua-frames" ] && grep -q "not a link" "$HOME/.local/bin/nfua-frames"'
rm -f "$HOME/.local/bin/nfua-frames"
python3 -c "import shutil,sys; p=sys.argv[1]; assert p.startswith(sys.argv[2]) and p.endswith('/Windows10-Toss'); shutil.rmtree(p, ignore_errors=True)" "$TH/Windows10-Toss" "$W/"   # the copy made above for the move test
ln -s /nonexistent/old-target "$HOME/.local/bin/win10frames"                 # an old link someone left
(cd "$ROOT" && ./install.sh >/dev/null 2>&1)
ok "install.sh leaves an old win10frames link alone (not removed, not repointed)" '[ "$(readlink "$HOME/.local/bin/win10frames")" = /nonexistent/old-target ]'
ok "install.sh makes no old-name theme folder" '[ -z "$(old_copies)" ]'
ok "install.sh notes the previous theme in the state folder, not the repo" '[ ! -e "$ROOT/backup/previous-theme.txt" ] || git -C "$ROOT" check-ignore -q backup/previous-theme.txt'
rm -f "$HOME/.local/bin/win10frames"
prev_before=$(cat "$XDG_STATE_HOME/nfua/frames/previous-theme.txt" 2>/dev/null)
xfconf-query -c xfwm4 -p /general/theme -s NFUA; sleep 1
ok "NFUA selected switches cleanly to NFUA-Alt on --apply (single A->B switch, previous-theme kept)" \
   '$CLI --apply >/dev/null && [ "$(xfconf-query -c xfwm4 -p /general/theme)" = NFUA-Alt ] && [ "$(cat "$XDG_STATE_HOME/nfua/frames/previous-theme.txt" 2>/dev/null)" = "$prev_before" ]'
ok "NFUA-Alt reload slot created during reload" '[ -f "$TH/NFUA-Alt/xfwm4/themerc" ]'
s=$($CLI --status)
ok "status tracks NFUA-Alt as active slot (selected, matches settings)" \
   'echo "$s" | python3 -c "import json,sys; d=json.load(sys.stdin); assert d[\"selected\"] and d[\"selected_theme\"]==\"NFUA-Alt\" and d[\"active_slot\"]==\"NFUA-Alt\" and d[\"scales\"][\"200\"][\"selected\"] and d[\"scales\"][\"200\"][\"active_slot\"]==\"NFUA-Alt\" and d[\"installed_matches_settings\"]"'
sleep 0.5
ok "NFUA-Alt selected switches cleanly back to NFUA on --apply (single B->A switch, previous-theme kept)" \
   '$CLI --apply >/dev/null && [ "$(xfconf-query -c xfwm4 -p /general/theme)" = NFUA ] && [ "$(cat "$XDG_STATE_HOME/nfua/frames/previous-theme.txt" 2>/dev/null)" = "$prev_before" ]'
s=$($CLI --status)
ok "status tracks NFUA as active slot again" \
   'echo "$s" | python3 -c "import json,sys; d=json.load(sys.stdin); assert d[\"selected\"] and d[\"selected_theme\"]==\"NFUA\" and d[\"active_slot\"]==\"NFUA\" and d[\"scales\"][\"200\"][\"selected\"] and d[\"scales\"][\"200\"][\"active_slot\"]==\"NFUA\" and d[\"installed_matches_settings\"]"'
# P1: dual-slot sync + --undo cleanup guard when xfconf-query fails
ok "dual-slot sync: NFUA and NFUA-Alt remain identical after --set" \
   '$CLI --set border_color=#112233 >/dev/null && cmp -s "$TH/NFUA/xfwm4/themerc" "$TH/NFUA-Alt/xfwm4/themerc"'
$CLI --set border_color default >/dev/null
mkdir -p "$W/failbin"
printf '#!/bin/sh\ncase "$*" in *"-s "*) exit 1;; esac\nexec /usr/bin/xfconf-query "$@"\n' > "$W/failbin/xfconf-query"
chmod 755 "$W/failbin/xfconf-query"
xfconf-query -c xfwm4 -p /general/theme -s NFUA-Alt; sleep 0.5
(cd "$ROOT" && PATH="$W/failbin:$PATH" NFUA_FRAMES_ARCHIVE=$W/archive ./install.sh --undo >/dev/null 2>&1); frc=$?
ok "install.sh --undo keeps -Alt slots when xfconf-query -s fails" \
   '[ $frc != 0 ] && [ -f "$TH/NFUA-Alt/xfwm4/themerc" ] && [ "$(xfconf-query -c xfwm4 -p /general/theme)" = NFUA-Alt ]'
(cd "$ROOT" && NFUA_FRAMES_ARCHIVE=$W/archive ./install.sh --undo >/dev/null 2>&1)
ok "install.sh --undo deletes -Alt slots once xfconf-query -s succeeds" \
   '[ ! -e "$TH/NFUA-Alt" ] && [ "$(xfconf-query -c xfwm4 -p /general/theme)" = Oldlook ]'
"$ROOT/tests/stop.sh" "$W"
ok "$ISO_LABEL" 'isolate_unchanged || { isolate_diff; false; }'
echo "$P passed, $F failed"; [ $F = 0 ]
