#!/bin/bash
# install.py --root-rename [--undo] (rebrand phase 4 wave 3) on FAKE roots only: the live old-name
# install of this PC copied in (read-only), the rename, a second run, undo (with and without changes
# in between, and with a /var/lib/nfua-sysprop already there), the gates. Never real sudo: a trap sudo
# is first in PATH, and the real root files are fingerprinted before and after.
cd "$(dirname "$(realpath "$0")")/.." || exit 2
. "$NFUA_COMMON/nfua_common/testing/hidden.sh"
case "$HOME" in "$REAL_HOME") echo "FAIL real HOME"; exit 1;; esac
mkdir -p "$W/trap"
printf '#!/bin/sh\necho "sudo $*" >> "%s/trap/sudo-calls"\nexit 99\n' "$W" > "$W/trap/sudo"; chmod +x "$W/trap/sudo"
export PATH="$W/trap:$PATH"
python3 tests/fixture.py --host-checks > "$W/host-before.json"
j() { python3 -c "import json,sys; d=json.load(sys.stdin); sys.exit(0 if ($1) else 1)"; }
OLDHELPER=/usr/local/libexec/win10sysprop/win10sysprop-service
OLDACT=/usr/share/dbus-1/system-services/org.win10shell.SysProp1.service
OLDCONF=/etc/dbus-1/system.d/org.win10shell.SysProp1.conf
OLDPOL=/usr/share/polkit-1/actions/org.win10shell.sysprop.policy
HELPER=/usr/local/libexec/nfua-sysprop/nfua-sysprop-service
NEWACT=/usr/share/dbus-1/system-services/io.github.nfuaos.SysProp1.service
NEWCONF=/etc/dbus-1/system.d/io.github.nfuaos.SysProp1.conf
NEWPOL=/usr/share/polkit-1/actions/io.github.nfuaos.sysprop.policy
MAN="$HOME/.local/share/nfua/sysprop/install-root.json"
rr() { NFUA_SYSPROP_INSTALL_ROOT="$1" python3 install.py --root-rename "${@:2}" 2>&1; }

