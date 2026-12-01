#!/bin/bash
# install.py in a fake root (NFUA_SHARING_ROOT) holding a copy of Ubuntu's packaged smb.conf, with a
# throwaway HOME (nfua_hidden): dry run changes nothing, install puts every file and ONE include line at
# the end of [global] (testparm accepts it, Samba then reads user shares on + password protected),
# a second install adds nothing, status, undo puts smb.conf back byte for byte, a Claude session is
# refused for the real thing; then an install over the build before the rename (old names installed,
# old config / data folders): new + kept old names, old icons retired, folders copied and parked, undo
# puts the old folders back. sudo / pkexec are traps on PATH.
cd "$(dirname "$(realpath "$0")")/.." || exit 2
[ -n "$W" ] || { echo "FAIL run me inside nfua_hidden"; exit 2; }
. "$NFUA_COMMON/nfua_common/testing/hidden.sh"
R="$W/fakeroot"
mkdir -p "$R/etc/samba" "$W/traps"
cp tests/data/smb.conf.ubuntu "$R/etc/samba/smb.conf"
for p in sudo pkexec; do cp tests/bin/trap "$W/traps/$p"; chmod +x "$W/traps/$p"; done
export PATH="$W/traps:$PATH"
unset $(env | grep -oE '^(CLAUDE|ANTIGRAVITY_|AGY_)[A-Za-z0-9_]*' | tr '\n' ' ') 2>/dev/null
export NFUA_SHARING_ROOT="$R"
before=$(sha256sum < "$R/etc/samba/smb.conf")

out=$(python3 install.py --dry-run 2>&1); rc=$?
nfua_check $rc "dry run exits 0"
echo "$out" | grep -q "would write /etc/samba/smb.conf"; nfua_check $? "dry run names the smb.conf change"
[ ! -e "$R/usr" ] && [ ! -e "$HOME/.local/bin/nfua-sharing" ] && [ ! -e "$HOME/.config/nfua/sharing" ]; nfua_check $? "dry run changed nothing"

me=$(id -un)
printf 'root:x:0:\nsambashare:x:998:\n' > "$R/etc/group"
out=$(python3 install.py 2>&1); rc=$?
nfua_check $rc "install exits 0"
echo "$out" | grep -q "adding $me to the sambashare group"; nfua_check $? "the user joins sambashare (any user name)"
echo "$out" | grep -q "testparm accepts"; nfua_check $? "testparm accepted the new smb.conf"
for f in /usr/local/libexec/nfua-sharing/nfua-sharing-service /usr/local/libexec/nfua-sharing/nfua_common/__init__.py \
         /usr/local/libexec/nfua-sharing/nfua_common/automation.py /usr/local/libexec/nfua-sharing/nfua_common/data/automation.txt \
         /usr/share/dbus-1/system-services/io.github.nfuaos.Sharing1.service \
         /etc/dbus-1/system.d/io.github.nfuaos.Sharing1.conf /usr/share/polkit-1/actions/io.github.nfuaos.sharing.policy \
         /etc/samba/nfua-sharing.conf /var/lib/nfua-sharing/smb.conf.before-nfua-sharing; do
    [ -f "$R$f" ]; nfua_check $? "installed $f"
done
cmp -s service/sharingservice.py "$R/usr/local/libexec/nfua-sharing/nfua-sharing-service"; nfua_check $? "the service is a copy of the repo file"
# dev bundle under /usr/bin/python3 -I -B (no PYTHONPATH / NFUA_COMMON, simulated euid=0): clean passes,
# marked ancestor caught, missing automation.txt fails closed (-1)
IPROC="$W/isolated-proc"
for kind in clean marked; do
  for pid in 2001 2000; do
    mkdir -p "$IPROC/$kind/$pid"
    if [ "$pid" = 2000 ]; then ppid=1; else ppid=2000; fi
    printf '%d (sh) S %d 0 0' "$pid" "$ppid" > "$IPROC/$kind/$pid/stat"
    if [ "$kind" = marked ] && [ "$pid" = 2000 ]; then
      printf 'HOME=/x\0ANTIGRAVITY_AGENT=1\0' > "$IPROC/$kind/$pid/environ"
    else
      printf 'HOME=/x\0' > "$IPROC/$kind/$pid/environ"
    fi
  done
