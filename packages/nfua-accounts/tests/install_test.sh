#!/bin/bash
# install.py inside the hidden harness: throwaway HOME, so the launcher, menu entries and icons land in the
# sandbox; --status, --undo put everything back. Never the real ~/.local.
cd "$(dirname "$(realpath "$0")")/.." || exit 2
. "$NFUA_COMMON/nfua_common/testing/hidden.sh"
case "$HOME" in "$REAL_HOME"|"") echo "FAIL not in a sandbox HOME"; exit 1;; esac
# 1. the real system files, before anything (compared at the end)
python3 tests/realsys.py snapshot "$W/realsys-before.json"; nfua_check $? "snapshot of the real helper / D-Bus / polkit files"
# 2. a sudo trap first on PATH: install.py calls "sudo" by name, so a real-system path would land here
mkdir -p "$W/nosudo"
cat > "$W/nosudo/sudo" <<TRAP
#!/bin/sh
echo "\$*" >> "$W/nosudo/called"
echo "install_test: sudo trap: a test reached sudo (\$*)" >&2
exit 97
TRAP
chmod +x "$W/nosudo/sudo"
export PATH="$W/nosudo:$PATH"
[ "$(command -v sudo)" = "$W/nosudo/sudo" ]; nfua_check $? "the sudo trap comes first on PATH"
out=$(python3 install.py --dry-run); nfua_check $? "install --dry-run"
echo "$out" | grep -q "Nothing of the system is changed"; nfua_check $? "dry run says nothing of the system changes"
[ ! -e "$HOME/.local/bin/nfua-accounts" ]; nfua_check $? "dry run wrote nothing"
python3 install.py >/dev/null; nfua_check $? "install"
[ -x "$HOME/.local/bin/nfua-accounts" ]; nfua_check $? "launcher in the sandbox ~/.local/bin"
for n in nfua-accounts nfua-accounts-netplwiz nfua-accounts-lusrmgr; do
    [ -f "$HOME/.local/share/applications/$n.desktop" ]; nfua_check $? "menu entry $n"
done
grep -q "Exec=.*nfua-accounts --netplwiz" "$HOME/.local/share/applications/nfua-accounts-netplwiz.desktop"; nfua_check $? "netplwiz entry runs --netplwiz"
grep -q "lusrmgr.msc" "$HOME/.local/share/applications/nfua-accounts-lusrmgr.desktop"; nfua_check $? "lusrmgr entry has the lusrmgr.msc keyword"
[ -f "$HOME/.config/nfua/accounts/install-state.json" ]; nfua_check $? "install state in ~/.config/nfua/accounts"
mkdir -p "$W/emptyroot"          # --status reads the real system otherwise (read-only); this test must not depend on it
NFUA_ACCOUNTS_ROOT="$W/emptyroot" python3 install.py --status | python3 -c 'import json,sys; d=json.load(sys.stdin); sys.exit(0 if d["user"] and d["helper"] is False else 1)'
nfua_check $? "--status JSON (user part installed, no helper in an empty fake root)"
CLAUDECODE=1 python3 install.py >/dev/null 2>&1; [ $? != 0 ]; nfua_check $? "install refuses under a CLAUDE* variable"
python3 install.py --undo >/dev/null; nfua_check $? "undo"
[ ! -e "$HOME/.local/bin/nfua-accounts" ] && [ ! -e "$HOME/.local/share/applications/nfua-accounts.desktop" ]
nfua_check $? "undo removed the launcher and the entries"
# an install over the live state of before the rename (old names installed, old settings folder)
OLD=$(python3 -c 'import wire; print(wire.old_names()[0])')
[ -n "$OLD" ]; nfua_check $? "the transition table names the old name ($OLD)"
python3 tests/old_install.py "$OLD"; nfua_check $? "a stand-in install under the old name"
python3 install.py >/dev/null; nfua_check $? "install over the old-name install"
[ -f "$HOME/.local/bin/$OLD" ] && [ ! -L "$HOME/.local/bin/$OLD" ] && grep -q /nonexistent/old/run.py "$HOME/.local/bin/$OLD"
nfua_check $? "an old command still there is left alone (not replaced by a link)"
! grep -q "^NoDisplay=true" "$HOME/.local/share/applications/$OLD.desktop"; nfua_check $? "the old main menu id left alone (no hidden alias written)"
mkdir -p "$W/moved"; mv "$HOME/.local/bin/$OLD" "$HOME/.local/share/applications/$OLD.desktop" "$W/moved/"   # the clean-up (wave 2b)
python3 install.py >/dev/null; nfua_check $? "install after the clean-up moved the old names away"
[ ! -e "$HOME/.local/bin/$OLD" ] && [ ! -e "$HOME/.local/share/applications/$OLD.desktop" ]; nfua_check $? "install does not bring the old names back"
mkdir -p "$W/emptyroot"
NFUA_ACCOUNTS_ROOT="$W/emptyroot" python3 install.py --status | python3 -c 'import json,sys; d=json.load(sys.stdin); sys.exit(0 if d["user"] and "missing" not in d["user"].values() else 1)'
nfua_check $? "--status: nothing missing (the moved old names are no problem)"
python3 -c 'import json,os,sys; h=os.path.expanduser("~/.local"); f=json.load(open(sys.argv[1]))["files"]; sys.exit(1 if {h+"/bin/"+sys.argv[2], h+"/share/applications/"+sys.argv[2]+".desktop"} & set(f) else 0)' "$HOME/.config/nfua/accounts/install-state.json" "$OLD"
nfua_check $? "the install state forgot the moved old names"
[ ! -e "$HOME/.local/share/applications/$OLD-netplwiz.desktop" ] && [ ! -e "$HOME/.local/share/applications/$OLD-lusrmgr.desktop" ]
nfua_check $? "the old netplwiz / lusrmgr entries are gone (no caller)"
[ ! -e "$HOME/.local/share/icons/hicolor/48x48/apps/$OLD.png" ] && [ -f "$HOME/.local/share/icons/hicolor/48x48/apps/nfua-accounts.png" ]
nfua_check $? "old icon names removed, new ones there"
[ -f "$HOME/.local/share/applications/$OLD-mine.desktop" ]; nfua_check $? "a file the old install did not make is left alone"
grep -q '"theme": "light"' "$HOME/.config/nfua/accounts/settings.json"; nfua_check $? "settings copied to ~/.config/nfua/accounts"
[ -f "$HOME/.config/nfua/accounts/journal.json" ]; nfua_check $? "the change journal came along"
[ ! -e "$HOME/.config/$OLD" ] && ls -d "$HOME/.config/$OLD".migrated-* >/dev/null 2>&1; nfua_check $? "the old settings folder renamed to <old>.migrated-<date>"
[ -f "$HOME/.local/share/nfua/accounts/install-root.json" ]; nfua_check $? "the helper manifest copied to ~/.local/share/nfua/accounts"
python3 install.py >/dev/null; nfua_check $? "a second install works"
python3 install.py --undo >/dev/null; nfua_check $? "undo after the install over the old names"
[ -d "$HOME/.config/$OLD" ] && ! ls -d "$HOME/.config/$OLD".migrated-* >/dev/null 2>&1; nfua_check $? "undo gave the old settings folder its name back"
grep -q '"theme": "light"' "$HOME/.config/$OLD/settings.json"; nfua_check $? "... with its settings"
for f in bin/nfua-accounts "bin/$OLD" share/applications/nfua-accounts.desktop "share/applications/$OLD.desktop" \
         share/applications/nfua-accounts-netplwiz.desktop share/icons/hicolor/48x48/apps/nfua-accounts.png; do
    [ ! -e "$HOME/.local/$f" ] || { echo "left: $f"; false; }
