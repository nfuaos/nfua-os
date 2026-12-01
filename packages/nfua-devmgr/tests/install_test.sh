#!/bin/bash
# install.py inside the harness: throwaway HOME (fenced). Run through nfua_hidden.
set -u
cd "$(dirname "$(realpath "$0")")/.." || exit 2
lib() {
    local d
    for d in "${NFUA_COMMON:-}" "$(dirname "$PWD")/nfua-common" "$(dirname "$PWD")"/*/; do
        d=${d%/}
        case "$d" in ""|*-dev) continue;; esac
        [ -f "$d/nfua_common/testing/hidden.sh" ] && { echo "$d"; return; }
    done
}
NFUA_COMMON=$(lib); export NFUA_COMMON
. "$NFUA_COMMON/nfua_common/testing/hidden.sh"
case "$HOME" in "$REAL_HOME") echo "FAIL real HOME"; exit 1;; esac
export NFUA_COMMON_INSTALL_FENCE="$HOME"
# Fenced from the first line (2026-11-16: an --undo here ran before the fake root was set and
# removed the user's real helper with sudo): a fake root for everything, a trap sudo first in PATH,
# and the real system files compared before and after.
F="$W/fake-root"; mkdir -p "$F"
export NFUA_DEVMGR_INSTALL_ROOT="$F"
mkdir -p "$W/trap-bin"
printf '#!/bin/sh\necho "$*" >> "%s/sudo-calls"\nexit 1\n' "$W" > "$W/trap-bin/sudo"; chmod +x "$W/trap-bin/sudo"
export PATH="$W/trap-bin:$PATH"
# every root path, new and old names (from the helper's own constants)
py() { python3 -I -c "import sys; sys.path.insert(0, '.'); sys.path.insert(0, 'service'); import wire, devservice as ds; $1"; }
OLD=$(python3 -c "import wire; print((wire.old_names() or [''])[0])")
[ -n "$OLD" ]; nfua_check $? "the old name comes from the transition table" "$OLD"
OLDBUS=$(py "print(ds.OLD_BUS_NAME)"); OLDPOL=$(py "print(ds.OLD_PREFIX + '.devmgr')")
OLDHELPER=$(py "print(ds.OLD_HELPER)"); OLDRULES=$(py "print(ds.OLD_RULES)"); OLDSTATE=$(py "print(ds.OLD_STATE_DIR)")
HELPER=$(py "print(ds.HELPER)"); RULES=$(py "print(ds.RULES)"); STATE=$(py "print(ds.STATE_DIR)")
OLD_FILES="$OLDHELPER /usr/share/dbus-1/system-services/$OLDBUS.service /etc/dbus-1/system.d/$OLDBUS.conf /usr/share/polkit-1/actions/$OLDPOL.policy"
NEW_FILES=$(python3 -c "import install; print(' '.join(d for d, _s, _m in install.helper_files()))")
REAL_LIST="$(dirname "$HELPER") $(dirname "$OLDHELPER") $NEW_FILES $OLD_FILES $STATE $OLDSTATE $RULES $OLDRULES"
real_state() { for p in $REAL_LIST; do ls -ld --time-style=full-iso "$p" 2>&1; [ -d "$p" ] && ls -l --time-style=full-iso "$p" 2>&1; done
               for h in "$HELPER" "$OLDHELPER"; do [ -f "$h" ] && sha256sum "$h"; done; }
REAL_BEFORE=$(real_state)

# ---- the user part: new names only (phase 4 wave 2c: no old link or entry made), old folders copied once
BIN="$HOME/.local/bin"; A="$HOME/.local/share/applications"; C="$XDG_CONFIG_HOME"; DH="$XDG_DATA_HOME"
mkdir -p "$BIN" "$A" "$C/$OLD" "$DH/$OLD"
printf '#!/bin/sh\necho old build\n' > "$BIN/$OLD"; chmod 755 "$BIN/$OLD"
printf '[Desktop Entry]\nType=Application\nName=Device Manager\nExec=%s\n' "$BIN/$OLD" > "$A/$OLD.desktop"
cp "$A/$OLD.desktop" "$W/old.desktop"
echo '{"marker": 7}' > "$C/$OLD/state.json"
echo "old log line" > "$DH/$OLD/changes.log"
out=$(python3 install.py 2>&1); nfua_check $? "install.py exits 0" "$out"
B="$BIN/nfua-devmgr"
[ -x "$B" ] && grep -q "run.py" "$B"; nfua_check $? "launcher ~/.local/bin/nfua-devmgr runs run.py"
D="$A/nfua-devmgr.desktop"
grep -q '^Name=Device Manager$' "$D" && grep -q "^Exec=$B$" "$D" && grep -q '^Icon=nfua-devmgr$' "$D" && grep -q '^StartupWMClass=nfua-devmgr$' "$D"
nfua_check $? "nfua-devmgr.desktop (Name, Exec, Icon, window class)"
! grep -qi '\.msc' "$D"; nfua_check $? "no .msc keyword (only a Run-box alias)"
n=$(ls "$HOME"/.local/share/icons/hicolor/*/apps/nfua-devmgr.png 2>/dev/null | wc -l)
nfua_check $([ "$n" = 9 ]; echo $?) "icon in 9 hicolor sizes ($n)"
[ ! -L "$BIN/$OLD" ] && grep -q "old build" "$BIN/$OLD"; nfua_check $? "an old command still there is left alone (not made a link)"
cmp -s "$W/old.desktop" "$A/$OLD.desktop"; nfua_check $? "an old menu entry still there is left alone (not rewritten)"
grep -q '"marker": 7' "$C/nfua/devmgr/state.json" && [ -f "$C/nfua/devmgr/.migrated-from" ]; nfua_check $? "old settings copied to nfua/devmgr"
grep -q "old log line" "$DH/nfua/devmgr/changes.log"; nfua_check $? "old data (change log) copied to nfua/devmgr"
[ ! -e "$C/$OLD" ] && [ ! -e "$DH/$OLD" ]; nfua_check $? "the old folders no longer have their old names"
ls "$C/$OLD".migrated-*/state.json "$DH/$OLD".migrated-*/changes.log >/dev/null 2>&1
nfua_check $? "... they are renamed <old>.migrated-<date> (never deleted)" "$(ls -d "$C/$OLD"* "$DH/$OLD"* 2>&1)"
python3 install.py --status | grep -q installed; nfua_check $? "--status lists the files"
r=$(python3 -c "import wire; m = wire.migrate()['config']; print(m and m['why'])"); [ "$r" = "None" ] || [ "$r" = "new exists" ]
nfua_check $? "second start: no second copy (the old folder is renamed)" "$r"
[ ! -e "$HOME/.config/autostart/nfua-devmgr.desktop" ]; nfua_check $? "no autostart (not resident)"
out=$(python3 install.py 2>&1); nfua_check $? "a second install exits 0" "$out"
out=$(python3 install.py --undo 2>&1); nfua_check $? "--undo exits 0" "$out"
[ ! -e "$B" ] && [ ! -e "$D" ]; nfua_check $? "undo: launcher and .desktop removed"
n=$(ls "$HOME"/.local/share/icons/hicolor/*/apps/nfua-devmgr.png 2>/dev/null | wc -l)
nfua_check $([ "$n" = 0 ]; echo $?) "undo: icons removed"
[ ! -L "$BIN/$OLD" ] && grep -q "old build" "$BIN/$OLD"; nfua_check $? "undo leaves the old launcher as it was"
cmp -s "$W/old.desktop" "$A/$OLD.desktop"; nfua_check $? "undo leaves the old menu entry as it was"
grep -q '"marker": 7' "$C/$OLD/state.json" && grep -q "old log line" "$DH/$OLD/changes.log" && ! ls -d "$C/$OLD".migrated-* >/dev/null 2>&1
nfua_check $? "undo gives the old folders their names back" "$(ls -d "$C/$OLD"* "$DH/$OLD"* 2>&1)"
out=$(python3 install.py 2>&1); nfua_check $? "install again after the undo" "$out"
ls -d "$C/$OLD".migrated-* >/dev/null 2>&1 && [ ! -e "$C/$OLD" ]; nfua_check $? "... the old folder is renamed again"
out=$(python3 install.py --undo 2>&1); nfua_check $? "... and undone again" "$out"
[ -d "$C/$OLD" ] && [ ! -L "$BIN/$OLD" ]; nfua_check $? "... old folder and old launcher back"
rm -f "${BIN:?}/${OLD:?}" "${A:?}/${OLD:?}.desktop"

# ---- over the live state of this PC: an install made under the OLD name (its state file copied to
# the new folder at the first start), then an install that made the old command a link and the old
# entry hidden (recorded in the state), then the clean-up (wave 2b) moved both out
H3="$W/home3"; mkdir -p "$H3/.config" "$H3/.local/share" "$H3/.cache"
h3() { HOME="$H3" XDG_CONFIG_HOME="$H3/.config" XDG_DATA_HOME="$H3/.local/share" XDG_CACHE_HOME="$H3/.cache" \
       NFUA_COMMON_INSTALL_FENCE="$H3" "$@"; }
out=$(h3 python3 tests/plant_old_install.py "$OLD" 2>&1); nfua_check $? "old-name install planted" "$out"
mkdir -p "$H3/.local/share/$OLD"; echo "old log" > "$H3/.local/share/$OLD/changes.log"
printf '#!/bin/sh\nexec /usr/bin/python3 /switched/run.py "$@"\n' > "$H3/.local/bin/$OLD"      # the folder switch's rewrite
h3 python3 -c "import wire; wire.migrate()"                    # the app's first start copied the folders
h3 python3 tests/plant_old_install.py "$OLD" --links           # what the installs before wave 2c added
rm -f "$H3/.local/bin/$OLD" "$H3/.local/share/applications/$OLD.desktop"   # wave 2b moved them out
[ -f "$H3/.config/nfua/devmgr/install-state.json" ]; nfua_check $? "the old install state is in the new folder"
out=$(h3 python3 install.py 2>&1); nfua_check $? "install.py over the live state exits 0" "$out"
[ -x "$H3/.local/bin/nfua-devmgr" ] && [ -f "$H3/.local/share/applications/nfua-devmgr.desktop" ]
nfua_check $? "new command and menu entry"
[ ! -e "$H3/.local/bin/$OLD" ] && [ ! -e "$H3/.local/share/applications/$OLD.desktop" ]
nfua_check $? "the moved-out old command and menu entry are not created again"
st=$(h3 python3 install.py --status 2>&1)
echo "$st" | python3 -c "import json, sys; sys.exit('missing' in json.load(sys.stdin)['files'].values())"
nfua_check $? "--status reports no user-part file missing" "$st"
! grep -q "/$OLD\"\|/$OLD.desktop\"" "$H3/.config/nfua/devmgr/install-state.json"
nfua_check $? "the records of the moved-out old files are gone (nothing to put back)"
n=$(ls "$H3"/.local/share/icons/hicolor/*/apps/"$OLD".png 2>/dev/null | wc -l)
nfua_check $([ "$n" = 0 ]; echo $?) "the old-name icons are removed ($n left)" "$out"
n=$(ls "$H3"/.local/share/icons/hicolor/*/apps/nfua-devmgr.png 2>/dev/null | wc -l)
nfua_check $([ "$n" = 9 ]; echo $?) "the new icons are there ($n)"
[ ! -e "$H3/.config/$OLD" ] && [ ! -e "$H3/.local/share/$OLD" ] && ls -d "$H3/.config/$OLD".migrated-* "$H3/.local/share/$OLD".migrated-* >/dev/null 2>&1
nfua_check $? "old settings and data folders renamed" "$(ls -d "$H3"/.config/* "$H3"/.local/share/* 2>&1)"
out=$(h3 python3 install.py 2>&1); nfua_check $? "install again exits 0" "$out"
out=$(h3 python3 install.py --undo 2>&1); nfua_check $? "--undo over the live state exits 0" "$out"
left=$(find "$H3/.local/bin" "$H3/.local/share/applications" "$H3/.local/share/icons" \( -type f -o -type l \) -not -name '*.cache' 2>/dev/null)
nfua_check $([ -z "$left" ]; echo $?) "undo: no launcher, menu entry or icon left (the old install is undone too)" "$left"
[ -d "$H3/.config/$OLD" ] && [ -f "$H3/.local/share/$OLD/changes.log" ]; nfua_check $? "undo: the old folders have their names back"

# ---- the real root is refused inside the harness, even without CLAUDE* variables
out=$(env -u NFUA_DEVMGR_INSTALL_ROOT python3 install.py --helper 2>&1); rc=$?
nfua_check $([ $rc = 2 ] && echo "$out" | grep -q "test harness"; echo $?) "--helper without a fake root inside the harness: refused (rc $rc)" "$out"
out=$(env -u NFUA_DEVMGR_INSTALL_ROOT python3 install.py --undo 2>&1)
nfua_check $([ ! -s "$W/sudo-calls" ]; echo $?) "--undo without a fake root: no sudo attempted" "$out"
# a HOME that is not the real home is refused on its own, even without the harness markers
out=$(env -u NFUA_DEVMGR_INSTALL_ROOT -u NFUA_COMMON_RESTART_TEST -u NFUA_COMMON_INSTALL_FENCE -u NFUA_HIDDEN_DISPLAY -u NFUA_HARNESS python3 install.py --helper 2>&1); rc=$?
nfua_check $([ $rc = 2 ] && echo "$out" | grep -q "not your own"; echo $?) "--helper with a throwaway HOME and no harness markers: refused (rc $rc)" "$out"
# a helper installed by someone else (no manifest in this HOME) is never removed by --undo
for h in "$HELPER" "$OLDHELPER"; do
  mkdir -p "$F$(dirname "$h")" && echo planted > "$F$h"
  out=$(python3 install.py --undo 2>&1)
  [ -f "$F$h" ] && echo "$out" | grep -q "left alone"
  nfua_check $? "--undo without this HOME's manifest leaves an installed helper alone ($(basename "$h"))" "$out"
  rm -f "${F:?}${h:?}"
done
rm -rf "${F:?}/usr"

# ---- the helper's system part, into the fake root (no sudo)
python3 tests/fixture.py "$F" >/dev/null
out=$(CLAUDE_X=1 env -u NFUA_DEVMGR_INSTALL_ROOT python3 install.py --helper 2>&1); nfua_check $([ $? = 2 ]; echo $?) "--helper refused from a Claude session" "$out"
out=$(ANTIGRAVITY_AGENT=1 env -u NFUA_DEVMGR_INSTALL_ROOT python3 install.py --helper 2>&1); nfua_check $([ $? = 2 ]; echo $?) "--helper refused from ANTIGRAVITY_AGENT" "$out"
out=$(AGY_ACCOUNT=x env -u NFUA_DEVMGR_INSTALL_ROOT python3 install.py --helper 2>&1); nfua_check $([ $? = 2 ]; echo $?) "--helper refused from AGY_ACCOUNT" "$out"
python3 - "$W" <<'PY'
import os, sys
sys.path.insert(0, ".")
import install as I
P = os.path.join(sys.argv[1], "fakeproc")
def proc(pid, ppid, env):
    d = os.path.join(P, str(pid)); os.makedirs(d, exist_ok=True)
    open(os.path.join(d, "environ"), "wb").write(b"\0".join(env))
    open(os.path.join(d, "stat"), "wb").write(b"%d (sh) S %d 0 0" % (pid, ppid))
proc(10, 1, [b"PATH=/bin"]); assert I.agent_ancestor_problem(P, 10) is None
proc(11, 10, [b"ANTIGRAVITY_AGENT=1"]); assert "ANTIGRAVITY_AGENT" in I.agent_ancestor_problem(P, 11)
proc(12, 10, [b"AGY_ACCOUNT=x"]); assert "AGY_ACCOUNT" in I.agent_ancestor_problem(P, 12)
assert "invalid" in I.agent_ancestor_problem(P, 0) and "invalid" in I.agent_ancestor_problem(P, -5)
proc(20, 21, [b"PATH=/bin"]); proc(21, 20, [b"PATH=/bin"]); assert "loops" in I.agent_ancestor_problem(P, 20)
proc(22, 0, [b"PATH=/bin"]); assert "invalid parent pid 0" in I.agent_ancestor_problem(P, 22)
I.FAKE_ROOT = ""
I.in_harness = lambda: False
I.agent_ancestor_problem = lambda *a, **k: "parent 10 (node) has ANTIGRAVITY_AGENT"
for k in [k for k in os.environ if k.startswith(("CLAUDE", "ANTIGRAVITY_", "AGY_"))]:
    del os.environ[k]
assert "automation session" in (I.agent_refusal(frozenset()) or "")
for fn in (lambda: I.root_run(["true"], False), lambda: I.root_write("/etc/x", b"1", 0o644, False)):
    try:
        fn(); assert False
    except I.RealRootRefused as e:
        assert "automation session" in str(e)
PY
nfua_check $? "non-root ancestor walk and sudo guards refuse stripped env when an agent parent exists"
out=$(env -u NFUA_DEVMGR_INSTALL_ROOT python3 install.py --helper --dry-run 2>&1); nfua_check $? "--helper --dry-run" "$out"
out=$(python3 install.py --helper 2>&1); nfua_check $? "--helper into the fake root" "$out"
for f in $NEW_FILES; do [ -f "$F$f" ]; nfua_check $? "installed $f"; done
cmp -s "$F$HELPER" service/devservice.py; nfua_check $? "the helper is this folder's copy"
python3 install.py --status | grep -q '"current"'; nfua_check $? "--status: helper current"
# dev --helper bundle under /usr/bin/python3 -I -B (no PYTHONPATH / NFUA_COMMON): clean chain passes,
# marked ancestor caught, and missing automation.txt fails closed (-1)
IPROC="$W/isolated-proc"
for kind in clean marked; do
  for pid in 2001 2000; do
    mkdir -p "$IPROC/$kind/$pid"
    if [ "$pid" = 2000 ]; then ppid=1; else ppid=2000; fi
    printf '%d (sh) S %d 0 0' "$pid" "$ppid" > "$IPROC/$kind/$pid/stat"
    if [ "$kind" = marked ] && [ "$pid" = 2000 ]; then
      printf 'HOME=/x\0CLAUDE_TEST=1\0' > "$IPROC/$kind/$pid/environ"
    else
      printf 'HOME=/x\0' > "$IPROC/$kind/$pid/environ"
    fi
  done
done
LIBEXEC="$F$(dirname "$HELPER")"
env -i PATH=/usr/bin:/bin /usr/bin/python3 -I -B - "$LIBEXEC" "$IPROC/clean" "$IPROC/marked" <<'PYI'
import importlib.machinery, importlib.util, os, sys
loader = importlib.machinery.SourceFileLoader("dm_helper", os.path.join(sys.argv[1], "nfua-devmgr-helper"))
spec = importlib.util.spec_from_loader("dm_helper", loader)
mod = importlib.util.module_from_spec(spec)
loader.exec_module(mod)
assert mod.agent_in_tree(2001, proc=sys.argv[2]) is None, "clean chain should pass"
assert mod.agent_in_tree(2001, proc=sys.argv[3]) == 2000, "marked ancestor should be caught"
PYI
nfua_check $? "python3 -I -B with bundled nfua_common: clean chain returns None, marked ancestor caught"
rm -f "$LIBEXEC/nfua_common/data/automation.txt"
env -i PATH=/usr/bin:/bin /usr/bin/python3 -I -B - "$LIBEXEC" "$IPROC/clean" "$IPROC/marked" <<'PYI'
import importlib.machinery, importlib.util, os, sys
loader = importlib.machinery.SourceFileLoader("dm_helper", os.path.join(sys.argv[1], "nfua-devmgr-helper"))
spec = importlib.util.spec_from_loader("dm_helper", loader)
mod = importlib.util.module_from_spec(spec)
loader.exec_module(mod)
assert mod.agent_in_tree(2001, proc=sys.argv[2]) == -1, "missing automation.txt must fail closed"
assert mod.agent_in_tree(2001, proc=sys.argv[3]) == -1, "missing automation.txt must fail closed"
PYI
nfua_check $? "python3 -I -B with missing automation.txt fails closed (-1)"
python3 install.py --helper >/dev/null 2>&1; nfua_check $? "reinstall --helper restores bundled automation.txt"
python3 install.py --helper >/dev/null 2>&1; nfua_check $? "second --helper run exits 0"
for b in nfua_common/__init__.py nfua_common/automation.py nfua_common/data/automation.txt; do
    [ -f "$LIBEXEC/$b" ]; nfua_check $? "second --helper keeps bundled $b"
done
[ ! -e "$LIBEXEC/nfua_common/__pycache__" ]; nfua_check $? "no __pycache__ left in bundled nfua_common"
env -i PATH=/usr/bin:/bin /usr/bin/python3 -I -B - "$LIBEXEC" "$IPROC/clean" "$IPROC/marked" <<'PYI'
import importlib.machinery, importlib.util, os, sys
loader = importlib.machinery.SourceFileLoader("dm_helper", os.path.join(sys.argv[1], "nfua-devmgr-helper"))
spec = importlib.util.spec_from_loader("dm_helper", loader)
mod = importlib.util.module_from_spec(spec)
loader.exec_module(mod)
assert mod.agent_in_tree(2001, proc=sys.argv[2]) is None, "clean chain should pass after 2nd --helper"
assert mod.agent_in_tree(2001, proc=sys.argv[3]) == 2000, "marked ancestor should be caught after 2nd --helper"
PYI
nfua_check $? "python3 -I -B still succeeds after second --helper run"
# audit H2: the manifest lives in the user's home (user-writable), so a path planted in it is never
# removed with root: only the hardcoded Device Manager root paths, always after `--`
MAN="$DH/nfua/devmgr/install-root.json"
mkdir -p "$F/etc" "$F/home/someone"; echo keep > "$F/etc/victim.conf"; echo keep > "$F/home/someone/victim"
plant_victims() {
python3 - "$MAN" <<'PY2'
import json, sys
m = json.load(open(sys.argv[1]))
for p in ("/etc/victim.conf", "/home/someone/victim", "-rf", "/usr/local/libexec/nfua-devmgr/../../../etc/victim.conf"):
    m["files"][p] = "0" * 64
json.dump(m, open(sys.argv[1], "w"))
PY2
}
plant_victims
out=$(python3 install.py --helper 2>&1); nfua_check $? "--helper again with planted manifest paths" "$out"
[ -f "$F/etc/victim.conf" ] && [ -f "$F/home/someone/victim" ] && echo "$out" | grep -q "left alone (not a Device Manager root path)"
nfua_check $? "--helper: planted manifest paths are left alone (reported)" "$out"
plant_victims
out=$(python3 install.py --undo --dry-run 2>&1)
echo "$out" | grep -q "would run: rm -f -- $F$HELPER" && ! echo "$out" | grep -q "would run:.*victim" && ! echo "$out" | grep -Eq "would run: rm -f [^-]"
nfua_check $? "--undo --dry-run: rm -f always with --, only Device Manager paths" "$out"
echo "$out" | grep -q "would run: rm -rf -- $F$STATE"; nfua_check $? "--undo --dry-run: the state folder with rm -rf --" "$out"
disable_net() {    # $1 = "old": state and rules under the old names (an install from before the rename)
python3 - "$F" "${1:-}" <<'PY'
import sys
sys.path.insert(0, "service"); sys.path.insert(0, "tests")
import devservice as ds, fakekernel
r, which = sys.argv[1], sys.argv[2]
kw = dict(rules=r + ds.OLD_RULES, state_dir=r + ds.OLD_STATE_DIR) if which == "old" else {}
d = ds.Devices(ds.Paths(r, **kw), kernel=fakekernel.FakeKernel(r), unmounter=fakekernel.FakeUnmounter(r))
d.disable("/devices/pci0000:00/0000:00:05.0", name="Realtek")
PY
}
disable_net
[ -f "$F$RULES" ]; nfua_check $? "a disabled device: rules file present (new name)"
grep -q "IMPORT{cmdline}=\"$(py "print(ds.SAFE_WORD)")\"" "$F$RULES" && grep -q "IMPORT{cmdline}=\"$(py "print(ds.OLD_SAFE_WORD)")\"" "$F$RULES"
nfua_check $? "the rules honour the new and the old boot word"
out=$(python3 install.py --undo 2>&1); nfua_check $? "--undo with a disabled device" "$out"
echo "$out" | grep -q "enabling the 1 device"; nfua_check $? "undo enables it first" "$out"
grep -q "0000:00:05.0" "$F/sys/bus/pci/drivers_probe"; nfua_check $? "undo: the network card was probed again (drivers_probe)"
[ ! -e "$F$RULES" ] && [ ! -e "$F$HELPER" ] && [ ! -e "$F$STATE" ] && [ ! -e "$F$(dirname "$HELPER")" ]
nfua_check $? "undo: rules, helper, its folder and state removed"
[ -f "$F/etc/victim.conf" ] && [ -f "$F/home/someone/victim" ] && echo "$out" | grep -q "left alone (not a Device Manager root path)"
nfua_check $? "--undo: planted manifest paths are left alone (reported)" "$out"
ls -d "$DH"/nfua/devmgr/removed-state-* >/dev/null 2>&1; nfua_check $? "undo kept a copy of the state"

# ---- a helper installed under the OLD names by this account (before the rename) moves to the new names
H2="$W/home2"; mkdir -p "$H2/.config" "$H2/.local/share/$OLD" "$H2/.cache"
h2() { HOME="$H2" XDG_CONFIG_HOME="$H2/.config" XDG_DATA_HOME="$H2/.local/share" XDG_CACHE_HOME="$H2/.cache" \
       NFUA_COMMON_INSTALL_FENCE="$H2" "$@"; }
F="$W/fake-root2"; export NFUA_DEVMGR_INSTALL_ROOT="$F"     # a fresh stand-in machine (drivers bound again)
python3 tests/fixture.py "$F" >/dev/null
for f in $OLD_FILES; do mkdir -p "$F$(dirname "$f")"; echo "old $f" > "$F$f"; done
disable_net old
[ -f "$F$OLDRULES" ] && [ -f "$F$OLDSTATE/disabled.json" ] && [ ! -e "$F$STATE/disabled.json" ]
nfua_check $? "old install planted (state + rules under the old names)"
python3 - "$H2/.local/share/$OLD/install-root.json" $OLD_FILES <<'PY'
import json, sys
json.dump({"files": {f: "0" * 64 for f in sys.argv[2:]}, "time": "old"}, open(sys.argv[1], "w"))
PY
h2 python3 -c "import sys; sys.path.insert(0, '.'); import hw; s = hw.Scan(hw.Source('$F')); print([d.name for d in s.devices.values() if d.problem and d.problem[0] == 22])" | grep -q "Realtek\|Ethernet\|0000:00:05.0\|Network"
nfua_check $? "before the move the window reads the old state (Code 22)"
out=$(h2 python3 install.py 2>&1); nfua_check $? "the user part first (the order of the switch)" "$out"
[ ! -e "$H2/.local/share/$OLD" ] && [ -f "$H2/.local/share/nfua/devmgr/install-root.json" ]
nfua_check $? "the old data folder is renamed, its root manifest is in the new one"
out=$(h2 python3 install.py --helper 2>&1); nfua_check $? "--helper over an old-name install" "$out"
for f in $NEW_FILES; do [ -f "$F$f" ]; nfua_check $? "new: $f"; done
gone=0; for f in $OLD_FILES; do [ -e "$F$f" ] && gone=1; done
nfua_check $gone "the old helper, its D-Bus and polkit files are removed (manifest of this account)"
[ ! -e "$F$(dirname "$OLDHELPER")" ]; nfua_check $? "... and the old helper folder"
grep -q "0000:00:05.0" "$F$STATE/disabled.json"; nfua_check $? "the disabled device is in the new state"
[ -f "$F$OLDSTATE/disabled.json" ]; nfua_check $? "the old state folder stays (copy, never move)"
[ ! -e "$F$OLDRULES" ] && grep -q "KERNEL==\"0000:00:05.0\"" "$F$RULES" && grep -q -- "$HELPER --boot-apply" "$F$RULES"
nfua_check $? "the rules moved to the new file and call the new helper" "$(cat "$F$RULES" 2>&1)"
grep -q "$(py "print(ds.OLD_SAFE_WORD)")" "$F$RULES"; nfua_check $? "the old boot word still skips them"
h2 python3 install.py --status | grep -q '"current"'; nfua_check $? "--status: helper current"
out=$(h2 python3 install.py --undo 2>&1); nfua_check $? "--undo after the move" "$out"
echo "$out" | grep -q "enabling the 1 device" && grep -q "0000:00:05.0" "$F/sys/bus/pci/drivers_probe"
nfua_check $? "undo enabled the device" "$out"
[ ! -e "$F$RULES" ] && [ ! -e "$F$HELPER" ] && [ ! -e "$F$STATE" ] && [ ! -e "$F$OLDSTATE" ]
nfua_check $? "undo: new helper, rules and both state folders removed"

# ---- empty-legacy guards (OLD_* == "") across install.py, rootrename.py, retirenames.py + bad bundle fail-closed
H5="$W/home5"; F5="$W/fake-root5"; mkdir -p "$H5/.config" "$H5/.local/share" "$H5/.cache" "$F5"
HOME="$H5" XDG_CONFIG_HOME="$H5/.config" XDG_DATA_HOME="$H5/.local/share" XDG_CACHE_HOME="$H5/.cache" \
NFUA_COMMON_INSTALL_FENCE="$H5" NFUA_DEVMGR_INSTALL_ROOT="$F5" python3 - "$F5" <<'PYE'
import os
import sys
sys.path.insert(0, ".")
sys.path.insert(0, "service")
import devservice as ds
import install
import retirenames as rn
import rootrename as rr

fake = sys.argv[1]
for attr in ("OLD_PREFIX", "OLD_APP", "OLD_BUS_NAME", "OLD_HELPER", "OLD_RULES", "OLD_STATE_DIR", "OLD_SAFE_WORD"):
    setattr(ds, attr, "")
for attr in ("OLD_HELPER", "OLD_STATE_DIR", "OLD_RULES"):
    setattr(install, attr, "")
install.OLD_BUS_FILES = ()
install.REMOVABLE = frozenset(p for p in [d for d, _s, _m in install.helper_files()] + [install.RULES] if p)
install.REMOVABLE_DIRS = frozenset((install.HELPER_DIR + "/nfua_common/data", install.HELPER_DIR + "/nfua_common", install.HELPER_DIR))
install.REMOVABLE_TREES = frozenset((install.STATE_DIR,))
rr.OLD_SERVICE = rr.OLD_CONF = rr.OLD_POLICY = ""
rr.OLD_FILES = ()
rn.OLD_BUS_FILES = ()

assert install.helper(frozenset()) is True, "1st --helper with empty OLD_* failed"
assert install.helper(frozenset()) is True, "2nd --helper with empty OLD_* failed"
man = install.read_manifest()
assert "old_state_dir" not in (man or {}), man
for d, _s, _m in install.COMMON_FILES:
    assert os.path.isfile(fake + d), "missing bundled %s" % d
assert rn.old_present() == []
assert rn.forward(False) == 0, "retirenames.forward with empty OLD_* failed"
assert rr.forward(False) == 0, "rootrename.forward with empty OLD_* failed"
assert os.path.isdir(fake) and os.path.isfile(fake + ds.HELPER), "fake root touched unexpectedly"
assert install.undo(frozenset()) is True, "undo with empty OLD_* failed"
assert os.path.isdir(fake), "undo removed FAKE_ROOT itself!"
assert not os.path.exists(fake + ds.HELPER) and not os.path.exists(fake + install.HELPER_DIR)
PYE
nfua_check $? "install/rootrename/retirenames with OLD_* == '' pass safely under FAKE_ROOT"

# corrupted bundled automation.py (bad UTF-8 / SyntaxError) fails closed under python3 -I -B
H6="$W/home6"; F6="$W/fake-root6"; mkdir -p "$H6/.config" "$H6/.local/share" "$H6/.cache" "$F6"
HOME="$H6" XDG_CONFIG_HOME="$H6/.config" XDG_DATA_HOME="$H6/.local/share" XDG_CACHE_HOME="$H6/.cache" \
NFUA_COMMON_INSTALL_FENCE="$H6" NFUA_DEVMGR_INSTALL_ROOT="$F6" python3 install.py --helper >/dev/null 2>&1
L6="$F6$(dirname "$HELPER")"
for bad in bad_utf8 bad_syntax; do
    if [ "$bad" = bad_utf8 ]; then
        printf '\xff\xfe\x00' > "$L6/nfua_common/automation.py"
    else
        printf 'def (\n' > "$L6/nfua_common/automation.py"
    fi
    env -i PATH=/usr/bin:/bin /usr/bin/python3 -I -B - "$L6" "$IPROC/clean" <<'PYB'
import importlib.machinery, importlib.util, os, sys
loader = importlib.machinery.SourceFileLoader("dm_helper", os.path.join(sys.argv[1], "nfua-devmgr-helper"))
spec = importlib.util.spec_from_loader("dm_helper", loader)
mod = importlib.util.module_from_spec(spec)
loader.exec_module(mod)
assert mod.agent_in_tree(2001, proc=sys.argv[2]) == -1, "corrupt bundle must fail closed"
PYB
    nfua_check $? "python3 -I -B with $bad automation.py fails closed (-1)"
done

[ ! -s "$W/sudo-calls" ]; nfua_check $? "the trap sudo was never called" "$(cat "$W/sudo-calls" 2>/dev/null)"
[ "$(real_state)" = "$REAL_BEFORE" ]; nfua_check $? "the real helper files are exactly as before" "$(diff <(echo "$REAL_BEFORE") <(real_state))"
nfua_summary
