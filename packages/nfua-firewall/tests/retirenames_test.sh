#!/bin/bash
# install.py --retire-old-names [--undo] (audit H-02) on a FAKE root only: the state after the root
# rename planted (old bus name still activatable, bus policy and polkit file with the old names, an
# older service), the retire step, a second run, undo, the gates. Never real sudo / ufw: trap commands
# are first in PATH and the real root files are compared before and after.
set -u
cd "$(dirname "$(realpath "$0")")/.." || exit 2
. "${NFUA_COMMON:-$(getent passwd "$(id -u)" | cut -d: -f6)/Claude/nfua-common}/nfua_common/testing/hidden.sh"
case "$HOME" in "$REAL_HOME") echo "FAIL real HOME"; exit 1;; esac
F="$W/fake-root"; mkdir -p "$F"
export NFUA_FIREWALL_ROOT="$F"
TRAP="$W/trap"; mkdir -p "$TRAP"
for c in sudo pkexec ufw; do printf '#!/bin/sh\necho "$0 $*" >> %s/called\nexit 99\n' "$TRAP" > "$TRAP/$c"; chmod +x "$TRAP/$c"; done
export PATH="$TRAP:$PATH"
HOST_BEFORE=$(python3 tests/sandbox.py)

py() { python3 -c "import sys; sys.path.insert(0, '.'); import install; rr = install.rootrename_module(); rn = install.retirenames_module(); $1"; }
OLDBUS=$(py "print(' '.join(rn.old_bus_files()))")
OLDSERVICE=$(py "print(rr.OLD_BUS_SERVICE)"); OLDCONF=$(py "print(rr.OLD_CONF)"); OLDPOLICY=$(py "print(rr.OLD_POLICY)")
NEWFILES=$(py "print(' '.join(d for d, _s, _m in rr.new_files()))")
SVC=$(py "print(install.SERVICE)"); OLDSVC=$(py "print(install.OLD_SERVICE)")
NEWBUS=/usr/share/dbus-1/system-services/io.github.nfuaos.Firewall1.service
NEWCONF=/etc/dbus-1/system.d/io.github.nfuaos.Firewall1.conf; NEWPOL=/usr/share/polkit-1/actions/io.github.nfuaos.firewall.policy
OLDNAME=org.win10shell.Firewall1
BACKUP=$(py "print(rn.BACKUP)"); RRBACKUP=$(py "print(rr.BACKUP)")
[ -n "$OLDBUS" ] && [ -n "$NEWFILES" ] && [ -n "$BACKUP" ]; nfua_check $? "names from the code" "$OLDBUS | $NEWFILES | $BACKUP"
REAL_LIST="$(dirname "$SVC") $(dirname "$OLDSVC") $OLDBUS $NEWFILES $BACKUP $RRBACKUP"
real_state() { for p in $REAL_LIST; do ls -ld --time-style=full-iso "$p" 2>&1; [ -d "$p" ] && ls -l --time-style=full-iso "$p" 2>&1; done
               for p in $OLDBUS $NEWFILES; do [ -f "$p" ] && sha256sum "$p"; done; }
REAL_BEFORE=$(real_state)
tree() { (cd "$F" && find . \( -type f -o -type l \) -not -name '*-commands.log' -print0 | sort -z | xargs -0 sha256sum); }
nobk() { grep -v "^[0-9a-f]*  \.$BACKUP/"; }

