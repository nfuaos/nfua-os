#!/bin/bash
# The installer inside nfua_hidden (throwaway HOME): user part, helper part into a fake root, status, undo,
# and the refusals: never real sudo inside the harness, never from a CLAUDE* environment.
cd "$(dirname "$(realpath "$0")")/.." || exit 2
. "$NFUA_COMMON/nfua_common/testing/hidden.sh"
NFUA_PASSED=0; NFUA_FAILED=0
FR=$(mktemp -d "$HOME/fakeroot-XXXXXX")
real_helper_before=$(ls -la /usr/local/libexec/nfua-cleanup 2>&1 | md5sum)

python3 install.py >/dev/null 2>&1; nfua_check $? "install.py (user part) exits 0"
[ -x "$HOME/.local/bin/nfua-cleanup" ]; nfua_check $? "launcher in the sandbox's ~/.local/bin"
grep -q "NFUA_COMMON=" "$HOME/.local/bin/nfua-cleanup"; nfua_check $? "the launcher names the library"
[ -f "$HOME/.local/share/applications/nfua-cleanup.desktop" ]; nfua_check $? "menu entry"
grep -q "^Name=Disk Cleanup" "$HOME/.local/share/applications/nfua-cleanup.desktop"; nfua_check $? "named Disk Cleanup"
ls "$HOME"/.local/share/icons/hicolor/*/apps/nfua-cleanup.png >/dev/null 2>&1; nfua_check $? "icons drawn from the slot"
out=$("$HOME/.local/bin/nfua-cleanup" --version 2>&1); [ "$out" = "0.1.0" ]; nfua_check $? "the launcher runs" "$out"

out=$(python3 install.py --helper 2>&1); rc=$?
[ "$rc" = 2 ] && echo "$out" | grep -q "test harness"; nfua_check $? "--helper without a fake root is refused in the harness" "$rc $out"
out=$(CLAUDE_X=1 python3 install.py --helper 2>&1); [ $? = 2 ]; nfua_check $? "--helper is refused with CLAUDE*" "$out"
out=$(ANTIGRAVITY_AGENT=1 python3 install.py --helper 2>&1); [ $? = 2 ]; nfua_check $? "--helper is refused with ANTIGRAVITY_*" "$out"
out=$(AGY_TEST=1 python3 install.py --helper 2>&1); [ $? = 2 ]; nfua_check $? "--helper is refused with AGY_*" "$out"

NFUA_CLEANUP_INSTALL_ROOT=$FR python3 install.py --helper >/dev/null 2>&1; nfua_check $? "--helper into the fake root"
for f in usr/local/libexec/nfua-cleanup/nfua-cleanup-helper usr/local/libexec/nfua-cleanup/automation.txt \
         usr/local/libexec/nfua-cleanup/nfua_cleanup/guard.py \
         usr/local/libexec/nfua-cleanup/nfua_cleanup/system.py usr/share/dbus-1/system-services/io.github.nfuaos.Cleanup1.service \
         etc/dbus-1/system.d/io.github.nfuaos.Cleanup1.conf usr/share/polkit-1/actions/io.github.nfuaos.cleanup.policy; do
    [ -f "$FR/$f" ]; nfua_check $? "installed: /$f"
done
! [ -e "$FR/usr/local/libexec/nfua-cleanup/nfua_cleanup/ui" ]; nfua_check $? "no window code goes to root"
out=$(cd / && python3 -I "$FR/usr/local/libexec/nfua-cleanup/nfua-cleanup-helper" 2>&1); [ $? = 2 ] && echo "$out" | grep -q "runs as root"
nfua_check $? "the installed helper loads its own copy and refuses to run as a user" "$out"
st=$(NFUA_CLEANUP_INSTALL_ROOT=$FR python3 install.py --status); echo "$st" | grep -q '"current"' && ! echo "$st" | grep -q missing
nfua_check $? "--status: every root file current"
NFUA_CLEANUP_INSTALL_ROOT=$FR python3 install.py --undo >/dev/null 2>&1; nfua_check $? "--undo"
! [ -e "$FR/usr/local/libexec/nfua-cleanup" ] && ! [ -e "$FR/etc/dbus-1/system.d/io.github.nfuaos.Cleanup1.conf" ]
nfua_check $? "--undo removed the root files"
! [ -e "$HOME/.local/bin/nfua-cleanup" ]; nfua_check $? "--undo removed the launcher"
[ "$(ls -la /usr/local/libexec/nfua-cleanup 2>&1 | md5sum)" = "$real_helper_before" ]; nfua_check $? "the real /usr/local/libexec is unchanged"
nfua_summary
