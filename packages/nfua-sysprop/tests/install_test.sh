#!/bin/bash
# install.py in a fake root with a trap sudo (a call to sudo fails the suite), inside the harness
# (throwaway HOME): dry run, install, status, a second install, undo with the state copy, the
# Claude refusal. The real /usr, /etc and /var are never touched.
cd "$(dirname "$(realpath "$0")")/.." || exit 2
. "$NFUA_COMMON/nfua_common/testing/hidden.sh"
FR="$W/fakeroot"; mkdir -p "$FR" "$W/trap"
printf '#!/bin/sh\necho "sudo $*" >> "%s/trap/sudo-calls"\nexit 99\n' "$W" > "$W/trap/sudo"; chmod +x "$W/trap/sudo"
export PATH="$W/trap:$PATH"
python3 tests/fixture.py --host-checks > "$W/host-before.json"
j() { python3 -c "import json,sys; d=json.load(sys.stdin); sys.exit(0 if ($1) else 1)"; }

out=$(NFUA_SYSPROP_INSTALL_ROOT="$FR" python3 install.py --dry-run); nfua_check $? "--dry-run exits 0"
for p in /usr/local/libexec/nfua-sysprop/nfua-sysprop-service /usr/share/dbus-1/system-services/io.github.nfuaos.SysProp1.service \
         /etc/dbus-1/system.d/io.github.nfuaos.SysProp1.conf /usr/share/polkit-1/actions/io.github.nfuaos.sysprop.policy; do
  echo "$out" | grep -q "would write $p"; nfua_check $? "--dry-run names $p"
done
echo "$out" | grep -q 'nfua-sysprop-signin" --sh'; nfua_check $? "--dry-run gives the ~/.xsessionrc line"
[ -z "$(ls -A "$FR")" ] && [ ! -e "$HOME/.local/bin/nfua-sysprop" ]; nfua_check $? "--dry-run changed nothing"
NFUA_SYSPROP_INSTALL_ROOT="$FR" python3 install.py > "$W/inst.txt" 2>&1; nfua_check $? "install in the fake root"
cmp -s service/spservice.py "$FR/usr/local/libexec/nfua-sysprop/nfua-sysprop-service"; nfua_check $? "the helper is a copy of service/spservice.py"
[ "$(stat -c %a "$FR/usr/local/libexec/nfua-sysprop/nfua-sysprop-service")" = 755 ]; nfua_check $? "helper mode 755"
[ "$(stat -c %a "$FR/usr/share/polkit-1/actions/io.github.nfuaos.sysprop.policy")" = 644 ]; nfua_check $? "policy mode 644"
grep -q "Exec=/usr/bin/python3 -I -B /usr/local/libexec/nfua-sysprop/nfua-sysprop-service" "$FR/usr/share/dbus-1/system-services/io.github.nfuaos.SysProp1.service"; nfua_check $? "activation runs the root copy with -I -B"
cmp -s "$NFUA_COMMON/nfua_common/data/automation.txt" "$FR/usr/local/libexec/nfua-sysprop/automation.txt" && [ "$(stat -c %a "$FR/usr/local/libexec/nfua-sysprop/automation.txt")" = 644 ]; nfua_check $? "automation.txt copied next to installed helper (0644)"
python3 - "$FR/usr/local/libexec/nfua-sysprop/nfua-sysprop-service" "$FR/usr/local/libexec/nfua-sysprop/automation.txt" "$W" <<'PY'
import json, os, subprocess, sys
helper, auto, w = sys.argv[1:]
proc = os.path.join(w, "iso-proc")
for pid, ppid, env in ((10, 1, [b"PATH=/bin"]), (11, 10, [b"PATH=/bin"]),
                       (20, 1, [b"ANTIGRAVITY_AGENT=1"]), (21, 20, [b"PATH=/bin"])):
    d = os.path.join(proc, str(pid)); os.makedirs(d, exist_ok=True)
    open(os.path.join(d, "environ"), "wb").write(b"\0".join(env))
    open(os.path.join(d, "stat"), "wb").write(b"%d (sh) S %d 0 0\n" % (pid, ppid))