done
LIBEXEC="$R/usr/local/libexec/nfua-sharing"
env -i PATH=/usr/bin:/bin /usr/bin/python3 -I -B - "$LIBEXEC" "$IPROC/clean" "$IPROC/marked" <<'PYI'
import importlib.machinery, importlib.util, os, sys
loader = importlib.machinery.SourceFileLoader("sh_svc", os.path.join(sys.argv[1], "nfua-sharing-service"))
spec = importlib.util.spec_from_loader("sh_svc", loader)
mod = importlib.util.module_from_spec(spec)
loader.exec_module(mod)
mod._automation.os.geteuid = lambda: 0
assert mod.agent_in_tree(2001, proc=sys.argv[2]) is None, "clean chain should pass"
assert mod.agent_in_tree(2001, proc=sys.argv[3]) == 2000, "marked ancestor should be caught"
PYI
nfua_check $? "python3 -I -B (euid=0) with bundled nfua_common: clean returns None, marked caught"
rm -f "$LIBEXEC/nfua_common/data/automation.txt"
env -i PATH=/usr/bin:/bin /usr/bin/python3 -I -B - "$LIBEXEC" "$IPROC/clean" "$IPROC/marked" <<'PYI'
import importlib.machinery, importlib.util, os, sys
loader = importlib.machinery.SourceFileLoader("sh_svc", os.path.join(sys.argv[1], "nfua-sharing-service"))
spec = importlib.util.spec_from_loader("sh_svc", loader)
mod = importlib.util.module_from_spec(spec)
loader.exec_module(mod)
mod._automation.os.geteuid = lambda: 0
assert mod.agent_in_tree(2001, proc=sys.argv[2]) == -1, "missing automation.txt must fail closed"
assert mod.agent_in_tree(2001, proc=sys.argv[3]) == -1, "missing automation.txt must fail closed"
PYI
nfua_check $? "python3 -I -B (euid=0) with missing automation.txt fails closed (-1)"
python3 -c 'import sys; open(sys.argv[1], "wb").write(b"\xff\xfe\xfd\n")' "$LIBEXEC/nfua_common/data/automation.txt"
env -i PATH=/usr/bin:/bin /usr/bin/python3 -I -B - "$LIBEXEC" "$IPROC/clean" "$IPROC/marked" <<'PYI'
import importlib.machinery, importlib.util, os, sys
loader = importlib.machinery.SourceFileLoader("sh_svc", os.path.join(sys.argv[1], "nfua-sharing-service"))
spec = importlib.util.spec_from_loader("sh_svc", loader)
mod = importlib.util.module_from_spec(spec)
loader.exec_module(mod)
mod._automation.os.geteuid = lambda: 0
assert mod.agent_in_tree(2001, proc=sys.argv[2]) == -1, "corrupt automation.txt must fail closed"
assert mod.agent_in_tree(2001, proc=sys.argv[3]) == -1, "corrupt automation.txt must fail closed"
assert mod.agent_label() == "automation session", "corrupt automation.txt falls back cleanly"
PYI
nfua_check $? "python3 -I -B (euid=0) with corrupt UTF-8 automation.txt fails closed (-1)"
python3 install.py >/dev/null 2>&1; nfua_check $? "reinstall restores bundled automation.txt"
[ ! -e "$R/usr/share/dbus-1/system-services/org.win10shell.Sharing1.service" ] && ! grep -rq "org.win10shell" "$R/etc/dbus-1" "$R/usr/share"
nfua_check $? "no old bus name: no activation file, bus policy or polkit id for it (retired, H-02)"
[ ! -e "$R/usr/local/libexec/win10sharing" ] && [ ! -e "$R/etc/samba/win10sharing.conf" ] && [ ! -e "$R/var/lib/win10sharing" ]
nfua_check $? "a fresh install makes nothing under the old root names"
[ -x "$HOME/.local/bin/nfua-sharing" ] && [ -f "$HOME/.local/share/applications/nfua-sharing.desktop" ]; nfua_check $? "launcher and menu entry"
grep -q "Keywords=.*sharing" "$HOME/.local/share/applications/nfua-sharing.desktop"; nfua_check $? "menu entry keywords"
grep -q "^StartupWMClass=nfua-sharing$" "$HOME/.local/share/applications/nfua-sharing.desktop"; nfua_check $? "menu entry: WM class nfua-sharing"
[ -x "$HOME/.local/bin/win10sharing" ] && grep -q "^NoDisplay=true" "$HOME/.local/share/applications/win10sharing.desktop"
nfua_check $? "old name kept for its callers: command + hidden menu entry"
[ -f "$HOME/.config/nfua/sharing/install-state.json" ] && [ -f "$HOME/.local/share/nfua/sharing/install-root.json" ]
nfua_check $? "install records in ~/.config/nfua/sharing and ~/.local/share/nfua/sharing"
for z in 16 22 24 32 48 64 96 128 256; do      # the user's set picture (icons/app), byte for byte
    cmp -s "icons/app/admin-sharing_$z.png" "$HOME/.local/share/icons/hicolor/${z}x$z/apps/nfua-sharing.png"
    nfua_check $? "icon ${z} px = the set's admin-sharing_$z.png"
