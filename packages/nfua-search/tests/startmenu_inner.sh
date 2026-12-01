#!/bin/bash
# Runs inside tests/hidden.sh: the Win7 start menu (dry run) against a sandbox searchd.
#   startmenu_inner.sh <start menu file> <out dir>
W=$(realpath "$(dirname "$(realpath "$0")")/..")   # this checkout (also a git worktree)
MENU=$1; OUT=$2; mkdir -p "$OUT"
# the start menu dials Search's socket via NFUA_SEARCH_SOCKET
export WIN7MENU_DRYRUN=1 NFUA_STARTMENU_DRYRUN=1 \
    NFUA_SEARCH_SOCKET="$NFUA_SEARCH_RUNTIME_DIR/nfua-search-$(id -u).sock"
fail=0
ok() { if [ "$1" = 0 ]; then echo "  ok: $2"; else echo "  FAIL: $2"; fail=1; fi; }
# real keys through the shared sender (nfua_common.testing.keys; only inside nfua_hidden, never :0)
nfua_key() { python3 -m nfua_common.testing.keys "$@"; }
nfua_key layouts us,ua >/dev/null
HIDDEN_SHOT="$(getent passwd "$(id -u)" | cut -d: -f6)/.local/bin/hidden-shot"   # the real user's tool
shot() { python3 "$HIDDEN_SHOT" "$OUT/$1.png" "$DISPLAY" >/dev/null 2>&1; }
# launchers that exist on this PC, so searchd's app results map onto the menu's own entries
for f in xfce4-terminal xfce4-appfinder; do
    [ -f /usr/share/applications/$f.desktop ] && cp /usr/share/applications/$f.desktop "$SEARCH_TEST_SANDBOX/share/applications/"
done
# the sandbox's own config (tests/hidden.sh writes one: sandbox folders only, no CPU / fullscreen
# pauses) must be there, and the fence must be up, before a search service is started here
[ -f "$SEARCH_TEST_SANDBOX/cfg/config.json" ] && [ "$NFUA_SEARCH_FENCE" = "$SEARCH_TEST_SANDBOX" ] || { echo "no sandbox config / fence: not starting searchd" >&2; exit 2; }
python3 $W/searchd.py & SD=$!
for _ in $(seq 100); do python3 $W/searchd.py ping >/dev/null 2>&1 && break; sleep 0.1; done
for _ in $(seq 300); do python3 $W/searchd.py status 2>/dev/null | grep -q '"state": "idle"' && break; sleep 0.2; done
python3 $W/searchd.py status 2>/dev/null | grep -q '"state": "idle"'; ok $? "the sandbox index is complete before the menu is tested"
python3 $W/searchd.py status 2>/dev/null | python3 -c '
import json, os, sys
sb = os.environ["SEARCH_TEST_SANDBOX"]
st = json.load(sys.stdin)
paths = [r.get("path", "") for r in (st.get("indexer") or {}).get("roots") or st.get("roots") or []]
bad = [p for p in paths if not p.startswith(sb + "/")]
print("   locations:", [os.path.relpath(p, sb) for p in paths], "outside:", bad)
sys.exit(1 if bad or not paths else 0)'; ok $? "only sandbox folders are indexed"
LOG="$OUT/menu.log"; : > "$LOG"
python3 "$MENU" --daemon >"$LOG" 2>&1 & MP=$!
sleep 3
open() { timeout 10 python3 "$MENU"; sleep 0.6; }
esc() { nfua_key press Escape; sleep 0.2; nfua_key press Escape; sleep 0.3; }
# 1. programs + files from searchd
open; nfua_key type "term"; sleep 0.6; shot 01-term
nfua_key press Return; sleep 0.5
grep -q "RUN \['xfce4-terminal'" "$LOG"; ok $? "typing 'term' + Enter starts the terminal (program row from searchd)"
open; nfua_key type "beach sun"; sleep 0.6; shot 02-beach
nfua_key press Return; sleep 0.5
grep -q "RUN \['xdg-open', '.*beach sun.*png'\]" "$LOG"; ok $? "a file result opens with xdg-open"
open; nfua_key type "summer trip"; sleep 0.6; shot 03-folder
nfua_key press Return; sleep 0.5
grep -q "RUN .*Summer Trip'\]" "$LOG"; ok $? "a folder result opens in the file manager"
open; nfua_key type "zebrafinch"; sleep 0.6; shot 04-content
nfua_key press Return; sleep 0.5
grep -q "RUN \['xdg-open', '.*Annual Report 2024 (final).txt'\]" "$LOG"; ok $? "a word inside a document finds the document"
open; nfua_key type "displ"; sleep 0.6; shot 05-setting
nfua_key press Return; sleep 0.5
grep -Eq "RUN \['.*/(nfua-settings|win10settings)', '--page', 'display'\]" "$LOG"; ok $? "a settings page opens it (nfua-settings --page; the old name accepted)"
open; nfua_key type "report"; sleep 0.6; nfua_key press Down; nfua_key press Down; sleep 0.2; shot 06-report-down
nfua_key press Return; sleep 0.5
[ "$(grep -c "^RUN" "$LOG")" = 6 ]; ok $? "arrow keys move over results, Enter opens the chosen one"
open; nfua_key type "іефке руку"; sleep 0.6; shot 07-layout
nfua_key press Return; sleep 0.5
grep -q "RUN \['xdg-open', '.*start here.txt'\]" "$LOG"; ok $? "wrong keyboard layout still finds the file"
# 2. searchd gone: the menu's own program search answers
python3 $W/searchd.py quit >/dev/null; wait $SD 2>/dev/null
n=$(grep -c "^RUN" "$LOG")
open; nfua_key type "term"; sleep 0.8; shot 08-fallback
nfua_key press Return; sleep 0.5
grep -q "RUN .*TerminalEmulator\|RUN .*erminal" <(tail -n 3 "$LOG"); ok $? "without searchd: the old program search still answers (a terminal launcher)"
open; nfua_key type "beach sun"; sleep 0.8; shot 09-fallback-nofiles
nfua_key press Return; sleep 0.5
[ "$(grep -c "^RUN" "$LOG")" = $((n + 1)) ]; ok $? "without searchd: no file results (as before the change)"
esc
timeout 10 python3 "$MENU" --quit
wait $MP; rc=$?
[ "$rc" = 0 ]; ok $? "the menu quit cleanly (exit $rc)"
grep -i "traceback\|error" "$LOG" | head -5
exit $fail
