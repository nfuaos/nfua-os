#!/bin/bash
# The installer inside nfua_hidden (throwaway HOME): user part, helper part into a fake root, status, undo,
# and the refusals: never real sudo inside the harness, never from a CLAUDE* environment.
cd "$(dirname "$(realpath "$0")")/.." || exit 2
. "$NFUA_COMMON/nfua_common/testing/hidden.sh"
NFUA_PASSED=0; NFUA_FAILED=0
FR=$(mktemp -d "$HOME/fakeroot-XXXXXX")
real_helper_before=$(ls -la /usr/local/libexec/nfua-install 2>&1 | md5sum)

out=$(env -u NFUA_COMMON -u PYTHONPATH python3 install.py --status 2>&1); nfua_check $? "install.py finds the library without NFUA_COMMON" "$out"
out=$(env -u NFUA_COMMON -u PYTHONPATH python3 run.py --version 2>&1); [ "$out" = "0.2.0" ]; nfua_check $? "run.py finds the library without NFUA_COMMON" "$out"
env -u NFUA_COMMON -u PYTHONPATH python3 install.py >/dev/null 2>&1; nfua_check $? "install.py (user part) exits 0 without NFUA_COMMON"
[ -x "$HOME/.local/bin/nfua-install" ]; nfua_check $? "launcher in the sandbox's ~/.local/bin"
grep -q "NFUA_COMMON=" "$HOME/.local/bin/nfua-install"; nfua_check $? "the launcher names the library"
[ -f "$HOME/.local/share/applications/nfua-install.desktop" ]; nfua_check $? "menu entry"
grep -q "^Name=App Installer" "$HOME/.local/share/applications/nfua-install.desktop"; nfua_check $? "named App Installer"
ls "$HOME"/.local/share/icons/hicolor/*/apps/nfua-install.png >/dev/null 2>&1; nfua_check $? "icons drawn from the slot"
for z in 16 24 32 48 64 128 256; do cmp -s "$HOME/.local/share/icons/hicolor/${z}x${z}/apps/nfua-install.png" "icons/app/png-full/app-installer_${z}.png" || { echo "icon $z differs"; false; } ; done 2>&1 | grep -q differs; [ $? -ne 0 ]; nfua_check $? "the installed menu icons are the user's pictures, byte for byte, at every size"
out=$("$HOME/.local/bin/nfua-install" --version 2>&1); [ "$out" = "0.2.0" ]; nfua_check $? "the launcher runs" "$out"

! ls "$HOME"/.config/autostart/*nfua-install* >/dev/null 2>&1; nfua_check $? "no autostart: nothing runs in the background"
! ls "$HOME"/.config/systemd/user/*nfua-install* >/dev/null 2>&1; nfua_check $? "no systemd unit or timer"
grep -q "^Categories=System;PackageManager;" "$HOME/.local/share/applications/nfua-install.desktop"; nfua_check $? "menu category"
D="$HOME/.local/share/applications/nfua-install.desktop"
grep -q "^MimeType=.*application/vnd.debian.binary-package;.*application/vnd.appimage;" "$D" && grep -q "^Exec=.* %f$" "$D"
nfua_check $? "the menu entry takes .deb files and AppImages (%f)"
! [ -e "$HOME/.config/mimeapps.list" ] || ! grep -q nfua-install "$HOME/.config/mimeapps.list"; nfua_check $? "a plain install does not change mimeapps.list"
mkdir -p "$HOME/.config"; printf '[Default Applications]\napplication/vnd.appimage=other-runner.desktop\ntext/plain=editor.desktop\n' > "$HOME/.config/mimeapps.list"
python3 install.py --default-opener >/dev/null 2>&1; nfua_check $? "--default-opener"
[ "$(XDG_CONFIG_HOME=$HOME/.config xdg-mime query default application/vnd.debian.binary-package 2>/dev/null)" = "nfua-install.desktop" ] || grep -q "^application/vnd.debian.binary-package=nfua-install.desktop" "$HOME/.config/mimeapps.list"
nfua_check $? ".deb files open with App Installer"
python3 install.py --status | grep -q '"default_opener": true'; nfua_check $? "--status says so"
python3 install.py --default-opener >/dev/null 2>&1
grep -q "^text/plain=editor.desktop" "$HOME/.config/mimeapps.list"; nfua_check $? "other defaults untouched"

out=$(python3 install.py --helper 2>&1); rc=$?
[ "$rc" = 2 ] && echo "$out" | grep -q "test harness"; nfua_check $? "--helper without a fake root is refused in the harness" "$rc $out"
out=$(CLAUDE_X=1 python3 install.py --helper 2>&1); [ $? = 2 ]; nfua_check $? "--helper is refused with CLAUDE*" "$out"
out=$(ANTIGRAVITY_AGENT=1 python3 install.py --helper 2>&1); [ $? = 2 ]; nfua_check $? "--helper is refused with ANTIGRAVITY_*" "$out"
out=$(AGY_SESSION=1 python3 install.py --helper 2>&1); [ $? = 2 ]; nfua_check $? "--helper is refused with AGY_*" "$out"

NFUA_INSTALL_INSTALL_ROOT=$FR python3 install.py --helper >/dev/null 2>&1; nfua_check $? "--helper into the fake root"
for f in usr/local/libexec/nfua-install/nfua-install-helper usr/local/libexec/nfua-install/nfua_install/names.py \
         usr/local/libexec/nfua-install/nfua_install/aptplan.py usr/share/dbus-1/system-services/io.github.nfuaos.Install1.service \
         etc/dbus-1/system.d/io.github.nfuaos.Install1.conf usr/share/polkit-1/actions/io.github.nfuaos.install.policy; do
    [ -f "$FR/$f" ]; nfua_check $? "installed: /$f"
done
! [ -e "$FR/usr/local/libexec/nfua-install/nfua_install/ui" ]; nfua_check $? "no window code goes to root"
[ "$(ls "$FR/usr/local/libexec/nfua-install/nfua_install" | tr '\n' ' ')" = "__init__.py aptplan.py aptread.py autocfg.py debfile.py locales.py names.py rollback.py " ]
nfua_check $? "root gets exactly names, aptplan, aptread, autocfg, debfile, locales and rollback" "$(ls "$FR/usr/local/libexec/nfua-install/nfua_install")"
[ -f "$FR/etc/systemd/system/nfua-update.timer" ] && [ -f "$FR/etc/systemd/system/nfua-update.service" ]
nfua_check $? "the automatic-updates timer and service are installed"
! ls -d "$FR"/etc/systemd/system/*.wants 2>/dev/null | grep -q . && ! [ -e "$FR/etc/nfua-install/auto.json" ]
nfua_check $? "... but not enabled, and no settings: automatic updates stay off"
out=$(cd / && python3 -I "$FR/usr/local/libexec/nfua-install/nfua-install-helper" 2>&1); [ $? = 2 ] && echo "$out" | grep -q "runs as root"
nfua_check $? "the installed helper loads its own copy and refuses to run as a user" "$out"
st=$(NFUA_INSTALL_INSTALL_ROOT=$FR python3 install.py --status); echo "$st" | grep -q '"current"' && ! echo "$st" | grep -q missing
nfua_check $? "--status: every root file current"
NFUA_INSTALL_INSTALL_ROOT=$FR python3 install.py --undo >/dev/null 2>&1; nfua_check $? "--undo"
mkdir -p "$FR/etc/nfua-install" "$FR/etc/systemd/system/nfua-update.timer.d" "$FR/var/lib/nfua-install/rollback/20261119-120000"
echo '{}' > "$FR/etc/nfua-install/auto.json"; echo x > "$FR/var/lib/nfua-install/rollback/20261119-120000/big.deb"
echo log > "$FR/var/lib/nfua-install/changes.log"
NFUA_INSTALL_INSTALL_ROOT=$FR python3 install.py --helper >/dev/null 2>&1
NFUA_INSTALL_INSTALL_ROOT=$FR python3 install.py --undo >/dev/null 2>&1
! [ -e "$FR/usr/local/libexec/nfua-install" ] && ! [ -e "$FR/etc/dbus-1/system.d/io.github.nfuaos.Install1.conf" ]
nfua_check $? "--undo removed the root files"
! [ -e "$FR/etc/systemd/system/nfua-update.timer" ] && ! [ -e "$FR/etc/systemd/system/nfua-update.timer.d" ] && ! [ -e "$FR/etc/nfua-install" ]
nfua_check $? "--undo removed the timer, its schedule and the automatic-updates settings"
kept=$(ls -td "$HOME"/.local/share/nfua-install/removed-state-* 2>/dev/null | head -1)
[ -f "$kept/changes.log" ] && ! [ -e "$kept/rollback" ]
nfua_check $? "--undo keeps a copy of the logs, not the kept .debs" "$kept"
! [ -e "$HOME/.local/bin/nfua-install" ]; nfua_check $? "--undo removed the launcher"
grep -q "^application/vnd.appimage=other-runner.desktop" "$HOME/.config/mimeapps.list" && ! grep -q nfua-install "$HOME/.config/mimeapps.list"
nfua_check $? "--undo gave the file types back (the earlier AppImage choice, twice installed)" "$(cat "$HOME/.config/mimeapps.list")"
# ---- never as root (a private user namespace gives uid 0; the fake root is set so nothing real could change)
REC="$HOME/.local/share/nfua-install/install-root.json"
FR2=$(mktemp -d "$HOME/fakeroot-XXXXXX")
if unshare -r true 2>/dev/null; then
    for args in "--helper" "--helper --dry-run" "--undo" "--undo --dry-run" "--status" "" "--default-opener"; do
        out=$(NFUA_INSTALL_INSTALL_ROOT=$FR2 unshare -r python3 install.py $args 2>&1); rc=$?
        [ "$rc" = 2 ] && echo "$out" | grep -q "do not run this under sudo or as root" && ! echo "$out" | grep -q "^Done"
        nfua_check $? "as root, install.py ${args:-(user part)}: refused, exit 2, says to run it as the user" "$rc $out"
    done
    [ -z "$(find "$FR2" -mindepth 1 | head -1)" ] && ! [ -e "$REC" ] && ! [ -e "$HOME/.local/bin/nfua-install" ]
    nfua_check $? "as root: nothing written (fake root empty, no record, no launcher)"
else
    nfua_check 1 "a private user namespace for the root checks (unshare -r)"
fi

# ---- a missing or stale record: --status reports it, --undo removes nothing and says what to do
python3 install.py >/dev/null 2>&1
NFUA_INSTALL_INSTALL_ROOT=$FR2 python3 install.py --helper >/dev/null 2>&1; nfua_check $? "--helper into a second fake root"
st=$(NFUA_INSTALL_INSTALL_ROOT=$FR2 python3 install.py --status)
echo "$st" | grep -q '"state": "matches"' && ! echo "$st" | grep -q '"note"'; nfua_check $? "--status: the record matches" "$st"
mv "$REC" "$REC.saved"
st=$(NFUA_INSTALL_INSTALL_ROOT=$FR2 python3 install.py --status); rc=$?
[ $rc = 0 ] && echo "$st" | grep -q '"state": "missing"' && echo "$st" | grep -q '"helper_installed_by": false' && echo "$st" | grep -q "no record of it"
nfua_check $? "no record: --status says the system part is installed without a record" "$st"
for args in "--undo --dry-run" "--undo"; do
    out=$(NFUA_INSTALL_INSTALL_ROOT=$FR2 python3 install.py $args 2>&1); rc=$?
    [ $rc = 1 ] && echo "$out" | grep -q "NOT done" && echo "$out" | grep -q "no record of it" && echo "$out" | grep -q -- "--helper"
    nfua_check $? "no record: $args exits 1, NOT done, names the fix" "$rc $out"
done
[ -f "$FR2/usr/local/libexec/nfua-install/nfua-install-helper" ] && [ -x "$HOME/.local/bin/nfua-install" ]
nfua_check $? "no record: --undo removed nothing (system part and launcher still there)"
mv "$REC.saved" "$REC"
echo "# changed by someone else" >> "$FR2/usr/local/libexec/nfua-install/nfua_install/debfile.py"
rm "$FR2/usr/share/polkit-1/actions/io.github.nfuaos.install.policy"
python3 - "$REC" <<'PY'
import json, sys
m = json.load(open(sys.argv[1])); m["files"].pop("/etc/systemd/system/nfua-update.timer"); json.dump(m, open(sys.argv[1], "w"))
PY
st=$(NFUA_INSTALL_INSTALL_ROOT=$FR2 python3 install.py --status)
python3 -c "
import json, sys; r = json.loads(sys.argv[1])['record']
ok = (r['state'] == 'stale' and r['changed'] == ['/usr/local/libexec/nfua-install/nfua_install/debfile.py'] and
      r['gone'] == ['/usr/share/polkit-1/actions/io.github.nfuaos.install.policy'] and
      r['unrecorded'] == ['/etc/systemd/system/nfua-update.timer'])
sys.exit(0 if ok else 1)" "$st" && echo "$st" | grep -q '"note"'
nfua_check $? "stale record: --status lists the changed, gone and unrecorded files" "$st"
for args in "--undo --dry-run" "--undo"; do
    out=$(NFUA_INSTALL_INSTALL_ROOT=$FR2 python3 install.py $args 2>&1); rc=$?
    [ $rc = 1 ] && echo "$out" | grep -q "NOT done" && echo "$out" | grep -q "does not match what is installed" && echo "$out" | grep -q "debfile.py"
    nfua_check $? "stale record: $args exits 1, NOT done, names the files" "$rc $out"
done
[ -f "$FR2/usr/local/libexec/nfua-install/nfua-install-helper" ] && grep -q "changed by someone else" "$FR2/usr/local/libexec/nfua-install/nfua_install/debfile.py" && [ -x "$HOME/.local/bin/nfua-install" ]
nfua_check $? "stale record: --undo removed and rewrote nothing"
NFUA_INSTALL_INSTALL_ROOT=$FR2 python3 install.py --helper >/dev/null 2>&1
NFUA_INSTALL_INSTALL_ROOT=$FR2 python3 install.py --status | grep -q '"state": "matches"'; nfua_check $? "--helper as the user records it again: matches"
NFUA_INSTALL_INSTALL_ROOT=$FR2 python3 install.py --undo >/dev/null 2>&1; rc=$?
[ $rc = 0 ] && ! [ -e "$FR2/usr/local/libexec/nfua-install" ] && ! [ -e "$REC" ] && ! [ -e "$HOME/.local/bin/nfua-install" ]
nfua_check $? "then --undo removes everything (system part, record, launcher)"

[ "$(ls -la /usr/local/libexec/nfua-install 2>&1 | md5sum)" = "$real_helper_before" ]; nfua_check $? "the real /usr/local/libexec is unchanged"
nfua_summary