done
nfua_check $? "undo removed what the installs put there (old and new names)"
[ -f "$HOME/.local/share/applications/$OLD-mine.desktop" ]; nfua_check $? "... and still not the file it did not make"
rm -f "$HOME/.local/share/applications/$OLD-mine.desktop"
# the helper, into a fake root (no sudo)
export NFUA_ACCOUNTS_ROOT="$W/fakeroot"
mkdir -p "$NFUA_ACCOUNTS_ROOT"
python3 install.py --helper --dry-run | grep -q "would write /usr/local/libexec/nfua-accounts/nfua-accounts-helper"
nfua_check $? "--helper --dry-run lists the root-owned copy"
[ ! -e "$NFUA_ACCOUNTS_ROOT/usr/local/libexec/nfua-accounts/nfua-accounts-helper" ]; nfua_check $? "dry run wrote nothing"
python3 install.py --helper >/dev/null; nfua_check $? "--helper into the fake root"
for f in usr/local/libexec/nfua-accounts/nfua-accounts-helper usr/local/libexec/nfua-accounts/automation.txt \
         usr/share/dbus-1/system-services/io.github.nfuaos.Accounts1.service \
         etc/dbus-1/system.d/io.github.nfuaos.Accounts1.conf usr/share/polkit-1/actions/io.github.nfuaos.accounts.policy; do
    [ -f "$NFUA_ACCOUNTS_ROOT/$f" ]; nfua_check $? "helper file /$f"
done
[ -x "$NFUA_ACCOUNTS_ROOT/usr/local/libexec/nfua-accounts/nfua-accounts-helper" ]; nfua_check $? "helper copy is executable"
cmp -s helper/accounts_helper.py "$NFUA_ACCOUNTS_ROOT/usr/local/libexec/nfua-accounts/nfua-accounts-helper"; nfua_check $? "helper copy = repo file"
cmp -s "$NFUA_COMMON/nfua_common/data/automation.txt" "$NFUA_ACCOUNTS_ROOT/usr/local/libexec/nfua-accounts/automation.txt"; nfua_check $? "automation.txt copy = library data file"
[ -d "$NFUA_ACCOUNTS_ROOT/var/lib/nfua-accounts" ]; nfua_check $? "state folder made"
python3 install.py --status | python3 -c 'import json,sys; d=json.load(sys.stdin); sys.exit(0 if d["helper"] and d["helper_current"] else 1)'
nfua_check $? "--status: helper installed and current"
echo "# changed" >> "$NFUA_ACCOUNTS_ROOT/usr/local/libexec/nfua-accounts/nfua-accounts-helper"
python3 install.py --status | grep -q "older than the repo copy"; nfua_check $? "--status notices an outdated copy"
echo "{}" > "$NFUA_ACCOUNTS_ROOT/var/lib/nfua-accounts/descriptions.json"
python3 install.py --undo-helper >/dev/null; nfua_check $? "--undo-helper"
[ ! -e "$NFUA_ACCOUNTS_ROOT/usr/local/libexec/nfua-accounts/nfua-accounts-helper" ] && \
    [ ! -e "$NFUA_ACCOUNTS_ROOT/usr/local/libexec/nfua-accounts/automation.txt" ] && \
    [ ! -e "$NFUA_ACCOUNTS_ROOT/etc/dbus-1/system.d/io.github.nfuaos.Accounts1.conf" ] && [ ! -d "$NFUA_ACCOUNTS_ROOT/var/lib/nfua-accounts" ]