done
n=$(grep -c "^ *include = $R/etc/samba/nfua-sharing.conf" "$R/etc/samba/smb.conf"); nfua_check $(( n != 1 )) "one include line"
D="$R/etc/systemd/system/wsdd-server.service.d"
grep -q "^EnvironmentFile=-/etc/systemd/system/wsdd-server.service.d/nfua-sharing.env" "$D/nfua-sharing.conf"; nfua_check $? "wsdd-server drop-in reads our env file"
grep -q '^WSDD_PARAMS=".*-w WORKGROUP"' "$D/nfua-sharing.env"; nfua_check $? "wsdd-server: Samba's workgroup"
dev=$(ip -j route show default 2>/dev/null | python3 -c 'import json,sys; r=json.load(sys.stdin); print(r[0]["dev"] if r else "")' 2>/dev/null)
if [ -n "$dev" ]; then grep -q -- "-i $dev " "$D/nfua-sharing.env"; nfua_check $? "wsdd-server: only the LAN card ($dev)"; fi
# the line is in [global], after its last setting and before [printers]
inc_line=$(grep -n "include = $R/etc/samba/nfua-sharing.conf" "$R/etc/samba/smb.conf" | cut -d: -f1)
prn_line=$(grep -n '^\[printers\]' "$R/etc/samba/smb.conf" | cut -d: -f1)
last_glob=$(grep -n '^ *usershare allow guests' "$R/etc/samba/smb.conf" | cut -d: -f1)
[ "$inc_line" -gt "$last_glob" ] && [ "$inc_line" -lt "$prn_line" ]; nfua_check $? "include at the end of [global] ($last_glob < $inc_line < $prn_line)"
diff <(sed '/^# nfua-sharing: Advanced sharing settings/,+1d' "$R/etc/samba/smb.conf" | cat -s) <(cat -s tests/data/smb.conf.ubuntu) >/dev/null
nfua_check $? "smb.conf differs only by the two lines"
eff=$(testparm -s -v "$R/etc/samba/smb.conf" 2>/dev/null)
echo "$eff" | grep -q "usershare max shares = 100"; nfua_check $? "Samba: user shares on (max 100)"
echo "$eff" | grep -q "usershare allow guests = No"; nfua_check $? "Samba: password protected (no guests)"
echo "$eff" | grep -q "map to guest = Never"; nfua_check $? "Samba: map to guest = Never"
echo "$eff" | grep -q "unix password sync = No"; nfua_check $? "Samba: unix password sync = No"
echo "$eff" | grep -q "load printers = No"; nfua_check $? "Samba: no printers"
echo "$eff" | grep -E -q "usershare prefix deny list = .*/\.ssh"; nfua_check $? "Samba: prefix deny list has .ssh"

printf 'root:x:0:\nsambashare:x:998:%s\n' "$me" > "$R/etc/group"
out=$(python3 install.py 2>&1); rc=$?
nfua_check $rc "second install exits 0"
echo "$out" | grep -q "$me is in the sambashare group already"; nfua_check $? "already in sambashare: no change"
n=$(grep -c "include = $R/etc/samba/nfua-sharing.conf" "$R/etc/samba/smb.conf"); nfua_check $(( n != 1 )) "still one include line"
echo "$out" | grep -q "kept (your current choices)"; nfua_check $? "the settings file is kept on a second install"

st=$(python3 install.py --status 2>&1)
echo "$st" | python3 -c 'import json,sys; d=json.load(sys.stdin); sys.exit(0 if d["include_line"] and d["service_current"] and d["settings_file"]["usershare max shares"]=="100" else 1)'
nfua_check $? "status: include line, service current, settings file"

out=$(python3 install.py --undo 2>&1); rc=$?
nfua_check $rc "undo exits 0"
after=$(sha256sum < "$R/etc/samba/smb.conf")
[ "$before" = "$after" ]; nfua_check $? "undo: smb.conf byte for byte as before"
[ ! -e "$R/usr/local/libexec/nfua-sharing" ] && [ ! -e "$R/etc/samba/nfua-sharing.conf" ] && [ ! -e "$R/var/lib/nfua-sharing" ] && \
    [ ! -e "$R/usr/share/dbus-1/system-services/org.win10shell.Sharing1.service" ] && [ ! -e "$R/usr/share/polkit-1/actions/io.github.nfuaos.sharing.policy" ]