probe = (
    "import importlib.machinery, importlib.util, json, os\n"
    "loader = importlib.machinery.SourceFileLoader('installed_sp', %r)\n"
    "spec = importlib.util.spec_from_loader('installed_sp', loader)\n"
    "mod = importlib.util.module_from_spec(spec)\n"
    "loader.exec_module(mod)\n"
    "mod.os.geteuid = lambda: 0\n"
    "_ri = mod.os.path.isfile\n"
    "mod.os.path.isfile = lambda p: False if p.startswith('/usr/') else _ri(p)\n"
    "print(json.dumps({'p': [x.decode() for x in mod._load_automation()], "
    "'clean': mod.agent_in_tree(11, 1, %r), 'marked': mod.agent_in_tree(21, 1, %r)}))\n"
) % (helper, proc, proc)
r1 = subprocess.run(["/usr/bin/python3", "-I", "-B", "-c", probe], env={"PATH": "/usr/bin:/bin"},
                    capture_output=True, text=True, timeout=30)
assert r1.returncode == 0, r1.stderr
d1 = json.loads(r1.stdout.strip())
assert d1["p"] and d1["clean"] is None and d1["marked"] == 20, d1
saved = open(auto, "rb").read()
os.remove(auto)
try:
    r2 = subprocess.run(["/usr/bin/python3", "-I", "-B", "-c", probe], env={"PATH": "/usr/bin:/bin"},
                        capture_output=True, text=True, timeout=30)
    assert r2.returncode == 0, r2.stderr
    d2 = json.loads(r2.stdout.strip())
    assert d2["p"] == [] and d2["clean"] == -1, d2
finally:
    open(auto, "wb").write(saved); os.chmod(auto, 0o644)