nfua_check $? "undo removed the helper files and the state folder"
ls "$HOME"/.local/share/nfua/accounts/removed-state-*/descriptions.json >/dev/null 2>&1; nfua_check $? "a copy of the state was kept"
unset NFUA_ACCOUNTS_ROOT
# the root rename (phase 4 wave 3), in a fake root that holds the live state from before it
RR="$W/renameroot"; mkdir -p "$RR"
out=$(python3 tests/old_root.py build "$RR" --with-state); nfua_check $? "a copy of the live old-name root state (+ stand-in descriptions / log)" "$out"
O=$(python3 -c 'import sys; sys.path.insert(0, "tests"); import old_root; print(old_root.OLD + ".Accounts1")')   # the old bus name (stand-in files only)
cp "$RR/usr/share/polkit-1/actions/${O%.*}.accounts.policy" "$W/rr-old-policy"
python3 tests/old_root.py tree "$RR" "$W/rr-before.json"
OA=$(python3 -c 'import wire; print(wire.old_names()[0])')               # the old app name
out=$(NFUA_ACCOUNTS_ROOT="$RR" python3 install.py --helper 2>&1); [ $? != 0 ] && echo "$out" | grep -q -- "--root-rename"
nfua_check $? "--helper over the old names: refused, points to --root-rename" "$out"
out=$(NFUA_ACCOUNTS_ROOT="$RR" python3 install.py --helper --dry-run 2>&1); [ $? = 0 ] && echo "$out" | grep -q "would refuse"
nfua_check $? "... its --dry-run says it would refuse" "$out"
out=$(NFUA_ACCOUNTS_ROOT="$RR" python3 install.py --root-rename --dry-run 2>&1); rc=$?
[ $rc = 0 ] && echo "$out" | grep -q "would write /usr/local/libexec/nfua-accounts/nfua-accounts-helper"
nfua_check $? "--root-rename --dry-run as a real subprocess lists the steps (rc $rc)" "$out"
python3 tests/old_root.py tree "$RR" "$W/rr-dry.json"; python3 tests/old_root.py compare "$W/rr-before.json" "$W/rr-dry.json"
nfua_check $? "the dry run changed nothing"
out=$(NFUA_ACCOUNTS_ROOT="$RR" python3 install.py --root-rename 2>&1); nfua_check $? "--root-rename" "$out"
for f in usr/local/libexec/nfua-accounts/nfua-accounts-helper:helper/accounts_helper.py \
         usr/share/dbus-1/system-services/io.github.nfuaos.Accounts1.service:system/io.github.nfuaos.Accounts1.service \
         etc/dbus-1/system.d/io.github.nfuaos.Accounts1.conf:system/io.github.nfuaos.Accounts1.conf \
         usr/share/polkit-1/actions/io.github.nfuaos.accounts.policy:system/io.github.nfuaos.accounts.policy; do
    cmp -s "${f#*:}" "$RR/${f%%:*}"; nfua_check $? "rename wrote /${f%%:*} = ${f#*:}"
done
[ -x "$RR/usr/local/libexec/nfua-accounts/nfua-accounts-helper" ]; nfua_check $? "the new helper copy is executable"
[ ! -e "$RR/etc/dbus-1/system.d/$O.conf" ] && [ ! -e "$RR/usr/local/libexec/$OA" ]; nfua_check $? "old bus policy and old helper folder removed"
[ ! -e "$RR/usr/share/polkit-1/actions/${O%.*}.accounts.policy" ] && [ ! -e "$RR/usr/share/dbus-1/system-services/$O.service" ]
nfua_check $? "the old polkit file and the old bus name's activation file removed (old names retired, H-02)"
! grep -rq "$O" "$RR/etc/dbus-1/system.d" "$RR/usr/share/dbus-1/system-services" "$RR/usr/share/polkit-1/actions"
nfua_check $? "no bus or polkit file names the old bus name after the rename"
grep -q '"anna": "Anna"' "$RR/var/lib/nfua-accounts/descriptions.json" && [ -f "$RR/var/lib/nfua-accounts/changes.log" ]
nfua_check $? "the state copied to /var/lib/nfua-accounts"
[ "$(stat -c %a "$RR/var/lib/nfua-accounts")" = 755 ]; nfua_check $? "the new state folder is 0755"
[ ! -e "$RR/var/lib/$OA" ] && ls -d "$RR/var/lib/$OA".migrated-* >/dev/null 2>&1; nfua_check $? "the old state folder renamed <old>.migrated-<date>"
[ "$(grep -c ReloadConfig "$RR/dbus-reload.log")" = 1 ]; nfua_check $? "the system bus reloaded once (stand-in)"
python3 tests/old_root.py tree "$RR" "$W/rr-after.json"
out=$(NFUA_ACCOUNTS_ROOT="$RR" python3 install.py --root-rename 2>&1); echo "$out" | grep -q "nothing to do"; nfua_check $? "a second run: nothing to do" "$out"
python3 tests/old_root.py tree "$RR" "$W/rr-again.json"; cmp -s "$W/rr-after.json" "$W/rr-again.json"; nfua_check $? "... and changed nothing (no reload either)"
NFUA_ACCOUNTS_ROOT="$RR" python3 install.py --status | python3 -c 'import json,sys; d=json.load(sys.stdin); sys.exit(0 if d["helper"] and d["helper_current"] and not d["old_root_names"] else 1)'
nfua_check $? "--status: helper under the new names, no old root names left"
out=$(NFUA_ACCOUNTS_ROOT="$RR" python3 install.py --root-rename --undo 2>&1); nfua_check $? "--root-rename --undo" "$out"
python3 tests/old_root.py tree "$RR" "$W/rr-undone.json"; out=$(python3 tests/old_root.py compare "$W/rr-before.json" "$W/rr-undone.json")
nfua_check $? "undo put back exactly the old state" "$out"
ls -d "$RR/var/lib/nfua-accounts.undone-"* >/dev/null 2>&1; nfua_check $? "the new state folder moved aside, not deleted"
out=$(NFUA_ACCOUNTS_ROOT="$RR" python3 install.py --root-rename --undo 2>&1); echo "$out" | grep -q "nothing to undo"; nfua_check $? "a second undo: nothing to undo" "$out"
NFUA_ACCOUNTS_ROOT="$RR" python3 install.py --root-rename >/dev/null; nfua_check $? "rename again after the undo"
python3 tests/old_root.py tree "$RR" "$W/rr-redo.json"; python3 tests/old_root.py same-new-state "$W/rr-after.json" "$W/rr-redo.json"
nfua_check $? "... gives the same new state"
# a description changed after the rename: --undo carries it back into the old state folder
echo '{"users": {"anna": "Anna B"}, "groups": {}}' > "$RR/var/lib/nfua-accounts/descriptions.json"
echo "2026-11-25T10:00:00 uid=1000 pid=2 SetDescription [] -> done" >> "$RR/var/lib/nfua-accounts/changes.log"
out=$(NFUA_ACCOUNTS_ROOT="$RR" python3 install.py --root-rename --undo 2>&1); nfua_check $? "--root-rename --undo after a change" "$out"
grep -q '"Anna B"' "$RR/var/lib/$OA/descriptions.json" && grep -q SetDescription "$RR/var/lib/$OA/changes.log"
nfua_check $? "undo: the descriptions and log changed since the rename are in the old state folder" "$(cat "$RR/var/lib/$OA/descriptions.json" 2>&1)"
[ ! -e "$RR/var/lib/nfua-accounts" ] && [ ! -e "$RR/usr/local/libexec/nfua-accounts" ] && [ -f "$RR/etc/dbus-1/system.d/$O.conf" ]
nfua_check $? "undo: no new state folder or helper folder, the old bus policy back"
# exactly the live state of this PC (empty state folder as it is here), rename, second run, undo
LR="$W/liveroot"; mkdir -p "$LR"
out=$(python3 tests/old_root.py build "$LR"); nfua_check $? "a byte copy of the live old-name root files" "$out"
for f in "/etc/dbus-1/system.d/$O.conf" "/usr/share/dbus-1/system-services/$O.service" "/usr/share/polkit-1/actions/${O%.*}.accounts.policy" \
         "/usr/local/libexec/$OA/$OA-helper"; do
    if [ -r "$f" ]; then cmp -s "$f" "$LR$f"; nfua_check $? "fixture $f = the live file"; fi
