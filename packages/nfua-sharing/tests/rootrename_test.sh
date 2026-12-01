#!/bin/bash
# install.py --root-rename [--undo] (rename wave 3) on a FAKE root only (NFUA_SHARING_ROOT): a copy of
# this PC's live old-name system part (its world-readable files, read only), the rename, a second
# run, undo byte for byte (with and without changes made through the new names in between), a
# testparm refusal, the gates. Never real sudo: a trap sudo / pkexec is first in PATH; the real root
# files are compared before and after; every command the step runs only goes to a log in the fake root.
cd "$(dirname "$(realpath "$0")")/.." || exit 2
[ -n "$W" ] || { echo "FAIL run me inside nfua_hidden"; exit 2; }
. "$NFUA_COMMON/nfua_common/testing/hidden.sh"
REAL_HOME_DIR=$(getent passwd "$(id -u)" | cut -d: -f6)
case "$HOME" in "$REAL_HOME_DIR") echo "FAIL the real HOME"; exit 1;; esac
mkdir -p "$W/traps"
for p in sudo pkexec smbcontrol; do cp tests/bin/trap "$W/traps/$p"; chmod +x "$W/traps/$p"; done
export PATH="$W/traps:$PATH"
unset $(env | grep -oE '^(CLAUDE|ANTIGRAVITY_|AGY_)[A-Za-z0-9_]*' | tr '\n' ' ') 2>/dev/null
F="$W/rr-root"; rm -rf "$F"; mkdir -p "$F"
export NFUA_SHARING_ROOT="$F"

py() { python3 -I -c "import sys; sys.path.insert(0, '.'); import install as I; $1"; }
OLDS=$(py "print(' '.join(I.OLD[k] for k in ('service', 'dbus_conf', 'policy', 'include', 'wsdd_dropin', 'wsdd_env')) + ' ' + I.OLD_DBUS_SERVICE)")
NEWS=$(py "print(' '.join([I.SERVICE, I.DBUS_SERVICE, I.DBUS_CONF, I.POLICY, I.INCLUDE, I.WSDD_DROPIN, I.WSDD_ENV]))")
OLDSTATE=$(py "print(I.OLD['state_dir'])"); STATE=$(py "print(I.STATE_DIR)"); RDIR=$(py "print(I.RENAME_DIR)"); TDIR=$(py "print(I.RETIRE_DIR)")
[ -n "$OLDS" ] && [ -n "$NEWS" ] && [ "$STATE" = /var/lib/nfua-sharing ]; nfua_check $? "names read from install.py" "$OLDS | $NEWS"
REAL_LIST="$OLDS $NEWS /etc/samba/smb.conf $OLDSTATE $STATE $RDIR $TDIR /usr/local/libexec/win10sharing /usr/local/libexec/nfua-sharing"
real_state() {
    for p in $REAL_LIST; do
        ls -ld --time-style=full-iso "$p" 2>&1
        if [ -d "$p" ]; then ls -l --time-style=full-iso "$p" 2>&1; elif [ -r "$p" ]; then sha256sum "$p"; fi
    done
    ls -d "$OLDSTATE".migrated-* 2>&1
}
REAL_BEFORE=$(real_state)
# the fake root's files (paths, modes, hashes), without the step's own record and command log
tree() { (cd "$F" && find . -not -path "./var/backups*" -not -name root-rename-commands.log -not -path . \
          -printf '%p %y %m\n' | sort; find . -type f -not -path "./var/backups*" -not -name root-rename-commands.log \
          -print0 | sort -z | xargs -0 -r sha256sum); }