PY
nfua_check $? "installed helper under /usr/bin/python3 -I -B (euid=0) reads sibling automation.txt and fails closed without it"
[ -z "$(find "$FR" -name '*win10*')" ] && ! grep -rq "org.win10shell" "$FR/etc" "$FR/usr"; nfua_check $? "a fresh install makes no old root name (no old activation file, bus name or polkit id: retired, H-02)"
[ -d "$FR/var/lib/nfua-sysprop" ]; nfua_check $? "state folder made"
[ -x "$HOME/.local/bin/nfua-sysprop" ] && [ -x "$HOME/.local/bin/nfua-sysprop-signin" ]; nfua_check $? "both launchers"
[ -z "$(find "$HOME/.local/bin" "$HOME/.local/share/applications" -name 'win10*' 2>/dev/null)" ]; nfua_check $? "no old command name or menu alias made"
grep -q -- "-I $PWD/signin.py" "$HOME/.local/bin/nfua-sysprop-signin"; nfua_check $? "the importer launcher runs signin.py isolated"
"$HOME/.local/bin/nfua-sysprop-signin" --sh >/dev/null; nfua_check $? "the importer launcher works"
grep -q "^Name=System Properties$" "$HOME/.local/share/applications/nfua-sysprop.desktop"; nfua_check $? "menu entry"
grep -q "^NoDisplay=true" "$HOME/.local/share/applications/nfua-sysprop-env.desktop" && grep -q -- "--env" "$HOME/.local/share/applications/nfua-sysprop-env.desktop"; nfua_check $? "'Edit environment variables for your account' entry"
ls "$HOME"/.local/share/icons/hicolor/48x48/apps/nfua-sysprop.png >/dev/null; nfua_check $? "icons"
NFUA_SYSPROP_INSTALL_ROOT="$FR" python3 install.py --status | j 'd["service_current"] is True and d["state_dir"] and all(f["ours"] for f in d["system"].values())'; nfua_check $? "--status: current, ours"
NFUA_SYSPROP_INSTALL_ROOT="$FR" python3 install.py > /dev/null 2>&1; nfua_check $? "a second install (refresh)"
mkdir -p "$FR/var/lib/nfua-sysprop/backups/environment/2026-11-16T10-00-00"; echo 'PATH="/usr/bin"' > "$FR/var/lib/nfua-sysprop/backups/environment/2026-11-16T10-00-00/environment"
mkdir -p "$HOME/.config/environment.d"; echo "EDITOR=nano" > "$HOME/.config/environment.d/99-nfua-sysprop.conf"
out=$(NFUA_SYSPROP_INSTALL_ROOT="$FR" python3 install.py --undo 2>&1); nfua_check $? "--undo"
[ -z "$(find "$FR" -type f)" ]; nfua_check $? "undo removed every root file"
[ ! -e "$HOME/.local/bin/nfua-sysprop" ] && [ ! -e "$HOME/.local/bin/nfua-sysprop-signin" ] && [ ! -e "$HOME/.local/share/applications/nfua-sysprop.desktop" ]; nfua_check $? "undo removed your part"
ls "$HOME"/.local/share/nfua/sysprop/removed-state-*/backups/environment/2026-11-16T10-00-00/environment >/dev/null; nfua_check $? "the backups were copied for you first"
[ -f "$HOME/.config/environment.d/99-nfua-sysprop.conf" ] && echo "$out" | grep -q "Your variables stay"; nfua_check $? "your variables file stays (and undo says so)"
# --- audit H2: undo removes only this app's root files (the record is the user's own file), always with --;
#     the state copy goes into a fresh folder this process makes (root only reads, never writes your folders)
FR3="$W/fakeroot3"; mkdir -p "$FR3"
NFUA_SYSPROP_INSTALL_ROOT="$FR3" python3 install.py > /dev/null 2>&1; nfua_check $? "H2: install in a third fake root"
mkdir -p "$FR3/var/lib/nfua-sysprop/backups/boot/2026-11-16T10-00-00"; echo 'GRUB_TIMEOUT=2' > "$FR3/var/lib/nfua-sysprop/backups/boot/2026-11-16T10-00-00/grub"
echo victim > "$FR3/victim-file"; echo victim > "$FR3/victim2"
MAN="$HOME/.local/share/nfua/sysprop/install-root.json"
python3 - "$MAN" <<'PY'
import json, sys
m = json.load(open(sys.argv[1]))
m["files"]["/victim-file"] = "0" * 64
m["files"]["/usr/share/polkit-1/actions/../../../victim2"] = "0" * 64
m["files"]["-rf"] = "0" * 64
json.dump(m, open(sys.argv[1], "w"))
PY
mkdir -p "$W/victim-dir"
now=$(date +%s); for i in $(seq 0 20); do ln -sfn "$W/victim-dir" "$HOME/.local/share/nfua/sysprop/removed-state-$(date -d "@$((now + i))" +%Y%m%d-%H%M%S)"; done
out=$(NFUA_SYSPROP_INSTALL_ROOT="$FR3" python3 install.py --undo --dry-run 2>&1); nfua_check $? "H2: --undo --dry-run"
echo "$out" | grep -q "would run: rm -f -- $FR3/usr/local/libexec/nfua-sysprop/nfua-sysprop-service" && echo "$out" | grep -q "would run: rm -rf -- $FR3/var/lib/nfua-sysprop" \
  && ! echo "$out" | grep -q "rm -f $FR3"; nfua_check $? "H2: every rm gets -- before its path" "$out"
touch "$W/before-undo3"; sleep 0.05
out=$(NFUA_SYSPROP_INSTALL_ROOT="$FR3" python3 install.py --undo 2>&1); nfua_check $? "H2: --undo with foreign paths in the record and planted state-copy names" "$out"
[ -f "$FR3/victim-file" ] && [ -f "$FR3/victim2" ]; nfua_check $? "H2: paths in the record that are not this app's files are not removed"
echo "$out" | grep -q "victim-file' in your install record is not a file install.py writes: left alone"; nfua_check $? "H2: undo names the refused record entries"
[ -z "$(ls -A "$W/victim-dir")" ]; nfua_check $? "H2: nothing was copied through a planted removed-state-<time> link"
c=$(find "$HOME/.local/share/nfua/sysprop" -maxdepth 1 -type d -name 'removed-state-*-*' -newer "$W/before-undo3" | head -1)
[ -n "$c" ] && [ ! -L "$c" ] && [ "$(stat -c %a "$c")" = 700 ] && [ "$(stat -c %U "$c")" = "$(id -un)" ] \
  && [ "$(cat "$c/backups/boot/2026-11-16T10-00-00/grub")" = GRUB_TIMEOUT=2 ]; nfua_check $? "H2: the state copy is in a fresh 0700 folder of yours, made by this process"