nfua_check $? "undo: service, bus + polkit files (both names), settings file and state folder gone"
[ ! -e "$R/etc/systemd/system/wsdd-server.service.d" ]; nfua_check $? "undo: the wsdd-server drop-in folder gone"
[ ! -e "$HOME/.local/bin/nfua-sharing" ] && [ ! -e "$HOME/.local/share/applications/nfua-sharing.desktop" ] && \
    [ ! -e "$HOME/.local/bin/win10sharing" ] && [ ! -e "$HOME/.local/share/applications/win10sharing.desktop" ]
nfua_check $? "undo: launchers and menu entries gone (new and old name)"
ls -d "$HOME"/.local/share/nfua/sharing/removed-state-* >/dev/null 2>&1; nfua_check $? "undo: a copy of the state folder kept for you"
echo "$out" | grep -q "sudo systemctl disable --now smbd wsdd-server"; nfua_check $? "undo prints how to stop smbd and wsdd-server"
# the record install-root.json is the user's own file: --undo removes only install.py's own root files,
# whatever the record names (wave B0 H2; before, every key went to `sudo rm -f`)
python3 install.py >/dev/null 2>&1; nfua_check $? "install again (for the record test)"
mkdir -p "$R/etc/ssh"; echo keep > "$R/etc/victim"; echo keep > "$R/etc/ssh/sshd_config"
python3 - "$HOME/.local/share/nfua/sharing/install-root.json" <<'PY'
import json, sys
p = sys.argv[1]; m = json.load(open(p))
m["files"].update({"/etc/victim": "0", "/etc/samba/../ssh/sshd_config": "0", "-rf": "0"})
json.dump(m, open(p, "w"))
PY
out=$(python3 install.py --undo 2>&1); rc=$?
[ $rc != 0 ] && [ -f "$R/etc/victim" ] && [ -f "$R/etc/ssh/sshd_config" ] && echo "$out" | grep -q "/etc/victim, which install.py never makes"
nfua_check $? "undo with a record naming foreign paths: they are left alone, said, and undo reports the failure (rc $rc)" "$out"
[ ! -e "$R/usr/local/libexec/nfua-sharing/nfua-sharing-service" ] && [ ! -e "$R/etc/dbus-1/system.d/io.github.nfuaos.Sharing1.conf" ] && \
    [ ! -e "$R/etc/samba/nfua-sharing.conf" ]
nfua_check $? "... its own files are still removed"
rm -f "$R/etc/victim"; rm -rf "$R/etc/ssh"
python3 - <<'PY'
import os, sys
sys.path.insert(0, ".")
import install as I
calls = []
I.FAKE_ROOT = ""; I.os.geteuid = lambda: 1000
I.agent_refusal = lambda *a, **k: None
I.subprocess.run = lambda argv, *a, **k: calls.append(list(argv)) or type("P", (), {"returncode": 0})()
for bad in ("/etc/shadow", "/etc/samba/../shadow", "-rf", "", I.SERVICE + "/"):
    assert I.root_remove(bad, False) is False, bad
assert calls == [], calls
for good in sorted(I.removable()):
    assert I.root_remove(good, False) is True, good
assert calls and all(c[:4] == ["sudo", "rm", "-f", "--"] and len(c) == 5 and c[4] in I.removable() for c in calls), calls
assert {I.SERVICE, I.DBUS_SERVICE, I.DBUS_CONF, I.POLICY, I.INCLUDE, I.WSDD_DROPIN, I.WSDD_ENV} <= I.removable()
PY
nfua_check $? "root_remove: anything outside install.py's own list is refused before sudo; its own files go as sudo rm -f -- PATH"

# testparm refusing: smb.conf is put back
cp tests/data/smb.conf.ubuntu "$R/etc/samba/smb.conf"
printf '\n[bad\n' >> "$R/etc/samba/smb.conf"
if ! testparm -s --suppress-prompt "$R/etc/samba/smb.conf" >/dev/null 2>&1; then
    b2=$(sha256sum < "$R/etc/samba/smb.conf")
    python3 install.py >/dev/null 2>&1; rc=$?
    [ "$rc" -ne 0 ] && [ "$(sha256sum < "$R/etc/samba/smb.conf")" = "$b2" ]; nfua_check $? "testparm refusing: install fails, smb.conf unchanged"
    python3 install.py --undo >/dev/null 2>&1
else
    nfua_check 1 "testparm accepts an unclosed section header (cannot test the put-back)"
fi

