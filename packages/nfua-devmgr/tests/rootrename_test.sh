#!/bin/bash
# install.py --root-rename [--undo] (rebrand phase 4 wave 3) on a FAKE root only: the live old-name
# install planted, the rename, a second run, undo (with and without a change in between), the gates.
# Never real sudo: a trap sudo is first in PATH and the real root files are compared before and after.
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
F="$W/fake-root"; mkdir -p "$F"
export NFUA_DEVMGR_INSTALL_ROOT="$F"
mkdir -p "$W/trap-bin"
printf '#!/bin/sh\necho "$*" >> "%s/sudo-calls"\nexit 1\n' "$W" > "$W/trap-bin/sudo"; chmod +x "$W/trap-bin/sudo"
export PATH="$W/trap-bin:$PATH"

py() { python3 -I -c "import sys; sys.path.insert(0, '.'); sys.path.insert(0, 'service'); import wire, devservice as ds, rootrename as rr; $1"; }
OLDFILES=$(py "print(' '.join(rr.OLD_FILES))")
NEWFILES=$(py "print(' '.join(rr.NEW_FILES))")
OLDSERVICE=$(py "print(rr.OLD_SERVICE)"); OLDCONF=$(py "print(rr.OLD_CONF)"); OLDPOLICY=$(py "print(rr.OLD_POLICY)")
HELPER=$(py "print(ds.HELPER)"); OLDHELPER=$(py "print(ds.OLD_HELPER)")
RULES=$(py "print(ds.RULES)"); OLDRULES=$(py "print(ds.OLD_RULES)")
STATE=$(py "print(ds.STATE_DIR)"); OLDSTATE=$(py "print(ds.OLD_STATE_DIR)")
BACKUP=$(py "print(rr.BACKUP)")
REAL_LIST="$(dirname "$HELPER") $(dirname "$OLDHELPER") $OLDFILES $NEWFILES $RULES $STATE $OLDSTATE $BACKUP"
real_state() { for p in $REAL_LIST; do ls -ld --time-style=full-iso "$p" 2>&1; [ -d "$p" ] && ls -l --time-style=full-iso "$p" 2>&1; done
               for h in "$HELPER" "$OLDHELPER"; do [ -f "$h" ] && sha256sum "$h"; done; ls -d "$OLDSTATE".migrated-* 2>&1; }
REAL_BEFORE=$(real_state)
tree() { (cd "$F" && find . \( -type f -o -type l \) -not -name root-rename-commands.log -not -path "./sys/*" -print0 | sort -z | xargs -0 sha256sum); }

# ---- the gates
unset $(env | grep -oE '^(CLAUDE|ANTIGRAVITY_|AGY_)[A-Za-z0-9_]*' | tr '\n' ' ') 2>/dev/null
out=$(env -u NFUA_DEVMGR_INSTALL_ROOT python3 install.py --root-rename 2>&1); rc=$?
nfua_check $([ $rc = 2 ] && echo "$out" | grep -q "run it as root"; echo $?) "no fake root and not root: refused (rc $rc)" "$out"
out=$(env -u NFUA_DEVMGR_INSTALL_ROOT python3 install.py --root-rename --undo 2>&1); rc=$?
nfua_check $([ $rc = 2 ]; echo $?) "... and its --undo too (rc $rc)" "$out"
for var in CLAUDECODE=1 ANTIGRAVITY_AGENT=1 AGY_ACCOUNT=x; do
    out=$(env -u NFUA_DEVMGR_INSTALL_ROOT "$var" python3 install.py --root-rename 2>&1); rc=$?
    nfua_check $([ $rc = 2 ] && echo "$out" | grep -q "automation session"; echo $?) "--root-rename with $var in own env: refused (rc $rc)" "$out"