[ ! -e "$FR3/var/lib/nfua-sysprop" ] && [ ! -e "$FR3/usr/local/libexec/nfua-sysprop/nfua-sysprop-service" ]; nfua_check $? "H2: this app's own files and state folder removed"
find "$HOME/.local/share/nfua/sysprop" -maxdepth 1 -name 'removed-state-*' -type l -delete
# --- audit H2: --root-rename on the real root refuses a Claude session / test harness anywhere up the chain
out=$(env -i HOME="$HOME" PATH="$PATH" NFUA_COMMON="$NFUA_COMMON" python3 install.py --root-rename 2>&1); rc=$?
[ $rc -eq 1 ] && echo "$out" | grep -q "is an automation session or a test harness"; nfua_check $? "H2: --root-rename from a clean child of the harness is refused by the parent walk (before the root check)" "$out"
out=$(env -i HOME="$HOME" PATH="$PATH" NFUA_COMMON="$NFUA_COMMON" python3 install.py --root-rename --undo 2>&1); rc=$?
[ $rc -eq 1 ] && echo "$out" | grep -q "is an automation session or a test harness"; nfua_check $? "H2: --root-rename --undo too" "$out"
python3 -c '
import sys
sys.path.insert(0, ".")
import install
install.FAKE_ROOT = ""
seen = []
def refuse(app, **kw):
    seen.append(app)
    raise SystemExit(3)
install.automation.refuse = refuse
try:
    install.root_rename(frozenset({"--root-rename"}))
except SystemExit as e:
    sys.exit(0 if e.code == 3 and seen == ["install.py --root-rename"] else 1)
sys.exit(1)'; nfua_check $? "H2: --root-rename asks the library gate (automation.refuse, exit 3) first"
# --- install over the live state of the rename (old names installed, old folders, old environment.d file)
FR2="$W/fakeroot2"; mkdir -p "$FR2"
rm -f "$HOME/.config/environment.d/99-nfua-sysprop.conf"
rm -rf "$HOME/.config/nfua/sysprop" "$HOME/.local/share/nfua/sysprop" "$HOME/.local/state/nfua/sysprop"
OLD=win10sysprop      # the old name (the shell's transition table has the same row)
mkdir -p "$HOME/.local/bin" "$HOME/.local/share/applications" "$HOME/.config/$OLD" "$HOME/.local/share/$OLD" "$HOME/.local/state/$OLD"
printf '#!/bin/sh\nexec /usr/bin/python3 /old/run.py "$@"\n' > "$HOME/.local/bin/$OLD"; chmod +x "$HOME/.local/bin/$OLD"
for e in "" -env -advanced; do printf '[Desktop Entry]\nType=Application\nName=Old%s\nExec=%s\n' "$e" "$OLD" > "$HOME/.local/share/applications/$OLD$e.desktop"; done
echo '{"theme": "dark", "import_all": false}' > "$HOME/.config/$OLD/settings.json"
cp tests/fixtures/backups.json "$HOME/.config/$OLD/"
echo '{"t": 1, "name": "OLD_VAR"}' > "$HOME/.local/share/$OLD/changes.log"
echo "old log line" > "$HOME/.local/state/$OLD/signin.log"
printf 'OLD_VAR=kept\n' > "$HOME/.config/environment.d/99-$OLD.conf"; chmod 600 "$HOME/.config/environment.d/99-$OLD.conf"
out=$(NFUA_SYSPROP_INSTALL_ROOT="$FR2" python3 install.py --user-only --dry-run 2>&1); nfua_check $? "--user-only --dry-run over the old state"
echo "$out" | grep -q "would copy $HOME/.config/$OLD" && [ -d "$HOME/.config/$OLD" ] && [ ! -e "$HOME/.config/nfua/sysprop" ]; nfua_check $? "the dry run names the folder copy and makes nothing"
out=$(NFUA_SYSPROP_INSTALL_ROOT="$FR2" python3 install.py --user-only 2>&1); nfua_check $? "--user-only over the old state" "$out"
[ -z "$(ls -A "$FR2")" ] && echo "$out" | grep -q "left as it is (--user-only)"; nfua_check $? "--user-only leaves the system part alone"
grep -q '"theme": "dark"' "$HOME/.config/nfua/sysprop/settings.json" && cmp -s tests/fixtures/backups.json "$HOME/.config/nfua/sysprop/backups.json"; nfua_check $? "settings and backups.json copied to ~/.config/nfua/sysprop"
grep -q OLD_VAR "$HOME/.local/share/nfua/sysprop/changes.log" && grep -q "old log line" "$HOME/.local/state/nfua/sysprop/signin.log"; nfua_check $? "data and state folders copied"
for b in .config .local/share .local/state; do
  [ ! -e "$HOME/$b/$OLD" ] && ls -d "$HOME/$b/$OLD".migrated-* >/dev/null 2>&1; nfua_check $? "old $b folder renamed <old>.migrated-<date>"