# ---- the gates
out=$(env -u NFUA_SHARING_ROOT CLAUDECODE=1 python3 install.py --root-rename 2>&1); rc=$?
[ $rc = 2 ] && echo "$out" | grep -q "CLAUDECODE is set"; nfua_check $? "a CLAUDE* variable, no fake root: refused (rc $rc)" "$out"
out=$(env -u NFUA_SHARING_ROOT ANTIGRAVITY_AGENT=1 python3 install.py --root-rename 2>&1); rc=$?
[ $rc = 2 ] && echo "$out" | grep -q "ANTIGRAVITY_AGENT is set"; nfua_check $? "ANTIGRAVITY_AGENT, no fake root: refused (rc $rc)" "$out"
out=$(env -u NFUA_SHARING_ROOT AGY_ACCOUNT=x python3 install.py --root-rename 2>&1); rc=$?
[ $rc = 2 ] && echo "$out" | grep -q "AGY_ACCOUNT is set"; nfua_check $? "AGY_ACCOUNT, no fake root: refused (rc $rc)" "$out"
out=$(env -u NFUA_SHARING_ROOT CLAUDECODE=1 python3 install.py --root-rename --undo 2>&1); rc=$?
[ $rc = 2 ]; nfua_check $? "... and its --undo too (rc $rc)" "$out"
out=$(env -u NFUA_SHARING_ROOT python3 install.py --root-rename 2>&1); rc=$?
[ $rc = 2 ] && echo "$out" | grep -q "refused"; nfua_check $? "the test harness's own variables: refused (rc $rc)" "$out"
out=$(env -i PATH="$PATH" HOME="$HOME" NFUA_COMMON="$NFUA_COMMON" python3 install.py --root-rename 2>&1); rc=$?
[ $rc = 2 ] && echo "$out" | grep -q "run it as root"; nfua_check $? "a clean environment, not root: run it as root (rc $rc)" "$out"
out=$(NFUA_SHARING_ROOT=/ python3 install.py --root-rename 2>&1); rc=$?
[ $rc = 2 ]; nfua_check $? "a fake root of / is refused (rc $rc)" "$out"
out=$(python3 install.py --root-rename --bogus 2>&1); [ $? = 2 ]; nfua_check $? "an unknown switch: usage" "$out"
r=$(py "print(I.rename_refusal(False, {'HOME': '/root', 'PATH': '/bin'}) is None, I.FAKE_ROOT != '')")
[ "$r" = "True True" ]; nfua_check $? "a fake root is always allowed" "$r"
r=$(NFUA_SHARING_ROOT= python3 -I -c "import sys, os; sys.path.insert(0, '.'); import install as I
os.geteuid = lambda: 0
print(I.rename_refusal(False, {'HOME': '/root'}) is None, bool(I.rename_refusal(False, {'CLAUDE_X': ''})),
      bool(I.rename_refusal(False, {'NFUA_HARNESS': '1'})), I.rename_refusal(False, {'NFUA_HARNESS': ''}) is None,
      I.rename_refusal(True, {'CLAUDECODE': '1'}) is None)")
[ "$r" = "True True True True True" ]; nfua_check $? "own environment only: root + plain = ok, CLAUDE* / harness = refused, dry run = ok" "$r"

# ---- nothing under the old names: nothing to do
before=$(tree)
out=$(python3 install.py --root-rename 2>&1); rc=$?
[ $rc = 0 ] && echo "$out" | grep -q "nothing to rename" && [ "$(tree)" = "$before" ]; nfua_check $? "empty root: nothing to rename, nothing changed" "$out"
out=$(python3 install.py --root-rename --undo 2>&1); rc=$?
[ $rc = 0 ] && echo "$out" | grep -q "nothing to undo"; nfua_check $? "empty root: nothing to undo" "$out"

# ---- the live state of this PC (2026-11-16 install, sharing off): copies of the real old-name files.
# After the real rename (2026-11-25) the old names are gone: the same state is rebuilt from the live
# renamed files with our names switched back (smb.conf's two lines, the settings file's and wsdd
# files' comments, the compat bus file's Exec), and the state folder from <old>.migrated-<date>.
plant() {
    rm -rf "$F"; mkdir -p "$F"
    local p src=""
    for p in $OLDS /etc/samba/smb.conf; do
        if [ -r "$p" ]; then mkdir -p "$F$(dirname "$p")"; cp -p "$p" "$F$p"; fi
    done
    if [ -d "$OLDSTATE" ]; then src=$OLDSTATE
    else src=$(ls -d "$OLDSTATE".migrated-* 2>/dev/null | sort | tail -1)
         [ -z "$src" ] && [ -d "$STATE" ] && src=$STATE
    fi
    if [ -n "$src" ]; then
        mkdir -p "$F$OLDSTATE"; chmod "$(stat -c %a "$src")" "$F$OLDSTATE"
        for p in "$src"/*; do
            [ -r "$p" ] && cp -p "$p" "$F$OLDSTATE/$(basename "$p" | sed 's/nfua-sharing/win10sharing/')"
        done
    fi
    # files of the same shape when this PC has none (another machine, or after the real rename)
    [ -f "$F/etc/samba/smb.conf" ] || { mkdir -p "$F/etc/samba"; cp tests/data/smb.conf.ubuntu "$F/etc/samba/smb.conf"; }
    python3 - "$F" <<'PY'
import os, sys
sys.path.insert(0, ".")
sys.path.insert(0, "service")
import sharingservice as svc
F = sys.argv[1]
old_inc = "/etc/samba/win10sharing.conf"
mark = "# win10sharing: Advanced sharing settings (install.py adds these two lines; install.py --undo removes them)"
new_inc = "/etc/samba/nfua-sharing.conf"
new_mark = mark.replace("win10sharing", "nfua-sharing")
D = "/etc/systemd/system/wsdd-server.service.d"
def back(text, comments_only):
    return "".join(l.replace("nfua-sharing", "win10sharing") if not comments_only or l.lstrip().startswith("#")
                   else l for l in text.splitlines(True))
# after the real rename: the live renamed files, our names switched back (read only, copied)
for new, old, comments_only in ((new_inc, old_inc, True), (D + "/nfua-sharing.conf", D + "/win10sharing.conf", False),
                                (D + "/nfua-sharing.env", D + "/win10sharing.env", True)):
    if not os.path.exists(F + old) and os.access(new, os.R_OK):
        os.makedirs(os.path.dirname(F + old), exist_ok=True)
        open(F + old, "w").write(back(open(new).read(), comments_only))
        os.chmod(F + old, os.stat(new).st_mode & 0o7777)
compat = F + "/usr/share/dbus-1/system-services/org.win10shell.Sharing1.service"
if os.path.exists(compat) and "nfua-sharing" in open(compat).read():
    open(compat, "w").write(back(open(compat).read(), False))
conf = F + "/etc/samba/smb.conf"
text = open(conf).read()
text = "".join(mark + "\n" if l.rstrip("\n") == new_mark else
               l.replace(new_inc, old_inc) if l.strip() == "include = " + new_inc else l
               for l in text.splitlines(True))
open(conf, "w").write(text)
p = F + old_inc
if not os.path.exists(p):
    open(p, "w").write(svc.include_text(True, ["/home/alice"]).replace("nfua-sharing", "win10sharing"))
conf = F + "/etc/samba/smb.conf"
text = open(conf).read()
if ("include = " + old_inc) not in text:          # the two lines the old install.py wrote (end of [global])
    text = text.replace("\n[printers]", "\n%s\n   include = %s\n[printers]" % (mark, old_inc), 1) \
        if "\n[printers]" in text else text + "%s\n   include = %s\n" % (mark, old_inc)
# the old install in a fake root names the include by its fake-root path
text = text.replace("include = " + old_inc, "include = " + F + old_inc)
open(conf, "w").write(text)
for path, body in (("/usr/local/libexec/win10sharing/win10sharing-service", None),
                   ("/usr/share/dbus-1/system-services/org.win10shell.Sharing1.service",
                    "[D-BUS Service]\nName=org.win10shell.Sharing1\nExec=/usr/bin/python3 -I /usr/local/libexec/win10sharing/win10sharing-service\nUser=root\n"),
                   ("/etc/dbus-1/system.d/org.win10shell.Sharing1.conf", "<busconfig/>\n"),
                   ("/usr/share/polkit-1/actions/org.win10shell.sharing.policy", "<policyconfig/>\n"),
                   ("/etc/systemd/system/wsdd-server.service.d/win10sharing.conf",
                    "[Service]\nEnvironmentFile=-/etc/systemd/system/wsdd-server.service.d/win10sharing.env\n"),
                   ("/etc/systemd/system/wsdd-server.service.d/win10sharing.env",
                    "# win10sharing (install.py): wsdd's arguments\nWSDD_PARAMS=\"-i eth9 -w WORKGROUP\"\n"),
                   ("/var/lib/win10sharing/smb.conf.before-win10sharing", "[global]\n")):
    q = F + path
    if not os.path.exists(q):
        os.makedirs(os.path.dirname(q), exist_ok=True)
        open(q, "w").write(body if body is not None else open("service/sharingservice.py").read())
        os.chmod(q, 0o755 if "libexec" in path else 0o644)
PY
}
plant
LIVE=$(tree)
cp -p "$F/etc/samba/smb.conf" "$W/live-smb.conf"; cp -p "$F/etc/samba/win10sharing.conf" "$W/live-settings.conf"
cp -p "$F/etc/systemd/system/wsdd-server.service.d/win10sharing.env" "$W/live-env"
for p in $OLDS "$OLDSTATE/smb.conf.before-win10sharing"; do [ -f "$F$p" ]; nfua_check $? "planted (live copy): $p"; done
grep -q "^ *include = $F/etc/samba/win10sharing.conf$" "$F/etc/samba/smb.conf"; nfua_check $? "planted smb.conf reads the old settings file"
# (the fake root's own path, named by the planted include line, is left out: it may hold the name)
newname() { grep -r "nfua-sharing" "$F/etc" "$F/usr/share" | sed "s#$F##g" | grep "nfua-sharing"
            find "$F/etc" "$F/usr/share" "$F$OLDSTATE" -name "*nfua-sharing*"; }
[ -z "$(newname)" ] && [ ! -e "$F$STATE" ]
nfua_check $? "planted: no new name anywhere (the state before the rename)" "$(newname 2>&1 | head -5)"

# dry run as a real subprocess (the exact path of the root launcher)
out=$(python3 install.py --root-rename --dry-run 2>&1); rc=$?
nfua_check $rc "--root-rename --dry-run exits 0 (subprocess)" "$out"
[ "$(tree)" = "$LIVE" ] && [ ! -e "$F$RDIR" ] && echo "$out" | grep -q "would write /usr/local/libexec/nfua-sharing/nfua-sharing-service"
nfua_check $? "--dry-run changes nothing and lists the steps" "$out"

# ---- the rename
out=$(python3 install.py --root-rename 2>&1); rc=$?
nfua_check $rc "--root-rename exits 0" "$out"
echo "$out" | grep -q "testparm accepts the renamed smb.conf"; nfua_check $? "testparm accepted the renamed smb.conf" "$out"
for f in $NEWS; do [ -f "$F$f" ]; nfua_check $? "new: $f"; done
cmp -s service/sharingservice.py "$F/usr/local/libexec/nfua-sharing/nfua-sharing-service" && \
    [ "$(stat -c %a "$F/usr/local/libexec/nfua-sharing/nfua-sharing-service")" = 755 ]; nfua_check $? "the service: this folder's copy, 755"
for pair in "system/io.github.nfuaos.Sharing1.service /usr/share/dbus-1/system-services/io.github.nfuaos.Sharing1.service" \
            "system/io.github.nfuaos.Sharing1.conf /etc/dbus-1/system.d/io.github.nfuaos.Sharing1.conf" \
            "system/io.github.nfuaos.sharing.policy /usr/share/polkit-1/actions/io.github.nfuaos.sharing.policy"; do
    set -- $pair; cmp -s "$1" "$F$2" && [ "$(stat -c %a "$F$2")" = 644 ]; nfua_check $? "$2 = $1 (644)"
done
[ ! -e "$F/usr/share/dbus-1/system-services/org.win10shell.Sharing1.service" ]
nfua_check $? "the old bus name's activation file is gone (old names retired, H-02)"
python3 - "$F" <<'PY'
import sys, xml.etree.ElementTree as ET
F = sys.argv[1]
ids = {a.get("id") for a in ET.parse(F + "/usr/share/polkit-1/actions/io.github.nfuaos.sharing.policy").getroot().iter("action")}
want = {"io.github.nfuaos.sharing." + w for w in ("read", "sessions", "change", "password")}
assert ids == want, ids
c = ET.parse(F + "/etc/dbus-1/system.d/io.github.nfuaos.Sharing1.conf").getroot()
owns = {e.get("own") for e in c.iter("allow") if e.get("own")}
assert owns == {"io.github.nfuaos.Sharing1"}, owns
PY
nfua_check $? "the policy defines the new action ids only; the bus file lets root own the new name only"
gone=0; for p in $(py "print(' '.join(I.OLD[k] for k in ('service', 'service_dir', 'dbus_conf', 'policy', 'include', 'wsdd_dropin', 'wsdd_env')))"); do
    [ -e "$F$p" ] && { gone=1; echo "    still there: $p"; }; done
nfua_check $gone "the old service (and its folder), bus file, policy, settings file and wsdd drop-in are gone"
n=$(grep -c "^ *include = $F/etc/samba/nfua-sharing.conf$" "$F/etc/samba/smb.conf"); m=$(grep -c "win10sharing" "$F/etc/samba/smb.conf")
nfua_check $(( n != 1 || m != 0 )) "smb.conf: one include line, the new name, no old name left ($n / $m)"
diff <(grep -vE "nfua-sharing.conf|^# nfua-sharing:" "$F/etc/samba/smb.conf") <(grep -v "win10sharing" "$W/live-smb.conf") >/dev/null && \
    [ "$(stat -c %a "$F/etc/samba/smb.conf")" = "$(stat -c %a "$W/live-smb.conf")" ]
nfua_check $? "smb.conf differs from the live one only in our two lines (mode kept)"
diff <(grep -v "^#" "$F/etc/samba/nfua-sharing.conf") <(grep -v "^#" "$W/live-settings.conf") >/dev/null
nfua_check $? "the settings file: the same settings, byte for byte (only comments renamed)"
eff=$(testparm -s -v "$F/etc/samba/smb.conf" 2>/dev/null)
want=$(grep -E "^usershare max shares" "$W/live-settings.conf" | sed 's/ *= */ = /')
echo "$eff" | grep -q "$want"; nfua_check $? "Samba reads the settings through the new include ($want)"
D=/etc/systemd/system/wsdd-server.service.d
grep -q "^EnvironmentFile=-$D/nfua-sharing.env$" "$F$D/nfua-sharing.conf"; nfua_check $? "wsdd-server drop-in reads the new env file"
p_new=$(grep "^WSDD_PARAMS=" "$F$D/nfua-sharing.env"); p_old=$(grep "^WSDD_PARAMS=" "$W/live-env")
[ -n "$p_new" ] && [ "$p_new" = "$p_old" ]; nfua_check $? "wsdd-server: the same WSDD_PARAMS as before ($p_new)"
[ ! -e "$F$OLDSTATE" ] && ls -d "$F$OLDSTATE".migrated-"$(date +%Y%m%d)" >/dev/null 2>&1 && \
    cmp -s "$F$OLDSTATE.migrated-$(date +%Y%m%d)/smb.conf.before-win10sharing" "$F$STATE/smb.conf.before-nfua-sharing"
nfua_check $? "the state folder: copied to $STATE (backup renamed), the old one kept as <old>.migrated-<date>" "$(ls -d "$F"/var/lib/* 2>&1)"
[ "$(stat -c %a "$F$RDIR")" = 700 ] && [ "$(stat -c %a "$F$RDIR/record.json")" = 600 ]; nfua_check $? "the record: root-only folder + file"
L="$F/root-rename-commands.log"
grep -q "org.freedesktop.DBus.ReloadConfig" "$L" && grep -q "^systemctl daemon-reload$" "$L"
nfua_check $? "bus config + systemd units re-read (stand-ins)" "$(cat "$L" 2>&1)"
! grep -qE "restart|start|stop|enable|disable|smbd|wsdd|lightdm" "$L"; nfua_check $? "nothing started, stopped or restarted (sharing stays off)" "$(cat "$L")"
st=$(python3 install.py --status 2>/dev/null)
echo "$st" | python3 -c 'import json,sys; d=json.load(sys.stdin); sys.exit(0 if d["old_root_names"] == [] and d["root_rename_record"] and d["include_line"] and d["service_current"] else 1)'
nfua_check $? "--status: no old names, the record, the include line, the service current"
RENAMED=$(tree)

# ---- a second run changes nothing
out=$(python3 install.py --root-rename 2>&1); rc=$?
[ $rc = 0 ] && echo "$out" | grep -q "nothing to rename" && [ "$(tree)" = "$RENAMED" ]; nfua_check $? "second run: no change" "$out"

# ---- undo: exactly the live state again
out=$(python3 install.py --root-rename --undo --dry-run 2>&1); rc=$?
[ $rc = 0 ] && [ "$(tree)" = "$RENAMED" ] && echo "$out" | grep -q "would put back /etc/samba/win10sharing.conf"
nfua_check $? "--undo --dry-run changes nothing" "$out"
out=$(python3 install.py --root-rename --undo 2>&1); rc=$?
nfua_check $rc "--root-rename --undo exits 0" "$out"
[ "$(tree)" = "$LIVE" ]; nfua_check $? "undo: every file, folder, mode and byte as before the rename" "$(diff <(echo "$LIVE") <(tree) | head -8)"
ls "$F$RDIR"/record.undone-*.json >/dev/null 2>&1 && [ ! -e "$F$RDIR/record.json" ] && ls -d "$F$RDIR"/state-at-undo-* >/dev/null 2>&1
nfua_check $? "undo: the record and the step's state copy kept aside (never deleted)"
out=$(python3 install.py --root-rename --undo 2>&1); rc=$?
[ $rc = 0 ] && echo "$out" | grep -q "nothing to undo" && [ "$(tree)" = "$LIVE" ]; nfua_check $? "a second undo: nothing to undo" "$out"

# ---- rename again; changes made through the new names in between survive the undo
out=$(python3 install.py --root-rename 2>&1); nfua_check $? "rename again after an undo" "$out"
[ "$(tree)" = "$RENAMED" ] || [ "$(tree | grep -v migrated)" = "$(echo "$RENAMED" | grep -v migrated)" ]
nfua_check $? "... the same result"
python3 - "$F" <<'PY'
import sys
sys.path.insert(0, "service")
import sharingservice as svc
F = sys.argv[1]
sh = svc.Sharing(svc.Paths(F))
# what the new service writes when the user turns password protected sharing off (testparm, no reload: smbd off)
open(F + "/etc/samba/nfua-sharing.conf", "w").write(svc.include_text(False, ["/home/alice"]))
open(F + "/var/lib/nfua-sharing/changes.log", "a").write("2026-11-25 12:00:00 uid=1000 SetPasswordProtected [False] done\n")
PY
echo "   ; a line the user added by hand" >> "$F/etc/samba/smb.conf"
out=$(python3 install.py --root-rename --undo 2>&1); rc=$?
nfua_check $rc "undo after changes exits 0" "$out"
grep -q "usershare allow guests = yes" "$F/etc/samba/win10sharing.conf" && ! grep -q "^# nfua-sharing" "$F/etc/samba/win10sharing.conf"
nfua_check $? "undo keeps the switch turned through the new names (old file, old comment names)" "$(head -3 "$F/etc/samba/win10sharing.conf")"
grep -q "SetPasswordProtected" "$F$OLDSTATE/changes.log"; nfua_check $? "undo keeps the change log"
grep -q "a line the user added by hand" "$F/etc/samba/smb.conf" && grep -q "^ *include = $F/etc/samba/win10sharing.conf$" "$F/etc/samba/smb.conf" && \
    ! grep -qE "nfua-sharing.conf|^# nfua-sharing:" "$F/etc/samba/smb.conf"; nfua_check $? "smb.conf edited since: only our two lines go back, the user's line stays" "$(grep -n 'sharing\|by hand' "$F/etc/samba/smb.conf")"
diff <(echo "$LIVE" | grep -vE "etc/samba/(smb|win10sharing).conf|var/lib/win10sharing$|changes.log") \
     <(tree | grep -vE "etc/samba/(smb|win10sharing).conf|var/lib/win10sharing$|changes.log") >/dev/null
nfua_check $? "everything else as before the rename" "$(diff <(echo "$LIVE") <(tree) | head -8)"

# ---- testparm refusing the renamed smb.conf: nothing renamed
plant
printf '\n[bad\n' >> "$F/etc/samba/smb.conf"
if ! testparm -s --suppress-prompt "$F/etc/samba/smb.conf" >/dev/null 2>&1; then
    B=$(tree)
    out=$(python3 install.py --root-rename 2>&1); rc=$?
    [ $rc = 1 ] && echo "$out" | grep -q "testparm refused" && [ "$(tree)" = "$B" ]; nfua_check $? "testparm refusing: rc 1, nothing renamed" "$out"
    out=$(python3 install.py --root-rename --undo 2>&1); rc=$?
    [ $rc = 0 ] && [ "$(tree)" = "$B" ]; nfua_check $? "... and its undo changes nothing" "$out"
else
    nfua_check 0 "testparm accepts an unclosed section here (put-back case not testable)"
fi
# smb.conf reading the old settings file in a line install.py did not write: refused before any change
plant
echo "   include = $F/etc/samba/win10sharing.conf   # hand-made" >> "$F/etc/samba/smb.conf"
B=$(tree)
out=$(python3 install.py --root-rename 2>&1); rc=$?
[ $rc = 1 ] && echo "$out" | grep -q "change it by hand first" && [ "$(tree)" = "$B" ] && [ ! -e "$F$RDIR" ]
nfua_check $? "a hand-made include of the old file: refused, nothing changed" "$out"

# ---- the old names retired (H-02): --retire-old-names [--undo] over the one-release state of this PC
O=org.win10shell                     # the retired names (stand-in files only)
RN="/usr/share/dbus-1/system-services/$O.Sharing1.service"
ONE="/usr/local/libexec/nfua-sharing/nfua-sharing-service /usr/share/dbus-1/system-services/io.github.nfuaos.Sharing1.service \
     /etc/dbus-1/system.d/io.github.nfuaos.Sharing1.conf /usr/share/polkit-1/actions/io.github.nfuaos.sharing.policy $RN"
one_release() {      # the files the rename of 2026-11-25 left: from this PC while it is in that state, else tests/live-renamed
    local p live=1
    grep -qs "nfua-sharing" "$RN" || live=0
    for p in $ONE; do [ -r "$p" ] || live=0; done
    for p in $ONE; do
        mkdir -p "$F$(dirname "$p")"
        if [ $live = 1 ]; then cp "$p" "$F$p"; else cp "tests/live-renamed/$(echo "${p#/}" | tr / %)" "$F$p"; fi
        chmod 644 "$F$p"
    done
    chmod 755 "$F/usr/local/libexec/nfua-sharing/nfua-sharing-service"
    mkdir -p "$F/var/lib"
    echo $live
}
F="$W/rt-root"; mkdir -p "$F"; export NFUA_SHARING_ROOT="$F"
live=$(one_release)
if [ "$live" = 1 ]; then
    for p in $ONE; do cmp -s "$p" "tests/live-renamed/$(echo "${p#/}" | tr / %)"; nfua_check $? "tests/live-renamed holds the live $p"; done
fi
grep -q "own=\"$O.Sharing1\"" "$F/etc/dbus-1/system.d/io.github.nfuaos.Sharing1.conf" && grep -q "^Name=$O.Sharing1$" "$F$RN" && \
    grep -q "action id=\"$O.sharing.read\"" "$F/usr/share/polkit-1/actions/io.github.nfuaos.sharing.policy"
nfua_check $? "the one-release state planted (live: $live): old name allowed, its activation file there, old action ids defined"
ONE_TREE=$(tree)
st=$(python3 install.py --status 2>/dev/null)
echo "$st" | python3 -c 'import json,sys; d=json.load(sys.stdin); sys.exit(0 if d["old_root_names"] == [] and len(d["old_names_left"]) == 3 and "retire-old-names" in d["note"] else 1)'
nfua_check $? "--status lists the old names left (activation file, bus policy, polkit file) and points to --retire-old-names" "$st"
out=$(python3 -I -c "import sys; sys.path.insert(0, '.'); import install as I; print(I.root_part(True))" 2>&1)
echo "$out" | grep -q -- "--retire-old-names" && [ "$(tree)" = "$ONE_TREE" ]; nfua_check $? "the normal system install over the one-release state: refused, points to --retire-old-names" "$out"
out=$(python3 install.py --retire-old-names --dry-run 2>&1); rc=$?
[ $rc = 0 ] && echo "$out" | grep -q "would remove $RN" && echo "$out" | grep -q "would write /usr/local/libexec/nfua-sharing/nfua-sharing-service" && \
    [ "$(tree)" = "$ONE_TREE" ] && [ ! -e "$F$TDIR" ]
nfua_check $? "--retire-old-names --dry-run lists the steps and changes nothing (rc $rc)" "$out"
out=$(python3 install.py --retire-old-names 2>&1); nfua_check $? "--retire-old-names" "$out"
[ ! -e "$F$RN" ] && [ ! -e "$F/etc/dbus-1/system.d/$O.Sharing1.conf" ] && [ ! -e "$F/usr/share/polkit-1/actions/$O.sharing.policy" ]
nfua_check $? "the old activation file is gone (no old system.d / polkit file either)"
for pair in "service/sharingservice.py /usr/local/libexec/nfua-sharing/nfua-sharing-service 755" \
            "system/io.github.nfuaos.Sharing1.service /usr/share/dbus-1/system-services/io.github.nfuaos.Sharing1.service 644" \
            "system/io.github.nfuaos.Sharing1.conf /etc/dbus-1/system.d/io.github.nfuaos.Sharing1.conf 644" \
            "system/io.github.nfuaos.sharing.policy /usr/share/polkit-1/actions/io.github.nfuaos.sharing.policy 644"; do
    set -- $pair; cmp -s "$1" "$F$2" && [ "$(stat -c %a "$F$2")" = "$3" ]; nfua_check $? "retire: $2 = $1 ($3)"
done
! grep -rq "$O" "$F/etc" "$F/usr"; nfua_check $? "no installed file names the old bus name or action ids any more"
[ "$(stat -c %a "$F$TDIR")" = 700 ] && [ "$(stat -c %a "$F$TDIR/record.json")" = 600 ]; nfua_check $? "backup folder 0700, record 0600"
python3 - "$F" "$TDIR" $ONE <<'PY'
import hashlib, json, os, sys
sys.path.insert(0, ".")
import install as I
F, T, paths = sys.argv[1], sys.argv[2], sys.argv[3:]
rec = json.load(open(F + T + "/record.json"))
same = {"/usr/share/dbus-1/system-services/io.github.nfuaos.Sharing1.service"}     # unchanged since the rename
common_dests = {d for d, _s, _m in I.COMMON_FILES}
assert set(paths) - same <= set(rec["before"]), sorted(rec["before"])
for p, b in rec["before"].items():
    if b["kind"] == "absent":
        assert p in common_dests, p
        continue
    assert b["kind"] == "file", p
    q = F + T + "/" + rec["backup"] + "/" + b["name"]
    assert os.stat(q).st_mode & 0o777 == 0o600, q
    assert hashlib.sha256(open(q, "rb").read()).hexdigest() == b["sha256"], p
PY
nfua_check $? "every replaced or removed file is backed up (0600) and recorded with its hash"
L="$F/root-rename-commands.log"
[ "$(grep -c ReloadConfig "$L")" = 1 ] && ! grep -qE "daemon-reload|restart|start|stop|smbd|wsdd" "$L"
nfua_check $? "only the bus configuration reloaded (stand-in), nothing started, stopped or restarted" "$(cat "$L")"
RETIRED_TREE=$(tree)
out=$(python3 install.py --retire-old-names 2>&1); rc=$?
[ $rc = 0 ] && echo "$out" | grep -q "nothing to do" && [ "$(tree)" = "$RETIRED_TREE" ] && [ "$(grep -c ReloadConfig "$L")" = 1 ]
nfua_check $? "a second run: nothing to do, nothing changed, no reload" "$out"
st=$(python3 install.py --status 2>/dev/null)
echo "$st" | python3 -c 'import json,sys; d=json.load(sys.stdin); sys.exit(0 if d["old_names_left"] == [] and d["old_names_retired"] and d["service_current"] else 1)'
nfua_check $? "--status: no old name left, retired, the service current" "$st"
# the user's --status on the live PC cannot read the record (root's 0700 folder): it must still tell the truth
retired() { python3 install.py --status 2>/dev/null | python3 -c 'import json,sys; d=json.load(sys.stdin); print(d["old_names_retired"])'; }
chmod 000 "$F$TDIR"
[ "$(retired)" = True ]; nfua_check $? "--status with the record unreadable (as the user sees root's folder): still retired"
cp "tests/live-renamed/$(echo "${RN#/}" | tr / %)" "$F$RN"
[ "$(retired)" = False ]; nfua_check $? "... an old activation file back: not retired"
rm -f -- "$F$RN"
cp "tests/live-renamed/usr%local%libexec%nfua-sharing%nfua-sharing-service" "$F/usr/local/libexec/nfua-sharing/nfua-sharing-service"
[ "$(retired)" = False ]; nfua_check $? "... the installed service copy still owning the old name: not retired"
cp service/sharingservice.py "$F/usr/local/libexec/nfua-sharing/nfua-sharing-service"
chmod 700 "$F$TDIR"
[ "$(tree)" = "$RETIRED_TREE" ]; nfua_check $? "(test step: the retired state is back)"
out=$(python3 install.py --retire-old-names --undo --dry-run 2>&1); rc=$?
[ $rc = 0 ] && echo "$out" | grep -q "would put back $RN" && [ "$(tree)" = "$RETIRED_TREE" ]; nfua_check $? "--undo --dry-run lists and changes nothing" "$out"
out=$(python3 install.py --retire-old-names --undo 2>&1); nfua_check $? "--retire-old-names --undo" "$out"
[ "$(tree)" = "$ONE_TREE" ]; nfua_check $? "undo: every file, mode and byte of the one-release state back" "$(diff <(echo "$ONE_TREE") <(tree) | head -6)"
ls "$F$TDIR"/record.undone-*.json >/dev/null 2>&1 && [ ! -e "$F$TDIR/record.json" ]; nfua_check $? "the record is kept as record.undone-<time>.json"
out=$(python3 install.py --retire-old-names --undo 2>&1); echo "$out" | grep -q "nothing to undo"; nfua_check $? "a second undo: nothing to undo" "$out"
python3 install.py --retire-old-names >/dev/null 2>&1; [ "$(tree)" = "$RETIRED_TREE" ]; nfua_check $? "retire again after the undo: the same retired state"
python3 - "$F$TDIR" "$W" <<'PY'
import glob, os, sys
b, w = (os.path.realpath(x) for x in sys.argv[1:])
assert b.startswith(w + os.sep)
hits = [p for p in glob.glob(os.path.join(b, "*", "*Sharing1.conf")) if os.path.realpath(p).startswith(b + os.sep)]
assert hits
for p in hits:
    os.unlink(p)
PY
nfua_check $? "(test step: one backup file removed)"
B=$(tree)
out=$(python3 install.py --retire-old-names --undo 2>&1); rc=$?
[ $rc = 1 ] && echo "$out" | grep -q "missing or changed" && [ "$(tree)" = "$B" ]; nfua_check $? "--undo with a backup missing: refused, nothing changed (rc $rc)" "$out"
# the whole chain: the old-name install of this PC, this version's rename, the one-release extras of the
# rename of 2026-11-25 put back; retire; the rename's undo waits; both undos give the state before the rename
F="$W/rt-chain"; export NFUA_SHARING_ROOT="$F"
plant
LIVE=$(tree)
out=$(python3 install.py --root-rename 2>&1); nfua_check $? "chain: --root-rename" "$out"
one_release >/dev/null
CHAIN1=$(tree)
out=$(python3 install.py --retire-old-names 2>&1); nfua_check $? "chain: retire" "$out"
CHAIN2=$(tree)
out=$(python3 install.py --root-rename --undo 2>&1); rc=$?
[ $rc = 1 ] && echo "$out" | grep -q -- "--retire-old-names --undo" && [ "$(tree)" = "$CHAIN2" ]
nfua_check $? "chain: --root-rename --undo while retired: refused, nothing changed (rc $rc)" "$out"
out=$(python3 install.py --root-rename 2>&1); echo "$out" | grep -q "nothing to rename" && [ "$(tree)" = "$CHAIN2" ]
nfua_check $? "chain: --root-rename after the retirement brings no old name back" "$out"
out=$(python3 install.py --retire-old-names --undo 2>&1); nfua_check $? "chain: retire --undo" "$out"
[ "$(tree)" = "$CHAIN1" ]; nfua_check $? "chain: the one-release state is back" "$(diff <(echo "$CHAIN1") <(tree) | head -6)"
out=$(python3 install.py --root-rename --undo 2>&1); nfua_check $? "chain: then --root-rename --undo" "$out"
[ "$(tree)" = "$LIVE" ]; nfua_check $? "chain: exactly the state before the rename" "$(diff <(echo "$LIVE") <(tree) | head -8)"
B=$(tree)
out=$(python3 install.py --retire-old-names 2>&1); rc=$?
[ $rc = 1 ] && echo "$out" | grep -q -- "--root-rename" && [ "$(tree)" = "$B" ]
nfua_check $? "--retire-old-names before the rename: refused, points to --root-rename, nothing changed (rc $rc)" "$out"
python3 install.py --retire-old-names --dry-run | grep -q "would refuse"; nfua_check $? "... its dry run says it would refuse"
# the gates
out=$(env -u NFUA_SHARING_ROOT HOME="$REAL_HOME_DIR" CLAUDE_CODE_TEST_GATE=1 python3 install.py --retire-old-names 2>&1); rc=$?
[ $rc = 3 ] && echo "$out" | grep -q "automation session"; nfua_check $? "--retire-old-names from an automation session (the library's guard): exit 3 (rc $rc)" "$out"
out=$(env -u NFUA_SHARING_ROOT CLAUDECODE=1 python3 install.py --retire-old-names --undo 2>&1); rc=$?
[ $rc = 2 ] && echo "$out" | grep -q "CLAUDECODE is set"; nfua_check $? "... with a test HOME: its own gate (rc $rc)" "$out"
out=$(env -u NFUA_SHARING_ROOT python3 install.py --retire-old-names 2>&1); rc=$?
[ $rc = 2 ] && echo "$out" | grep -q "refused"; nfua_check $? "the test harness's own variables: refused (rc $rc)" "$out"
out=$(env -i PATH="$PATH" HOME="$HOME" NFUA_COMMON="$NFUA_COMMON" python3 install.py --retire-old-names 2>&1); rc=$?
[ $rc = 2 ] && echo "$out" | grep -q "run it as root: sudo -n python3 .*--retire-old-names"; nfua_check $? "a clean environment, not root: run it as root (rc $rc)" "$out"
out=$(NFUA_SHARING_ROOT=/ python3 install.py --retire-old-names 2>&1); rc=$?
[ $rc = 2 ]; nfua_check $? "a fake root of / is refused (rc $rc)" "$out"
python3 - "$W" <<'PY'
import os, sys
os.environ.pop("NFUA_SHARING_ROOT", None)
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
I.FAKE_ROOT = ""; I.os.geteuid = lambda: 0
I.rename_refusal = lambda *a, **k: None
I.automation.refuse = lambda *a, **k: None
I.gated_parent = lambda *a: 4242
r = I.retire_refusal(False)
assert r and "process 4242" in r, r
PY
nfua_check $? "the parent walk: agent / harness in a parent or an unreadable parent refuses, a clean chain passes; retire_refusal uses it as root"
# --root-rename (and --undo) gets the same gates (wave B0 H2): the library's agent-session guard and the
# parent walk as root. Stand-ins only: root_rename / root_rename_undo are replaced by recorders.
python3 - <<'PY'
import os, sys
os.environ.pop("NFUA_SHARING_ROOT", None)
sys.path.insert(0, ".")
import install as I
I.FAKE_ROOT = ""; I.os.geteuid = lambda: 0
for k in [k for k in os.environ if k.startswith(("CLAUDE", "ANTIGRAVITY_", "AGY_")) or k + "=" in I.RENAME_GATE]:
    del os.environ[k]
ran, guarded = [], []
I.root_rename = lambda dry: ran.append(("rename", dry)) or True
I.root_rename_undo = lambda dry: ran.append(("undo", dry)) or True
I.automation.refuse = lambda app, *a, **k: guarded.append(app)
I.gated_parent = lambda *a: 4242                     # an automation session or harness up the parent chain
for argv in (["--root-rename"], ["--root-rename", "--undo"]):
    rc = I.root_rename_main(argv)
    assert rc == 2 and ran == [], (argv, rc, ran)
assert guarded == ["install.py --root-rename"] * 2, guarded
r = I.root_step_refusal(False, "--root-rename")
assert r and "process 4242" in r and "--root-rename" in r, r
I.gated_parent = lambda *a: None                      # a clean chain: the step runs
assert I.root_rename_main(["--root-rename"]) == 0 and ran == [("rename", False)], ran
def refuse(app, *a, **k):
    raise SystemExit(3)
I.automation.refuse = refuse
try:
    I.root_rename_main(["--root-rename", "--undo"]); rc = None
except SystemExit as e:
    rc = e.code
assert rc == 3 and ran == [("rename", False)], (rc, ran)
assert I.root_rename_main(["--root-rename", "--dry-run"]) == 0 and ran[-1] == ("rename", True), ran   # reads only
PY
nfua_check $? "--root-rename (and --undo): the library's agent guard (exit 3) and the parent walk as root (exit 2) refuse before anything runs; a clean chain and --dry-run pass"
out=$(env -u NFUA_SHARING_ROOT HOME="$REAL_HOME_DIR" CLAUDE_CODE_TEST_GATE=1 python3 install.py --root-rename 2>&1); rc=$?
[ $rc = 3 ] && echo "$out" | grep -q "automation session"; nfua_check $? "--root-rename from an automation session (the library's guard): exit 3 (rc $rc)" "$out"
mkdir -p "$W/rt-empty"
out=$(NFUA_SHARING_ROOT="$W/rt-empty" python3 install.py --retire-old-names 2>&1); rc=$?
[ $rc = 1 ] && echo "$out" | grep -q "not installed" && [ -z "$(ls -A "$W/rt-empty")" ]
nfua_check $? "--retire-old-names with no service installed: refused (rc $rc), nothing written" "$out"
env -u NFUA_SHARING_ROOT python3 install.py --retire-old-names --dry-run >/dev/null; nfua_check $? "--dry-run on the real system only reads"
env -u NFUA_SHARING_ROOT python3 install.py --retire-old-names --undo --dry-run >/dev/null; nfua_check $? "... and its --undo --dry-run"
out=$(python3 install.py --retire-old-names --bogus 2>&1); [ $? = 2 ]; nfua_check $? "an unknown switch: usage" "$out"

# ---- the real system
[ "$(real_state)" = "$REAL_BEFORE" ]; nfua_check $? "the real root files are unchanged" "$(diff <(echo "$REAL_BEFORE") <(real_state) | head -5)"
[ ! -s "$W/trap.log" ] && [ ! -s "$W/traps.log" ]; nfua_check $? "sudo / pkexec / smbcontrol never ran"
nfua_summary