done
out=$(NFUA_DEVMGR_INSTALL_ROOT=/ python3 install.py --root-rename 2>&1); rc=$?
nfua_check $([ $rc = 2 ]; echo $?) "a fake root of / is refused (rc $rc)" "$out"
out=$(python3 install.py --root-rename --bogus 2>&1); nfua_check $([ $? = 2 ]; echo $?) "an unknown switch: usage" "$out"
P="$W/proc"; mkdir -p "$P/10" "$P/20" "$P/30"
printf 'HOME=/root\0PATH=/bin\0' > "$P/30/environ"; echo "30 (python3) S 20 1 1" > "$P/30/stat"
printf 'SUDO_USER=x\0' > "$P/20/environ"; echo "20 (sudo) S 10 1 1" > "$P/20/stat"
printf 'CLAUDECODE=1\0HOME=/home/x\0' > "$P/10/environ"; echo "10 (bash (Claude)) S 1 1 1" > "$P/10/stat"
r=$(py "print(rr.gated_parent(30, proc='$P'))"); [ "$r" = 10 ]; nfua_check $? "a Claude session above sudo is found (sudo clears the environment)" "$r"
printf 'HOME=/home/x\0' > "$P/10/environ"
r=$(py "print(rr.gated_parent(30, proc='$P'))"); [ "$r" = None ]; nfua_check $? "a plain terminal above sudo passes" "$r"
printf 'NFUA_HARNESS=1\0' > "$P/20/environ"
r=$(py "print(rr.gated_parent(30, proc='$P'))"); [ "$r" = 20 ]; nfua_check $? "a test harness in the tree is found" "$r"
rm -f "$P/20/environ"
r=$(py "print(rr.gated_parent(30, proc='$P'))"); [ "$r" = 20 ]; nfua_check $? "an unreadable parent fails closed" "$r"
mkdir -p "$P/40" "$P/41" "$P/42"
printf 'PATH=/bin\0' > "$P/40/environ"; echo "40 (sh) S 41 1 1" > "$P/40/stat"
printf 'PATH=/bin\0' > "$P/41/environ"; echo "41 (sh) S 40 1 1" > "$P/41/stat"
printf 'PATH=/bin\0' > "$P/42/environ"; echo "42 (sh) S 0 1 1" > "$P/42/stat"
r=$(py "print(rr.gated_parent(0, proc='$P'), rr.gated_parent(-5, proc='$P'), rr.gated_parent(40, proc='$P'), rr.gated_parent(42, proc='$P'))")
[ "$r" = "-1 -1 40 -1" ]; nfua_check $? "gated_parent fails closed on pid<=0, cycle, ppid<=0" "$r"

# ---- nothing under the old names: nothing to do
python3 tests/fixture.py "$F" >/dev/null
before=$(tree)
out=$(python3 install.py --root-rename 2>&1); nfua_check $? "no old install: exits 0" "$out"
echo "$out" | grep -q "nothing to rename" && [ "$(tree)" = "$before" ]; nfua_check $? "... and changes nothing" "$out"

# ---- the live state of this PC: the helper installed under the old names (2026-11-16), one device disabled
plant() {
    for f in "$OLDHELPER" "$OLDSERVICE" "$OLDCONF" "$OLDPOLICY"; do
        mkdir -p "$F$(dirname "$f")"; echo "old file $f" > "$F$f"
    done
    chmod 755 "$F$OLDHELPER"
    python3 - "$F" <<'PY'
import sys
sys.path.insert(0, "."); sys.path.insert(0, "service"); sys.path.insert(0, "tests")
import wire, devservice as ds, fakekernel
r = sys.argv[1]
d = ds.Devices(ds.Paths(r, rules=r + ds.OLD_RULES, state_dir=r + ds.OLD_STATE_DIR), helper=ds.OLD_HELPER,
               kernel=fakekernel.FakeKernel(r), unmounter=fakekernel.FakeUnmounter(r))
d.disable("/devices/pci0000:00/0000:00:05.0", name="Realtek")
PY
    echo "2026-11-16 16:00 disabled Realtek" > "$F$OLDSTATE/changes.log"     # the service writes the log
}
plant
[ -f "$F$OLDRULES" ] && [ -f "$F$OLDSTATE/disabled.json" ] && grep -q -- "$OLDHELPER --boot-apply" "$F$OLDRULES"
nfua_check $? "old install planted (helper, bus + polkit files, state, rules)"
LIVE=$(tree)
out=$(python3 install.py --root-rename --dry-run 2>&1); nfua_check $? "--dry-run exits 0" "$out"
[ "$(tree)" = "$LIVE" ] && echo "$out" | grep -q "would write $HELPER"; nfua_check $? "--dry-run changes nothing and lists the steps" "$out"
# the live library folder has its own install.py: `import install` in rootrename must still get THIS one
out=$(NFUA_COMMON="$HOME/Claude/nfua-common" python3 install.py --root-rename --dry-run 2>&1); rc=$?
[ $rc = 0 ] && [ "$(tree)" = "$LIVE" ] && echo "$out" | grep -q "would write $HELPER" && ! echo "$out" | grep -q Traceback
nfua_check $? "--dry-run with the live library folder first on the path (rc $rc)" "$out"