done
[ "$(cat "$HOME/.config/environment.d/99-nfua-sysprop.conf")" = "OLD_VAR=kept" ] && [ ! -e "$HOME/.config/environment.d/99-$OLD.conf" ] \
  && ls "$HOME/.config/environment.d/99-$OLD.conf".migrated-* >/dev/null 2>&1 \
  && [ "$(stat -c %a "$HOME/.config/environment.d/99-nfua-sysprop.conf")" = 600 ]; nfua_check $? "environment.d file moved to 99-nfua-sysprop.conf (mode kept, old one renamed out of *.conf)"
grep -q "/old/run.py" "$HOME/.local/bin/$OLD" && [ ! -L "$HOME/.local/bin/$OLD" ] && [ ! -e "$HOME/.local/bin/$OLD-signin" ]; nfua_check $? "an old command still there is left alone; no old -signin made (wave 2c)"
"$HOME/.local/bin/nfua-sysprop-signin" --sh | grep -q OLD_VAR; nfua_check $? "nfua-sysprop-signin (~/.xsessionrc) runs the importer and finds the moved file"
ok=0; for e in "" -env -advanced; do f="$HOME/.local/share/applications/$OLD$e.desktop"; grep -q "^Name=Old$e$" "$f" && ! grep -q "nfua-sysprop" "$f" || ok=1; done; nfua_check $ok "old menu entries still there are left alone (no aliases made)"
NFUA_SYSPROP_INSTALL_ROOT="$FR2" python3 install.py --status | j 'not [p for p, s in d["user"].items() if s != "installed"]'; nfua_check $? "--status: every installed file ours, nothing missing"
rm -f "$HOME/.local/bin/$OLD" "$HOME/.local/share/applications/$OLD-env.desktop"
NFUA_SYSPROP_INSTALL_ROOT="$FR2" python3 install.py --status | j 'not [p for p, s in d["user"].items() if s != "installed"]'; nfua_check $? "--status: old names moved out by the coordinator are no problem"
printf '#!/bin/sh\nexec /usr/bin/python3 /old/run.py "$@"\n' > "$HOME/.local/bin/$OLD"; chmod +x "$HOME/.local/bin/$OLD"
printf '[Desktop Entry]\nType=Application\nName=Old-env\nExec=%s\n' "$OLD" > "$HOME/.local/share/applications/$OLD-env.desktop"
out=$(NFUA_SYSPROP_INSTALL_ROOT="$FR2" python3 install.py --user-only 2>&1); nfua_check $? "a second --user-only over the new state"
[ "$(ls -d "$HOME/.config/$OLD".migrated-* | wc -l)" = 1 ] && [ "$(cat "$HOME/.config/environment.d/99-nfua-sysprop.conf")" = "OLD_VAR=kept" ]; nfua_check $? "the second run moved nothing again"
out=$(NFUA_SYSPROP_INSTALL_ROOT="$FR2" python3 install.py --undo --user-only 2>&1); nfua_check $? "--undo --user-only" "$out"
[ ! -e "$HOME/.local/bin/nfua-sysprop" ] && grep -q "/old/run.py" "$HOME/.local/bin/$OLD" && [ ! -L "$HOME/.local/bin/$OLD" ] && [ ! -e "$HOME/.local/bin/$OLD-signin" ]; nfua_check $? "undo: new commands gone, the old launcher back as it was"
grep -q "^Name=Old-env$" "$HOME/.local/share/applications/$OLD-env.desktop"; nfua_check $? "undo: old menu entries back as they were"
grep -q '"theme": "dark"' "$HOME/.config/$OLD/settings.json" && [ -f "$HOME/.local/share/$OLD/changes.log" ] && [ -f "$HOME/.local/state/$OLD/signin.log" ]; nfua_check $? "undo: old folders back under their old names"
[ "$(cat "$HOME/.config/environment.d/99-$OLD.conf")" = "OLD_VAR=kept" ] && [ ! -e "$HOME/.config/environment.d/99-nfua-sysprop.conf" ]; nfua_check $? "undo: the environment.d file back under its old name"
rm -f "$HOME/.config/environment.d/99-$OLD.conf"
python3 -c '
import os, sys
sys.path.insert(0, ".")
import install
install.harness_reason = lambda: None
os.environ["CLAUDE_TEST"] = "1"
sys.exit(0 if install.automation_refusal(frozenset({"--user-only"})) is None and install.automation_refusal(frozenset()) else 1)'; nfua_check $? "an automation session may run --user-only (no sudo), not the full install"
out=$(env CLAUDE_TEST=1 python3 install.py 2>&1); [ $? -eq 1 ] && echo "$out" | grep -q "automation session"; nfua_check $? "refused from CLAUDE_TEST (real root)"
out=$(env ANTIGRAVITY_AGENT=1 python3 install.py 2>&1); [ $? -eq 1 ] && echo "$out" | grep -q "automation session"; nfua_check $? "refused from ANTIGRAVITY_AGENT (real root)"
out=$(env AGY_ACCOUNT=x python3 install.py 2>&1); [ $? -eq 1 ] && echo "$out" | grep -q "automation session"; nfua_check $? "refused from AGY_ACCOUNT (real root)"
env CLAUDE_TEST=1 python3 install.py --undo >/dev/null 2>&1; [ $? -eq 1 ]; nfua_check $? "undo refused from an automation session too"
env CLAUDE_TEST=1 python3 install.py --dry-run >/dev/null 2>&1; nfua_check $? "--dry-run allowed from a Claude session"
out=$(python3 install.py 2>&1); [ $? -eq 1 ] && echo "$out" | grep -q "test harness is running"; nfua_check $? "real install refused inside the harness (no CLAUDE* needed)"
out=$(python3 install.py --undo 2>&1); [ $? -eq 1 ] && echo "$out" | grep -q "test harness is running"; nfua_check $? "real undo refused inside the harness"
out=$(env -u NFUA_HARNESS -u NFUA_COMMON_HIDDEN -u NFUA_HIDDEN_DISPLAY -u NFUA_NO_BUS -u NFUA_COMMON_RESTART_TEST DBUS_SESSION_BUS_ADDRESS=unix:path=/tmp/nfua-sp-none python3 install.py --undo 2>&1); [ $? -eq 1 ] && echo "$out" | grep -q "HOME is"; nfua_check $? "real undo refused with a throwaway HOME even without the harness marks"
out=$(env -u NFUA_HARNESS -u NFUA_COMMON_HIDDEN -u NFUA_HIDDEN_DISPLAY -u NFUA_NO_BUS -u NFUA_COMMON_RESTART_TEST DBUS_SESSION_BUS_ADDRESS=unix:path=/tmp/nfua-sp-none python3 -c 'import sys; sys.path.insert(0, "."); import install; install.sudo(["true"])' 2>&1); [ $? -ne 0 ] && echo "$out" | grep -q "sudo refused"; nfua_check $? "the one sudo() call refuses by itself"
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
I.harness_reason = lambda: None
I.agent_ancestor_problem = lambda *a, **k: "parent 10 (node) has ANTIGRAVITY_AGENT"
for k in [k for k in os.environ if k.startswith(("CLAUDE", "ANTIGRAVITY_", "AGY_"))]:
    del os.environ[k]
