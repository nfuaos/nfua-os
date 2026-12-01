#!/bin/bash
# install.py inside the harness: throwaway HOME (fenced), the harness's PRIVATE xfconfd (its own
# config folder in the sandbox), never the real shortcut. Run through nfua_hidden (not --no-wm).
set -u
cd "$(dirname "$(realpath "$0")")/.." || exit 2
[ -n "${NFUA_COMMON:-}" ] || NFUA_COMMON=$(python3 -I -c 'import os, sys; sys.path.insert(0, "."); import wire; print(wire.LIB or os.path.dirname(os.path.dirname(wire.paths.__file__)))')
export NFUA_COMMON
. "$NFUA_COMMON/nfua_common/testing/hidden.sh"
case "$DISPLAY" in ""|":0"|":0.0") echo "FAIL not on a hidden screen"; exit 1;; esac
case "$HOME" in "$REAL_HOME") echo "FAIL real HOME"; exit 1;; esac
export NFUA_COMMON_INSTALL_FENCE="$HOME"

# the live-install guard (2026-11-21): pointed at the REAL home, install and undo refuse and the
# real files stay as they are (the fence and the harness's private xfconfd are a second net)
real_sig() { stat -c '%n %Y %s' "$REAL_HOME/.config/nfua/run/install-state.json" "$REAL_HOME/.local/bin/nfua-run" \
             "$REAL_HOME/.local/share/applications/nfua-run.desktop" 2>&1; ls -la "$REAL_HOME/.local/bin" 2>&1 | md5sum; }
before=$(real_sig)
for mode in "" "--undo"; do
  out=$(HOME="$REAL_HOME" XDG_CONFIG_HOME="$REAL_HOME/.config" XDG_DATA_HOME="$REAL_HOME/.local/share" python3 install.py $mode 2>&1); rc=$?
  nfua_check $([ $rc != 0 ] && echo "$out" | grep -q "refused: "; echo $?) "install.py $mode with the real HOME in the harness: refused" "$out"
  for var in CLAUDECODE ANTIGRAVITY_AGENT AGY_SESSION; do
    out=$(env -u NFUA_HARNESS -u NFUA_COMMON_HIDDEN $(env | awk -F= '/^(CLAUDE|ANTIGRAVITY_|AGY_)/{printf "-u %s ", $1}') "$var=1" HOME="$REAL_HOME" XDG_CONFIG_HOME="$REAL_HOME/.config" XDG_DATA_HOME="$REAL_HOME/.local/share" python3 install.py $mode 2>&1); rc=$?
    nfua_check $([ $rc != 0 ] && echo "$out" | grep -qE "refused: an? automation session|refusing to change the real home from an? automation session"; echo $?) "install.py $mode with $var=1 and the real HOME: refused" "$out"
  done
