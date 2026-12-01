#!/bin/bash
# The installer inside nfua_hidden (throwaway HOME): user part, helper part into a fake root, status, undo
# (restore points kept unless --purge), and the refusals: never real sudo inside the harness, never from a
# CLAUDE* environment. A trap `sudo` on PATH records any call; there must be none.
cd "$(dirname "$(realpath "$0")")/.." || exit 2
. "$NFUA_COMMON/nfua_common/testing/hidden.sh"
NFUA_PASSED=0; NFUA_FAILED=0
FR=$(mktemp -d "$HOME/fakeroot-XXXXXX")
TRAP=$(mktemp -d "$HOME/trap-XXXXXX")
printf '#!/bin/sh\necho "$@" >> %s/sudo-calls\nexit 1\n' "$TRAP" > "$TRAP/sudo"; chmod +x "$TRAP/sudo"
export PATH="$TRAP:$PATH"
real_before=$(ls -la /usr/local/libexec/nfua-restore /etc/nfua-restore /var/lib/nfua-restore /etc/apt/apt.conf.d/80nfua-restore /etc/grub.d 2>&1 | md5sum)

python3 install.py >/dev/null 2>&1; nfua_check $? "install.py (user part) exits 0"
[ -x "$HOME/.local/bin/nfua-restore" ]; nfua_check $? "launcher in the sandbox's ~/.local/bin"
grep -q "NFUA_COMMON=" "$HOME/.local/bin/nfua-restore"; nfua_check $? "the launcher names the library"
D="$HOME/.local/share/applications"
grep -q "^Name=System Restore" "$D/nfua-restore.desktop" && grep -q -- "--wizard" "$D/nfua-restore.desktop"
nfua_check $? "menu entry System Restore opens the wizard"
grep -q "rstrui" "$D/nfua-restore.desktop"; nfua_check $? "the menu entry has the rstrui keyword"
grep -q "^NoDisplay=true" "$D/nfua-restore-create.desktop" && grep -q -- "--create-dialog" "$D/nfua-restore-create.desktop"
nfua_check $? "hidden 'Create a restore point' entry for Search"
grep -q -- "--after-sign-in" "$HOME/.config/autostart/nfua-restore-result.desktop"; nfua_check $? "sign-in result check"
ls "$HOME"/.local/share/icons/hicolor/*/apps/nfua-restore.png >/dev/null 2>&1; nfua_check $? "icons drawn from the slot"
out=$("$HOME/.local/bin/nfua-restore" --version 2>&1); [ "$out" = "0.1.0" ]; nfua_check $? "the launcher runs" "$out"
out=$(NFUA_RESTORE_BUS_ADDRESS=unix:path=$HOME/none "$HOME/.local/bin/nfua-restore" --after-sign-in 2>&1); rc=$?
[ "$rc" = 0 ]; nfua_check $? "--after-sign-in with nothing new exits quietly" "$rc $out"

# an idle window quits at once on SIGTERM (default action kept; no Python handler that would wait for Qt)
FX=$(mktemp -d "$HOME/fx-XXXXXX")
NFUA_RESTORE_ROOT=$FX NFUA_RESTORE_BUS_ADDRESS=unix:path=$HOME/none "$HOME/.local/bin/nfua-restore" --wizard >/dev/null 2>&1 &
wpid=$!
for i in $(seq 1 50); do xdotool search --pid "$wpid" >/dev/null 2>&1 && break; sleep 0.1; done
xdotool search --pid "$wpid" >/dev/null 2>&1; nfua_check $? "the wizard window opens on the hidden screen"
sleep 1
t0=$(date +%s%N); kill -TERM "$wpid"
for i in $(seq 1 40); do kill -0 "$wpid" 2>/dev/null || break; sleep 0.05; done
ms=$(( ($(date +%s%N) - t0) / 1000000 ))
! kill -0 "$wpid" 2>/dev/null && [ "$ms" -lt 2000 ]; nfua_check $? "an idle window quits on SIGTERM in under 2 s" "${ms} ms"
kill -KILL "$wpid" 2>/dev/null

out=$(python3 install.py --helper 2>&1); rc=$?
[ "$rc" = 2 ] && echo "$out" | grep -q "test harness"; nfua_check $? "--helper without a fake root is refused in the harness" "$rc $out"
out=$(CLAUDE_X=1 python3 install.py --helper 2>&1); [ $? = 2 ]; nfua_check $? "--helper is refused with CLAUDE*" "$out"
out=$(ANTIGRAVITY_AGENT=1 python3 install.py --helper 2>&1); [ $? = 2 ]; nfua_check $? "--helper is refused with ANTIGRAVITY_*" "$out"
out=$(AGY_SESSION=1 python3 install.py --helper 2>&1); [ $? = 2 ]; nfua_check $? "--helper is refused with AGY_*" "$out"
out=$(python3 install.py --helper --dry-run 2>&1); [ $? = 0 ] && echo "$out" | grep -q "would write /etc/apt/apt.conf.d/80nfua-restore"
nfua_check $? "--helper --dry-run lists what it would write" "$out"

NFUA_RESTORE_INSTALL_ROOT=$FR python3 install.py --helper >/dev/null 2>&1; nfua_check $? "--helper into the fake root"
L=usr/local/libexec/nfua-restore
for f in $L/nfua-restore-helper $L/automation.txt $L/nfua-restore-apt-hook $L/nfua_restore/engine.py $L/nfua_restore/boot.py \
         $L/nfua_restore/auto.py $L/nfua_restore/excludes.py etc/systemd/system/nfua-restore-boot.service \
         etc/systemd/system/nfua-restore-scheduled.timer etc/apt/apt.conf.d/80nfua-restore \
         usr/share/dbus-1/system-services/io.github.nfuaos.Restore1.service \
         etc/dbus-1/system.d/io.github.nfuaos.Restore1.conf usr/share/polkit-1/actions/io.github.nfuaos.restore.policy; do
    [ -f "$FR/$f" ]; nfua_check $? "installed: /$f"
done
cmp -s "$NFUA_COMMON/nfua_common/data/automation.txt" "$FR/$L/automation.txt"; nfua_check $? "automation.txt matches library data"
[ -x "$FR/$L/nfua-restore-helper" ] && [ -x "$FR/$L/nfua-restore-apt-hook" ]; nfua_check $? "helper and apt hook are executable"
[ -d "$FR/var/lib/nfua-restore" ]; nfua_check $? "state folder made"
! [ -e "$FR/etc/nfua-restore/restore.json" ]; nfua_check $? "no settings file: protection stays off"
! [ -e "$FR/$L/nfua_restore/ui" ] && ! [ -e "$FR/$L/nfua_restore/client.py" ] && ! [ -e "$FR/$L/nfua_restore/cli.py" ]
nfua_check $? "no window, client or command-line code goes to root"
out=$(cd / && /usr/bin/python3 -I -B "$FR/$L/nfua-restore-helper" 2>&1); [ $? = 2 ] && echo "$out" | grep -q "runs as root"
nfua_check $? "the installed helper loads its own copy and refuses to run as a user" "$out"
out=$(cd / && echo "VERSION 3" | python3 -I "$FR/$L/nfua-restore-helper" --apt-hook 2>&1); [ $? = 0 ]
nfua_check $? "the installed apt hook never fails apt (as a user it does nothing)" "$out"
grep -q '^DPkg::Pre-Install-Pkgs { "/usr/local/libexec/nfua-restore/nfua-restore-apt-hook || \[ ! -x /usr/local/libexec/nfua-restore/nfua-restore-apt-hook \]"; };' "$FR/etc/apt/apt.conf.d/80nfua-restore" &&
  grep -q 'nfua-restore-apt-hook::Version "3"' "$FR/etc/apt/apt.conf.d/80nfua-restore"
nfua_check $? "apt hook line + protocol version 3"
grep -q "ConditionPathExists=|/var/lib/nfua-restore/pending.json" "$FR/etc/systemd/system/nfua-restore-boot.service"
nfua_check $? "the boot unit runs only with a pending restore"
[ -f "$FR/etc/systemd/system/nfua-restore-console.target" ] && [ -f "$FR/$L/nfua_restore/console.py" ]
nfua_check $? "the restore point console (target, service, module) is installed"
! [ -e "$FR/etc/grub.d/45_nfua-restore" ]; nfua_check $? "--helper does not touch the boot menu"
FR2=$(mktemp -d "$HOME/fakeroot2-XXXXXX")
out=$(NFUA_RESTORE_INSTALL_ROOT=$FR2 python3 install.py --grub-entry 2>&1); [ $? = 1 ] && echo "$out" | grep -q -- "--helper"
nfua_check $? "--grub-entry needs the system part first" "$out"
out=$(NFUA_RESTORE_INSTALL_ROOT=$FR python3 install.py --grub-entry 2>&1); nfua_check $? "--grub-entry into the fake root" "$out"
[ -x "$FR/etc/grub.d/45_nfua-restore" ] && echo "$out" | grep -q "update-grub"; nfua_check $? "the GRUB entry script (0755) and update-grub (not run in a fake root)"
out=$(python3 install.py --grub-entry 2>&1); [ $? = 2 ]; nfua_check $? "--grub-entry without a fake root is refused in the harness" "$out"
st=$(NFUA_RESTORE_INSTALL_ROOT=$FR python3 install.py --status); echo "$st" | grep -q '"current"' && ! echo "$st" | grep -q missing
nfua_check $? "--status: every root file current"

# the installer's record of the system part (this account's ~/.local/share/nfua-restore/install-root.json)
REC=$(python3 -c 'import install; print(install.manifest_path())')
case "$REC" in "$HOME"/*) true ;; *) false ;; esac; nfua_check $? "the record lives in the (sandbox) home" "$REC"
rec() { NFUA_RESTORE_INSTALL_ROOT=$FR python3 install.py --status | python3 -c 'import json,sys; print(json.load(sys.stdin)["record"]["state"])'; }
[ "$(rec)" = current ]; nfua_check $? "--status: the record is current" "$(rec)"
grep -q '"grub_entry"' "$REC" && NFUA_RESTORE_INSTALL_ROOT=$FR python3 install.py --helper >/dev/null 2>&1 && grep -q '"grub_entry"' "$REC"
nfua_check $? "--helper again keeps the boot entry in the record"
cp "$FR/$L/nfua_restore/auto.py" "$HOME/auto.py.keep"; echo "# changed" >> "$FR/$L/nfua_restore/auto.py"
[ "$(rec)" = stale ]; nfua_check $? "--status: an installed file that differs from the record = stale" "$(rec)"
cp "$HOME/auto.py.keep" "$FR/$L/nfua_restore/auto.py"
mv "$REC" "$REC.keep"
[ "$(rec)" = missing ]; nfua_check $? "--status: no record = missing" "$(rec)"
out=$(NFUA_RESTORE_INSTALL_ROOT=$FR python3 install.py --undo --dry-run 2>&1)
echo "$out" | grep -q "no record of installing it" && echo "$out" | grep -q -- "--helper" && ! echo "$out" | grep -q "would remove /usr"
nfua_check $? "--undo without a record leaves the system part alone and says how to take it over" "$out"
mv "$REC.keep" "$REC"
# never as root: the record would go to /root (simulated euid 0; nothing runs as root here)
for a in --helper --undo --grub-entry "" "--helper --dry-run"; do
    out=$(python3 -c 'import sys, install; sys.exit(install.main(sys.argv[1:], euid=0))' $a 2>&1); rc=$?
    [ "$rc" = 2 ] && echo "$out" | grep -q "do not run it with sudo or as root" && echo "$out" | grep -q "Run it as yourself"
    nfua_check $? "as root, install.py ${a:-(user part)} is refused with the way to run it" "$rc $out"
done
out=$(NFUA_RESTORE_INSTALL_ROOT=$FR python3 -c 'import sys, install; sys.exit(install.main(sys.argv[1:], euid=0))' --status 2>&1)
[ $? = 0 ] && echo "$out" | grep -q '"record"'; nfua_check $? "as root, --status (read only) still answers"
mkdir -p "$FR/var/lib/nfua-restore/points/20260101-000000" "$FR/etc/nfua-restore"
echo '{}' > "$FR/var/lib/nfua-restore/points/20260101-000000/point.json"; echo '{"enabled": true}' > "$FR/etc/nfua-restore/restore.json"
out=$(NFUA_RESTORE_INSTALL_ROOT=$FR python3 install.py --undo 2>&1); nfua_check $? "--undo" "$out"
! [ -e "$FR/$L" ] && ! [ -e "$FR/etc/dbus-1/system.d/io.github.nfuaos.Restore1.conf" ] && ! [ -e "$FR/etc/apt/apt.conf.d/80nfua-restore" ] &&
  ! [ -e "$FR/etc/nfua-restore" ] && ! [ -e "$FR/etc/grub.d/45_nfua-restore" ]
nfua_check $? "--undo removed the root files and the settings"
[ -f "$FR/var/lib/nfua-restore/points/20260101-000000/point.json" ] && echo "$out" | grep -q "kept"
nfua_check $? "--undo keeps the restore points and says so"
! [ -e "$HOME/.local/bin/nfua-restore" ] && ! [ -e "$HOME/.config/autostart/nfua-restore-result.desktop" ]
nfua_check $? "--undo removed the user part"
NFUA_RESTORE_INSTALL_ROOT=$FR python3 install.py --helper >/dev/null 2>&1
mkdir -p -m 755 "$FR/var/lib/nfua-restore/snapshots"
NFUA_RESTORE_INSTALL_ROOT=$FR python3 install.py --helper >/dev/null 2>&1
[ "$(stat -c %a "$FR/var/lib/nfua-restore/snapshots")" = "700" ]; nfua_check $? "--helper tightens pre-existing snapshots/ to 0700"
NFUA_RESTORE_INSTALL_ROOT=$FR python3 install.py --undo --purge >/dev/null 2>&1; nfua_check $? "--undo --purge"
! [ -e "$FR/var/lib/nfua-restore" ]; nfua_check $? "--purge deleted the restore points"
! [ -s "$TRAP/sudo-calls" ]; nfua_check $? "sudo was never called" "$(cat "$TRAP/sudo-calls" 2>/dev/null)"
[ "$(ls -la /usr/local/libexec/nfua-restore /etc/nfua-restore /var/lib/nfua-restore /etc/apt/apt.conf.d/80nfua-restore /etc/grub.d 2>&1 | md5sum)" = "$real_before" ]
nfua_check $? "the real system's restore folders are unchanged"
nfua_summary