done
python3 tests/old_root.py tree "$LR" "$W/lr-before.json"
out=$(NFUA_ACCOUNTS_ROOT="$LR" python3 install.py --root-rename 2>&1); nfua_check $? "--root-rename over the live copy" "$out"
[ ! -e "$LR/usr/share/dbus-1/system-services/$O.service" ] && [ ! -e "$LR/usr/share/polkit-1/actions/${O%.*}.accounts.policy" ]
nfua_check $? "live copy: the old bus name's activation file and old polkit file removed"
python3 tests/old_root.py tree "$LR" "$W/lr-after.json"
out=$(NFUA_ACCOUNTS_ROOT="$LR" python3 install.py --root-rename 2>&1); python3 tests/old_root.py tree "$LR" "$W/lr-again.json"
echo "$out" | grep -q "nothing to do" && cmp -s "$W/lr-after.json" "$W/lr-again.json"; nfua_check $? "live copy: a second run changes nothing" "$out"
out=$(NFUA_ACCOUNTS_ROOT="$LR" python3 install.py --root-rename --undo 2>&1); nfua_check $? "live copy: --undo" "$out"
python3 tests/old_root.py tree "$LR" "$W/lr-undone.json"; out=$(python3 tests/old_root.py compare "$W/lr-before.json" "$W/lr-undone.json")
nfua_check $? "live copy: undo put back exactly the live state" "$out"
# after the rename the normal --helper / --undo-helper still work (an update of the helper, then removal)
out=$(NFUA_ACCOUNTS_ROOT="$RR" python3 install.py --root-rename 2>&1); nfua_check $? "rename the first fake root again" "$out"
out=$(NFUA_ACCOUNTS_ROOT="$RR" python3 install.py --helper 2>&1); nfua_check $? "--helper after the rename (an update) is not refused" "$out"
out=$(NFUA_ACCOUNTS_ROOT="$RR" python3 install.py --undo-helper 2>&1); nfua_check $? "--undo-helper after the rename" "$out"
[ ! -e "$RR/usr/share/dbus-1/system-services/$O.service" ] && [ ! -e "$RR/usr/local/libexec/nfua-accounts" ] && \
    [ ! -e "$RR/etc/dbus-1/system.d/io.github.nfuaos.Accounts1.conf" ] && [ ! -e "$RR/var/lib/nfua-accounts" ] && \
    [ ! -e "$RR/usr/share/polkit-1/actions/${O%.*}.accounts.policy" ]
