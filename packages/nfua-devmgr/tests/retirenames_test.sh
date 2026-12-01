#!/bin/bash
# install.py --retire-old-names [--undo] (audit H-02) on a FAKE root only: the state after the root
# rename planted (old bus name still activatable, bus policy and polkit file with the old names, an
# older helper), the retire step, a second run, undo, the gates. Never real sudo: a trap sudo is first in
# PATH and the real root files are compared before and after.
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

py() { python3 -I -c "import sys; sys.path.insert(0, '.'); sys.path.insert(0, 'service'); import wire, devservice as ds, rootrename as rr, retirenames as rn; $1"; }
OLDBUS=$(py "print(' '.join(rn.OLD_BUS_FILES))")
OLDSERVICE=$(py "print(rr.OLD_SERVICE)"); OLDCONF=$(py "print(rr.OLD_CONF)"); OLDPOLICY=$(py "print(rr.OLD_POLICY)")
NEWFILES=$(py "print(' '.join(rr.NEW_FILES))")
HELPER=$(py "print(ds.HELPER)"); OLDHELPER=$(py "print(ds.OLD_HELPER)"); OLDNAME=$(py "print(ds.OLD_BUS_NAME)")
BACKUP=$(py "print(rn.BACKUP)"); RRBACKUP=$(py "print(rr.BACKUP)")
REAL_LIST="$(dirname "$HELPER") $(dirname "$OLDHELPER") $OLDBUS $NEWFILES $BACKUP $RRBACKUP"
real_state() { for p in $REAL_LIST; do ls -ld --time-style=full-iso "$p" 2>&1; [ -d "$p" ] && ls -l --time-style=full-iso "$p" 2>&1; done
               for p in $OLDBUS $NEWFILES; do [ -f "$p" ] && sha256sum "$p"; done; }
REAL_BEFORE=$(real_state)
tree() { (cd "$F" && find . \( -type f -o -type l \) -not -name '*-commands.log' -not -path "./sys/*" -print0 | sort -z | xargs -0 sha256sum); }

# ---- the gates
out=$(env -u NFUA_DEVMGR_INSTALL_ROOT python3 install.py --retire-old-names 2>&1); rc=$?
nfua_check $([ $rc = 2 ] && echo "$out" | grep -q "run it as root"; echo $?) "no fake root and not root: refused (rc $rc)" "$out"
out=$(env -u NFUA_DEVMGR_INSTALL_ROOT python3 install.py --retire-old-names --undo 2>&1); rc=$?
nfua_check $([ $rc = 2 ]; echo $?) "... and its --undo too (rc $rc)" "$out"
out=$(NFUA_DEVMGR_INSTALL_ROOT=/ python3 install.py --retire-old-names 2>&1); rc=$?
nfua_check $([ $rc = 2 ]; echo $?) "a fake root of / is refused (rc $rc)" "$out"
out=$(python3 install.py --retire-old-names --bogus 2>&1); nfua_check $([ $? = 2 ]; echo $?) "an unknown switch: usage" "$out"
out=$(HOME="$REAL_HOME" CLAUDE_TEST_SESSION=1 python3 install.py --retire-old-names 2>&1); rc=$?
nfua_check $([ $rc = 3 ] && echo "$out" | grep -q "automation session"; echo $?) "an automation session (own environment, real HOME): refused, exit 3 (rc $rc)" "$out"
out=$(HOME="$REAL_HOME" CLAUDE_TEST_SESSION=1 python3 install.py --retire-old-names --undo 2>&1); rc=$?
nfua_check $([ $rc = 3 ]; echo $?) "... and its --undo too (rc $rc)" "$out"
[ -z "$(ls -A "$F")" ]; nfua_check $? "the refusals wrote nothing" "$(ls -A "$F")"

python3 tests/fixture.py "$F" >/dev/null
out=$(python3 install.py --retire-old-names 2>&1); rc=$?
nfua_check $([ $rc = 1 ] && echo "$out" | grep -q "not installed"; echo $?) "no helper installed: refused (rc $rc)" "$out"
mkdir -p "$F$(dirname "$OLDHELPER")"; echo "old helper" > "$F$OLDHELPER"
out=$(python3 install.py --retire-old-names 2>&1); rc=$?
nfua_check $([ $rc = 1 ] && echo "$out" | grep -q -- "--root-rename"; echo $?) "the helper still under its old names: refused, run --root-rename first (rc $rc)" "$out"
rm -f "$F$OLDHELPER"; rmdir "$F$(dirname "$OLDHELPER")"