out=$(python3 install.py --root-rename 2>&1); nfua_check $? "--root-rename exits 0" "$out"
for f in $NEWFILES; do [ -f "$F$f" ]; nfua_check $? "new: $f"; done
cmp -s "$F$HELPER" service/devservice.py; nfua_check $? "the helper is this folder's copy"
[ "$(stat -c %a "$F$HELPER")" = 755 ]; nfua_check $? "the helper is 755"
grep -q "0000:00:05.0" "$F$STATE/disabled.json"; nfua_check $? "the disabled device is in /var/lib/nfua-devmgr"
grep -q "disabled Realtek" "$F$STATE/changes.log"; nfua_check $? "... with the change log"
[ ! -e "$F$OLDRULES" ] && grep -q 'KERNEL=="0000:00:05.0"' "$F$RULES" && grep -q -- "$HELPER --boot-apply" "$F$RULES"
nfua_check $? "the rules: new file name, new helper path" "$(cat "$F$RULES" 2>&1)"
for w in nfua_devmgr.safe nfua-devmgr.safe win10devmgr.safe; do
    grep -q "IMPORT{cmdline}=\"$w\"" "$F$RULES" && grep -q "ENV{$w}!=\"1\"" "$F$RULES"; nfua_check $? "the rules honour the boot word $w"