assert I.automation_refusal(frozenset({"--user-only"})) is None
assert "automation session" in (I.automation_refusal(frozenset()) or "")
for fn in (lambda: I.sudo(["true"]), lambda: I.sudo_pipe(["true"])):
    try:
        fn(); assert False
    except SystemExit as e:
        assert "sudo refused" in str(e) and "automation session" in str(e)
for var in ("ANTIGRAVITY_AGENT", "AGY_ACCOUNT"):
    I.agent_ancestor_problem = lambda *a, **k: None
    os.environ[var] = "1"
    try:
        for fn in (lambda: I.sudo(["true"]), lambda: I.sudo_pipe(["true"])):
            try:
                fn(); assert False
            except SystemExit as e:
                assert "sudo refused" in str(e)
    finally:
        os.environ.pop(var, None)
PY
nfua_check $? "non-root ancestor walk and sudo/sudo_pipe guards refuse agent markers and stripped env with agent ancestor"
# --- empty-legacy guards (no legacy-names.txt anywhere): OLD_* == "", OLD_PREFIX == b"", R("") not probed
NL_LIB="$W/noleg/nfua-common"; NL_ROOT="$W/noleg/root"; NL_HOME="$W/noleg/home"
mkdir -p "$NL_LIB" "$NL_ROOT" "$NL_HOME"
cp -a "$NFUA_COMMON/nfua_common" "$NL_LIB/"
: > "$NL_LIB/nfua_common/data/legacy-names.txt"
NFUA_COMMON="$NL_LIB" NFUA_SYSPROP_INSTALL_ROOT="$NL_ROOT" HOME="$NL_HOME" \
  XDG_CONFIG_HOME="$NL_HOME/.config" XDG_DATA_HOME="$NL_HOME/.local/share" XDG_STATE_HOME="$NL_HOME/.local/state" \
  python3 - <<'PY'