# ---- the live state after the root rename (2026-11-25): the old .service starts the new helper, the bus
# ---- policy and polkit file carry the old names, and (another machine) an old .conf / .policy left over
plant() {
    for f in $NEWFILES; do mkdir -p "$F$(dirname "$f")"; done
    echo "helper from the root rename (owns both names)" > "$F$HELPER"; chmod 755 "$F$HELPER"
    cp system/io.github.nfuaos.DevMgr1.service "$F/usr/share/dbus-1/system-services/"
    printf '<busconfig><policy user="root"><allow own="%s"/></policy></busconfig>\n' "$OLDNAME" > "$F/etc/dbus-1/system.d/io.github.nfuaos.DevMgr1.conf"
    printf '<policyconfig><action id="%s.devmgr.change"/></policyconfig>\n' "${OLDNAME%.*}" > "$F/usr/share/polkit-1/actions/io.github.nfuaos.devmgr.policy"
    printf '[D-BUS Service]\nName=%s\nExec=/usr/bin/python3 -I %s\nUser=root\n' "$OLDNAME" "$HELPER" > "$F$OLDSERVICE"
    echo "old bus policy" > "$F$OLDCONF"; echo "old polkit actions" > "$F$OLDPOLICY"
    chmod 644 "$F$OLDSERVICE" "$F$OLDCONF" "$F$OLDPOLICY"
    mkdir -p "$F$RRBACKUP"; echo '{"time": "2026-11-25 20:38:00", "backups": {}, "created": {}, "compat": {}}' > "$F$RRBACKUP/manifest.json"
}
plant
LIVE=$(tree)
out=$(python3 install.py --retire-old-names --dry-run 2>&1); nfua_check $? "--dry-run exits 0" "$out"
[ "$(tree)" = "$LIVE" ] && echo "$out" | grep -q "would remove $OLDSERVICE" && echo "$out" | grep -q "would write $HELPER"
nfua_check $? "--dry-run changes nothing and lists the steps" "$out"
out=$(env -u NFUA_DEVMGR_INSTALL_ROOT python3 install.py --retire-old-names --dry-run 2>&1); rc=$?
{ [ $rc = 0 ] || [ $rc = 1 ]; } && ! echo "$out" | grep -q Traceback; nfua_check $? "--dry-run needs no root (reads the real root only) (rc $rc)" "$out"
out=$(NFUA_COMMON="$HOME/Claude/nfua-common" python3 install.py --retire-old-names --dry-run 2>&1); rc=$?
[ $rc = 0 ] && [ "$(tree)" = "$LIVE" ] && ! echo "$out" | grep -q Traceback
nfua_check $? "--dry-run with the live library folder first on the path (rc $rc)" "$out"

out=$(python3 install.py --retire-old-names 2>&1); nfua_check $? "--retire-old-names exits 0" "$out"
for f in $OLDBUS; do [ ! -e "$F$f" ]; nfua_check $? "old file gone: $f"; done
for f in $NEWFILES; do [ -f "$F$f" ]; nfua_check $? "new file there: $f"; done
cmp -s "$F$HELPER" service/devservice.py; nfua_check $? "the helper is this folder's copy"
[ "$(stat -c %a "$F$HELPER")" = 755 ]; nfua_check $? "the helper is 755"
cmp -s "$F/etc/dbus-1/system.d/io.github.nfuaos.DevMgr1.conf" system/io.github.nfuaos.DevMgr1.conf && \
    cmp -s "$F/usr/share/polkit-1/actions/io.github.nfuaos.devmgr.policy" system/io.github.nfuaos.devmgr.policy
nfua_check $? "the bus policy and polkit file are this folder's copies"
! grep -rq "$OLDNAME\|${OLDNAME%.*}\.devmgr" "$F/usr/share/dbus-1" "$F/etc/dbus-1" "$F/usr/share/polkit-1" 2>/dev/null
nfua_check $? "no bus or polkit file names the old bus name or the old ids" "$(grep -rl "$OLDNAME" "$F/usr/share/dbus-1" "$F/etc/dbus-1" "$F/usr/share/polkit-1" 2>&1)"
python3 -I - "$F$HELPER" <<'PY'
import ast, sys
t = ast.parse(open(sys.argv[1]).read())
names = {n.targets[0].id: n.value for n in ast.walk(t) if isinstance(n, ast.Assign) and isinstance(n.targets[0], ast.Name)}
src = open(sys.argv[1]).read()
assert ast.unparse(names["NAMES"]) == "((BUS_NAME, OBJ, IFACE, ERR),)", ast.unparse(names["NAMES"])
own = src[src.index("def own_names"):src.index("def main")]
assert "bus_own_name_on_connection(conn, BUS_NAME," in own and "OLD" not in own, own
assert "OLD_ACTIONS" not in src
PY
nfua_check $? "the installed helper requests only the new bus name and asks polkit only for the new ids"
n=$(ls "$F$BACKUP/files$OLDSERVICE" "$F$BACKUP/files$OLDCONF" "$F$BACKUP/files$OLDPOLICY" "$F$BACKUP/files$HELPER" \
       "$F$BACKUP/files/etc/dbus-1/system.d/io.github.nfuaos.DevMgr1.conf" "$F$BACKUP/files/usr/share/polkit-1/actions/io.github.nfuaos.devmgr.policy" 2>/dev/null | wc -l)