# ---- over the build before the rename (the live state of 2026-11-20): old install, old folders
OLD_REV=7a769d5                              # last commit before the rename (install.py named win10sharing)
O="$W/oldbuild"; H2="$W/home2"; R2="$W/fakeroot2"
rm -rf "$O" "$H2" "$R2"; mkdir -p "$O" "$H2" "$R2/etc/samba"
cp tests/data/smb.conf.ubuntu "$R2/etc/samba/smb.conf"
printf 'root:x:0:\nsambashare:x:998:%s\n' "$me" > "$R2/etc/group"
before2=$(sha256sum < "$R2/etc/samba/smb.conf")
# the official run copies the committed files without .git: then the repo of the main folder
GITDIR=.
git rev-parse --git-dir >/dev/null 2>&1 || GITDIR="$(getent passwd "$(id -u)" | cut -d: -f6)/Claude/nfua-sharing"
if git -C "$GITDIR" archive "$OLD_REV" 2>/dev/null | tar -x -C "$O" && [ -f "$O/install.py" ]; then
    # the old build imports the library as win10common; the library dropped that alias in 0.2.30, so
    # a stand-in in the test's own folder maps every win10common.X onto the live nfua_common.X
    mkdir -p "$W/oldlib/win10common"
    cat > "$W/oldlib/win10common/__init__.py" <<'PY'
"""Test stand-in: the pre-rename name of the library (win10common.X -> nfua_common.X, one copy)."""
import importlib
import importlib.abc
import importlib.util
import sys


class _Alias(importlib.abc.MetaPathFinder, importlib.abc.Loader):
    def find_spec(self, name, path=None, target=None):
        if name.startswith("win10common."):
            return importlib.util.spec_from_loader(name, self)
        return None

    def create_module(self, spec):
        return importlib.import_module("nfua_common" + spec.name[len("win10common"):])

    def exec_module(self, module):
        pass


sys.meta_path.insert(0, _Alias())
from nfua_common import *  # noqa: E402,F401,F403
PY
    (export HOME="$H2" XDG_CONFIG_HOME="$H2/.config" XDG_DATA_HOME="$H2/.local/share" WIN10SHARING_ROOT="$R2" \
            WIN10COMMON="$W/oldlib" PYTHONPATH="$NFUA_COMMON${PYTHONPATH:+:$PYTHONPATH}"; unset NFUA_SHARING_ROOT
     python3 "$O/install.py" >"$W/oldbuild-install.log" 2>&1); rc=$?
    [ "$rc" -eq 0 ] || tail -5 "$W/oldbuild-install.log" | sed 's/^/    old build: /'
    nfua_check $rc "old build installs (old names)"
    mkdir -p "$H2/.config/win10sharing"
    python3 - "$H2/.config/win10sharing/settings.json" <<'PY'
import json, sys
p = sys.argv[1]
try:
    d = json.load(open(p))
except (OSError, ValueError):
    d = {}
