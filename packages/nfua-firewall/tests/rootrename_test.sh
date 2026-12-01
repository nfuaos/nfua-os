#!/bin/bash
# install.py --root-rename [--undo] (rebrand phase 4 wave 3) on a FAKE root only: this PC's old-name
# install rebuilt read-only (the live files before the real rename, its backup copies or tests/live-old
# after it), the rename, a second run, undo (with
# and without changes in between), install.py --helper over the old names, the gates. Real ufw only in
# tests/sandbox.py's namespaces. A trap sudo / pkexec / ufw is first in PATH and the real root files
# are compared before and after.
set -u
cd "$(dirname "$(realpath "$0")")/.." || exit 2
. "$NFUA_COMMON/nfua_common/testing/hidden.sh"
case "$HOME" in "$REAL_HOME") echo "FAIL real HOME"; exit 1;; esac
TRAP="$W/trap"; mkdir -p "$TRAP"
for c in sudo pkexec ufw busctl dbus-send; do
    printf '#!/bin/sh\necho "$0 $*" >> %s/called\nexit 99\n' "$TRAP" > "$TRAP/$c"; chmod +x "$TRAP/$c"
done
export PATH="$TRAP:$PATH"
F="$W/fake-root"; mkdir -p "$F"
export NFUA_FIREWALL_ROOT="$F"
HOST_BEFORE=$(python3 tests/sandbox.py)
REAL_LIST="/usr/local/libexec/win10firewall/win10firewall-service /usr/share/dbus-1/system-services/org.win10shell.Firewall1.service
/etc/dbus-1/system.d/org.win10shell.Firewall1.conf /usr/share/polkit-1/actions/org.win10shell.firewall.policy
/usr/local/libexec/nfua-firewall/nfua-firewall-service /usr/share/dbus-1/system-services/io.github.nfuaos.Firewall1.service
/etc/dbus-1/system.d/io.github.nfuaos.Firewall1.conf /usr/share/polkit-1/actions/io.github.nfuaos.firewall.policy
/etc/ufw/applications.d/* /var/lib/win10firewall/* /var/lib/win10firewall.migrated-*/* /var/lib/nfua-firewall/* /etc/ufw/ufw.conf"
real_state() { for p in $REAL_LIST $(find /var/backups/nfua-firewall-root-rename -type f 2>/dev/null | sort); do
                   [ -e "$p" ] && { stat -c '%a %U %Y %n' "$p"; sha256sum "$p"; } || echo "absent $p"; done
               ls -ld /var/lib/*firewall* /var/backups/nfua-firewall-root-rename /usr/local/libexec/*firewall* 2>&1; }
REAL_BEFORE=$(real_state)
tree() { (cd "$F" && find . \( -type f -o -type l \) -not -name root-rename-commands.log -not -path "./var/backups/*" -printf '%m %p\n' | sort
          find . -type f -not -name root-rename-commands.log -not -path "./var/backups/*" -print0 | sort -z | xargs -0 -r sha256sum
          find . -type d -empty -not -path "./var/backups/*" | sort); }
j() { python3 -c "import json,sys; d=json.load(sys.stdin); sys.exit(0 if ($1) else 1)"; }
OLDSVC=/usr/local/libexec/win10firewall/win10firewall-service; NEWSVC=/usr/local/libexec/nfua-firewall/nfua-firewall-service
OLDBUS=/usr/share/dbus-1/system-services/org.win10shell.Firewall1.service; NEWBUS=/usr/share/dbus-1/system-services/io.github.nfuaos.Firewall1.service
OLDCONF=/etc/dbus-1/system.d/org.win10shell.Firewall1.conf; NEWCONF=/etc/dbus-1/system.d/io.github.nfuaos.Firewall1.conf
OLDPOL=/usr/share/polkit-1/actions/org.win10shell.firewall.policy; NEWPOL=/usr/share/polkit-1/actions/io.github.nfuaos.firewall.policy
APPS=/etc/ufw/applications.d; BK=/var/backups/nfua-firewall-root-rename

# ---- the gates (the real root is never touched: the refusals come first, sudo is a trap)
out=$(env -u NFUA_FIREWALL_ROOT python3 install.py --root-rename 2>&1); rc=$?
[ $rc = 2 ] && echo "$out" | grep -q "test harness"; nfua_check $? "in a test harness without a fake root: refused (rc $rc)" "$out"
out=$(env -i PATH="$PATH" HOME="$HOME" NFUA_COMMON="$NFUA_COMMON" python3 install.py --root-rename 2>&1); rc=$?
[ $rc = 2 ] && echo "$out" | grep -q "is an automation session or a test harness"; nfua_check $? "no fake root, a clean environment: the parent walk still refuses (audit H2, before the root check) (rc $rc)" "$out"
out=$(env -i PATH="$PATH" HOME="$HOME" NFUA_COMMON="$NFUA_COMMON" python3 -c 'import sys; sys.path.insert(0, "."); import install
rr = install.rootrename_module()
rr.gated_parent = lambda pid=None, proc="/proc": None
print(rr.refusal(False))' 2>&1)
echo "$out" | grep -q "run it as root"; nfua_check $? "no fake root, not root (with a clean parent chain): refused with the command to run" "$out"
out=$(env -i PATH="$PATH" HOME="$HOME" NFUA_COMMON="$NFUA_COMMON" CLAUDE_CODE_ENTRYPOINT=x python3 install.py --root-rename --undo 2>&1); rc=$?
[ $rc = 2 ] && echo "$out" | grep -q "CLAUDE_CODE_ENTRYPOINT"; nfua_check $? "a CLAUDE* variable in its own environment, no fake root: refused, --undo too (rc $rc)" "$out"
out=$(env -i PATH="$PATH" HOME="$HOME" NFUA_COMMON="$NFUA_COMMON" ANTIGRAVITY_AGENT=1 python3 install.py --root-rename --undo 2>&1); rc=$?
[ $rc = 2 ] && echo "$out" | grep -q "ANTIGRAVITY_AGENT"; nfua_check $? "ANTIGRAVITY_AGENT in its own environment, no fake root: refused, --undo too (rc $rc)" "$out"
out=$(env -i PATH="$PATH" HOME="$HOME" NFUA_COMMON="$NFUA_COMMON" AGY_ACCOUNT=x python3 install.py --root-rename --undo 2>&1); rc=$?
[ $rc = 2 ] && echo "$out" | grep -q "AGY_ACCOUNT"; nfua_check $? "AGY_ACCOUNT in its own environment, no fake root: refused, --undo too (rc $rc)" "$out"
out=$(NFUA_FIREWALL_ROOT=/ python3 install.py --root-rename 2>&1); rc=$?
[ $rc = 2 ] && echo "$out" | grep -q "real root"; nfua_check $? "a fake root of / is refused (rc $rc)" "$out"
out=$(python3 install.py --root-rename --bogus 2>&1); nfua_check $([ $? = 2 ]; echo $?) "an unknown switch: usage" "$out"
# the coordinator's path: a real `python3 install.py --root-rename --dry-run` (reads the REAL root, changes nothing)
out=$(env -u NFUA_FIREWALL_ROOT python3 install.py --root-rename --dry-run 2>&1); rc=$?
[ $rc = 0 ] && ! echo "$out" | grep -q Traceback; nfua_check $? "--dry-run on the real root as a subprocess: runs (reads only), no crash (rc $rc)" "$out"
[ ! -e "$TRAP/called" ] && [ "$(real_state)" = "$REAL_BEFORE" ]; nfua_check $? "... and changed nothing, called nothing"

# ---- nothing under the old names: nothing to do
mkdir -p "$F$APPS" "$F/etc/ufw"; printf 'ENABLED=no\n' > "$F/etc/ufw/ufw.conf"
before=$(tree)
out=$(python3 install.py --root-rename 2>&1); nfua_check $? "no old install: exits 0" "$out"
echo "$out" | grep -q "nothing to rename" && [ "$(tree)" = "$before" ] && [ ! -e "$F$BK" ]; nfua_check $? "... and changes nothing" "$out"

# ---- this PC's install under the OLD names, rebuilt read-only in the fake root. Works in both live states:
# before the real rename (the old files are live: copied) and after it (the old files are gone: the
# rename's own backup copies in $BK/files, world-readable; else tests/live-old, read-only copies of
# those same files). Never the live nfua-fw-* profiles: old and new together would list each
# [section] twice, which is exactly what the rename must never leave behind.
OLDPROFS="$APPS/win10fw-phonelink $APPS/win10fw-qbittorrent $APPS/win10fw-sharing $APPS/win10fw-steam"
old_src() {   # old_src <old path>: where its old bytes come from (while the real rename is in effect the
              # backup first: the old bus .service name is still live there, but as the compat file)
    if [ -r "$BK/manifest.json" ] && [ -r "$BK/files$1" ]; then echo "$BK/files$1"
    elif [ -r "$1" ]; then echo "$1"
    elif [ -r "$BK/files$1" ]; then echo "$BK/files$1"
    else echo "tests/live-old/$(echo "${1#/}" | tr / %)"; fi
}
plant() {
    local f d
    for f in "$OLDSVC" "$OLDBUS" "$OLDCONF" "$OLDPOL" $OLDPROFS; do
        mkdir -p "$F$(dirname "$f")"; cp "$(old_src "$f")" "$F$f"; chmod 644 "$F$f"
    done
    chmod 755 "$F$OLDSVC"
    for f in /etc/ufw/applications.d/*; do            # the other packages' profiles (cups, samba, ...)
        case "$(basename "$f")" in win10fw-*|nfua-fw-*) continue;; esac
        [ -r "$f" ] && cp "$f" "$F$APPS/"
    done
    mkdir -p "$F/var/lib/win10firewall"
    d=$(ls -d /var/lib/win10firewall.migrated-* 2>/dev/null | sort | tail -1)
    if [ -r /var/lib/win10firewall/state.json ]; then cp -p /var/lib/win10firewall/* "$F/var/lib/win10firewall/"
    elif [ -n "$d" ] && [ -r "$d/state.json" ]; then cp -p "$d"/* "$F/var/lib/win10firewall/"   # after the rename
    else printf '{"version": 1, "networks": {"enp42s0": "private"}, "rules": {}, "order": []}\n' > "$F/var/lib/win10firewall/state.json"; fi
    mkdir -p "$F/var/lib/win10firewall/backups"; echo '{"format": "win10firewall-policy"}' > "$F/var/lib/win10firewall/backups/export.json"
    # ufw's root-only rules file cannot be read here: a stand-in with the live rule that uses a profile
    printf '### tuple ### allow any any 0.0.0.0/0 any 0.0.0.0/0 in_enp42s0 qBittorrent - in\n' > "$F/etc/ufw/user.rules"
}
plant
case "$(old_src "$OLDSVC")" in "$OLDSVC") s="the live files";; "$BK"/*) s="the real rename's backup";; *) s="tests/live-old";; esac
ok=0; for f in "$OLDSVC" "$OLDBUS" "$OLDCONF" "$OLDPOL"; do      # (profiles: their ports are yours to change)
    case "$(old_src "$f")" in tests/*) ;; *) cmp -s "$(old_src "$f")" "tests/live-old/$(echo "${f#/}" | tr / %)" || ok=1;; esac; done
[ $ok = 0 ] && [ ! -e "$F$APPS/nfua-fw-qbittorrent" ] && grep -q "^Exec=.*$OLDSVC" "$F$OLDBUS"
nfua_check $? "the old-name files planted from $s; tests/live-old equals the live / backed-up old bytes; the old .service starts the OLD service (not the compat file); no nfua-fw-* profile" "$(cat "$F$OLDBUS")"
# your account's record of the system part, as it was before the rename (the real one while it still
# lists the old names, else one made from the planted files) and your own app list (win10fw-*)
mkdir -p "$HOME/.local/share/nfua/firewall" "$HOME/.config/nfua/firewall/app-profiles"
REC="$REAL_HOME/.local/share/nfua/firewall/install-root.json"
if [ -r "$REC" ] && grep -q "\"$OLDSVC\"" "$REC"; then cp "$REC" "$HOME/.local/share/nfua/firewall/"
else python3 -c "
import hashlib, json, sys
f = {p: hashlib.sha256(open(sys.argv[2] + p, 'rb').read()).hexdigest() for p in sys.argv[3:]}
json.dump({'files': f, 'state_created': True}, open(sys.argv[1], 'w'), indent=1)" "$HOME/.local/share/nfua/firewall/install-root.json" \
    "$F" "$OLDSVC" "$OLDBUS" "$OLDCONF" "$OLDPOL" $OLDPROFS; fi
for f in "$REAL_HOME"/.config/nfua/firewall/app-profiles/win10fw-*; do [ -r "$f" ] && cp "$f" "$HOME/.config/nfua/firewall/app-profiles/"; done
ls "$HOME/.config/nfua/firewall/app-profiles/" | grep -q . || cp tests/legacy-profiles/win10fw-* "$HOME/.config/nfua/firewall/app-profiles/"
[ -f "$F$OLDSVC" ] && [ -f "$F$OLDCONF" ] && [ "$(ls "$F$APPS" | grep -c '^win10fw-')" = 4 ] && [ -f "$F/var/lib/win10firewall/state.json" ]
nfua_check $? "the live old-name install planted (service, bus + polkit files, 4 win10fw-* profiles, state)" "$(ls -R "$F")"
cp -r "$F$APPS" "$W/apps-before"
cp -a "$F/var/lib/win10firewall" "$W/state-live"
for n in phonelink qbittorrent sharing steam; do sha256sum < "$F$APPS/win10fw-$n" > "$W/sha-$n"; done
LIVE=$(tree)
st=$(python3 install.py --status 2>/dev/null); echo "$st" | j 'd["root_rename"] == "pending" and len(d["old_root_names_present"]) == 8'
nfua_check $? "--status: root rename pending, 8 old-name files" "$st"

out=$(python3 install.py --root-rename --dry-run 2>&1); nfua_check $? "--dry-run exits 0" "$out"
[ "$(tree)" = "$LIVE" ] && echo "$out" | grep -q "would write $NEWSVC" && echo "$out" | grep -q "would rename /var/lib/win10firewall -> /var/lib/win10firewall.migrated-"
nfua_check $? "--dry-run changes nothing and lists the steps" "$out"

# ---- the rename
out=$(python3 install.py --root-rename 2>&1); nfua_check $? "--root-rename exits 0" "$out"
cmp -s "$F$NEWSVC" service/fwservice.py && [ "$(stat -c %a "$F$NEWSVC")" = 755 ]; nfua_check $? "new: $NEWSVC (this folder's copy, 755)"
cmp -s "$F$NEWBUS" system/io.github.nfuaos.Firewall1.service; nfua_check $? "new: $NEWBUS"
cmp -s "$F$NEWCONF" system/io.github.nfuaos.Firewall1.conf; nfua_check $? "new: $NEWCONF"
cmp -s "$F$NEWPOL" system/io.github.nfuaos.firewall.policy; nfua_check $? "new: $NEWPOL"
for a in read change switch; do grep -q "id=\"io.github.nfuaos.firewall.$a\"" "$F$NEWPOL" && ! grep -q "id=\"org.win10shell.firewall.$a\"" "$F$NEWPOL"
    nfua_check $? "the new policy has io.github.nfuaos.firewall.$a and not the old id (retired, H-02)"; done
! grep -q 'org.win10shell.Firewall1' "$F$NEWCONF"; nfua_check $? "the new bus policy does not name the old bus name (retired, H-02)"
[ ! -e "$F$OLDBUS" ]; nfua_check $? "the old bus name gets no .service file (retired, H-02)" "$(cat "$F$OLDBUS" 2>&1)"
[ ! -e "$F$OLDSVC" ] && [ ! -e "$F$(dirname "$OLDSVC")" ] && [ ! -e "$F$OLDCONF" ] && [ ! -e "$F$OLDPOL" ]
nfua_check $? "the old service, its folder, the old .conf and .policy are removed"
for n in phonelink qbittorrent sharing steam; do
    [ ! -e "$F$APPS/win10fw-$n" ] && [ "$(sha256sum < "$F$APPS/nfua-fw-$n")" = "$(cat "$W/sha-$n")" ]
    nfua_check $? "profile win10fw-$n renamed nfua-fw-$n, bytes unchanged"
done
python3 - "$W/apps-before" "$F$APPS" > "$W/secs.out" 2>&1 <<'PY'
import configparser, os, sys
def secs(d):
    out = {}
    for n in os.listdir(d):
        cp = configparser.RawConfigParser(strict=False); cp.read(os.path.join(d, n))
        for s in cp.sections():
            out.setdefault(s, []).append(n)
    return out
a, b = secs(sys.argv[1]), secs(sys.argv[2])
print(sorted(a) == sorted(b), all(len(v) == 1 for v in b.values()), sorted(b))
sys.exit(0 if sorted(a) == sorted(b) and all(len(v) == 1 for v in b.values()) else 1)
PY
nfua_check $? "every ufw profile [section] is still there, each exactly once" "$(cat "$W/secs.out")"
cmp -s "$F/var/lib/nfua-firewall/state.json" "$F"/var/lib/win10firewall.migrated-*/state.json && [ -f "$F/var/lib/nfua-firewall/backups/export.json" ]
nfua_check $? "the state copied to /var/lib/nfua-firewall (state.json, backups)"
[ ! -e "$F/var/lib/win10firewall" ] && [ "$(ls -d "$F"/var/lib/win10firewall.migrated-$(date +%Y%m%d) 2>/dev/null | wc -l)" = 1 ]
nfua_check $? "the old state folder is renamed win10firewall.migrated-<date> (kept)" "$(ls "$F/var/lib")"
n=$(find "$F$BK/files" -type f | wc -l); [ "$n" = 8 ]; nfua_check $? "the 8 old files are backed up ($n)"
[ "$(cat "$F/root-rename-commands.log")" = "busctl call org.freedesktop.DBus /org/freedesktop/DBus org.freedesktop.DBus ReloadConfig" ]
nfua_check $? "only the system bus reloaded (stand-in); no ufw, no restart" "$(cat "$F/root-rename-commands.log")"
grep -q "ENABLED=no" "$F/etc/ufw/ufw.conf" && grep -q " qBittorrent - in" "$F/etc/ufw/user.rules"; nfua_check $? "ufw's own files untouched (still off; the rule names the app qBittorrent)"
python3 -I -c "
import sys; sys.path.insert(0, 'service'); import fwservice as fs
p = fs.Paths(etc_ufw='$F/etc/ufw', state_dir='$F' + fs.STATE_DIR)
st = fs.Store(p); src = open('$F/var/lib/nfua-firewall/state.json').read()
prof = {x['file']: x['ours'] for x in fs.read_profiles(p)}
sys.exit(0 if st.data['networks'] == __import__('json').loads(src)['networks'] and prof.get('nfua-fw-qbittorrent') and prof.get('nfua-fw-sharing') else 1)"
nfua_check $? "the new service reads the moved state and counts the nfua-fw-* profiles as its own"
python3 tests/rootrename_ufw.py "$W/ufw" "$W/apps-before" "$F$APPS" > "$W/ufw.out" 2>&1; nfua_check $? "real ufw (sandbox): rules that use a profile keep working after the file rename" "$(grep FAIL "$W/ufw.out"; tail -3 "$W/ufw.out")"
m=$(python3 -c "import install; print(' '.join(sorted(install.read_manifest()['files'])))")
echo "$m" | grep -q "$NEWSVC" && echo "$m" | grep -q "$APPS/nfua-fw-qbittorrent"; nfua_check $? "the user part's install / --undo know the files the rename made" "$m"
python3 install.py --status 2>/dev/null | j 'd["root_rename"] == "done" and d["old_root_names_present"] == [] and d["service_current"] is True'
nfua_check $? "--status: root rename done, no file under the old names, service current"