# plant <root>: this PC's install under the old names (tests/live-old: the live files, copied read-only), the live /var/lib/win10sysprop names, a little state, GRUB + environment
plant() {
    local F=$1 p
    for p in "$OLDHELPER" "$OLDACT" "$OLDCONF" "$OLDPOL"; do
        mkdir -p "$F$(dirname "$p")"; cp "tests/live-old/$(echo "${p#/}" | tr / %)" "$F$p"; chmod 644 "$F$p"
    done
    chmod 755 "$F$OLDHELPER" "$F$(dirname "$OLDHELPER")"
    mkdir -p "$F/var/lib/win10sysprop"; chmod 755 "$F/var/lib/win10sysprop"
    for p in $(ls -A /var/lib/win10sysprop 2>/dev/null); do        # names only (a user may list it)
        [ -d "/var/lib/win10sysprop/$p" ] && mkdir -p "$F/var/lib/win10sysprop/$p" || echo "stand-in for $p" > "$F/var/lib/win10sysprop/$p"
    done
    mkdir -p "$F/var/lib/win10sysprop/backups/boot/2026-11-17T10-00-00" "$F/etc/default" "$F/boot/grub"
    echo '2026-11-17T10:00:00 uid=1000 pid=1 SetBootSettings {} -> done' > "$F/var/lib/win10sysprop/changes.log"
    echo 'GRUB_TIMEOUT=2' > "$F/var/lib/win10sysprop/backups/boot/2026-11-17T10-00-00/grub"
    echo '{"old": "a", "new": "b", "boot_id": "x"}' > "$F/var/lib/win10sysprop/hostname.json"
    printf 'GRUB_DEFAULT=0\nGRUB_TIMEOUT=2\n' > "$F/etc/default/grub"
    printf 'PATH="/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"\n' > "$F/etc/environment"
    echo "menuentry 'Ubuntu' {}" > "$F/boot/grub/grub.cfg"
}
user_manifest() {          # the user's install record as the live one is (the old four files)
    mkdir -p "$(dirname "$MAN")"
    python3 - "$1" > "$MAN" <<'PY'
import hashlib, json, sys
fr = sys.argv[1]
files = {p: hashlib.sha256(open(fr + p, "rb").read()).hexdigest() for p in (
    "/usr/local/libexec/win10sysprop/win10sysprop-service", "/usr/share/dbus-1/system-services/org.win10shell.SysProp1.service",
    "/etc/dbus-1/system.d/org.win10shell.SysProp1.conf", "/usr/share/polkit-1/actions/org.win10shell.sysprop.policy")}
print(json.dumps({"files": files, "state_created": True}, indent=1))
PY
}
# every path with mode and type, every file's sha256 (the stand-in command log and kept leftovers aside)
tree() { (cd "$1" && find . \( -name root-rename-commands.log -o -path './var/lib/nfua-sysprop.undone-*' \) -prune -o -print0 | sort -z | xargs -0 stat -c '%n %a %F' \
          && find . \( -name root-rename-commands.log -o -path './var/lib/nfua-sysprop.undone-*' \) -prune -o -type f -print0 | sort -z | xargs -0 sha256sum); }

# ---- the gates (real subprocesses, no fake root)
out=$(env CLAUDE_TEST=1 python3 install.py --root-rename 2>&1); rc=$?
[ $rc = 1 ] && echo "$out" | grep -q "automation session"; nfua_check $? "no fake root, CLAUDE* in its own environment: refused (rc $rc)" "$out"
out=$(env ANTIGRAVITY_AGENT=1 python3 install.py --root-rename 2>&1); rc=$?
[ $rc = 1 ] && echo "$out" | grep -q "automation session"; nfua_check $? "no fake root, ANTIGRAVITY_AGENT: refused (rc $rc)" "$out"
out=$(env AGY_ACCOUNT=x python3 install.py --root-rename 2>&1); rc=$?
[ $rc = 1 ] && echo "$out" | grep -q "automation session"; nfua_check $? "no fake root, AGY_ACCOUNT: refused (rc $rc)" "$out"
out=$(env CLAUDE_TEST=1 python3 install.py --root-rename --undo 2>&1); rc=$?
[ $rc = 1 ] && echo "$out" | grep -q "automation session"; nfua_check $? "... and its --undo too (rc $rc)" "$out"
out=$(env -u NFUA_SYSPROP_INSTALL_ROOT python3 install.py --root-rename 2>&1); rc=$?
[ $rc = 1 ] && echo "$out" | grep -q "test harness"; nfua_check $? "inside the test harness: refused (rc $rc)" "$out"
out=$(env -u NFUA_HARNESS -u NFUA_COMMON_HIDDEN -u NFUA_HIDDEN_DISPLAY -u NFUA_NO_BUS -u NFUA_COMMON_RESTART_TEST \
      DBUS_SESSION_BUS_ADDRESS=unix:path=/tmp/nfua-sp-none python3 install.py --root-rename 2>&1); rc=$?
[ $rc = 1 ] && echo "$out" | grep -q "is an automation session or a test harness"; nfua_check $? "marks gone from its own environment: the parent walk still refuses (audit H2, before the root check) (rc $rc)" "$out"
out=$(env -u NFUA_SYSPROP_INSTALL_ROOT -u NFUA_HARNESS -u NFUA_COMMON_HIDDEN -u NFUA_HIDDEN_DISPLAY -u NFUA_NO_BUS -u NFUA_COMMON_RESTART_TEST \
      DBUS_SESSION_BUS_ADDRESS=unix:path=/tmp/nfua-sp-none python3 -c 'import sys; sys.path.insert(0, "."); import install
install.gated_parent = lambda pid=None, proc="/proc": None
print(install.root_rename_refusal(False))' 2>&1)
echo "$out" | grep -q "run it as root: sudo -n python3"; nfua_check $? "not root (with a clean parent chain): refused with the command to run" "$out"
out=$(rr / ); rc=$?; [ $rc = 1 ] && echo "$out" | grep -q "real root"; nfua_check $? "a fake root of / is refused (rc $rc)" "$out"
out=$(python3 install.py --root-rename --bogus 2>&1); [ $? = 2 ] && echo "$out" | grep -q usage; nfua_check $? "an unknown switch: usage" "$out"
python3 -c '
import os, sys
sys.path.insert(0, ".")
import install
install.os.geteuid = lambda: 0
os.environ["CLAUDE_TEST"] = "1"
r = install.rename_refusal()
sys.exit(0 if r and "automation" in r else 1)'; nfua_check $? "as root with CLAUDE* in its environment: refused"
python3 -c '
import os, sys
sys.path.insert(0, ".")
import install
install.os.geteuid = lambda: 0
for k in list(os.environ):
    if k.startswith(("CLAUDE", "ANTIGRAVITY_", "AGY_")) or k in install.HARNESS_MARKS or k == "DBUS_SESSION_BUS_ADDRESS":
        del os.environ[k]
sys.exit(0 if install.rename_refusal() is None else 1)'; nfua_check $? "as root with a plain environment: allowed (parents are not read)"
out=$(env CLAUDE_TEST=1 python3 install.py --root-rename --dry-run 2>&1); rc=$?
[ $rc = 0 ] && echo "$out" | grep -q "Root rename"; nfua_check $? "--dry-run on the real root as a real subprocess runs (reads only; rc $rc)" "$out"
[ ! -e "$MAN" ]; nfua_check $? "... and writes nothing"

# ---- nothing under the old names: nothing to do
E="$W/empty-root"; mkdir -p "$E/etc"; echo x > "$E/etc/environment"; before=$(tree "$E")
out=$(rr "$E"); nfua_check $? "no old install: exits 0" "$out"
echo "$out" | grep -q "nothing to rename" && [ "$(tree "$E")" = "$before" ]; nfua_check $? "... and changes nothing" "$out"

# ---- this PC's live old-name install
F="$W/fr-live"; plant "$F"; user_manifest "$F"; cp "$MAN" "$W/man-old.json"
grep -q "^Name=org.win10shell.SysProp1$" "$F$OLDACT" && [ -s "$F$OLDHELPER" ] && [ -s "$F$OLDCONF" ] && [ -s "$F$OLDPOL" ]
nfua_check $? "the live old-name install planted (tests/live-old)"
if [ -r "$OLDHELPER" ] && [ -e "$OLDCONF" ]; then                # the live install still has its old names
    ok=0; for p in "$OLDHELPER" "$OLDACT" "$OLDCONF" "$OLDPOL"; do cmp -s "$p" "$F$p" || ok=1; done
    nfua_check $ok "tests/live-old equals this PC's live old-name files"
fi
tree "$F" > "$W/live.txt"
out=$(rr "$F" --dry-run); nfua_check $? "--dry-run exits 0 (real subprocess)" "$out"
tree "$F" | cmp -s - "$W/live.txt" && echo "$out" | grep -q "would copy /var/lib/win10sysprop to /var/lib/nfua-sysprop" \
  && echo "$out" | grep -q "would write $HELPER" && echo "$out" | grep -q "would move $OLDHELPER"
nfua_check $? "--dry-run lists the steps and changes nothing" "$out"
out=$(NFUA_SYSPROP_INSTALL_ROOT="$F" python3 install.py 2>&1)
echo "$out" | grep -q -- "--root-rename" && [ ! -e "$F$HELPER" ]; nfua_check $? "a plain install over the old names asks for --root-rename first and writes no root file" "$out"
tree "$F" | cmp -s - "$W/live.txt"; nfua_check $? "... the root tree unchanged"
cp "$W/man-old.json" "$MAN"

out=$(rr "$F"); nfua_check $? "--root-rename over the live state" "$out"
cmp -s service/spservice.py "$F$HELPER" && [ "$(stat -c %a "$F$HELPER")" = 755 ]; nfua_check $? "the helper under its new name, this folder's copy, 755"
for p in "$NEWACT" "$NEWCONF" "$NEWPOL"; do
    [ -f "$F$p" ] && [ "$(stat -c %a "$F$p")" = 644 ]; nfua_check $? "written: $p (644)"
done
grep -q "^Name=io.github.nfuaos.SysProp1$" "$F$NEWACT" && grep -q "^Exec=/usr/bin/python3 -I -B $HELPER$" "$F$NEWACT"; nfua_check $? "the new bus name starts the new helper"
[ ! -e "$F$(dirname "$OLDHELPER")" ] && [ ! -e "$F$OLDCONF" ] && [ ! -e "$F$OLDPOL" ] && [ ! -e "$F$OLDACT" ]; nfua_check $? "the old helper (and its folder), activation file, bus policy and polkit file moved away (old names retired, H-02)"
n=$(ls "$F/var/lib/nfua-sysprop/.root-rename/old-files" | wc -l); [ "$n" = 4 ]; nfua_check $? "the 4 old files kept for --undo ($n)"
[ "$(stat -c %a "$F/var/lib/nfua-sysprop/.root-rename/old-files")" = 700 ] && [ "$(stat -c %a "$F/var/lib/nfua-sysprop/.root-rename/record.json")" = 600 ]; nfua_check $? "the record and the kept files are root-only"
python3 - "$F$NEWPOL" <<'PY'
import re, sys
sys.path.insert(0, "service")
import spservice as sp
pol = open(sys.argv[1]).read()
ids = set(re.findall(r'<action id="([^"]+)"', pol))
new = {v for k, v in vars(sp).items() if k.startswith("ACTION_")}
sys.exit(0 if new == ids else 1)
PY
nfua_check $? "the polkit file has exactly the new action ids (no old ones)"
! grep -q 'org.win10shell' "$F$NEWCONF" && grep -q 'own="io.github.nfuaos.SysProp1"' "$F$NEWCONF"
nfua_check $? "the bus policy: the helper owns only the new name"
grep -q SetBootSettings "$F/var/lib/nfua-sysprop/changes.log" && [ -f "$F/var/lib/nfua-sysprop/backups/boot/2026-11-17T10-00-00/grub" ] \
  && [ -f "$F/var/lib/nfua-sysprop/hostname.json" ]; nfua_check $? "the state copied to /var/lib/nfua-sysprop"
[ ! -e "$F/var/lib/win10sysprop" ] && ls -d "$F"/var/lib/win10sysprop.migrated-$(date +%Y%m%d) >/dev/null 2>&1 \
  && [ -f "$F/var/lib/win10sysprop.migrated-$(date +%Y%m%d)/changes.log" ]; nfua_check $? "the old state folder renamed <old>.migrated-<YYYYMMDD>, contents kept"
for p in /etc/default/grub /etc/environment /boot/grub/grub.cfg; do
    grep -q " ./${p#/}$" "$W/live.txt" && [ "$(cd "$F" && sha256sum ".$p")" = "$(grep " ./${p#/}$" "$W/live.txt" | tail -1)" ]
    nfua_check $? "untouched by the rename: $p"
done
grep -q "org.freedesktop.DBus.ReloadConfig" "$F/root-rename-commands.log"; nfua_check $? "the system bus reloads its configuration (stand-in)" "$(cat "$F/root-rename-commands.log")"
! grep -qiE "restart|stop|systemctl|lightdm|update-grub|grub-mkconfig" "$F/root-rename-commands.log"; nfua_check $? "nothing restarted, no update-grub"
python3 -c "import json,sys; m=json.load(open(sys.argv[1])); f=m['files']; sys.exit(0 if '$HELPER' in f and '$OLDACT' not in f and '$OLDHELPER' not in f and '$OLDCONF' not in f and m['state_created'] else 1)" "$MAN"
nfua_check $? "your install record names the new files (install.py --undo removes them)" "$(cat "$MAN")"
NFUA_SYSPROP_INSTALL_ROOT="$F" python3 install.py --status | j 'd["service_current"] is True and not d["old_root_names"] and d["root_rename_done"] and all(f["ours"] and f["current"] for f in d["system"].values())'
nfua_check $? "--status after the rename: current, ours, no old root names"
NFUA_SYSPROP_BUS_ADDRESS=unix:path=/nonexistent-sp NFUA_SYSPROP_ROOT="$F" python3 -c "
import sys; sys.path.insert(0, '.')
import sysbus, spservice as sp
p = sysbus.state_file('hostname.json')
sys.exit(0 if p == '$F/var/lib/nfua-sysprop/hostname.json' and sp.Paths().state_dir == '/var/lib/nfua-sysprop' else 1)"
nfua_check $? "the window and the helper read the moved state"

tree "$F" > "$W/renamed.txt"; man_after=$(cat "$MAN")
out=$(rr "$F"); nfua_check $? "a second --root-rename exits 0" "$out"
tree "$F" | cmp -s - "$W/renamed.txt" && echo "$out" | grep -q "done already" && [ "$(cat "$MAN")" = "$man_after" ]; nfua_check $? "... and changes nothing" "$out"

# ---- undo with nothing changed in between: exactly the live state
out=$(rr "$F" --undo --dry-run); nfua_check $? "--undo --dry-run" "$out"
tree "$F" | cmp -s - "$W/renamed.txt"; nfua_check $? "... changes nothing"
out=$(rr "$F" --undo); nfua_check $? "--root-rename --undo" "$out"
tree "$F" | cmp -s - "$W/live.txt"; nfua_check $? "undo: exactly the live root state again (paths, modes, contents)" "$(tree "$F" | diff - "$W/live.txt" | head -12 | tr '\n' '|')"
ls -d "$F"/var/lib/nfua-sysprop.undone-* >/dev/null 2>&1; nfua_check $? "undo keeps the renamed state as /var/lib/nfua-sysprop.undone-<time>"
python3 -c "import json,sys; sys.exit(0 if json.load(open(sys.argv[1])) == json.load(open(sys.argv[2])) else 1)" "$W/man-old.json" "$MAN"
nfua_check $? "undo: your install record is the old one again"
grep -c ReloadConfig "$F/root-rename-commands.log" | grep -q '^2$'; nfua_check $? "undo reloads the bus again"
out=$(rr "$F" --undo); nfua_check $? "a second undo exits 0" "$out"
echo "$out" | grep -q "nothing to undo" && tree "$F" | cmp -s - "$W/live.txt"; nfua_check $? "... and has nothing to undo" "$out"

# ---- rename, the helper writes (a backup, the log, a new rename journal), then undo: kept in the old folder
out=$(rr "$F"); nfua_check $? "rename again after the undo" "$out"
S="$F/var/lib/nfua-sysprop"
mkdir -p "$S/backups/environment/2026-11-25T10-00-00"; echo 'PATH="/usr/bin"' > "$S/backups/environment/2026-11-25T10-00-00/environment"
echo '2026-11-25T10:00:00 uid=1000 pid=2 SetSystemEnvironment [EDITOR] -> done' >> "$S/changes.log"
echo '{"old": "b", "new": "c", "boot_id": "y"}' > "$S/hostname.json"
out=$(rr "$F" --undo); nfua_check $? "--undo after the helper wrote" "$out"
O="$F/var/lib/win10sysprop"
[ -f "$O/backups/environment/2026-11-25T10-00-00/environment" ] && grep -q SetSystemEnvironment "$O/changes.log" && grep -q '"c"' "$O/hostname.json" \
  && [ -f "$O/backups/boot/2026-11-17T10-00-00/grub" ]; nfua_check $? "undo: the newer backup, log and rename journal are in the old folder" "$out"
diff <(grep -v "/var/lib/win10sysprop" "$W/live.txt" | grep -v "^[0-9a-f]\{64\}  ./var/lib/win10sysprop") \
     <(tree "$F" | grep -v "/var/lib/win10sysprop" | grep -v "^[0-9a-f]\{64\}  ./var/lib/win10sysprop") >/dev/null
nfua_check $? "undo: every other root file exactly as before"

# ---- /var/lib/nfua-sysprop already there (a fresh install's folder): merged, undo takes out only what it added
G="$W/fr-both"; plant "$G"; user_manifest "$G"; cp "$MAN" "$W/man-old2.json"
mkdir -p "$G/var/lib/nfua-sysprop"; echo "fresh" > "$G/var/lib/nfua-sysprop/changes.log"
tree "$G" > "$W/both.txt"
out=$(rr "$G"); nfua_check $? "--root-rename with both state folders" "$out"
grep -q fresh "$G/var/lib/nfua-sysprop/changes.log" && [ -f "$G/var/lib/nfua-sysprop/hostname.json" ] && ls -d "$G"/var/lib/win10sysprop.migrated-* >/dev/null 2>&1
nfua_check $? "the new folder keeps its files, gets the old ones it lacked; the old one renamed"
out=$(rr "$G" --undo); nfua_check $? "... --undo" "$out"
diff <(grep -v "nfua-sysprop/.root-rename" "$W/both.txt") <(tree "$G" | grep -v "nfua-sysprop/.root-rename") >/dev/null
nfua_check $? "undo: exactly the state before (the kept record aside)" "$(diff <(grep -v "nfua-sysprop/.root-rename" "$W/both.txt") <(tree "$G" | grep -v "nfua-sysprop/.root-rename") | head -8 | tr '\n' '|')"
out=$(rr "$G" --undo); echo "$out" | grep -q "nothing to undo"; nfua_check $? "... a second undo has nothing to undo" "$out"

# ---- the old names retired (H-02): --retire-old-names [--undo] over the one-release state of this PC
ONE="$HELPER $NEWACT $NEWCONF $NEWPOL $OLDACT"
TD=/var/backups/nfua-sysprop-retire-old-names
rt() { NFUA_SYSPROP_INSTALL_ROOT="$1" python3 install.py --retire-old-names "${@:2}" 2>&1; }
one_release() {      # the files the rename of 2026-11-25 left: from this PC while it is in that state, else tests/live-renamed
    local F=$1 p live=1
    grep -qs "nfua-sysprop" "$OLDACT" || live=0
    for p in $ONE; do [ -r "$p" ] || live=0; done
    for p in $ONE; do
        mkdir -p "$F$(dirname "$p")"
        if [ $live = 1 ]; then cp "$p" "$F$p"; else cp "tests/live-renamed/$(echo "${p#/}" | tr / %)" "$F$p"; fi
        chmod 644 "$F$p"
    done
    chmod 755 "$F$HELPER"
    echo $live
}
T="$W/fr-retire"; mkdir -p "$T/var/lib/nfua-sysprop"
live=$(one_release "$T")
if [ "$live" = 1 ]; then
    for p in $ONE; do cmp -s "$p" "tests/live-renamed/$(echo "${p#/}" | tr / %)"; nfua_check $? "tests/live-renamed holds the live $p"; done
fi
grep -q 'own="org.win10shell.SysProp1"' "$T$NEWCONF" && grep -q "^Name=org.win10shell.SysProp1$" "$T$OLDACT" && grep -q 'action id="org.win10shell.sysprop.read"' "$T$NEWPOL"
nfua_check $? "the one-release state planted (live: $live): old name allowed, its activation file there, old action ids defined"
tree "$T" > "$W/one.txt"
NFUA_SYSPROP_INSTALL_ROOT="$T" python3 install.py --status | j 'len(d["old_root_names_left"]) == 3 and "retire-old-names" in d["note"] and not d["old_names_retired"]'
nfua_check $? "--status lists the old names left (activation file, bus policy, polkit file) and points to --retire-old-names"
out=$(NFUA_SYSPROP_INSTALL_ROOT="$T" python3 install.py 2>&1); echo "$out" | grep -q -- "--retire-old-names"
tree "$T" | cmp -s - "$W/one.txt"; nfua_check $? "a plain install over the one-release state: points to --retire-old-names, the root tree unchanged" "$out"
out=$(rt "$T" --dry-run); rc=$?
[ $rc = 0 ] && echo "$out" | grep -q "would remove $OLDACT" && echo "$out" | grep -q "would write $HELPER" && tree "$T" | cmp -s - "$W/one.txt"
nfua_check $? "--retire-old-names --dry-run lists the steps and changes nothing (rc $rc)" "$out"
out=$(rt "$T"); nfua_check $? "--retire-old-names" "$out"
[ ! -e "$T$OLDACT" ] && [ ! -e "$T$OLDCONF" ] && [ ! -e "$T$OLDPOL" ]; nfua_check $? "the old activation file is gone (no old system.d / polkit file either)"
for pair in "service/spservice.py $HELPER 755" "system/io.github.nfuaos.SysProp1.service $NEWACT 644" \
            "system/io.github.nfuaos.SysProp1.conf $NEWCONF 644" "system/io.github.nfuaos.sysprop.policy $NEWPOL 644"; do
    set -- $pair; cmp -s "$1" "$T$2" && [ "$(stat -c %a "$T$2")" = "$3" ]; nfua_check $? "retire: $2 = $1 ($3)"
done
! grep -rq "org.win10shell" "$T/etc" "$T/usr"; nfua_check $? "no installed file names the old bus name or action ids any more"
[ "$(stat -c %a "$T$TD")" = 700 ] && [ "$(stat -c %a "$T$TD/record.json")" = 600 ]; nfua_check $? "backup folder 0700, record 0600"
python3 - "$T" "$TD" $ONE <<'PY'
import hashlib, json, os, sys
F, T, paths = sys.argv[1], sys.argv[2], sys.argv[3:]
rec = json.load(open(F + T + "/record.json"))
same = {"/usr/share/dbus-1/system-services/io.github.nfuaos.SysProp1.service"}       # unchanged since the rename
assert set(paths) - same <= set(rec["before"]), sorted(rec["before"])
for p, b in rec["before"].items():
    assert b["kind"] in ("file", "absent"), p
    if b["kind"] != "file":
        continue
    q = F + T + "/" + rec["backup"] + "/" + b["name"]
    assert os.stat(q).st_mode & 0o777 == 0o600, q
    assert hashlib.sha256(open(q, "rb").read()).hexdigest() == b["sha256"], p
PY
nfua_check $? "every replaced or removed file is backed up (0600) and recorded with its hash"
[ "$(grep -c ReloadConfig "$T/root-rename-commands.log")" = 1 ] && ! grep -qiE "restart|stop|systemctl|update-grub" "$T/root-rename-commands.log"
nfua_check $? "only the bus configuration reloaded (stand-in), nothing restarted" "$(cat "$T/root-rename-commands.log")"
tree "$T" > "$W/retired.txt"
out=$(rt "$T"); rc=$?
[ $rc = 0 ] && echo "$out" | grep -q "nothing to do" && tree "$T" | cmp -s - "$W/retired.txt" && [ "$(grep -c ReloadConfig "$T/root-rename-commands.log")" = 1 ]
nfua_check $? "a second run: nothing to do, nothing changed, no reload" "$out"
NFUA_SYSPROP_INSTALL_ROOT="$T" python3 install.py --status | j 'd["old_root_names_left"] == [] and d["old_names_retired"] and d["service_current"]'
nfua_check $? "--status: no old name left, retired, the helper current"
# the user's --status on the live PC cannot read the record (root's 0700 folder): it must still tell the truth
chmod 000 "$T$TD"
NFUA_SYSPROP_INSTALL_ROOT="$T" python3 install.py --status | j 'd["old_names_retired"] and "note" not in d'
nfua_check $? "--status with the record unreadable (as the user sees root's folder): still retired"
cp "tests/live-renamed/$(echo "${OLDACT#/}" | tr / %)" "$T$OLDACT"
NFUA_SYSPROP_INSTALL_ROOT="$T" python3 install.py --status | j 'not d["old_names_retired"]'
nfua_check $? "... an old activation file back: not retired"
rm -f -- "$T$OLDACT"
cp "tests/live-renamed/$(echo "${HELPER#/}" | tr / %)" "$T$HELPER"
NFUA_SYSPROP_INSTALL_ROOT="$T" python3 install.py --status | j 'not d["old_names_retired"]'
nfua_check $? "... the installed helper copy still owning the old name: not retired"
cp service/spservice.py "$T$HELPER"
chmod 700 "$T$TD"
tree "$T" | cmp -s - "$W/retired.txt"; nfua_check $? "(test step: the retired state is back)"
out=$(rt "$T" --undo --dry-run); rc=$?
[ $rc = 0 ] && echo "$out" | grep -q "would put back $OLDACT" && tree "$T" | cmp -s - "$W/retired.txt"; nfua_check $? "--undo --dry-run lists and changes nothing" "$out"
out=$(rt "$T" --undo); nfua_check $? "--retire-old-names --undo" "$out"
diff <(grep -v "root-rename-commands.log" "$W/one.txt") <(tree "$T" | grep -v "root-rename-commands.log" | grep -v "nfua-sysprop-retire-old-names\|var/backups") >/dev/null
nfua_check $? "undo: every file, mode and byte of the one-release state back" "$(diff "$W/one.txt" <(tree "$T") | head -6 | tr '\n' '|')"
ls "$T$TD"/record.undone-*.json >/dev/null 2>&1 && [ ! -e "$T$TD/record.json" ]; nfua_check $? "the record is kept as record.undone-<time>.json"
out=$(rt "$T" --undo); echo "$out" | grep -q "nothing to undo"; nfua_check $? "a second undo: nothing to undo" "$out"
rt "$T" >/dev/null; diff <(grep -v "commands.log" "$W/retired.txt" | grep -v "retire-old-names") <(tree "$T" | grep -v "commands.log" | grep -v "retire-old-names") >/dev/null
nfua_check $? "retire again after the undo: the same retired state"
python3 - "$T$TD" "$W" <<'PY'
import glob, os, sys
b, w = (os.path.realpath(x) for x in sys.argv[1:])
assert b.startswith(w + os.sep)
hits = [p for p in glob.glob(os.path.join(b, "*", "*SysProp1.conf")) if os.path.realpath(p).startswith(b + os.sep)]
assert hits
for p in hits:
    os.unlink(p)
PY
nfua_check $? "(test step: one backup file removed)"
tree "$T" > "$W/miss.txt"
out=$(rt "$T" --undo); rc=$?
[ $rc = 1 ] && echo "$out" | grep -q "missing or changed" && tree "$T" | cmp -s - "$W/miss.txt"; nfua_check $? "--undo with a backup missing: refused, nothing changed (rc $rc)" "$out"
# the whole chain: this PC's old-name install, this version's rename, the one-release files of the rename
# of 2026-11-25 put back; retire; the rename's undo waits; both undos give the state before the rename
C="$W/fr-chain"; plant "$C"; user_manifest "$C"
tree "$C" > "$W/chain0.txt"
out=$(rr "$C"); nfua_check $? "chain: --root-rename" "$out"
[ ! -e "$C$OLDACT" ]; nfua_check $? "chain: this version's rename leaves no old activation file"
one_release "$C" >/dev/null
tree "$C" > "$W/chain1.txt"
out=$(rt "$C"); nfua_check $? "chain: retire" "$out"
tree "$C" > "$W/chain2.txt"
out=$(rr "$C" --undo); rc=$?
[ $rc = 1 ] && echo "$out" | grep -q -- "--retire-old-names --undo" && tree "$C" | cmp -s - "$W/chain2.txt"
nfua_check $? "chain: --root-rename --undo while retired: refused, nothing changed (rc $rc)" "$out"
out=$(rr "$C"); echo "$out" | grep -q "done already" && tree "$C" | cmp -s - "$W/chain2.txt"; nfua_check $? "chain: --root-rename after the retirement brings no old name back" "$out"
out=$(rt "$C" --undo); nfua_check $? "chain: retire --undo" "$out"
diff <(grep -v "commands.log" "$W/chain1.txt") <(tree "$C" | grep -v "commands.log" | grep -v "retire-old-names\|var/backups") >/dev/null
nfua_check $? "chain: the one-release state is back"
out=$(rr "$C" --undo); nfua_check $? "chain: then --root-rename --undo" "$out"
diff <(grep -v "commands.log" "$W/chain0.txt") <(tree "$C" | grep -v "commands.log" | grep -v "retire-old-names\|var/backups\|nfua-sysprop.undone") >/dev/null
nfua_check $? "chain: exactly the state before the rename" "$(diff "$W/chain0.txt" <(tree "$C") | head -8 | tr '\n' '|')"
tree "$C" > "$W/chain3.txt"
out=$(rt "$C"); rc=$?
[ $rc = 1 ] && echo "$out" | grep -q -- "--root-rename" && tree "$C" | cmp -s - "$W/chain3.txt"
nfua_check $? "--retire-old-names before the rename: refused, points to --root-rename, nothing changed (rc $rc)" "$out"
rt "$C" --dry-run | grep -q "would refuse"; nfua_check $? "... its dry run says it would refuse"
mkdir -p "$W/fr-none"
out=$(rt "$W/fr-none"); rc=$?
[ $rc = 1 ] && echo "$out" | grep -q "not installed" && [ -z "$(ls -A "$W/fr-none")" ]; nfua_check $? "--retire-old-names with no helper installed: refused (rc $rc), nothing written" "$out"
# the gates
out=$(env -u NFUA_SYSPROP_INSTALL_ROOT HOME="$REAL_HOME" CLAUDE_CODE_TEST_GATE=1 python3 install.py --retire-old-names 2>&1); rc=$?
[ $rc = 3 ] && echo "$out" | grep -qi "automation"; nfua_check $? "--retire-old-names from an automation session (the library's guard): exit 3 (rc $rc)" "$out"
out=$(env CLAUDE_TEST=1 python3 install.py --retire-old-names --undo 2>&1); rc=$?
[ $rc = 2 ] && echo "$out" | grep -q "automation session"; nfua_check $? "... with a test HOME: its own gate, exit 2 (rc $rc)" "$out"
out=$(python3 install.py --retire-old-names 2>&1); rc=$?
[ $rc = 2 ] && echo "$out" | grep -q "test harness"; nfua_check $? "inside the test harness: refused (rc $rc)" "$out"
out=$(env -u NFUA_HARNESS -u NFUA_COMMON_HIDDEN -u NFUA_HIDDEN_DISPLAY -u NFUA_NO_BUS -u NFUA_COMMON_RESTART_TEST \
      DBUS_SESSION_BUS_ADDRESS=unix:path=/tmp/nfua-sp-none python3 install.py --retire-old-names 2>&1); rc=$?
[ $rc = 2 ] && echo "$out" | grep -q "run it as root: sudo -n python3 .*--retire-old-names"; nfua_check $? "not root: refused with the command to run (rc $rc)" "$out"
out=$(rt / ); rc=$?; [ $rc = 2 ]; nfua_check $? "a fake root of / is refused (rc $rc)" "$out"
python3 - "$W" <<'PY'
import os, sys
sys.path.insert(0, ".")
import install as I
W = sys.argv[1]
P = os.path.join(W, "fakeproc")
def proc(pid, ppid, env):
    d = os.path.join(P, str(pid)); os.makedirs(d, exist_ok=True)
    open(os.path.join(d, "environ"), "wb").write(b"\0".join(env))
    open(os.path.join(d, "stat"), "wb").write(b"%d (py thon) S %d 0 0" % (pid, ppid))
proc(30, 20, [b"HOME=/root"]); proc(20, 10, [b"PATH=/bin"]); proc(10, 1, [b"CLAUDE_CODE_X=1"])
assert I.gated_parent(30, P) == 10, I.gated_parent(30, P)
proc(10, 1, [b"ANTIGRAVITY_AGENT=1"]); assert I.gated_parent(30, P) == 10
proc(10, 1, [b"AGY_ACCOUNT=x"]); assert I.gated_parent(30, P) == 10
proc(10, 1, [b"NFUA_HARNESS=1"]); assert I.gated_parent(30, P) == 10
proc(10, 1, [b"LANG=C"]); assert I.gated_parent(30, P) is None
proc(20, 9, [b"PATH=/bin"]); assert I.gated_parent(30, P) == 9          # pid 9 unreadable: fail closed
assert I.gated_parent(0, P) == -1 and I.gated_parent(-5, P) == -1
proc(40, 41, [b"PATH=/bin"]); proc(41, 40, [b"PATH=/bin"]); assert I.gated_parent(40, P) == 40
proc(42, 0, [b"PATH=/bin"]); assert I.gated_parent(42, P) == -1
I.FAKE_ROOT = ""
I.rename_refusal = lambda *a, **k: None
I.gated_parent = lambda *a: 4242
r = I.retire_refusal(False)
assert r and "process 4242" in r, r
PY
nfua_check $? "the parent walk: CLAUDE* / harness in a parent or an unreadable parent refuses, a clean chain passes; retire_refusal uses it as root"
out=$(env CLAUDE_TEST=1 python3 install.py --retire-old-names --dry-run 2>&1); rc=$?
[ $rc = 0 ]; nfua_check $? "--dry-run on the real root only reads (rc $rc)" "$out"
out=$(python3 install.py --retire-old-names --bogus 2>&1); [ $? = 2 ] && echo "$out" | grep -q usage; nfua_check $? "an unknown switch: usage" "$out"

[ ! -e "$W/trap/sudo-calls" ]; nfua_check $? "sudo was never called" "$(cat "$W/trap/sudo-calls" 2>/dev/null)"
python3 tests/fixture.py --host-checks > "$W/host-after.json"
cmp -s "$W/host-before.json" "$W/host-after.json"; nfua_check $? "the real root files (old and new names, /var/lib, /etc, /boot) did not change (sha256 / listing)" "$(diff "$W/host-before.json" "$W/host-after.json" | head -5)"
nfua_summary