d["warn_folders"] = ["Projects"]
json.dump(d, open(p, "w"))
PY
    [ -x "$H2/.local/bin/win10sharing" ] && [ -f "$H2/.local/share/icons/hicolor/48x48/apps/win10sharing.png" ] && \
        [ -f "$H2/.config/win10sharing/install-state.json" ] && [ -f "$H2/.local/share/win10sharing/install-root.json" ]
    nfua_check $? "old build: command, icons, state and root record under the old names"
    h2() { HOME="$H2" XDG_CONFIG_HOME="$H2/.config" XDG_DATA_HOME="$H2/.local/share" NFUA_SHARING_ROOT="$R2" "$@"; }
    out=$(h2 python3 install.py 2>&1); rc=$?
    [ "$rc" -ne 0 ] && echo "$out" | grep -q -- "--root-rename\` first; nothing changed in it" && [ -f "$R2/etc/samba/win10sharing.conf" ] && \
        [ ! -e "$R2/etc/samba/nfua-sharing.conf" ]; nfua_check $? "over the old: install.py stops at the system part until --root-rename ran" "$out"
    out=$(h2 python3 install.py --root-rename 2>&1); rc=$?
    nfua_check $rc "over the old: --root-rename (fake root) exits 0" "$out"
    out=$(h2 python3 install.py 2>&1); rc=$?
    nfua_check $rc "new install over the old one exits 0" "$out"
    python3 -c 'import json,sys; f=json.load(open(sys.argv[1]))["files"]; sys.exit(0 if all("win10sharing" not in k and "win10shell" not in k for k in f) and len(f) == 9 else 1)' \
        "$H2/.local/share/nfua/sharing/install-root.json"; nfua_check $? "over the old: the root record names the new files"
    [ -x "$H2/.local/bin/nfua-sharing" ] && [ -f "$H2/.local/share/applications/nfua-sharing.desktop" ] && \
        [ -f "$H2/.local/share/icons/hicolor/48x48/apps/nfua-sharing.png" ]; nfua_check $? "over the old: new names installed"
    [ -x "$H2/.local/bin/win10sharing" ] && grep -q "^NoDisplay=true" "$H2/.local/share/applications/win10sharing.desktop" && \
        grep -q "^Exec=$H2/.local/bin/nfua-sharing --advanced" "$H2/.local/share/applications/win10sharing.desktop"
    nfua_check $? "over the old: old command + hidden old menu entry kept (start the new name)"
    [ ! -e "$H2/.local/share/icons/hicolor/48x48/apps/win10sharing.png" ]; nfua_check $? "over the old: old-name icons retired"
    grep -q '"Projects"' "$H2/.config/nfua/sharing/settings.json" 2>/dev/null; nfua_check $? "over the old: settings copied to ~/.config/nfua/sharing"
    [ -f "$H2/.config/nfua/sharing/.migrated-from" ] && [ -f "$H2/.local/share/nfua/sharing/install-root.json" ]
    nfua_check $? "over the old: config + data folders copied (with their install records)"
    [ ! -e "$H2/.config/win10sharing" ] && ls -d "$H2"/.config/win10sharing.migrated-* >/dev/null 2>&1 && \
        ls -d "$H2"/.local/share/win10sharing.migrated-* >/dev/null 2>&1; nfua_check $? "over the old: old folders parked as <old>.migrated-<date>"
    n=$(grep -c "include = $R2/etc/samba/nfua-sharing.conf" "$R2/etc/samba/smb.conf"); m=$(grep -c "win10sharing" "$R2/etc/samba/smb.conf")
    nfua_check $(( n != 1 || m != 0 )) "over the old: one include line, the new name"
    out=$(HOME="$H2" XDG_CONFIG_HOME="$H2/.config" XDG_DATA_HOME="$H2/.local/share" NFUA_SHARING_ROOT="$R2" python3 install.py 2>&1); rc=$?
    nfua_check $rc "over the old: a second new install exits 0"
    out=$(HOME="$H2" XDG_CONFIG_HOME="$H2/.config" XDG_DATA_HOME="$H2/.local/share" NFUA_SHARING_ROOT="$R2" python3 install.py --undo 2>&1); rc=$?
    nfua_check $rc "over the old: undo exits 0"
    [ ! -e "$H2/.local/bin/nfua-sharing" ] && [ ! -e "$H2/.local/bin/win10sharing" ] && \
        [ ! -e "$H2/.local/share/applications/win10sharing.desktop" ] && [ ! -e "$H2/.local/share/icons/hicolor/48x48/apps/nfua-sharing.png" ]
    nfua_check $? "over the old: undo removes every launcher, menu entry and icon"
    [ "$(sha256sum < "$R2/etc/samba/smb.conf")" = "$before2" ] && [ ! -e "$R2/usr/local/libexec/win10sharing" ] && \
        [ ! -e "$R2/usr/local/libexec/nfua-sharing" ] && [ ! -e "$R2/etc/samba/nfua-sharing.conf" ] && [ ! -e "$R2/var/lib/nfua-sharing" ] && \
        [ -z "$(find "$R2/usr" "$R2/etc/dbus-1" -type f 2>/dev/null)" ]
    nfua_check $? "over the old: undo puts smb.conf back and removes the root files"
    grep -q '"Projects"' "$H2/.config/win10sharing/settings.json" 2>/dev/null && [ -d "$H2/.local/share/win10sharing" ] && \
        ! ls -d "$H2"/.config/win10sharing.migrated-* >/dev/null 2>&1; nfua_check $? "over the old: undo puts the old folders back"
    # ---- install.py --user: only the user part (what the coordinator runs; no sudo), and its undo
    H3="$W/home3"; R3="$W/fakeroot3"; rm -rf "$H3" "$R3"; mkdir -p "$H3" "$R3/etc/samba"
    cp tests/data/smb.conf.ubuntu "$R3/etc/samba/smb.conf"
    printf 'root:x:0:\nsambashare:x:998:%s\n' "$me" > "$R3/etc/group"
    h3() { HOME="$H3" XDG_CONFIG_HOME="$H3/.config" XDG_DATA_HOME="$H3/.local/share" XDG_STATE_HOME="$H3/.local/state" NFUA_SHARING_ROOT="$R3" "$@"; }
    (export HOME="$H3" XDG_CONFIG_HOME="$H3/.config" XDG_DATA_HOME="$H3/.local/share" WIN10SHARING_ROOT="$R3" \
            WIN10COMMON="$W/oldlib" PYTHONPATH="$NFUA_COMMON${PYTHONPATH:+:$PYTHONPATH}"; unset NFUA_SHARING_ROOT
     python3 "$O/install.py" >"$W/oldbuild-install3.log" 2>&1); nfua_check $? "--user: old build installed (old names)"
    echo '{"warn_folders": ["Projects"]}' > "$H3/.config/win10sharing/settings.json"
    ufiles() { (cd "$H3" && find .local/bin .local/share/applications .local/share/icons .config .local/share/win10sharing \
                 -not -path "*/nfua/*" \( -type f -o -type l \) -print0 2>/dev/null | sort -z | xargs -0 -r sha256sum); }
    U0=$(ufiles)
    out=$(h3 python3 install.py --root-rename 2>&1); nfua_check $? "--user: the fake root renamed first" "$out"
    out=$(h3 python3 install.py --user --dry-run 2>&1); rc=$?
    [ $rc = 0 ] && [ "$(ufiles)" = "$U0" ] && [ ! -e "$H3/.local/bin/nfua-sharing" ] && [ ! -e "$H3/.config/nfua" ]
    nfua_check $? "--user --dry-run changes nothing" "$out"
    out=$(h3 python3 install.py --user 2>&1); rc=$?
    nfua_check $rc "install.py --user exits 0" "$out"
    [ -x "$H3/.local/bin/nfua-sharing" ] && grep -q "^StartupWMClass=nfua-sharing$" "$H3/.local/share/applications/nfua-sharing.desktop" && \
        [ -f "$H3/.local/share/icons/hicolor/48x48/apps/nfua-sharing.png" ]; nfua_check $? "--user: new launcher, menu entry and icons"
    [ -x "$H3/.local/bin/win10sharing" ] && grep -q "^NoDisplay=true" "$H3/.local/share/applications/win10sharing.desktop"
    nfua_check $? "--user: the old command + a hidden old menu entry stay for their callers"
    grep -q '"Projects"' "$H3/.config/nfua/sharing/settings.json" && ls -d "$H3"/.config/win10sharing.migrated-* >/dev/null 2>&1 && \
        ls -d "$H3"/.local/share/win10sharing.migrated-* >/dev/null 2>&1; nfua_check $? "--user: folders copied, old ones parked"
    python3 -c 'import json,sys; f=json.load(open(sys.argv[1]))["files"]; sys.exit(0 if f and all("win10sharing" not in k for k in f) else 1)' \
        "$H3/.local/share/nfua/sharing/install-root.json"; nfua_check $? "--user: the root record follows the renamed system part"
    [ -z "$(find "$R3" -newer "$H3/.local/bin/nfua-sharing" -type f -not -name root-rename-commands.log 2>/dev/null)" ]
    nfua_check $? "--user: no system file written"
    U1=$(cd "$H3" && find .local .config -print | sort)
    out=$(h3 python3 install.py --user 2>&1); rc=$?
    [ $rc = 0 ] && [ "$(cd "$H3" && find .local .config -print | sort)" = "$U1" ]; nfua_check $? "--user a second time: no new files" "$out"
    out=$(h3 python3 install.py --user --undo 2>&1); rc=$?
    nfua_check $rc "install.py --user --undo exits 0" "$out"
    [ "$(ufiles)" = "$U0" ]; nfua_check $? "--user --undo: the old command, menu entry, icons, folders byte for byte" "$(diff <(echo "$U0") <(ufiles) | head -6)"
    [ ! -e "$H3/.local/bin/nfua-sharing" ] && [ ! -e "$H3/.local/share/applications/nfua-sharing.desktop" ] && \
        [ ! -e "$H3/.local/share/icons/hicolor/48x48/apps/nfua-sharing.png" ] && [ ! -e "$H3/.config/nfua/sharing" ] && \
        ls -d "$H3"/.config/nfua/sharing.undone-* >/dev/null 2>&1; nfua_check $? "--user --undo: new files gone, the new folders kept aside"
    out=$(h3 python3 install.py --user --undo 2>&1); rc=$?
    [ $rc = 0 ] && echo "$out" | grep -q "nothing to undo"; nfua_check $? "--user --undo again: nothing to undo" "$out"
    r=$(HOME="$(getent passwd "$(id -u)" | cut -d: -f6)" NFUA_HARNESS=1 python3 -I -c "import sys; sys.path.insert(0, '.'); import install as I; print(bool(I.user_refusal()))")
    [ "$r" = True ]; nfua_check $? "--user: refused in a test harness with the real HOME" "$r"