import io, json, os, sys
from contextlib import redirect_stdout
sys.path.insert(0, ".")
import install
assert install._OLD_APP == "" and install._OLD_NS == "" and install.OLD_ACTIVATION == ""
assert install.OLD_SERVICE == "" and install.OLD_ROOT_FILES == () and install.OLD_STATE_DIR == ""
assert install.RENAME_MOVES == () and install.RETIRED == () and install.OLD_PREFIX == b""
assert "" not in install.REMOVABLE
assert install.old_root_present() == [] and install.old_names_left() == []
assert install.install(frozenset()) is True
assert install.old_names_retired() is True
buf = io.StringIO()
with redirect_stdout(buf):
    assert install.status() is True
st = json.loads(buf.getvalue())
assert st["old_names_retired"] is True and st["old_root_names_left"] == [] and st["old_root_names"] == []
assert install.root_rename(frozenset({"--root-rename"})) == 0
assert install.retire_main(["--retire-old-names"]) == 0
assert os.path.isdir(os.environ["NFUA_SYSPROP_INSTALL_ROOT"])
assert install.undo(frozenset()) is True
PY
nfua_check $? "empty legacy-names.txt under FAKE_ROOT: install, --status, --root-rename, --retire-old-names, --undo succeed cleanly"

[ ! -e "$W/trap/sudo-calls" ]; nfua_check $? "sudo was never called"
python3 tests/fixture.py --host-checks > "$W/host-after.json"
cmp -s "$W/host-before.json" "$W/host-after.json" || diff "$W/host-before.json" "$W/host-after.json" | head -5
cmp -s "$W/host-before.json" "$W/host-after.json"; nfua_check $? "the real install (helper, D-Bus, polkit, /var/lib/win10sysprop, launchers) and /etc, /boot did not change"
nfua_summary