done
out=$(HOME="$REAL_HOME" XDG_CONFIG_HOME="$REAL_HOME/.config" XDG_DATA_HOME="$REAL_HOME/.local/share" python3 install.py --status 2>&1); rc=$?
nfua_check $rc "--status (read only) still works with the real HOME" "$out"
nfua_check $([ "$(real_sig)" = "$before" ]; echo $?) "the real home's Run box files are untouched" "$before / $(real_sig)"
python3 - "$REAL_HOME" <<'EOF_G'
import os, sys
sys.path.insert(0, ".")
import install
real, sb = sys.argv[1], os.environ["HOME"]
base = {"PATH": "/usr/bin"}
cases = [  # (name, env, here, ancestors, wanted words or "" = allowed)
    ("CLAUDE* in env, real home", dict(base, HOME=real, CLAUDECODE="1"), "/x/nfua-run", [], "automation session"),
    ("CLAUDE_CODE_ENTRYPOINT only, real home", dict(base, HOME=real, CLAUDE_CODE_ENTRYPOINT="cli"), "/x/nfua-run", [], "automation session"),
    ("ANTIGRAVITY_AGENT only, real home", dict(base, HOME=real, ANTIGRAVITY_AGENT="1"), "/x/nfua-run", [], "automation session"),
    ("AGY_SESSION only, real home", dict(base, HOME=real, AGY_SESSION="1"), "/x/nfua-run", [], "automation session"),
    ("cleaned env (no agent vars), real home, main: the coordinator's deploy", dict(base, HOME=real, DISPLAY=":0"), "/x/nfua-run", [], ""),
    ("harness var, real home", dict(base, HOME=real, NFUA_HARNESS="hidden"), "/x/nfua-run", [], "test harness"),
    ("dev worktree, real home", dict(base, HOME=real), "/x/nfua-run-dev", [], "worktree"),
    ("test HOME, real XDG_CONFIG_HOME", dict(base, HOME=sb, XDG_CONFIG_HOME=real + "/.config", CLAUDECODE="1"), "/x/nfua-run", [], "automation session"),
    ("test HOME, real XDG_CONFIG_HOME, ANTIGRAVITY_AGENT", dict(base, HOME=sb, XDG_CONFIG_HOME=real + "/.config", ANTIGRAVITY_AGENT="1"), "/x/nfua-run", [], "automation session"),
    ("user's own clean session, real home, main", dict(base, HOME=real), "/x/nfua-run", [{"DISPLAY": ":0"}], ""),
    ("test HOME, Claude everywhere, dev tree", dict(base, HOME=sb, XDG_CONFIG_HOME=sb + "/.config", XDG_DATA_HOME=sb + "/.local/share", CLAUDECODE="1", NFUA_HARNESS="hidden"), "/x/nfua-run-dev", [{"CLAUDECODE": "1"}], ""),
]
bad = 0
for name, env, here, anc, want in cases:
    got = install.live_refusal(env, here)
    ok = (want in got and got) if want else got == ""
    print(("ok   " if ok else "FAIL ") + "guard: %s -> %r" % (name, got))
    bad += not ok