else
    nfua_check 1 "git archive $OLD_REV (the build before the rename) for the over-the-old test"
fi

# a Claude session may not run the real thing
unset NFUA_SHARING_ROOT
out=$(CLAUDE_TEST_MARK=1 python3 install.py 2>&1); rc=$?
nfua_check $(( rc != 1 )) "from a Claude session: refused (exit 1)"
echo "$out" | grep -q "run it yourself"; nfua_check $? "the refusal says so"
out=$(CLAUDE_TEST_MARK=1 python3 install.py --undo 2>&1); rc=$?
nfua_check $(( rc != 1 )) "undo from a Claude session: refused"
# no CLAUDE* variable, but a sandbox HOME / the harness: still refused without the fake root
out=$(python3 install.py 2>&1); rc=$?
nfua_check $(( rc != 1 )) "sandbox HOME, no fake root: install refused"
out=$(python3 install.py --undo 2>&1); rc=$?
nfua_check $(( rc != 1 )) "sandbox HOME, no fake root: undo refused"
echo "$out" | grep -q "refused without NFUA_SHARING_ROOT"; nfua_check $? "the refusal names the fake root"
out=$(NFUA_SHARING_ROOT=/ python3 install.py --undo 2>&1); rc=$?
nfua_check $(( rc != 1 )) "NFUA_SHARING_ROOT=/ refused"
REAL_HOME=$(getent passwd "$(id -u)" | cut -d: -f6)
for var in CLAUDECODE=1 ANTIGRAVITY_AGENT=1 AGY_ACCOUNT=x; do
    for sub in "--user" "--user --undo"; do
        out=$(env -u NFUA_SHARING_ROOT HOME="$REAL_HOME" "$var" python3 install.py $sub 2>&1); rc=$?
        [ $rc = 3 ] && echo "$out" | grep -q "automation session"
        nfua_check $? "$sub with real HOME + $var: refused with exit 3 (rc $rc)" "$out"
    done