# ---- the gates
out=$(env -u NFUA_FIREWALL_ROOT python3 install.py --retire-old-names 2>&1); rc=$?
nfua_check $([ $rc = 2 ] && echo "$out" | grep -q "run it as root"; echo $?) "no fake root and not root: refused (rc $rc)" "$out"
out=$(env -u NFUA_FIREWALL_ROOT python3 install.py --retire-old-names --undo 2>&1); rc=$?
nfua_check $([ $rc = 2 ]; echo $?) "... and its --undo too (rc $rc)" "$out"
out=$(NFUA_FIREWALL_ROOT=/ python3 install.py --retire-old-names 2>&1); rc=$?
nfua_check $([ $rc = 2 ]; echo $?) "a fake root of / is refused (rc $rc)" "$out"
out=$(python3 install.py --retire-old-names --bogus 2>&1); nfua_check $([ $? = 2 ]; echo $?) "an unknown switch: usage" "$out"
out=$(HOME="$REAL_HOME" CLAUDE_TEST_SESSION=1 python3 install.py --retire-old-names 2>&1); rc=$?
nfua_check $([ $rc = 3 ] && echo "$out" | grep -q "automation session"; echo $?) "an automation session (own environment, real HOME): refused, exit 3 (rc $rc)" "$out"
out=$(HOME="$REAL_HOME" CLAUDE_TEST_SESSION=1 python3 install.py --retire-old-names --undo 2>&1); rc=$?
nfua_check $([ $rc = 3 ]; echo $?) "... and its --undo too (rc $rc)" "$out"
[ -z "$(ls -A "$F")" ]; nfua_check $? "the refusals wrote nothing" "$(ls -A "$F")"
P="$W/proc"; mkdir -p "$P/10" "$P/20" "$P/30"
printf 'HOME=/root\0PATH=/bin\0' > "$P/30/environ"; echo "30 (python3) S 20 1 1" > "$P/30/stat"
printf 'SUDO_USER=x\0' > "$P/20/environ"; echo "20 (sudo) S 10 1 1" > "$P/20/stat"
printf 'CLAUDECODE=1\0HOME=/home/x\0' > "$P/10/environ"; echo "10 (bash (Claude)) S 1 1 1" > "$P/10/stat"
r=$(py "print(rn.gated_parent(30, proc='$P'))"); [ "$r" = 10 ]; nfua_check $? "a Claude session above sudo is found (sudo clears the environment)" "$r"
printf 'HOME=/home/x\0' > "$P/10/environ"
r=$(py "print(rn.gated_parent(30, proc='$P'))"); [ "$r" = None ]; nfua_check $? "a plain terminal above sudo passes" "$r"
printf 'NFUA_HARNESS=1\0' > "$P/20/environ"
r=$(py "print(rn.gated_parent(30, proc='$P'))"); [ "$r" = 20 ]; nfua_check $? "a test harness in the tree is found" "$r"
rm -f "$P/20/environ"
r=$(py "print(rn.gated_parent(30, proc='$P'))"); [ "$r" = 20 ]; nfua_check $? "an unreadable parent fails closed" "$r"
mkdir -p "$P/40" "$P/41" "$P/42"
printf 'PATH=/bin\0' > "$P/40/environ"; echo "40 (sh) S 41 1 1" > "$P/40/stat"
printf 'PATH=/bin\0' > "$P/41/environ"; echo "41 (sh) S 40 1 1" > "$P/41/stat"
printf 'PATH=/bin\0' > "$P/42/environ"; echo "42 (sh) S 0 1 1" > "$P/42/stat"
r=$(py "print(rn.gated_parent(0, proc='$P'), rn.gated_parent(-5, proc='$P'), rn.gated_parent(40, proc='$P'), rn.gated_parent(42, proc='$P'))")
[ "$r" = "-1 -1 40 -1" ]; nfua_check $? "gated_parent fails closed on pid<=0, cycle, ppid<=0" "$r"

mkdir -p "$F/etc/ufw/applications.d"; printf 'ENABLED=no\n' > "$F/etc/ufw/ufw.conf"
out=$(python3 install.py --retire-old-names 2>&1); rc=$?
nfua_check $([ $rc = 1 ] && echo "$out" | grep -q "not installed"; echo $?) "no service installed: refused (rc $rc)" "$out"
mkdir -p "$F$(dirname "$OLDSVC")" "$F$(dirname "$SVC")"; echo "old service" > "$F$OLDSVC"; echo "new service" > "$F$SVC"
out=$(python3 install.py --retire-old-names 2>&1); rc=$?
nfua_check $([ $rc = 1 ] && echo "$out" | grep -q -- "--root-rename"; echo $?) "the service still under its old names: refused, run --root-rename first (rc $rc)" "$out"
rm -f "$F$OLDSVC" "$F$SVC"; rmdir "$F$(dirname "$OLDSVC")"