sys.exit(1 if bad else 0)
EOF_G
nfua_check $? "live_refusal: CLAUDE* in its own env / harness / -dev worktree into the real home refused; a test HOME and a cleaned env allowed"
P='/commands/custom/<Super>r'
N="$P/startup-notify"
xq() { xfconf-query -c xfce4-keyboard-shortcuts "$@"; }
CFG="$XDG_CONFIG_HOME/nfua/run"
BIN="$HOME/.local/bin"
APPS="$HOME/.local/share/applications"
icons() { ls "$HOME"/.local/share/icons/hicolor/*/apps/"$1".png 2>/dev/null | wc -l; }
# the former name (from the shell's table, never written here); empty once the move is over
OLD=$(python3 -I -c 'import sys; sys.path.insert(0, "."); import wire; print((wire.old_names() or [""])[0])')

# the private xfconf has no real shortcuts (the real one binds <Super>e)
xq -p '/commands/custom/<Super>e' >/dev/null 2>&1; nfua_check $(( ! $? )) "xfconf is the private one (no real <Super>e)"
nfua_check $([ "$XDG_CONFIG_HOME" != "$REAL_HOME/.config" ]; echo $?) "config folder is the sandbox's"
nfua_check $([ -n "$OLD" ]; echo $?) "the former name is known (shell table)"

# the state before: Xfce's own Run box
xq -p "$P" -n -t string -s "xfce4-appfinder -c"
xq -p "$N" -n -t bool -s true
out=$(python3 install.py 2>&1); rc=$?
nfua_check $rc "install.py exits 0" "$out"
B="$BIN/nfua-run"
nfua_check $([ -x "$B" ]; echo $?) "launcher ~/.local/bin/nfua-run"
grep -q "run.py" "$B"; nfua_check $? "launcher runs run.py"
D="$APPS/nfua-run.desktop"
grep -q '^Name=Run$' "$D" && grep -q "^Exec=$B$" "$D" && grep -q '^Icon=nfua-run$' "$D" && grep -q '^StartupWMClass=nfua-run$' "$D"
nfua_check $? "nfua-run.desktop (Name=Run, Exec, Icon, window class)"
n=$(icons nfua-run)
nfua_check $([ "$n" = 9 ]; echo $?) "icon in 9 hicolor sizes ($n)"
nfua_check $([ "$(xq -p "$P")" = "$B" ]; echo $?) "Win+R -> nfua-run" "$(xq -p "$P")"
nfua_check $([ "$(xq -p "$N")" = "false" ]; echo $?) "startup-notify off"
nfua_check $([ ! -e "$BIN/$OLD" ] && [ ! -L "$BIN/$OLD" ]; echo $?) "no command under the former name (wave 2c)" "$(ls -l "$BIN")"
nfua_check $([ ! -e "$APPS/$OLD.desktop" ] && [ "$(icons "$OLD")" = 0 ]; echo $?) "no menu entry or icon under the former name"
nfua_check $([ -f "$CFG/install-state.json" ]; echo $?) "install record in ~/.config/nfua/run"
python3 install.py >/dev/null 2>&1
st=$(python3 install.py --status)
echo "$st" | grep -q '"command": "xfce4-appfinder -c"'; nfua_check $? "a second install keeps the first original" "$st"
echo "$st" | grep -q '"installed"'; nfua_check $? "install.py --status lists the files"

out=$(python3 install.py --undo 2>&1); rc=$?
nfua_check $rc "install.py --undo exits 0" "$out"
nfua_check $([ "$(xq -p "$P")" = "xfce4-appfinder -c" ]; echo $?) "undo: Win+R back to xfce4-appfinder -c"
nfua_check $([ "$(xq -p "$N")" = "true" ]; echo $?) "undo: startup-notify back to true"
nfua_check $([ ! -e "$B" ] && [ ! -e "$D" ] && [ ! -L "$BIN/$OLD" ]; echo $?) "undo: launcher, link and .desktop removed"
n=$(icons nfua-run)
nfua_check $([ "$n" = 0 ]; echo $?) "undo: icons removed"
nfua_check $([ ! -e "$CFG/hotkey-state.json" ] && [ ! -e "$CFG/install-state.json" ]; echo $?) "undo: no install record left"

# no shortcut at all before: undo removes it again
xq -p "$N" -r; xq -p "$P" -r
python3 install.py >/dev/null 2>&1
python3 install.py --undo >/dev/null 2>&1
xq -p "$P" >/dev/null 2>&1; nfua_check $(( ! $? )) "undo with no shortcut before: the property is gone again"
xq -p "$N" >/dev/null 2>&1; nfua_check $(( ! $? )) "... and startup-notify too"

# changed by someone else since: left alone
xq -p "$P" -n -t string -s "xfce4-appfinder -c"
python3 install.py >/dev/null 2>&1
xq -p "$P" -s "something-else"
out=$(python3 install.py --undo 2>&1); rc=$?
nfua_check $([ $rc != 0 ]; echo $?) "undo after an outside change: exit 1" "$out"
nfua_check $([ "$(xq -p "$P")" = "something-else" ]; echo $?) "... and the outside value stays"
xq -p "$P" -s "$B"; python3 install.py --undo >/dev/null 2>&1
rm -f "$CFG/install-state.json" "$CFG/.migrated-from"; rmdir "$CFG" 2>/dev/null

# the live case at the switch: installed under the former name (record, launcher, menu entry,
# icons, Win+R in the former settings folder, written by the same library calls the former
# install.py made); the new install takes it over, undo still puts xfce4-appfinder -c back
xq -p "$P" -n -t string -s "xfce4-appfinder -c" 2>/dev/null || xq -p "$P" -s "xfce4-appfinder -c"
xq -p "$N" -n -t bool -s true 2>/dev/null || xq -p "$N" -s true
python3 - "$OLD" <<'PY'
import os, sys
sys.path.insert(0, ".")
import wire  # noqa: F401
from nfua_common import installer
old = sys.argv[1]
d = os.path.join(os.environ["XDG_CONFIG_HOME"], old)
i = installer.Installer(old, here=os.getcwd(), state_file=os.path.join(d, "install-state.json"), quiet=True)
i.launcher(old, ["/usr/bin/python3", os.path.join(os.getcwd(), "run.py")])
i.desktop_entry(old, Name="Run", Exec=i.bin(old), Icon=old, Terminal=False)
for s in (16, 22, 24, 32, 48, 64, 96, 128, 256):
    i.icon_bytes(old, s, b"\x89PNG old %d" % s)
i.xfce_hotkey("<Super>r", i.bin(old), startup_notify=False)
i.finish()
with open(os.path.join(d, "history.json"), "w") as f:
    f.write('{"items": ["regedit", "calc"]}')
PY
nfua_check $([ "$(xq -p "$P")" = "$BIN/$OLD" ] && [ -f "$APPS/$OLD.desktop" ] && [ "$(icons "$OLD")" = 9 ]; echo $?) "the former install is in place"
out=$(python3 install.py 2>&1); rc=$?
nfua_check $rc "install over the former name exits 0" "$out"
nfua_check $([ -f "$CFG/.migrated-from" ] && [ -f "$CFG/history.json" ] && [ -f "$XDG_CONFIG_HOME/$OLD/history.json" ]; echo $?) "the former settings folder is copied (and kept)"
nfua_check $([ -f "$BIN/$OLD" ] && [ ! -L "$BIN/$OLD" ] && grep -q run.py "$BIN/$OLD"; echo $?) "the former launcher is left as it is (no link made, nothing deleted)" "$(ls -l "$BIN")"
nfua_check $([ ! -e "$APPS/$OLD.desktop" ] && [ "$(icons "$OLD")" = 0 ]; echo $?) "the former menu entry and icons are gone (one Run in the menus)"
nfua_check $([ -f "$D" ] && [ "$(icons nfua-run)" = 9 ]; echo $?) "nfua-run.desktop and its icons are there"
nfua_check $([ "$(xq -p "$P")" = "$B" ]; echo $?) "Win+R -> nfua-run" "$(xq -p "$P")"
st=$(python3 install.py --status)
echo "$st" | grep -q '"command": "xfce4-appfinder -c"'; nfua_check $? "... and xfce4-appfinder -c is still the original" "$st"
out=$(python3 install.py --undo 2>&1); rc=$?
nfua_check $rc "undo after the move exits 0" "$out"
nfua_check $([ "$(xq -p "$P")" = "xfce4-appfinder -c" ] && [ "$(xq -p "$N")" = "true" ]; echo $?) "undo after the move: Win+R back to xfce4-appfinder -c, notify true" "$(xq -p "$P" 2>&1) / $(xq -p "$N" 2>&1)"
nfua_check $([ ! -e "$B" ] && [ ! -e "$D" ]; echo $?) "... launcher and menu entry gone" "$(ls -la "$BIN" "$APPS" 2>&1)"
nfua_check $([ ! -e "$BIN/$OLD" ] && [ ! -L "$BIN/$OLD" ]; echo $?) "... and the former launcher too (its record came with the copied settings folder: undo as before)"
nfua_check $([ -f "$CFG/history.json" ]; echo $?) "... the history stays"
[ -n "$OLD" ] && rm -rf "$XDG_CONFIG_HOME/nfua" "$XDG_CONFIG_HOME/$OLD"
[ -n "$OLD" ] && rm -f "$BIN/$OLD" "$APPS/$OLD.desktop"

# wave 2c: a record of the former link from an earlier install (link moved out since) is
# dropped by the next install and --status never calls it missing; a former link still on
# disk is left alone by install and removed by undo as before
fake_old_record() {
python3 - "$CFG" "$BIN/$OLD" "$B" <<'EOF_REC'
import json, os, sys
d, old, new = sys.argv[1:]
p = os.path.join(d, "install-state.json")
st = json.load(open(p))
st["files"][old] = {"before": {"kind": "absent"}, "ours": "link:" + new}
json.dump(st, open(p, "w"))
EOF_REC
}
python3 install.py >/dev/null 2>&1
fake_old_record
st=$(python3 install.py --status)
echo "$st" | grep -q '"missing"'; nfua_check $(( ! $? )) "--status: a former link moved out is not reported missing" "$st"
python3 install.py >/dev/null 2>&1
grep -q "\"$BIN/$OLD\"" "$CFG/install-state.json"; nfua_check $(( ! $? )) "install drops the record of the gone former link"
nfua_check $([ ! -e "$BIN/$OLD" ] && [ ! -L "$BIN/$OLD" ]; echo $?) "... and does not make it again"
ln -s "$B" "$BIN/$OLD"
fake_old_record
python3 install.py >/dev/null 2>&1
nfua_check $([ -L "$BIN/$OLD" ] && [ "$(readlink "$BIN/$OLD")" = "$B" ]; echo $?) "a former link still there is left alone by install"
python3 install.py --undo >/dev/null 2>&1
nfua_check $([ ! -L "$BIN/$OLD" ] && [ ! -e "$B" ]; echo $?) "... and undo removes it as before"
rm -f "$CFG/.migrated-from"; rmdir "$CFG" 2>/dev/null

# installed by the pre-0.1.3 install.py (record in hotkey-state.json, no hotkey in the
# Installer's state); a new install and then --undo must still put xfce4-appfinder -c back
xq -p "$P" -s "xfce4-appfinder -c"; xq -p "$N" -s true
python3 install.py >/dev/null 2>&1
python3 - "$CFG" <<'PY'
import json, os, sys
d = sys.argv[1]
st = json.load(open(os.path.join(d, "install-state.json")))
st.pop("hotkeys", None)                          # as the old install.py left it
json.dump(st, open(os.path.join(d, "install-state.json"), "w"))
json.dump({"before": {"command": "xfce4-appfinder -c", "startup_notify": "true"},
           "ours": os.path.expanduser("~/.local/bin/nfua-run")}, open(os.path.join(d, "hotkey-state.json"), "w"))
PY
out=$(python3 install.py 2>&1); rc=$?
nfua_check $rc "install over an old-style record exits 0" "$out"
echo "$out" | grep -q "was: xfce4-appfinder -c"; nfua_check $? "... and keeps xfce4-appfinder -c as the original" "$out"
nfua_check $([ ! -e "$CFG/hotkey-state.json" ]; echo $?) "... the old record file is taken over (gone)"
python3 install.py --undo >/dev/null 2>&1
nfua_check $([ "$(xq -p "$P")" = "xfce4-appfinder -c" ] && [ "$(xq -p "$N")" = "true" ]; echo $?) "undo after the take-over: Win+R back to xfce4-appfinder -c, notify true"
nfua_check $([ ! -e "$CFG/install-state.json" ]; echo $?) "undo: no install state left"

# undo straight from an old-style record (no new install in between)
python3 install.py >/dev/null 2>&1
python3 - "$CFG" <<'PY'
import json, os, sys
d = sys.argv[1]
st = json.load(open(os.path.join(d, "install-state.json")))
rec = st.pop("hotkeys")["/commands/custom/<Super>r"]
json.dump(st, open(os.path.join(d, "install-state.json"), "w"))
json.dump(rec, open(os.path.join(d, "hotkey-state.json"), "w"))
PY
out=$(python3 install.py --undo 2>&1); rc=$?
nfua_check $rc "undo from an old-style record exits 0" "$out"
nfua_check $([ "$(xq -p "$P")" = "xfce4-appfinder -c" ] && [ ! -e "$CFG/hotkey-state.json" ]; echo $?) "... Win+R back, old record gone"
nfua_summary