done
[ ! -e "$F$OLDSTATE" ] && ls "$F$OLDSTATE".migrated-*/disabled.json >/dev/null 2>&1
nfua_check $? "the old state folder is renamed <old>.migrated-<date> (kept)" "$(ls -d "$F"/var/lib/* 2>&1)"
[ ! -e "$F$OLDHELPER" ] && [ ! -e "$F$(dirname "$OLDHELPER")" ] && [ ! -e "$F$OLDCONF" ] && [ ! -e "$F$OLDPOLICY" ]
nfua_check $? "the old helper, its folder, the old .conf and .policy are removed"
[ ! -e "$F$OLDSERVICE" ]; nfua_check $? "the old bus name gets no service file (retired, H-02)" "$(cat "$F$OLDSERVICE" 2>&1)"
n=$(ls "$F$BACKUP"/files$(dirname "$OLDHELPER")/* "$F$BACKUP/files$OLDSERVICE" "$F$BACKUP/files$OLDCONF" "$F$BACKUP/files$OLDPOLICY" "$F$BACKUP/files$OLDRULES" 2>/dev/null | wc -l)
nfua_check $([ "$n" = 5 ]; echo $?) "the 5 old files are backed up ($n)"
grep -q "ReloadConfig" "$F/root-rename-commands.log" && grep -q "udevadm control --reload" "$F/root-rename-commands.log"
nfua_check $? "bus and udev reloaded (stand-ins), nothing restarted" "$(cat "$F/root-rename-commands.log")"
! grep -qiE "restart|lightdm|systemctl|smbd" "$F/root-rename-commands.log"; nfua_check $? "no service restarted"
python3 - "$F" <<'PY'
import sys
sys.path.insert(0, "."); sys.path.insert(0, "service")
import wire, devservice as ds
d = ds.Devices(ds.Paths(sys.argv[1]), unmounter="x")
st = d.state()
assert "/devices/pci0000:00/0000:00:05.0" in st["disabled"], st
PY
nfua_check $? "the new helper reads the moved state"
h=$(python3 -c "import sys; sys.path.insert(0, '.'); import install; m = install.read_manifest(); print(sorted(m['files']))")
echo "$h" | grep -q "$HELPER" && ! echo "$h" | grep -q "$OLDSERVICE"; nfua_check $? "the user part's --undo knows the files the rename made" "$h"

AFTER=$(tree)
out=$(python3 install.py --root-rename 2>&1); nfua_check $? "second run exits 0" "$out"
[ "$(tree)" = "$AFTER" ] && echo "$out" | grep -q "nothing to change"; nfua_check $? "second run: no change" "$out"

# ---- undo with no change in between: exactly the live state back
out=$(python3 install.py --root-rename --undo 2>&1); nfua_check $? "--undo exits 0" "$out"
diff <(echo "$LIVE") <(tree | grep -v "^[0-9a-f]*  ./var/backups/") >/dev/null
nfua_check $? "undo: every old file byte for byte, no new file left" "$(diff <(echo "$LIVE") <(tree | grep -v "^[0-9a-f]*  ./var/backups/"))"
[ ! -e "$F$STATE" ] && [ ! -e "$F$(dirname "$HELPER")" ] && [ -d "$F$OLDSTATE" ] && ! ls -d "$F$OLDSTATE".migrated-* >/dev/null 2>&1
nfua_check $? "undo: /var/lib/nfua-devmgr and the new helper folder gone, the old state folder under its name"
ls -d "$F$BACKUP"/state-at-undo-* "$F$BACKUP"/manifest.undone-*.json >/dev/null 2>&1; nfua_check $? "undo keeps a copy of the new state and the manifest"
out=$(python3 install.py --root-rename --undo 2>&1); nfua_check $? "second --undo exits 0" "$out"
echo "$out" | grep -q "nothing to undo"; nfua_check $? "... and has nothing to undo" "$out"

# ---- rename, a device enabled and another disabled in between, then undo: the user's list survives
out=$(python3 install.py --root-rename 2>&1); nfua_check $? "rename again" "$out"
python3 - "$F" <<'PY'
import sys
sys.path.insert(0, "service"); sys.path.insert(0, "tests")
import devservice as ds, fakekernel
r = sys.argv[1]
d = ds.Devices(ds.Paths(r), kernel=fakekernel.FakeKernel(r), unmounter=fakekernel.FakeUnmounter(r))
d.enable("/devices/pci0000:00/0000:00:05.0")
PY
nfua_check $? "the device enabled after the rename"
out=$(python3 install.py --root-rename --undo 2>&1); nfua_check $? "--undo after a change" "$out"
! grep -q "0000:00:05.0" "$F$OLDSTATE/disabled.json" && [ ! -e "$F$OLDRULES" ]
nfua_check $? "undo: the old state has the current list (device enabled, no rules)" "$(cat "$F$OLDSTATE/disabled.json" 2>&1)"
cmp -s "$F$OLDHELPER" "$F$BACKUP/files$OLDHELPER" && grep -q "old file" "$F$OLDSERVICE"
nfua_check $? "undo: the old helper and the old service file are back"
[ ! -e "$F$HELPER" ] && [ ! -e "$F$RULES" ]; nfua_check $? "undo: no new helper, no new rules"

[ ! -s "$W/sudo-calls" ]; nfua_check $? "the trap sudo was never called" "$(cat "$W/sudo-calls" 2>/dev/null)"
[ "$(real_state)" = "$REAL_BEFORE" ]; nfua_check $? "the real root files are exactly as before" "$(diff <(echo "$REAL_BEFORE") <(real_state))"
nfua_summary