# ---- the live state after the root rename (2026-11-25): the old .service starts the new service, the
# ---- bus policy and polkit file carry the old names, and (another machine) an old .conf / .policy left over
plant() {
    for f in $NEWFILES $OLDBUS; do mkdir -p "$F$(dirname "$f")"; done
    echo "service from the root rename (owns both names)" > "$F$SVC"; chmod 755 "$F$SVC"
    cp system/io.github.nfuaos.Firewall1.service "$F$NEWBUS"
    printf '<busconfig><policy user="root"><allow own="%s"/></policy></busconfig>\n' "$OLDNAME" > "$F$NEWCONF"
    printf '<policyconfig><action id="org.win10shell.firewall.change"/></policyconfig>\n' > "$F$NEWPOL"
    printf '[D-BUS Service]\nName=%s\nExec=/usr/bin/python3 -I %s\nUser=root\n' "$OLDNAME" "$SVC" > "$F$OLDSERVICE"
    echo "old bus policy" > "$F$OLDCONF"; echo "old polkit actions" > "$F$OLDPOLICY"
    chmod 644 "$F$NEWBUS" "$F$NEWCONF" "$F$NEWPOL" "$F$OLDSERVICE" "$F$OLDCONF" "$F$OLDPOLICY"
    cp profiles/nfua-fw-sharing "$F/etc/ufw/applications.d/"
    mkdir -p "$F/var/lib/nfua-firewall"; echo '{"version": 1, "networks": {}, "rules": {}, "order": []}' > "$F/var/lib/nfua-firewall/state.json"
    mkdir -p "$F$RRBACKUP"; echo '{"time": "2026-11-25 20:38:00", "backups": {}, "created": {}, "compat": {}, "profiles": {}}' > "$F$RRBACKUP/manifest.json"
}
plant
LIVE=$(tree)
out=$(python3 install.py --retire-old-names --dry-run 2>&1); nfua_check $? "--dry-run exits 0" "$out"
[ "$(tree)" = "$LIVE" ] && echo "$out" | grep -q "would remove $OLDSERVICE" && echo "$out" | grep -q "would write $SVC"
nfua_check $? "--dry-run changes nothing and lists the steps" "$out"
out=$(env -u NFUA_FIREWALL_ROOT python3 install.py --retire-old-names --dry-run 2>&1); rc=$?
{ [ $rc = 0 ] || [ $rc = 1 ]; } && ! echo "$out" | grep -q Traceback; nfua_check $? "--dry-run needs no root (reads the real root only) (rc $rc)" "$out"

out=$(python3 install.py --retire-old-names 2>&1); nfua_check $? "--retire-old-names exits 0" "$out"
for f in $OLDBUS; do [ ! -e "$F$f" ]; nfua_check $? "old file gone: $f"; done
cmp -s "$F$SVC" service/fwservice.py && [ "$(stat -c %a "$F$SVC")" = 755 ]; nfua_check $? "the service is this folder's copy, 755"
cmp -s "$F$NEWBUS" system/io.github.nfuaos.Firewall1.service && cmp -s "$F$NEWCONF" system/io.github.nfuaos.Firewall1.conf && \
    cmp -s "$F$NEWPOL" system/io.github.nfuaos.firewall.policy