AFTER=$(tree)
out=$(python3 install.py --root-rename 2>&1); nfua_check $? "second run exits 0" "$out"
[ "$(tree)" = "$AFTER" ] && echo "$out" | grep -q "nothing to change"; nfua_check $? "second run: no change" "$out"

# ---- undo with no change in between: exactly the live state back
out=$(python3 install.py --root-rename --undo 2>&1); nfua_check $? "--undo exits 0" "$out"
diff <(echo "$LIVE") <(tree) > "$W/undo.diff"; nfua_check $? "undo: every old file byte for byte (and mode), the old state folder, no new file left" "$(head -20 "$W/undo.diff")"
ls "$F$BK"/manifest.undone-*.json >/dev/null 2>&1 && [ ! -e "$F$BK/manifest.json" ]; nfua_check $? "undo keeps the manifest as manifest.undone-*"
out=$(python3 install.py --root-rename --undo 2>&1); nfua_check $? "second --undo exits 0" "$out"
echo "$out" | grep -q "nothing to undo" && [ -z "$(diff <(echo "$LIVE") <(tree))" ]; nfua_check $? "... and has nothing to undo" "$out"

# ---- rename, a port changed in the window and a state change in between, then undo: both survive
out=$(python3 install.py --root-rename 2>&1); nfua_check $? "rename again" "$out"
sed -i 's/52145/52146/g' "$F$APPS/nfua-fw-qbittorrent"
echo "2026-11-25T10:00:00 uid=1000 SetNetwork done" >> "$F/var/lib/nfua-firewall/changes.log"
out=$(python3 install.py --root-rename --undo 2>&1); nfua_check $? "--undo after changes" "$out"
grep -q "52146/tcp" "$F$APPS/win10fw-qbittorrent" && [ ! -e "$F$APPS/nfua-fw-qbittorrent" ]; nfua_check $? "undo: win10fw-qbittorrent back with the port changed since" "$(ls "$F$APPS")"
grep -q "SetNetwork done" "$F/var/lib/win10firewall/changes.log" && [ ! -e "$F/var/lib/nfua-firewall" ]; nfua_check $? "undo: the old state folder has the change made since; the new one gone"
ls -d "$F$BK"/state-at-undo-* >/dev/null 2>&1; nfua_check $? "undo keeps a copy of the new state folder"
cmp -s "$F$OLDSVC" "$F$BK/files$OLDSVC" && cmp -s "$F$OLDBUS" "$F$BK/files$OLDBUS" && [ ! -e "$F$NEWSVC" ] && [ ! -e "$F$NEWBUS" ]
nfua_check $? "undo: the old service and .service file are back, the new ones gone"
sed -i 's/52146/52145/g' "$F$APPS/win10fw-qbittorrent"
case "$F" in "$W"/*) rm -rf "$F/var/lib/win10firewall"; cp -a "$W/state-live" "$F/var/lib/win10firewall";; esac
[ "$(tree)" = "$LIVE" ]; nfua_check $? "(test reset to the live state)" "$(diff <(echo "$LIVE") <(tree) | head)"

# ---- install.py --helper over the old names (the user's own update): the rename runs first, then the rest
out=$(python3 install.py 2>&1); nfua_check $? "plain install (your part) over the old names exits 0" "$out"
[ "$(tree)" = "$LIVE" ] && ! echo "$out" | grep -q "move first"; nfua_check $? "plain install: no root step, the old names untouched (H-03)" "$out"
out=$(python3 install.py --helper 2>&1); nfua_check $? "--helper over the old names exits 0" "$out"
echo "$out" | grep -q "they move first" && [ -f "$F$BK/manifest.json" ] && [ -f "$F$NEWSVC" ] && [ ! -e "$F$OLDSVC" ] && [ -z "$(ls "$F$APPS" | grep '^win10fw-')" ]
nfua_check $? "--helper: the root rename ran first, only new names" "$out"
# Wave B1: your list's two profiles with other products' names became the generic ones (ports kept)
L=$HOME/.config/nfua/firewall/app-profiles; K=$HOME/.config/nfua/firewall/app-profiles-renamed
for pair in qbittorrent:torrent-client steam:game-store-client; do o=${pair%%:*}; n=${pair#*:}
    cmp -s "$F$APPS/nfua-fw-$n" "$L/nfua-fw-$n" && [ -f "$K/win10fw-$o" ] && [ ! -e "$F$APPS/nfua-fw-$o" ] && [ ! -e "$L/win10fw-$o" ] &&
        [ "$(grep '^ports=' "$L/nfua-fw-$n")" = "$(grep '^ports=' "$K/win10fw-$o")" ]
    nfua_check $? "your profile win10fw-$o: renamed nfua-fw-$n (generic names, the same ports), installed; the old file kept beside your list" "$(ls "$F$APPS" "$L" "$K" 2>&1)"; done
python3 -c "import json,sys; m=json.load(open('$HOME/.local/share/nfua/firewall/install-root.json')); sys.exit(0 if not [d for d in m['files'] if 'win10' in d] and '$NEWSVC' in m['files'] else 1)"
nfua_check $? "--helper: your record lists only the new names"
out=$(python3 install.py --helper 2>&1); nfua_check $? "--helper again exits 0" "$out"
! echo "$out" | grep -q "move first"; nfua_check $? "... and does not rename again"
out=$(python3 install.py --undo 2>&1); nfua_check $? "plain --undo after the rename exits 0" "$out"
[ ! -e "$F$NEWSVC" ] && [ ! -e "$F$NEWBUS" ] && [ ! -e "$F$OLDBUS" ] && [ ! -e "$F$NEWCONF" ] && [ ! -e "$F$NEWPOL" ] && [ -z "$(ls "$F$APPS" | grep -E '^(nfua-fw|win10fw)-')" ] && [ ! -e "$F/var/lib/nfua-firewall" ]
nfua_check $? "plain --undo: every new-name file and the new state folder removed" "$(cd "$F" && find . -path ./var/backups -prune -o -type f -print)"
ls -d "$F"/var/lib/win10firewall.migrated-* >/dev/null 2>&1 && [ -f "$HOME/.config/nfua/firewall/app-profiles/nfua-fw-torrent-client" ]
nfua_check $? "plain --undo: the old state folder (.migrated) and your own list are kept"
[ ! -e "$F$BK/manifest.json" ] && ls "$F$BK"/manifest.uninstalled-*.json >/dev/null 2>&1; nfua_check $? "plain --undo retires the rename record (so --root-rename --undo cannot bring old files back)"
out=$(python3 install.py --root-rename --undo 2>&1); echo "$out" | grep -q "nothing to undo"; nfua_check $? "... --root-rename --undo then has nothing to undo" "$out"

[ ! -e "$TRAP/called" ]; nfua_check $? "sudo / pkexec / ufw / busctl / dbus-send never called" "$(cat "$TRAP/called" 2>/dev/null)"
[ "$(real_state)" = "$REAL_BEFORE" ]; nfua_check $? "the real root files are exactly as before (sha256, modes, times)" "$(diff <(echo "$REAL_BEFORE") <(real_state))"
[ "$(python3 tests/sandbox.py)" = "$HOST_BEFORE" ]; nfua_check $? "the host's ufw config, sysctls and netns unchanged"
nfua_summary