nfua_check $([ "$n" = 6 ]; echo $?) "the 3 old files and the 3 replaced new files are backed up ($n)"
[ -f "$F$BACKUP/manifest.json" ]; nfua_check $? "the manifest is in $BACKUP"
grep -q "ReloadConfig" "$F/retire-old-names-commands.log"; nfua_check $? "the system bus reloads its configuration (stand-in)" "$(cat "$F/retire-old-names-commands.log" 2>&1)"
! grep -qiE "restart|lightdm|systemctl|kill" "$F/retire-old-names-commands.log"; nfua_check $? "nothing restarted or killed"
s=$(python3 install.py --status 2>&1)
echo "$s" | grep -q '"old_names_retired": true' && ! echo "$s" | grep -q "$OLDSERVICE"; nfua_check $? "--status: retired, no old bus file present" "$s"
out=$(python3 install.py --root-rename --undo 2>&1); rc=$?
nfua_check $([ $rc = 1 ] && echo "$out" | grep -q -- "--retire-old-names --undo"; echo $?) "--root-rename --undo is refused while the retire step is in effect (rc $rc)" "$out"

AFTER=$(tree)
out=$(python3 install.py --retire-old-names 2>&1); nfua_check $? "second run exits 0" "$out"
[ "$(tree)" = "$AFTER" ] && echo "$out" | grep -q "nothing to change"; nfua_check $? "second run: no change" "$out"
echo "came back" > "$F$OLDSERVICE"
out=$(python3 install.py --retire-old-names 2>&1); nfua_check $? "an old file that came back: exits 0" "$out"
[ ! -e "$F$OLDSERVICE" ] && grep -q "^Name=$OLDNAME" "$F$BACKUP/files$OLDSERVICE"
nfua_check $? "... it goes again, the first backup is kept" "$(cat "$F$BACKUP/files$OLDSERVICE" 2>&1)"

# ---- undo: exactly the live state back
out=$(python3 install.py --retire-old-names --undo 2>&1); nfua_check $? "--undo exits 0" "$out"
diff <(echo "$LIVE") <(tree | grep -v "^[0-9a-f]*  \.$BACKUP/") >/dev/null
nfua_check $? "undo: every file byte for byte as before" "$(diff <(echo "$LIVE") <(tree | grep -v "^[0-9a-f]*  \.$BACKUP/"))"
[ "$(stat -c %a "$F$HELPER")" = 755 ] && [ "$(stat -c %a "$F$OLDSERVICE")" = 644 ]; nfua_check $? "undo: modes as before"
ls "$F$BACKUP"/manifest.undone-*.json >/dev/null 2>&1 && [ ! -e "$F$BACKUP/manifest.json" ]; nfua_check $? "undo keeps the manifest as manifest.undone-*"
out=$(python3 install.py --retire-old-names --undo 2>&1); nfua_check $? "second --undo exits 0" "$out"
echo "$out" | grep -q "nothing to undo"; nfua_check $? "... and has nothing to undo" "$out"

# ---- a machine with only the compat .service (this PC): retire, then undo
rm -f "$F$OLDCONF" "$F$OLDPOLICY"
cp service/devservice.py "$F$HELPER"; cp system/io.github.nfuaos.DevMgr1.conf "$F/etc/dbus-1/system.d/"
cp system/io.github.nfuaos.devmgr.policy "$F/usr/share/polkit-1/actions/"
PC=$(tree | grep -v "^[0-9a-f]*  \.$BACKUP/")
out=$(python3 install.py --retire-old-names 2>&1); nfua_check $? "this PC's state: exits 0" "$out"
[ ! -e "$F$OLDSERVICE" ] && echo "$out" | grep -q "remove $OLDSERVICE" && ! echo "$out" | grep -q "write $HELPER"
nfua_check $? "only the old .service goes; current files are not rewritten" "$out"
out=$(python3 install.py --retire-old-names --undo 2>&1); nfua_check $? "... undo exits 0" "$out"
diff <(echo "$PC") <(tree | grep -v "^[0-9a-f]*  \.$BACKUP/") >/dev/null; nfua_check $? "... and puts it back" "$(diff <(echo "$PC") <(tree | grep -v "^[0-9a-f]*  \.$BACKUP/"))"

[ ! -s "$W/sudo-calls" ]; nfua_check $? "the trap sudo was never called" "$(cat "$W/sudo-calls" 2>/dev/null)"
[ "$(real_state)" = "$REAL_BEFORE" ]; nfua_check $? "the real root files are exactly as before" "$(diff <(echo "$REAL_BEFORE") <(real_state))"
nfua_summary