nfua_check $? "--undo-helper after the rename removes the new files, the old name's activation file and old polkit ids"
out=$(python3 install.py --root-rename 2>&1); [ $? != 0 ]; nfua_check $? "--root-rename without a fake root inside the harness: refused" "$out"
out=$(python3 install.py --root-rename --undo 2>&1); [ $? != 0 ]; nfua_check $? "--root-rename --undo without a fake root: refused" "$out"
out=$(env -u NFUA_ACCOUNTS_ROOT CLAUDE_CODE_TEST_GATE=1 python3 install.py --root-rename 2>&1); rc=$?
[ $rc != 0 ] && echo "$out" | grep -q "automation session"; nfua_check $? "--root-rename with a CLAUDE* variable and no fake root: refused (rc $rc)" "$out"
out=$(env -u NFUA_ACCOUNTS_ROOT CLAUDE_CODE_TEST_GATE=1 python3 install.py --root-rename --undo 2>&1); rc=$?
[ $rc != 0 ] && echo "$out" | grep -q "automation session"; nfua_check $? "... and its --undo too (rc $rc)" "$out"
out=$(NFUA_ACCOUNTS_ROOT=/ python3 install.py --root-rename 2>&1); [ $? != 0 ]; nfua_check $? "a fake root of / is refused" "$out"
python3 install.py --root-rename --dry-run >/dev/null; nfua_check $? "--root-rename --dry-run on the real system only reads"
python3 install.py --root-rename --bogus >/dev/null 2>&1; [ $? = 2 ]; nfua_check $? "--root-rename with a wrong word: usage"
# the old names retired (H-02): --retire-old-names [--undo] over the one-release state of this PC
RN="$W/retireroot"; mkdir -p "$RN"
out=$(python3 tests/old_root.py renamed "$RN"); nfua_check $? "the live one-release state (renamed, old names kept) in a fake root" "$out"
if echo "$out" | grep -q "from this PC"; then
    for p in /usr/share/dbus-1/system-services/$O.service /usr/share/polkit-1/actions/${O%.*}.accounts.policy \
             /etc/dbus-1/system.d/io.github.nfuaos.Accounts1.conf /usr/local/libexec/nfua-accounts/nfua-accounts-helper; do
        cmp -s "$p" "tests/live-renamed/$(echo "${p#/}" | tr / %)"; nfua_check $? "tests/live-renamed holds the live $p"
    done
fi
grep -q "own=\"$O\"" "$RN/etc/dbus-1/system.d/io.github.nfuaos.Accounts1.conf" && grep -q "^Name=$O$" "$RN/usr/share/dbus-1/system-services/$O.service"
nfua_check $? "... the bus policy allows the old name and its activation file is there"
python3 tests/old_root.py tree "$RN" "$W/rn-before.json"
NFUA_ACCOUNTS_ROOT="$RN" python3 install.py --status | python3 -c 'import json,sys; d=json.load(sys.stdin); sys.exit(0 if not d["old_root_names"] and len(d["old_names_left"]) == 2 and "retire-old-names" in d["note"] else 1)'
nfua_check $? "--status lists the two old names left and points to --retire-old-names"
out=$(NFUA_ACCOUNTS_ROOT="$RN" python3 install.py --helper 2>&1); [ $? != 0 ] && echo "$out" | grep -q -- "--retire-old-names"
nfua_check $? "--helper over the one-release state: refused, points to --retire-old-names" "$out"
out=$(NFUA_ACCOUNTS_ROOT="$RN" python3 install.py --retire-old-names --dry-run 2>&1); rc=$?
[ $rc = 0 ] && echo "$out" | grep -q "would remove /usr/share/dbus-1/system-services/$O.service" && \
    echo "$out" | grep -q "would remove /usr/share/polkit-1/actions/${O%.*}.accounts.policy" && \
    echo "$out" | grep -q "would write /usr/local/libexec/nfua-accounts/nfua-accounts-helper"
nfua_check $? "--retire-old-names --dry-run lists the removals and the refreshed helper (rc $rc)" "$out"
python3 tests/old_root.py tree "$RN" "$W/rn-dry.json"; cmp -s "$W/rn-before.json" "$W/rn-dry.json"; nfua_check $? "... and changed nothing"
out=$(NFUA_ACCOUNTS_ROOT="$RN" python3 install.py --retire-old-names 2>&1); nfua_check $? "--retire-old-names" "$out"
[ ! -e "$RN/usr/share/dbus-1/system-services/$O.service" ] && [ ! -e "$RN/usr/share/polkit-1/actions/${O%.*}.accounts.policy" ] && \
    [ ! -e "$RN/etc/dbus-1/system.d/$O.conf" ]
nfua_check $? "the old activation file, old polkit file (and no old system.d file) are gone"
for f in usr/local/libexec/nfua-accounts/nfua-accounts-helper:helper/accounts_helper.py \
         usr/share/dbus-1/system-services/io.github.nfuaos.Accounts1.service:system/io.github.nfuaos.Accounts1.service \
         etc/dbus-1/system.d/io.github.nfuaos.Accounts1.conf:system/io.github.nfuaos.Accounts1.conf \
         usr/share/polkit-1/actions/io.github.nfuaos.accounts.policy:system/io.github.nfuaos.accounts.policy; do
    cmp -s "${f#*:}" "$RN/${f%%:*}"; nfua_check $? "retire: /${f%%:*} = ${f#*:}"
done
[ "$(stat -c %a "$RN/usr/local/libexec/nfua-accounts/nfua-accounts-helper")" = 755 ]; nfua_check $? "the refreshed helper copy is 0755"
! grep -rq "$O" "$RN/etc" "$RN/usr"; nfua_check $? "no installed file names the old bus name any more"
B="$RN/var/backups/nfua-accounts-retire-old-names"
[ "$(stat -c %a "$B")" = 700 ] && [ "$(stat -c %a "$B/record.json")" = 600 ]; nfua_check $? "backup folder 0700, record 0600"
python3 - "$RN" "$W/rn-before.json" "$O" <<'PY'
import hashlib, json, os, sys
root, before, old = sys.argv[1], json.load(open(sys.argv[2])), sys.argv[3]
B = root + "/var/backups/nfua-accounts-retire-old-names"
rec = json.load(open(B + "/record.json"))
want = {"/usr/share/dbus-1/system-services/%s.service" % old, "/usr/share/polkit-1/actions/%s.accounts.policy" % old.rsplit(".", 1)[0],
        "/usr/local/libexec/nfua-accounts/nfua-accounts-helper", "/etc/dbus-1/system.d/io.github.nfuaos.Accounts1.conf"}
assert want <= set(rec["before"]), sorted(rec["before"])
for p, b in rec["before"].items():
    if b["kind"] != "file":
        continue
    data = open(os.path.join(B, rec["backup"], b["name"]), "rb").read()
    assert hashlib.sha256(data).hexdigest() == before[p.lstrip("/")][2], p
    assert os.stat(os.path.join(B, rec["backup"], b["name"])).st_mode & 0o777 == 0o600, p
PY
nfua_check $? "every replaced or removed file is backed up byte for byte (0600) and recorded"
[ "$(grep -c ReloadConfig "$RN/dbus-reload.log")" = 1 ]; nfua_check $? "the system bus reloaded once (stand-in)"
python3 tests/old_root.py tree "$RN" "$W/rn-after.json"
out=$(NFUA_ACCOUNTS_ROOT="$RN" python3 install.py --retire-old-names 2>&1); echo "$out" | grep -q "nothing to do"; nfua_check $? "a second run: nothing to do" "$out"
python3 tests/old_root.py tree "$RN" "$W/rn-again.json"; cmp -s "$W/rn-after.json" "$W/rn-again.json"; nfua_check $? "... and changed nothing (no reload either)"
NFUA_ACCOUNTS_ROOT="$RN" python3 install.py --status | python3 -c 'import json,sys; d=json.load(sys.stdin); sys.exit(0 if d["helper"] and d["helper_current"] and not d["old_names_left"] and d["old_names_retired"] and "note" not in d else 1)'
nfua_check $? "--status: helper current, no old name left, retired"
# the user's --status on the live PC cannot read the record (root's 0700 folder): it must still tell the truth
chmod 000 "$B"
NFUA_ACCOUNTS_ROOT="$RN" python3 install.py --status | python3 -c 'import json,sys; d=json.load(sys.stdin); sys.exit(0 if d["old_names_retired"] and "note" not in d else 1)'
nfua_check $? "--status with the record unreadable (as the user sees root's folder): still retired"
cp "tests/live-renamed/usr%share%dbus-1%system-services%$O.service" "$RN/usr/share/dbus-1/system-services/$O.service"
NFUA_ACCOUNTS_ROOT="$RN" python3 install.py --status | python3 -c 'import json,sys; d=json.load(sys.stdin); sys.exit(0 if not d["old_names_retired"] and d["old_names_left"] else 1)'
nfua_check $? "... an old activation file back: not retired, listed as left"
rm -f -- "$RN/usr/share/dbus-1/system-services/$O.service"
printf '%s\n' "# ${O%.*}.accounts.manage" >> "$RN/etc/dbus-1/system.d/io.github.nfuaos.Accounts1.conf"
NFUA_ACCOUNTS_ROOT="$RN" python3 install.py --status | python3 -c 'import json,sys; d=json.load(sys.stdin); sys.exit(0 if not d["old_names_retired"] else 1)'
nfua_check $? "... an installed file naming an old id: not retired"
cp system/io.github.nfuaos.Accounts1.conf "$RN/etc/dbus-1/system.d/io.github.nfuaos.Accounts1.conf"
chmod 700 "$B"
out=$(NFUA_ACCOUNTS_ROOT="$RN" python3 install.py --helper 2>&1); nfua_check $? "--helper after the retirement (an update) is not refused" "$out"
python3 tests/old_root.py tree "$RN" "$W/rn-again.json"
out=$(NFUA_ACCOUNTS_ROOT="$RN" python3 install.py --retire-old-names --undo --dry-run 2>&1); rc=$?
python3 tests/old_root.py tree "$RN" "$W/rn-undodry.json"
[ $rc = 0 ] && echo "$out" | grep -q "would put back /usr/share/dbus-1/system-services/$O.service" && cmp -s "$W/rn-again.json" "$W/rn-undodry.json"
nfua_check $? "--retire-old-names --undo --dry-run lists and changes nothing" "$out"
out=$(NFUA_ACCOUNTS_ROOT="$RN" python3 install.py --retire-old-names --undo 2>&1); nfua_check $? "--retire-old-names --undo" "$out"
python3 tests/old_root.py tree "$RN" "$W/rn-undone.json"; out=$(python3 tests/old_root.py compare "$W/rn-before.json" "$W/rn-undone.json")
nfua_check $? "undo put back exactly the one-release state (modes and bytes)" "$out"
ls "$B"/record.undone-*.json >/dev/null 2>&1 && [ ! -e "$B/record.json" ]; nfua_check $? "the record is kept as record.undone-<time>.json"
out=$(NFUA_ACCOUNTS_ROOT="$RN" python3 install.py --retire-old-names --undo 2>&1); echo "$out" | grep -q "nothing to undo"; nfua_check $? "a second undo: nothing to undo" "$out"
NFUA_ACCOUNTS_ROOT="$RN" python3 install.py --retire-old-names >/dev/null; nfua_check $? "retire again after the undo"
python3 tests/old_root.py tree "$RN" "$W/rn-redo.json"; python3 tests/old_root.py same-new-state "$W/rn-after.json" "$W/rn-redo.json"
nfua_check $? "... gives the same retired state"
# a backup that went missing: --undo changes nothing
python3 - "$B" "$W" <<'PY'
import glob, os, sys
b, w = (os.path.realpath(x) for x in sys.argv[1:])
assert b.startswith(w + os.sep)
hits = [p for p in glob.glob(os.path.join(b, "*", "usr__share__polkit-1__actions__*.accounts.policy"))
        if os.path.realpath(p).startswith(b + os.sep)]
assert hits, "no policy backup"
for p in hits:
    os.unlink(p)
PY
nfua_check $? "(test step: one backup file removed)"
python3 tests/old_root.py tree "$RN" "$W/rn-miss0.json"
out=$(NFUA_ACCOUNTS_ROOT="$RN" python3 install.py --retire-old-names --undo 2>&1); rc=$?
python3 tests/old_root.py tree "$RN" "$W/rn-miss1.json"
[ $rc = 1 ] && echo "$out" | grep -q "missing or changed" && cmp -s "$W/rn-miss0.json" "$W/rn-miss1.json"
nfua_check $? "--undo with a backup missing: refused, nothing changed (rc $rc)" "$out"
# the whole chain on a fresh fake root: the old-name install, this version's rename + the one-release
# extras the rename of 2026-11-25 left; retire; the rename's undo waits for the retirement's undo; both
# undos give the state from before the rename
RR="$W/chainroot"; mkdir -p "$RR"
python3 tests/old_root.py build "$RR" --with-state >/dev/null
python3 tests/old_root.py tree "$RR" "$W/rr-before.json"
out=$(NFUA_ACCOUNTS_ROOT="$RR" python3 install.py --root-rename 2>&1); nfua_check $? "chain: --root-rename" "$out"
cp "$W/rr-old-policy" "$RR/usr/share/polkit-1/actions/${O%.*}.accounts.policy"
cp "tests/live-renamed/usr%share%dbus-1%system-services%$O.service" "$RR/usr/share/dbus-1/system-services/$O.service"
for f in usr/local/libexec/nfua-accounts/nfua-accounts-helper etc/dbus-1/system.d/io.github.nfuaos.Accounts1.conf; do
    cp "tests/live-renamed/$(echo "$f" | tr / %)" "$RR/$f"
done
chmod 644 "$RR/usr/share/polkit-1/actions/${O%.*}.accounts.policy" "$RR/usr/share/dbus-1/system-services/$O.service"
python3 tests/old_root.py tree "$RR" "$W/rr-chain1.json"
out=$(NFUA_ACCOUNTS_ROOT="$RR" python3 install.py --retire-old-names 2>&1); nfua_check $? "chain: retire after the rename" "$out"
python3 tests/old_root.py tree "$RR" "$W/rr-chain2.json"
out=$(NFUA_ACCOUNTS_ROOT="$RR" python3 install.py --root-rename --undo 2>&1); rc=$?
python3 tests/old_root.py tree "$RR" "$W/rr-chain3.json"
[ $rc != 0 ] && echo "$out" | grep -q -- "--retire-old-names --undo" && cmp -s "$W/rr-chain2.json" "$W/rr-chain3.json"
nfua_check $? "chain: --root-rename --undo while retired is refused, changes nothing (rc $rc)" "$out"
out=$(NFUA_ACCOUNTS_ROOT="$RR" python3 install.py --root-rename 2>&1); echo "$out" | grep -q "nothing to do"
nfua_check $? "chain: --root-rename after the retirement: nothing to do (it brings no old name back)" "$out"
out=$(NFUA_ACCOUNTS_ROOT="$RR" python3 install.py --retire-old-names --undo 2>&1); nfua_check $? "chain: retire --undo" "$out"
python3 tests/old_root.py tree "$RR" "$W/rr-chain4.json"; out=$(python3 tests/old_root.py compare "$W/rr-chain1.json" "$W/rr-chain4.json")
nfua_check $? "chain: the one-release state is back" "$out"
out=$(NFUA_ACCOUNTS_ROOT="$RR" python3 install.py --root-rename --undo 2>&1); nfua_check $? "chain: then --root-rename --undo" "$out"
python3 tests/old_root.py tree "$RR" "$W/rr-chain5.json"; out=$(python3 tests/old_root.py compare "$W/rr-before.json" "$W/rr-chain5.json")
nfua_check $? "chain: the state from before the rename is back exactly" "$out"
# a retirement over an install still under its old names is refused (the rename comes first)
python3 tests/old_root.py tree "$RR" "$W/rr-chain6.json"
out=$(NFUA_ACCOUNTS_ROOT="$RR" python3 install.py --retire-old-names 2>&1); rc=$?
python3 tests/old_root.py tree "$RR" "$W/rr-chain7.json"
[ $rc = 1 ] && echo "$out" | grep -q -- "--root-rename" && cmp -s "$W/rr-chain6.json" "$W/rr-chain7.json"
nfua_check $? "--retire-old-names before the rename: refused, points to --root-rename, nothing changed (rc $rc)" "$out"
NFUA_ACCOUNTS_ROOT="$RR" python3 install.py --retire-old-names --dry-run | grep -q "would refuse"; nfua_check $? "... its dry run says it would refuse"
mkdir -p "$W/emptyroot2"
out=$(NFUA_ACCOUNTS_ROOT="$W/emptyroot2" python3 install.py --retire-old-names 2>&1); rc=$?
[ $rc = 1 ] && echo "$out" | grep -q "not installed" && [ -z "$(ls -A "$W/emptyroot2")" ]
nfua_check $? "--retire-old-names with no helper installed: refused (rc $rc), nothing written" "$out"
# the gates
out=$(python3 install.py --retire-old-names 2>&1); [ $? = 2 ] && echo "$out" | grep -q "test harness"; nfua_check $? "--retire-old-names without a fake root inside the harness: refused (exit 2)" "$out"
out=$(python3 install.py --retire-old-names --undo 2>&1); [ $? = 2 ]; nfua_check $? "... and its --undo" "$out"
out=$(env -u NFUA_ACCOUNTS_ROOT HOME="$REAL_HOME" CLAUDE_CODE_TEST_GATE=1 python3 install.py --retire-old-names 2>&1); rc=$?
[ $rc = 3 ] && echo "$out" | grep -q "automation session"; nfua_check $? "--retire-old-names from an automation session (the library's guard): refused, exit 3 (rc $rc)" "$out"
out=$(env -u NFUA_ACCOUNTS_ROOT CLAUDE_CODE_TEST_GATE=1 python3 install.py --retire-old-names --undo 2>&1); rc=$?
[ $rc != 0 ] && echo "$out" | grep -q "automation session"; nfua_check $? "... with a test HOME too (its own gate; rc $rc)" "$out"
out=$(env -u NFUA_HARNESS -u NFUA_HIDDEN_DISPLAY -u NFUA_COMMON_HIDDEN -u NFUA_COMMON_RESTART_TEST -u NFUA_ACCOUNTS_ROOT \
      -u W10_HARNESS -u W10_HIDDEN_DISPLAY -u WIN10COMMON_HIDDEN -u WIN10COMMON_RESTART_TEST \
      python3 install.py --retire-old-names 2>&1); rc=$?
[ $rc = 2 ] && echo "$out" | grep -q "run it as root: sudo -n python3 .*--retire-old-names"; nfua_check $? "not root: refused with the command to run (rc $rc)" "$out"
out=$(NFUA_ACCOUNTS_ROOT=/ python3 install.py --retire-old-names 2>&1); [ $? = 2 ]; nfua_check $? "a fake root of / is refused" "$out"
# the parent walk (as root on the real root): a CLAUDE* / harness variable in any parent refuses; an
# unreadable parent refuses (fail closed); a clean chain passes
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
# agent_ancestor_problem: non-root walk catches stripped env when an ancestor has agent markers, fails closed on bad pid/cycle/ppid<=0
proc(50, 1, [b"PATH=/bin"]); assert I.agent_ancestor_problem(P, 50) is None
proc(51, 50, [b"ANTIGRAVITY_AGENT=1"]); assert "ANTIGRAVITY_AGENT" in I.agent_ancestor_problem(P, 51)
proc(52, 50, [b"AGY_ACCOUNT=x"]); assert "AGY_ACCOUNT" in I.agent_ancestor_problem(P, 52)
assert "invalid" in I.agent_ancestor_problem(P, 0) and "invalid" in I.agent_ancestor_problem(P, -5)
assert "loops" in I.agent_ancestor_problem(P, 40)
assert "invalid parent pid 0" in I.agent_ancestor_problem(P, 42)
# root_refusal / root_run / root_write enforce agent_ancestor_problem even when own env is clean
I.FAKE_ROOT = ""
I.in_harness = lambda: []
I.os.path.expanduser = lambda _: I.real_home()
I.agent_ancestor_problem = lambda *a, **k: "parent 10 (node) has ANTIGRAVITY_AGENT"
for k in [k for k in os.environ if k.startswith(("CLAUDE", "ANTIGRAVITY_", "AGY_"))]:
    del os.environ[k]
assert "automation session" in (I.root_refusal(frozenset()) or "")
for fn in (lambda: I.root_run(["true"], False), lambda: I.root_write("/etc/x", b"1", 0o644, False)):
    try:
        fn(); assert False
    except SystemExit as e:
        assert "automation session" in str(e)
I.FAKE_ROOT = ""; I.os.geteuid = lambda: 0
for k in [k for k in os.environ if k.startswith(("CLAUDE", "ANTIGRAVITY_", "AGY_")) or k in I.HARNESS_MARKERS]:
    del os.environ[k]
I.in_harness = lambda: []
I.gated_parent = lambda *a: 4242
# the library guard (0.2.32+) walks the REAL parents when euid is 0: stub it, this checks the app's own walk
I.automation.refuse = lambda *a, **k: None
r = I.retire_refusal(frozenset())
assert r and "process 4242" in r, r
PY
nfua_check $? "the parent walk: CLAUDE* / harness in a parent or an unreadable parent refuses, a clean chain passes; retire_refusal uses it as root"
# --root-rename gets the same gates (audit H-3 / wave B0 H2): the library's automation-session guard and the
# parent walk as root. Stand-ins only: root_rename / root_rename_undo are replaced by recorders.
python3 - <<'PY'
import os, sys
sys.path.insert(0, ".")
import install as I
I.FAKE_ROOT = ""; I.os.geteuid = lambda: 0
for k in [k for k in os.environ if k.startswith(("CLAUDE", "ANTIGRAVITY_", "AGY_")) or k in I.HARNESS_MARKERS]:
    del os.environ[k]
I.in_harness = lambda: []
ran, guarded = [], []
I.root_rename = lambda opts: ran.append("rename") or True
I.root_rename_undo = lambda opts: ran.append("undo") or True
I.automation.refuse = lambda app, *a, **k: guarded.append(app)
I.gated_parent = lambda *a: 4242                     # an automation session or harness up the parent chain
for argv in (["--root-rename"], ["--root-rename", "--undo"]):
    rc = I.main(argv)
    assert rc == 2 and ran == [], (argv, rc, ran)
assert guarded == ["install.py --root-rename"] * 2, guarded
r = I.root_step_refusal(frozenset(), "--root-rename")
assert r and "process 4242" in r and "--root-rename" in r, r
I.gated_parent = lambda *a: None                      # a clean chain: the step runs
assert I.main(["--root-rename"]) == 0 and ran == ["rename"], ran
def refuse(app, *a, **k):
    raise SystemExit(3)
I.automation.refuse = refuse
try:
    I.main(["--root-rename", "--undo"]); rc = None
except SystemExit as e:
    rc = e.code
assert rc == 3 and ran == ["rename"], (rc, ran)
assert I.main(["--root-rename", "--dry-run"]) == 0 and ran == ["rename", "rename"], ran   # a dry run only reads
PY
nfua_check $? "--root-rename (and --undo): the library's automation guard (exit 3) and the parent walk as root (exit 2) refuse before anything runs; a clean chain and --dry-run pass"
out=$(env -u NFUA_ACCOUNTS_ROOT HOME="$REAL_HOME" CLAUDE_CODE_TEST_GATE=1 python3 install.py --root-rename 2>&1); rc=$?
[ $rc = 3 ] && echo "$out" | grep -q "automation session"; nfua_check $? "--root-rename from an automation session (the library's guard): refused, exit 3 (rc $rc)" "$out"
python3 install.py --retire-old-names --dry-run >/dev/null; nfua_check $? "--retire-old-names --dry-run on the real system only reads"
python3 install.py --retire-old-names --undo --dry-run >/dev/null; nfua_check $? "... and its --undo --dry-run"
python3 install.py --retire-old-names --bogus >/dev/null 2>&1; [ $? = 2 ]; nfua_check $? "--retire-old-names with a wrong word: usage"
# the guards themselves, without a fake root (the trap catches any sudo that would slip through)
out=$(python3 install.py --helper 2>&1); rc=$?
[ $rc != 0 ] && echo "$out" | grep -q "inside a test harness"; nfua_check $? "--helper without a fake root inside the harness: refused" "$out"
out=$(python3 install.py --undo-helper 2>&1); rc=$?
[ $rc != 0 ] && echo "$out" | grep -q "inside a test harness"; nfua_check $? "--undo-helper without a fake root inside the harness: refused" "$out"
CLAUDE_X=1 python3 install.py --helper >/dev/null 2>&1; [ $? != 0 ]; nfua_check $? "--helper refuses under a CLAUDE* variable"
ANTIGRAVITY_AGENT=1 python3 install.py --helper >/dev/null 2>&1; [ $? != 0 ]; nfua_check $? "--helper refuses under ANTIGRAVITY_AGENT"
AGY_ACCOUNT=x python3 install.py --helper >/dev/null 2>&1; [ $? != 0 ]; nfua_check $? "--helper refuses under AGY_ACCOUNT"
NFUA_ACCOUNTS_ROOT=/ python3 install.py --undo-helper >/dev/null 2>&1; [ $? != 0 ]; nfua_check $? "a fake root of / is refused"
NFUA_ACCOUNTS_ROOT=relative/dir python3 install.py --helper >/dev/null 2>&1; [ $? != 0 ]; nfua_check $? "a relative fake root is refused"
out=$(HOME="$REAL_HOME" python3 install.py --undo 2>&1); rc=$?
[ $rc != 0 ] && echo "$out" | grep -q "real HOME"; nfua_check $? "the user part refuses the real HOME inside the harness" "$out"
out=$(HOME="$REAL_HOME" python3 install.py --undo-helper 2>&1); [ $? != 0 ]; nfua_check $? "--undo-helper with the real HOME inside the harness: refused"
out=$(python3 install.py --helper --dry-run 2>&1); rc=$?
[ $rc = 0 ] && echo "$out" | grep -qE "would write|would refuse: "
nfua_check $? "--helper --dry-run still works on the real system (prints only; before the rename it points to --root-rename)" "$out"
[ ! -e "$W/nosudo/called" ]; nfua_check $? "the sudo trap was never reached" "$(cat "$W/nosudo/called" 2>/dev/null)"
# 3. the real system files are exactly as before
out=$(python3 tests/realsys.py compare "$W/realsys-before.json"); nfua_count "$out"
nfua_summary