nfua_check $? "the activation, bus policy and polkit files are this folder's copies"
! grep -rq "org.win10shell" "$F/usr/share/dbus-1" "$F/etc/dbus-1" "$F/usr/share/polkit-1" 2>/dev/null
nfua_check $? "no bus or polkit file names the old bus name or the old ids" "$(grep -rl "org.win10shell" "$F/usr/share/dbus-1" "$F/etc/dbus-1" "$F/usr/share/polkit-1" 2>&1)"
python3 -I - "$F$SVC" <<'PY'
import ast, sys
src = open(sys.argv[1]).read()
t = ast.parse(src)
names = {n.targets[0].id: n.value for n in ast.walk(t) if isinstance(n, ast.Assign) and isinstance(n.targets[0], ast.Name)}
assert ast.unparse(names["NAMES"]) == "((BUS_NAME, OBJ, IFACE, ERR),)", ast.unparse(names["NAMES"])
own = src[src.index("def own_names"):src.index("def main")]
assert "bus_own_name_on_connection(conn, BUS_NAME," in own and "OLD" not in own, own
assert "OLD_ACTIONS" not in src and "OLD_BUS_NAME" not in src
PY
nfua_check $? "the installed service requests only the new bus name and asks polkit only for the new ids"
cmp -s "$F/etc/ufw/applications.d/nfua-fw-sharing" profiles/nfua-fw-sharing && cmp -s "$F/etc/ufw/ufw.conf" <(printf 'ENABLED=no\n')
nfua_check $? "ufw profiles and ufw.conf untouched"
n=$(ls "$F$BACKUP/files$OLDSERVICE" "$F$BACKUP/files$OLDCONF" "$F$BACKUP/files$OLDPOLICY" "$F$BACKUP/files$SVC" \
       "$F$BACKUP/files$NEWCONF" "$F$BACKUP/files$NEWPOL" 2>/dev/null | wc -l)
nfua_check $([ "$n" = 6 ] && [ ! -e "$F$BACKUP/files$NEWBUS" ]; echo $?) "the 3 old files and the 3 replaced new files are backed up, the unchanged one is not ($n)"
grep -q "ReloadConfig" "$F/retire-old-names-commands.log"; nfua_check $? "the system bus reloads its configuration (stand-in)" "$(cat "$F/retire-old-names-commands.log" 2>&1)"
! grep -qiE "restart|systemctl|kill|ufw" "$F/retire-old-names-commands.log"; nfua_check $? "nothing restarted, ufw never run"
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
diff <(echo "$LIVE") <(tree | nobk) >/dev/null; nfua_check $? "undo: every file byte for byte as before" "$(diff <(echo "$LIVE") <(tree | nobk))"
[ "$(stat -c %a "$F$SVC")" = 755 ] && [ "$(stat -c %a "$F$OLDSERVICE")" = 644 ]; nfua_check $? "undo: modes as before"
ls "$F$BACKUP"/manifest.undone-*.json >/dev/null 2>&1 && [ ! -e "$F$BACKUP/manifest.json" ]; nfua_check $? "undo keeps the manifest as manifest.undone-*"
out=$(python3 install.py --retire-old-names --undo 2>&1); nfua_check $? "second --undo exits 0" "$out"
echo "$out" | grep -q "nothing to undo"; nfua_check $? "... and has nothing to undo" "$out"

# ---- this PC: only the compat .service left; the other files current
rm -f "$F$OLDCONF" "$F$OLDPOLICY"
cp service/fwservice.py "$F$SVC"; cp system/io.github.nfuaos.Firewall1.conf "$F$NEWCONF"; cp system/io.github.nfuaos.firewall.policy "$F$NEWPOL"
PC=$(tree | nobk)
out=$(python3 install.py --retire-old-names 2>&1); nfua_check $? "this PC's state: exits 0" "$out"
[ ! -e "$F$OLDSERVICE" ] && echo "$out" | grep -q "remove $OLDSERVICE" && ! echo "$out" | grep -q "write $SVC"
nfua_check $? "only the old .service goes; current files are not rewritten" "$out"
out=$(python3 install.py --retire-old-names --undo 2>&1); nfua_check $? "... undo exits 0" "$out"
diff <(echo "$PC") <(tree | nobk) >/dev/null; nfua_check $? "... and puts it back" "$(diff <(echo "$PC") <(tree | nobk))"

[ ! -e "$TRAP/called" ]; nfua_check $? "sudo / pkexec / ufw never called" "$(cat "$TRAP/called" 2>/dev/null)"
[ "$(real_state)" = "$REAL_BEFORE" ]; nfua_check $? "the real root files are exactly as before" "$(diff <(echo "$REAL_BEFORE") <(real_state))"
[ "$(python3 tests/sandbox.py)" = "$HOST_BEFORE" ]; nfua_check $? "the host's ufw config, sysctls and netns unchanged"
nfua_summary