done
python3 - "$W" <<'PY'
import os, sys
sys.path.insert(0, ".")
import install as I
P = os.path.join(sys.argv[1], "fakeproc")
def proc(pid, ppid, env):
    d = os.path.join(P, str(pid)); os.makedirs(d, exist_ok=True)
    open(os.path.join(d, "environ"), "wb").write(b"\0".join(env))
    open(os.path.join(d, "stat"), "wb").write(b"%d (sh) S %d 0 0" % (pid, ppid))
proc(10, 1, [b"PATH=/bin"]); assert I.agent_ancestor_problem(P, 10) is None
proc(11, 10, [b"ANTIGRAVITY_AGENT=1"]); assert "ANTIGRAVITY_AGENT" in I.agent_ancestor_problem(P, 11)
proc(12, 10, [b"AGY_ACCOUNT=x"]); assert "AGY_ACCOUNT" in I.agent_ancestor_problem(P, 12)
assert "invalid" in I.agent_ancestor_problem(P, 0) and "invalid" in I.agent_ancestor_problem(P, -5)
proc(20, 21, [b"PATH=/bin"]); proc(21, 20, [b"PATH=/bin"]); assert "loops" in I.agent_ancestor_problem(P, 20)
proc(22, 0, [b"PATH=/bin"]); assert "invalid parent pid 0" in I.agent_ancestor_problem(P, 22)
I.FAKE_ROOT = ""
I.os.path.expanduser = lambda _: __import__("pwd").getpwuid(os.getuid()).pw_dir
for m in ("NFUA_HARNESS", "NFUA_HIDDEN_DISPLAY", "NFUA_COMMON_RESTART_TEST") + I.OLD_HARNESS_MARKERS + ("W",):
    I.os.environ.pop(m, None)
I.N.env = lambda *a, **k: None
I.agent_ancestor_problem = lambda *a, **k: "parent 10 (node) has ANTIGRAVITY_AGENT"
for k in [k for k in os.environ if k.startswith(("CLAUDE", "ANTIGRAVITY_", "AGY_"))]:
    del os.environ[k]
assert "automation session" in (I.agent_refusal(frozenset()) or "")
for fn in (lambda: I.root_run(["true"], False),
           lambda: I.root_write("/etc/x", b"1", 0o644, False),
           lambda: I.root_remove(I.INCLUDE, False)):
    try:
        fn(); assert False
    except SystemExit as e:
        assert "automation session" in str(e)
PY
nfua_check $? "non-root ancestor walk and sudo guards refuse stripped env when an agent parent exists"
[ ! -s "$W/trap.log" ]; nfua_check $? "sudo / pkexec never ran"
nfua_summary
