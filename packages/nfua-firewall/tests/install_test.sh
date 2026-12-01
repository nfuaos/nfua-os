#!/bin/bash
# install.py in a throwaway HOME (nfua_hidden) and a fake root ($NFUA_FIREWALL_ROOT): no sudo, nothing
# outside the sandbox. A stand-in sudo first on PATH fails and records, so even a wrong code path
# cannot reach the real system.
cd "$(dirname "$(realpath "$0")")/.." || exit 2
. "$NFUA_COMMON/nfua_common/testing/hidden.sh"
[ -n "${W:-}" ] && [ -n "${REAL_HOME:-}" ] && [ "$HOME" != "$REAL_HOME" ] || { echo "FAIL not in nfua_hidden (HOME=$HOME)"; exit 1; }
TRAP="$W/trap"; mkdir -p "$TRAP"
for c in sudo pkexec ufw; do printf '#!/bin/sh\necho "$0 $*" >> %s/called\nexit 99\n' "$TRAP" > "$TRAP/$c"; chmod +x "$TRAP/$c"; done
export PATH="$TRAP:$PATH"
export NFUA_FIREWALL_ROOT="$W/root"
mkdir -p "$NFUA_FIREWALL_ROOT/etc/ufw/applications.d"
printf 'ENABLED=no\n' > "$NFUA_FIREWALL_ROOT/etc/ufw/ufw.conf"
U=$HOME/.config/nfua/firewall/app-profiles         # the user's own app profiles
P=$NFUA_FIREWALL_ROOT/etc/ufw/applications.d
R=$NFUA_FIREWALL_ROOT
HOST_BEFORE=$(python3 tests/sandbox.py)
B=$HOME/.local/bin/nfua-firewall
A=$HOME/.local/share/applications

out=$(python3 install.py --dry-run 2>&1); nfua_check $? "--dry-run exits 0"
! echo "$out" | grep -q "nfua-firewall-service" && echo "$out" | grep -q "system part was left"; nfua_check $? "plain --dry-run: your part only, says the system part is left (H-03)" "$out"
out=$(python3 install.py --helper --dry-run 2>&1); nfua_check $? "--helper --dry-run exits 0"
echo "$out" | grep -q "would write /usr/local/libexec/nfua-firewall/nfua-firewall-service"; nfua_check $? "dry run lists the service"
echo "$out" | grep -q "would write /usr/share/polkit-1/actions/io.github.nfuaos.firewall.policy"; nfua_check $? "dry run lists the polkit policy"
[ ! -e "$B" ] && [ -z "$(find "$R" -type f -newer "$R/etc/ufw/ufw.conf")" ]; nfua_check $? "dry run changed nothing"

out=$(python3 install.py 2>&1); nfua_check $? "install exits 0"
[ -x "$B" ]; nfua_check $? "launcher"
[ -z "$(find "$R" -type f -newer "$R/etc/ufw/ufw.conf")" ] && [ ! -e "$TRAP/called" ] && echo "$out" | grep -q "install.py --helper"
nfua_check $? "plain install: your part only, no root file, no sudo; it names --helper (H-03)" "$out"
out=$(python3 install.py --helper 2>&1); nfua_check $? "--helper exits 0" "$out"
out=$(python3 install.py --helper --user-only 2>&1); nfua_check $([ $? = 2 ]; echo $?) "--helper with --user-only: refused (usage)" "$out"
grep -q "Keywords=firewall;firewall.cpl" "$A/nfua-firewall.desktop"; nfua_check $? "firewall.cpl entry"
grep -q "Exec=$B --page advanced" "$A/nfua-firewall-advanced.desktop" && grep -q "wf.msc" "$A/nfua-firewall-advanced.desktop"; nfua_check $? "wf.msc entry"
[ -f "$HOME/.local/share/icons/hicolor/48x48/apps/nfua-firewall.png" ]; nfua_check $? "icon"
cmp -s service/fwservice.py "$R/usr/local/libexec/nfua-firewall/nfua-firewall-service"; nfua_check $? "service copied (a copy, not a link)"
[ ! -L "$R/usr/local/libexec/nfua-firewall/nfua-firewall-service" ] && [ -x "$R/usr/local/libexec/nfua-firewall/nfua-firewall-service" ]; nfua_check $? "service executable, not a link"
cmp -s "$NFUA_COMMON/nfua_common/data/automation.txt" "$R/usr/local/libexec/nfua-firewall/automation.txt" && [ "$(stat -c %a "$R/usr/local/libexec/nfua-firewall/automation.txt")" = 644 ]; nfua_check $? "automation.txt copied next to installed service (0644)"
python3 - "$R/usr/local/libexec/nfua-firewall/nfua-firewall-service" "$R/usr/local/libexec/nfua-firewall/automation.txt" "$W" <<'PY'
import json, os, subprocess, sys
svc, auto, w = sys.argv[1:]
proc = os.path.join(w, "iso-proc")
for pid, ppid, env in ((10, 1, [b"PATH=/bin"]), (11, 10, [b"PATH=/bin"]),
                       (20, 1, [b"ANTIGRAVITY_AGENT=1"]), (21, 20, [b"PATH=/bin"])):
    d = os.path.join(proc, str(pid)); os.makedirs(d, exist_ok=True)
    open(os.path.join(d, "environ"), "wb").write(b"\0".join(env))
    open(os.path.join(d, "stat"), "wb").write(b"%d (sh) S %d 0 0\n" % (pid, ppid))
probe = (
    "import importlib.machinery, importlib.util, json, os\n"
    "loader = importlib.machinery.SourceFileLoader('installed_fw', %r)\n"
    "spec = importlib.util.spec_from_loader('installed_fw', loader)\n"
    "mod = importlib.util.module_from_spec(spec)\n"
    "loader.exec_module(mod)\n"
    "mod.os.geteuid = lambda: 0\n"
    "_ri = mod.os.path.isfile\n"
    "mod.os.path.isfile = lambda p: False if p.startswith('/usr/') else _ri(p)\n"
    "p, _ = mod._load_automation()\n"
    "print(json.dumps({'p': [x.decode() for x in p], "
    "'clean': mod.agent_in_tree(11, 1, %r), 'marked': mod.agent_in_tree(21, 1, %r)}))\n"
) % (svc, proc, proc)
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
nfua_check $? "installed service under /usr/bin/python3 -I -B (euid=0) reads sibling automation.txt and fails closed without it"
grep -q "^Exec=/usr/bin/python3 -I -B /usr/local/libexec/nfua-firewall/nfua-firewall-service$" "$R/usr/share/dbus-1/system-services/io.github.nfuaos.Firewall1.service"; nfua_check $? "activation runs the root service with -I -B"
cmp -s system/io.github.nfuaos.Firewall1.conf "$R/etc/dbus-1/system.d/io.github.nfuaos.Firewall1.conf"; nfua_check $? "bus policy"
cmp -s system/io.github.nfuaos.Firewall1.service "$R/usr/share/dbus-1/system-services/io.github.nfuaos.Firewall1.service" && [ ! -e "$R/usr/share/dbus-1/system-services/org.win10shell.Firewall1.service" ]; nfua_check $? "activation file: the new bus name only (the old one is retired, H-02)"
[ ! -e "$R/usr/local/libexec/win10firewall" ] && [ ! -e "$R/var/lib/win10firewall" ] && [ ! -e "$R/etc/dbus-1/system.d/org.win10shell.Firewall1.conf" ] && [ ! -e "$R/usr/share/polkit-1/actions/org.win10shell.firewall.policy" ] && [ ! -e "$R/var/backups/nfua-firewall-root-rename" ]; nfua_check $? "a fresh install makes only the new root names (no old service, state, .conf, .policy, no rename record)"
cmp -s system/io.github.nfuaos.firewall.policy "$R/usr/share/polkit-1/actions/io.github.nfuaos.firewall.policy"; nfua_check $? "polkit policy"
[ "$(ls "$P" | tr '\n' ' ')" = "nfua-fw-phonelink nfua-fw-sharing " ] && [ ! -e "$U" ]; nfua_check $? "only the app's own profiles shipped: no one's apps, no list made"
python3 -c "import json,sys; d=json.load(open('$R/var/lib/nfua-firewall/state.json')); sys.exit(0 if d['rules']=={} and isinstance(d['networks'],dict) else 1)"; nfua_check $? "initial state.json"
grep -q "ENABLED=no" "$R/etc/ufw/ufw.conf"; nfua_check $? "the firewall itself not changed"
st=$(python3 install.py --status); nfua_check $? "--status exits 0"
echo "$st" | python3 -c "import json,sys; d=json.load(sys.stdin); sys.exit(0 if d['service_current'] is True and all(v['present'] and v['ours'] for v in d['system'].values()) else 1)"; nfua_check $? "--status: all ours and current"
echo "# changed" >> "$R/usr/local/libexec/nfua-firewall/nfua-firewall-service"
st=$(python3 install.py --status); echo "$st" | python3 -c "import json,sys; d=json.load(sys.stdin); sys.exit(0 if d['service_current'] is False and d['note'].endswith('run install.py --helper again') else 1)"
nfua_check $? "--status sees an outdated service and names the root step (install.py --helper)" "$st"
python3 install.py --helper >/dev/null 2>&1; cmp -s service/fwservice.py "$R/usr/local/libexec/nfua-firewall/nfua-firewall-service"; nfua_check $? "install again updates it"

# one-time move: an older install put the torrent client + game store profiles there (under the names
# they had then); they become your list, and then (Wave B1) the generic profiles with your ports
LEG=tests/legacy-profiles
cp $LEG/win10fw-qbittorrent $LEG/win10fw-steam "$P/"
python3 -c "
import json, install
m = json.load(open(install.manifest_path()))
for n in ('win10fw-qbittorrent', 'win10fw-steam'):
    m['files']['/etc/ufw/applications.d/' + n] = 'old'
json.dump(m, open(install.manifest_path(), 'w'))"
# rules that use the old names (as ufw writes them) and the window's record of one
OLDT=$(python3 -c "import sys; sys.path.insert(0, 'service'); import fwservice as f; print(f.APP_RENAMES[0][0])")
HX=$(printf '%s' "$OLDT" | od -An -tx1 | tr -d ' \n')
{ printf '*filter\n### RULES ###\n'
  printf '### tuple ### allow tcp 51413 0.0.0.0/0 any 0.0.0.0/0 %s - in_enp1s0 comment=%s\n' "$OLDT" "$HX"
  printf -- "-A ufw-user-input -i enp1s0 -p tcp --dport 51413 -j ACCEPT -m comment --comment 'dapp_%s'\n" "$OLDT"
  printf '### tuple ### allow tcp 22 0.0.0.0/0 any 0.0.0.0/0 in\n-A ufw-user-input -p tcp --dport 22 -j ACCEPT\n### END RULES ###\nCOMMIT\n'
} > "$R/etc/ufw/user.rules"
cp "$R/etc/ufw/user.rules" "$W/user.rules.before"
python3 - "$R/var/lib/nfua-firewall/state.json" "$OLDT" <<'PY'
import json, sys
d = json.load(open(sys.argv[1]))
d["rules"]["r1"] = {"name": sys.argv[2], "app": sys.argv[2], "group": "Allowed apps", "enabled": True,
                    "description": "Incoming BitTorrent peers (TCP and UDP 51413)", "profiles": ["private"],
                    "action": "allow", "direction": "in", "interface": "", "local_addresses": [], "local_ports": "",
                    "program": "", "protocol": "any", "remote_addresses": [], "remote_ports": "",
                    "applied": [{"action": "allow", "direction": "in", "iface": "enp1s0", "proto": "any", "src": "any",
                                 "sport": "", "dst": "any", "dport": "", "comment": sys.argv[2], "app": sys.argv[2]}]}
d["order"] = ["r1"]
json.dump(d, open(sys.argv[1], "w"))
PY
cp "$R/var/lib/nfua-firewall/state.json" "$W/state.before"
out=$(python3 install.py --helper --dry-run 2>&1)
echo "$out" | grep -q "would keep win10fw-qbittorrent as your own app profile" && echo "$out" | grep -q "would rename your app profile win10fw-qbittorrent to nfua-fw-torrent-client" && echo "$out" | grep -q "would write /etc/ufw/applications.d/nfua-fw-game-store-client" && echo "$out" | grep -q "would run .*--rename-apps" && [ ! -e "$U" ] && cmp -s "$R/etc/ufw/user.rules" "$W/user.rules.before" && [ -e "$P/win10fw-steam" ]
nfua_check $? "dry run: tells about the move, the rename to generic names and the rule rename; makes nothing" "$out"
out=$(python3 install.py --helper 2>&1); nfua_check $? "install with an older manifest exits 0" "$out"
KEPT=$HOME/.config/nfua/firewall/app-profiles-renamed
cmp -s "$KEPT/win10fw-qbittorrent" $LEG/win10fw-qbittorrent && cmp -s "$KEPT/win10fw-steam" $LEG/win10fw-steam && [ ! -e "$U/win10fw-qbittorrent" ] && [ ! -e "$U/win10fw-steam" ]
nfua_check $? "older profiles moved to your list, then renamed: the old files kept in app-profiles-renamed (never installed)" "$(ls "$U" "$KEPT" 2>&1)"
grep -q '^\[Torrent Client\]$' "$U/nfua-fw-torrent-client" && grep -q '^ports=51413/tcp|51413/udp$' "$U/nfua-fw-torrent-client" && grep -q '^\[Game Store Streaming\]$' "$U/nfua-fw-game-store-client" && grep -q '^\[Game Store LAN Transfers\]$' "$U/nfua-fw-game-store-client" && grep -q '^ports=27031:27036/udp|27036,27037/tcp$' "$U/nfua-fw-game-store-client" && grep -q '^ports=27040/tcp|27036/udp$' "$U/nfua-fw-game-store-client"
nfua_check $? "your list: generic [sections], titles and descriptions, the ports exactly as they were" "$(cat "$U"/* 2>&1)"
cmp -s "$U/nfua-fw-torrent-client" "$P/nfua-fw-torrent-client" && cmp -s "$U/nfua-fw-game-store-client" "$P/nfua-fw-game-store-client" && [ ! -e "$P/win10fw-qbittorrent" ] && [ ! -e "$P/win10fw-steam" ] && [ ! -e "$P/nfua-fw-qbittorrent" ] && [ ! -e "$P/nfua-fw-steam" ]
nfua_check $? "installed under the generic names; the old profile files removed" "$(ls "$P")"
! grep -rqiE 'qbit|steam' "$P"/nfua-fw-* "$U"; nfua_check $? "no other product's name in any installed profile or your list" "$(grep -rniE 'qbit|steam' "$P"/nfua-fw-* "$U")"
python3 - "$R/etc/ufw/user.rules" "$W/user.rules.before" <<'PY'
import sys
sys.path.insert(0, "service")
import fwservice as f
want, n = f.rename_app_lines(open(sys.argv[2]).read(), dict(f.APP_RENAMES), dict(f.TITLE_RENAMES))
sys.exit(0 if n == 1 and open(sys.argv[1]).read() == want and "Torrent%20Client - in_enp1s0" in want else 1)
PY
nfua_check $? "the rule that used the old name now uses Torrent Client (tuple, comment, dapp_ comment), the rest byte for byte" "$(cat "$R/etc/ufw/user.rules")"
python3 -c "
import json, sys
r = json.load(open('$R/var/lib/nfua-firewall/state.json'))['rules']['r1']
sys.exit(0 if (r['name'], r['app'], r['applied'][0]['app'], r['applied'][0]['comment']) == ('Torrent Client',) * 4 and r['description'].startswith('Incoming torrent peers') else 1)"
nfua_check $? "the window's record follows (name, app, the applied ufw rule)" "$(cat "$R/var/lib/nfua-firewall/state.json")"
ls "$R/var/lib/nfua-firewall/backups/"*before-app-rename* >/dev/null 2>&1; nfua_check $? "a backup of the rules before the rename (backups/)"
echo "$out" | grep -q "is now /etc/ufw/applications.d/nfua-fw-torrent-client (generic names; the rules that used it were renamed)"; nfua_check $? "install says which old file became which" "$out"
[ ! -e "$TRAP/called" ]; nfua_check $? "the rename ran no sudo and no ufw (fake root)" "$(cat "$TRAP/called" 2>/dev/null)"
out=$(python3 install.py --helper 2>&1); nfua_check $? "install again exits 0" "$out"
! echo "$out" | grep -qE "rename your app profile|is now /etc"; nfua_check $? "... and renames nothing again" "$out"
# a port changed in the window on the OLD profile before the update (Allowed apps' Update): kept
cp $LEG/win10fw-qbittorrent "$U/nfua-fw-qbittorrent"; rm -f "$U/nfua-fw-torrent-client"
cp $LEG/win10fw-qbittorrent "$P/nfua-fw-qbittorrent"; rm -f "$P/nfua-fw-torrent-client"
python3 -c "
import hashlib, json, install
m = json.load(open(install.manifest_path()))
m['files'].pop('/etc/ufw/applications.d/nfua-fw-torrent-client', None)
m['files']['/etc/ufw/applications.d/nfua-fw-qbittorrent'] = hashlib.sha256(open('$LEG/win10fw-qbittorrent', 'rb').read()).hexdigest()
json.dump(m, open(install.manifest_path(), 'w'))"
sed -i 's/51413/52146/g' "$P/nfua-fw-qbittorrent"
out=$(python3 install.py --helper 2>&1); nfua_check $? "update over a window-changed old profile exits 0" "$out"
grep -q '^ports=52146/tcp|52146/udp$' "$U/nfua-fw-torrent-client" && grep -q '^ports=52146/tcp|52146/udp$' "$P/nfua-fw-torrent-client" && [ ! -e "$P/nfua-fw-qbittorrent" ]
nfua_check $? "the port changed in the window is kept in the generic profile (your list and installed)" "$out"
printf '[My Game]\ntitle=My Game\ndescription=Game server\nports=7777/udp\n' > "$U/win10fw-mygame"
printf '[Bad]\nports=1/tcp\n' > "$U/evil.conf"
printf 'junk\n' > "$U/win10fw-junk"
printf '[File and Printer Sharing]\nports=1:65535/tcp\n' > "$U/win10fw-sharing"
out=$(python3 install.py --helper 2>&1); nfua_check $? "install with your own list exits 0"
cmp -s "$U/win10fw-mygame" "$P/nfua-fw-mygame"; nfua_check $? "your own app profile installed"
[ ! -e "$P/evil.conf" ] && [ ! -e "$P/nfua-fw-junk" ] && cmp -s profiles/nfua-fw-sharing "$P/nfua-fw-sharing"; nfua_check $? "bad names, non-profiles and the app's own file name: skipped"
echo "$out" | grep -q "skipped .*evil.conf" && echo "$out" | grep -q "skipped .*win10fw-junk" && echo "$out" | grep -q "skipped .*win10fw-sharing: this app ships"; nfua_check $? "each skipped file is named with why"
python3 install.py --status | python3 -c "import json,sys; d=json.load(sys.stdin); s=d['system']; sys.exit(0 if all(s[p]['ours'] and s[p]['current'] for p in s) and '/etc/ufw/applications.d/nfua-fw-mygame' in s else 1)"; nfua_check $? "--status covers your profiles"
sed -i 's/7777/7778/' "$P/nfua-fw-mygame"          # Allowed apps' port Update changed the installed copy
python3 install.py --helper >/dev/null 2>&1
grep -q "7778/udp" "$P/nfua-fw-mygame" && grep -q "7778/udp" "$U/win10fw-mygame"; nfua_check $? "a profile updated in the window is kept, and your list follows it"
rm -f "$U/nfua-fw-game-store-client" "$U/evil.conf" "$U/win10fw-junk" "$U/win10fw-sharing"
python3 install.py --helper >/dev/null 2>&1
[ ! -e "$P/nfua-fw-game-store-client" ] && [ -e "$P/nfua-fw-torrent-client" ] && [ ! -e "$U/nfua-fw-game-store-client" ]; nfua_check $? "taken out of your list: removed at the next install, never moved back"
touch "$R/var/lib/nfua-firewall/keep-me"

# refusal from a Claude session (no fake root): nothing runs, not even the stand-in sudo
rm -f "$TRAP/called"
out=$(env -u NFUA_FIREWALL_ROOT CLAUDE_TEST=1 python3 install.py --helper 2>&1); rc=$?
[ $rc -eq 1 ] && echo "$out" | grep -qE "automation session|test harness" && [ ! -e "$TRAP/called" ]; nfua_check $? "--helper refused from an automation session, nothing run"
out=$(env -u NFUA_FIREWALL_ROOT CLAUDE_TEST=1 python3 install.py --undo 2>&1); [ $? -eq 1 ] && [ ! -e "$TRAP/called" ]; nfua_check $? "undo refused from an automation session"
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
assert "automation session" in (I.automation_refusal(frozenset()) or "")
for fn in (lambda: I.root_run(["true"], False),
           lambda: I.root_write("/etc/x", b"1", 0o644, False),
           lambda: I.profile_in_use("/etc/ufw/applications.d/nfua-fw-sharing")):
    try:
        fn(); assert False
    except SystemExit as e:
        assert "automation session" in str(e)
PY
nfua_check $? "non-root ancestor walk and sudo guards refuse stripped env when an agent parent exists"

# undo while ufw is ON: never decides by itself
cmp -s profiles/nfua-fw-sharing "$R/etc/ufw/applications.d/nfua-fw-sharing"; nfua_check $? "sharing profiles installed"
cmp -s profiles/nfua-fw-phonelink "$R/etc/ufw/applications.d/nfua-fw-phonelink"; nfua_check $? "NFUA Phone Link profile installed"
printf 'ENABLED=yes\n' > "$R/etc/ufw/ufw.conf"
out=$(python3 install.py --undo --dry-run 2>&1); nfua_check $? "undo --dry-run exits 0"
echo "$out" | grep -q "would run: rm -f -- $R/usr/local/libexec/nfua-firewall/nfua-firewall-service" && echo "$out" | grep -q "rm -rf -- $R/var/lib/nfua-firewall" && ! echo "$out" | grep -q "rm -f $R" && echo "$out" | grep -q "will ask whether to leave it on"; nfua_check $? "undo --dry-run lists every root path and the question"
[ -e "$B" ] && [ -e "$R/var/lib/nfua-firewall/state.json" ]; nfua_check $? "undo --dry-run removed nothing"
out=$(python3 install.py --undo </dev/null 2>&1); rc=$?
[ $rc -eq 1 ] && echo "$out" | grep -q "leave-on" && [ -e "$B" ] && [ -e "$R/usr/local/libexec/nfua-firewall/nfua-firewall-service" ]; nfua_check $? "ufw on, no terminal, no flag: undo stops, nothing changed"
python3 install.py --undo --leave-on --turn-off >/dev/null 2>&1; [ $? -eq 1 ] && [ -e "$B" ]; nfua_check $? "both flags: refused, nothing changed"
printf '### tuple ### allow tcp 51111 0.0.0.0/0 any 0.0.0.0/0 Torrent%%20Client - in_enp1s0\n' > "$R/etc/ufw/user.rules"
out=$(python3 install.py --undo --leave-on 2>&1); nfua_check $? "undo --leave-on exits 0"
[ ! -e "$B" ] && [ ! -e "$A/nfua-firewall.desktop" ] && [ ! -e "$A/nfua-firewall-advanced.desktop" ]; nfua_check $? "your part removed"
[ ! -e "$R/usr/local/libexec/nfua-firewall" ] && [ ! -e "$R/etc/dbus-1/system.d/io.github.nfuaos.Firewall1.conf" ] && [ ! -e "$R/usr/share/polkit-1/actions/io.github.nfuaos.firewall.policy" ] && [ ! -e "$R/usr/share/dbus-1/system-services/org.win10shell.Firewall1.service" ] && [ ! -e "$R/usr/share/dbus-1/system-services/io.github.nfuaos.Firewall1.service" ]; nfua_check $? "service, bus and polkit files removed"
[ -z "$(ls "$R/etc/ufw/applications.d/" 2>/dev/null | grep -E "nfua-fw|win10fw")" ] && echo "$out" | grep -q "keeps that rule working"; nfua_check $? "all our profiles removed (a rule using one is told to keep working)"
[ ! -e "$R/var/lib/nfua-firewall" ]; nfua_check $? "state folder removed"
[ -f "$U/nfua-fw-torrent-client" ] && [ -f "$U/win10fw-mygame" ]; nfua_check $? "undo keeps your own list"
ls -d "$HOME/.local/share/nfua/firewall/removed-state-"*/keep-me >/dev/null 2>&1; nfua_check $? "a copy of the state folder is kept for you"
grep -q "ENABLED=yes" "$R/etc/ufw/ufw.conf" && echo "$out" | grep -q "is still ON" && echo "$out" | grep -q "^To turn it off:  sudo ufw disable$"; nfua_check $? "--leave-on: firewall left on; says so and gives sudo ufw disable"
python3 install.py --helper >/dev/null 2>&1; nfua_check $? "install again"
out=$(python3 install.py --undo --turn-off 2>&1); nfua_check $? "undo --turn-off exits 0"
grep -q "ENABLED=no" "$R/etc/ufw/ufw.conf" && [ ! -e "$R/var/lib/nfua-firewall" ]; nfua_check $? "--turn-off: firewall off, everything removed"
echo "$out" | grep -q "The firewall (ufw) is off."; nfua_check $? "--turn-off: says the firewall is off"
python3 install.py >/dev/null 2>&1 && python3 install.py --helper >/dev/null 2>&1
out=$(python3 install.py --undo 2>&1); nfua_check $? "ufw off: undo needs no answer"
[ ! -e "$B" ]; nfua_check $? "removed"
# audit H2: install and undo remove only this app's root files (the record is the user's own file), with --
python3 install.py >/dev/null 2>&1 && python3 install.py --helper >/dev/null 2>&1; nfua_check $? "H2: install again"
echo victim > "$R/victim-file"; echo victim > "$R/etc/victim2"; echo victim > "$P/victim3"; echo victim > "$P/nfua-fw-gone"
python3 - "$HOME/.local/share/nfua/firewall/install-root.json" <<'PY'
import json, sys
m = json.load(open(sys.argv[1]))
for d in ("/victim-file", "/etc/ufw/applications.d/../../victim2", "/etc/ufw/applications.d/victim3", "-rf"):
    m["files"][d] = "0" * 64
m["files"]["/etc/ufw/applications.d/nfua-fw-gone"] = "0" * 64      # a profile of yours taken out of the list
json.dump(m, open(sys.argv[1], "w"))
PY
out=$(python3 install.py --helper 2>&1); nfua_check $? "H2: --helper with foreign paths in the record" "$out"
[ -f "$R/etc/victim2" ] && [ -f "$P/victim3" ] && [ ! -e "$P/nfua-fw-gone" ]; nfua_check $? "H2: --helper removes a profile of yours taken out of the list, never another path of the record" "$out"
echo "$out" | grep -q "victim2' in your install record is not a file install.py writes: left alone"; nfua_check $? "H2: --helper names the refused entry"
python3 - "$HOME/.local/share/nfua/firewall/install-root.json" <<'PY'
import json, sys
m = json.load(open(sys.argv[1]))
for d in ("/victim-file", "/etc/ufw/applications.d/../../victim2", "/etc/ufw/applications.d/victim3", "-rf"):
    m["files"][d] = "0" * 64
json.dump(m, open(sys.argv[1], "w"))
PY
out=$(python3 install.py --undo 2>&1); nfua_check $? "H2: undo with foreign paths in the record" "$out"
[ -f "$R/victim-file" ] && [ -f "$R/etc/victim2" ] && [ -f "$P/victim3" ]; nfua_check $? "H2: undo never removes a record path that is not this app's file"
[ ! -e "$R/usr/local/libexec/nfua-firewall/nfua-firewall-service" ] && [ ! -e "$R/var/lib/nfua-firewall" ] && [ ! -e "$B" ]; nfua_check $? "H2: undo still removes this app's own files"
echo "$out" | grep -q "victim-file' in your install record is not a file install.py writes: left alone"; nfua_check $? "H2: undo names the refused entries"
rm -f "$R/victim-file" "$R/etc/victim2" "$P/victim3"
# audit H2: --root-rename on the real root refuses an automation session / test harness anywhere up the chain
out=$(env -i HOME="$HOME" PATH="$PATH" NFUA_COMMON="$NFUA_COMMON" python3 install.py --root-rename 2>&1); rc=$?
[ $rc -eq 2 ] && echo "$out" | grep -q "is an automation session or a test harness" && [ ! -e "$TRAP/called" ]; nfua_check $? "H2: --root-rename from a clean child of the harness is refused by the parent walk (before the root check)" "$out"
out=$(env -i HOME="$HOME" PATH="$PATH" NFUA_COMMON="$NFUA_COMMON" python3 install.py --root-rename --undo 2>&1); rc=$?
[ $rc -eq 2 ] && echo "$out" | grep -q "is an automation session or a test harness"; nfua_check $? "H2: --root-rename --undo too" "$out"
env -u NFUA_FIREWALL_ROOT python3 -c '
import sys
sys.path.insert(0, ".")
import install
seen = []
def refuse(app, **kw):
    seen.append(app)
    raise SystemExit(3)
install.automation.refuse = refuse
for argv, want in ((["--root-rename"], "install.py --root-rename"),
                   (["--retire-old-names"], "install.py --retire-old-names")):
    seen.clear()
    try:
        if argv[0] == "--root-rename":
            install.rootrename_module().main(argv, install)
        else:
            install.retirenames_module().main(argv)
    except SystemExit as e:
        if e.code == 3 and seen == [want]:
            continue
    sys.exit(1)
sys.exit(0)'; nfua_check $? "H2: --root-rename and --retire-old-names ask the library gate (automation.refuse, exit 3) first"
# the real system part is refused in a harness even without a Claude variable and without the fake root
rm -f "$TRAP/called"
out=$(env -u NFUA_FIREWALL_ROOT -u CLAUDECODE python3 install.py --helper 2>&1); rc=$?
[ $rc -eq 1 ] && echo "$out" | grep -q "test harness" && [ ! -e "$TRAP/called" ]; nfua_check $? "no fake root in a harness: --helper refused before any sudo"
out=$(env -u NFUA_FIREWALL_ROOT -u CLAUDECODE python3 install.py 2>&1); rc=$?
[ $rc -eq 0 ] && [ ! -e "$TRAP/called" ] && echo "$out" | grep -q "system part was left"
nfua_check $? "no fake root: a plain install.py runs no sudo step at all, only your part (H-03) (rc $rc)" "$out"
python3 install.py --undo --user-only >/dev/null 2>&1
out=$(env -u NFUA_FIREWALL_ROOT python3 install.py --undo --leave-on 2>&1); rc=$?
[ $rc -eq 1 ] && echo "$out" | grep -q "test harness" && [ ! -e "$TRAP/called" ]; nfua_check $? "no fake root in a harness: undo refused before any sudo"
out=$(env -u NFUA_FIREWALL_ROOT -u NFUA_HARNESS -u NFUA_HIDDEN_DISPLAY -u NFUA_HIDDEN_PID -u NFUA_COMMON_RESTART_TEST -u W10_HIDDEN_DISPLAY -u W10_HIDDEN_PID -u WIN10COMMON_RESTART_TEST -u W10_NO_BUS -u WIN10SHELL_TEST python3 install.py --undo --leave-on 2>&1); rc=$?
[ $rc -eq 1 ] && echo "$out" | grep -q "HOME is not your real home" && [ ! -e "$TRAP/called" ]; nfua_check $? "markers gone but a throwaway HOME: still refused"
# --user-only (the coordinator's deploy from a Claude session): your part only, no fake root, never sudo
out=$(env -u NFUA_FIREWALL_ROOT CLAUDECODE=1 python3 install.py --user-only 2>&1); nfua_check $? "--user-only from a Claude session, no fake root: exits 0"
[ -x "$B" ] && grep -q "^Name=NFUA Firewall$" "$A/nfua-firewall.desktop" && grep -q "^Name=NFUA Firewall with Advanced Security$" "$A/nfua-firewall-advanced.desktop" && ! grep -qi defender "$A/nfua-firewall.desktop" "$A/nfua-firewall-advanced.desktop"; nfua_check $? "--user-only: launcher + both entries named NFUA Firewall, no 'defender' keyword"
[ ! -e "$TRAP/called" ] && echo "$out" | grep -q "system part was left"; nfua_check $? "--user-only: no sudo, the system part left alone"
out=$(env -u NFUA_FIREWALL_ROOT CLAUDECODE=1 python3 install.py --undo --user-only 2>&1); nfua_check $? "--undo --user-only exits 0"
[ ! -e "$B" ] && [ ! -e "$A/nfua-firewall.desktop" ] && [ ! -e "$A/nfua-firewall-advanced.desktop" ]; nfua_check $? "--undo --user-only removed your part"

# the move to the new names (rebrand phase 4) over the live state: an install under the OLD name
# (command, two menu entries, settings + your app profiles, data) in a second throwaway HOME
H2="$W/home-old"; mkdir -p "$H2"
OLD=$(python3 -c "import wire; print((wire.old_names() or [''])[0])")
[ -n "$OLD" ]; nfua_check $? "the transition table gives the old name ($OLD)"
h2() { env HOME="$H2" XDG_CONFIG_HOME="$H2/.config" XDG_DATA_HOME="$H2/.local/share" "$@"; }
h2 python3 - "$OLD" <<'PY'
import os, sys
import wire  # noqa: F401
from nfua_common import installer
old, home = sys.argv[1], os.environ["HOME"]
i = installer.Installer(old, state_file=os.path.join(home, ".config", old, "install-state.json"), quiet=True)
i.launcher(old, ["/usr/bin/python3", "/nonexistent/run.py"])
i.desktop_entry(old, Name="NFUA Firewall", Exec=i.bin(old), Icon=old, StartupWMClass=old)
i.desktop_entry(old + "-advanced", Name="NFUA Firewall with Advanced Security", Exec=i.bin(old) + " --page advanced", Icon=old)
i.finish()
os.makedirs(os.path.join(home, ".config", old, "app-profiles"))
open(os.path.join(home, ".config", old, "app-profiles", "win10fw-mygame"), "w").write("[My Game]\nports=7777/udp\n")
open(os.path.join(home, ".config", old, "settings.json"), "w").write('{"theme": "light"}\n')
os.makedirs(os.path.join(home, ".local", "share", old))
open(os.path.join(home, ".local", "share", old, "changes.log"), "w").write("old line\n")
PY
nfua_check $? "old install made in the second HOME"
C2="$H2/.config/nfua/firewall"; D2="$H2/.local/share/nfua/firewall"; B2="$H2/.local/bin"; A2="$H2/.local/share/applications"
out=$(h2 python3 install.py --user-only --dry-run 2>&1); nfua_check $? "dry run over the old install exits 0"
echo "$out" | grep -q "would copy ~/.config/$OLD" && [ ! -e "$C2" ] && [ -d "$H2/.config/$OLD" ]; nfua_check $? "dry run: tells about the copy, copies and renames nothing"
out=$(h2 python3 install.py --user-only 2>&1); nfua_check $? "install over the old install exits 0"
grep -q '"light"' "$C2/settings.json" && [ -f "$C2/app-profiles/win10fw-mygame" ] && [ -f "$C2/.migrated-from" ] && grep -q "old line" "$D2/changes.log"; nfua_check $? "settings, your app profiles and data copied to the new folders"
[ ! -e "$H2/.config/$OLD" ] && ls -d "$H2/.config/$OLD.migrated-"* >/dev/null 2>&1; nfua_check $? "the old settings folder renamed to .migrated-<date>, not deleted"
[ -x "$B2/nfua-firewall" ] && [ ! -L "$B2/$OLD" ] && grep -q /nonexistent/run.py "$B2/$OLD"; nfua_check $? "new command; the old command still there is left exactly as it was (not made a link)"
grep -q "^Exec=$B2/$OLD --page advanced" "$A2/$OLD-advanced.desktop" && ! grep -q NoDisplay "$A2/$OLD.desktop" && ! grep -q NoDisplay "$A2/nfua-firewall.desktop"; nfua_check $? "old menu entries left as they were (not rewritten); the new one shown"
grep -q "^StartupWMClass=nfua-firewall" "$A2/nfua-firewall.desktop" && [ -f "$H2/.local/share/icons/hicolor/48x48/apps/nfua-firewall.png" ]; nfua_check $? "new window class and icon name"
out=$(h2 python3 install.py --user-only 2>&1); nfua_check $? "install again (old + new names present) exits 0"
[ "$(ls -d "$H2/.config/$OLD".migrated-* | wc -l)" = 1 ]; nfua_check $? "install again: nothing renamed twice"
# the clean-up (wave 2b) takes the old command and menu entries away: install never brings them back
mkdir -p "$W/moved-out"; mv "$B2/$OLD" "$A2/$OLD.desktop" "$A2/$OLD-advanced.desktop" "$W/moved-out/"
out=$(h2 python3 install.py --user-only 2>&1); nfua_check $? "install after the clean-up exits 0"
[ ! -e "$B2/$OLD" ] && [ ! -e "$A2/$OLD.desktop" ] && [ ! -e "$A2/$OLD-advanced.desktop" ] && [ -z "$(ls "$H2/.local/share/icons/hicolor/48x48/apps/" | grep -v '^nfua-firewall.png$')" ]; nfua_check $? "no old command, menu entry or icon made again"
[ -z "$(ls -A "$B2" | grep -v '^nfua-firewall$')" ] && [ -z "$(ls -A "$A2" | grep -v '^nfua-firewall\(-advanced\)\?\.desktop$\|^mimeinfo.cache$')" ]; nfua_check $? "only new names in ~/.local/bin and the menu folder"
h2 python3 install.py --status | python3 -c "import json,sys; d=json.load(sys.stdin); u=d['user']; sys.exit(0 if 'missing' not in u.values() and len(d['old_names_gone']) == 3 and all(v == 'installed' for v in u.values()) else 1)"; nfua_check $? "--status: the old names taken away are listed as gone, not missing; the rest installed"
out=$(h2 python3 install.py --undo --user-only 2>&1); nfua_check $? "undo over the moved install exits 0"
[ -d "$H2/.config/$OLD" ] && grep -q '"light"' "$H2/.config/$OLD/settings.json" && ! ls -d "$H2/.config/$OLD.migrated-"* >/dev/null 2>&1; nfua_check $? "undo: the old settings folder has its name back"
[ ! -e "$B2/nfua-firewall" ] && [ ! -e "$B2/$OLD" ] && [ ! -e "$A2/nfua-firewall.desktop" ] && [ ! -e "$A2/$OLD.desktop" ]; nfua_check $? "undo: every command and menu entry install.py made is gone"
case "$(realpath "$H2")" in "$(realpath "$W")"/*) rm -rf "$H2";; esac

# --- empty-legacy guards (no legacy-names.txt anywhere): OLD_* == "", FAKE_ROOT untouched as R("")
NL_LIB="$W/noleg/nfua-common"; NL_ROOT="$W/noleg/root"; NL_HOME="$W/noleg/home"
mkdir -p "$NL_LIB" "$NL_ROOT/etc/ufw/applications.d" "$NL_HOME/.config/nfua/firewall/app-profiles"
cp -a "$NFUA_COMMON/nfua_common" "$NL_LIB/"
: > "$NL_LIB/nfua_common/data/legacy-names.txt"
printf 'ENABLED=no\n' > "$NL_ROOT/etc/ufw/ufw.conf"
printf '[Not Generic]\nports=1234/tcp\n' > "$NL_HOME/.config/nfua/firewall/app-profiles/qbittorrent"
NFUA_COMMON="$NL_LIB" NFUA_FIREWALL_ROOT="$NL_ROOT" HOME="$NL_HOME" \
  XDG_CONFIG_HOME="$NL_HOME/.config" XDG_DATA_HOME="$NL_HOME/.local/share" XDG_STATE_HOME="$NL_HOME/.local/state" \
  python3 - <<'PY'
import io, os, sys
from contextlib import redirect_stdout
sys.path.insert(0, ".")
import install
assert install._OLD_APP == "" and install.OLD_BUS_PREFIX == "" and install.OLD_SERVICE == ""
assert install.OLD_STATE_DIR == "" and install.OLD_PROFILE_PREFIX == "" and install.OLD_ROOT_FILES == ()
assert install.ALL_PROFILE_PREFIXES == ("nfua-fw-",)
assert install.install(frozenset()) is True
assert install.helper(frozenset()) is True
assert os.path.isfile(os.path.join(os.environ["NFUA_FIREWALL_ROOT"], "usr/local/libexec/nfua-firewall/automation.txt"))
buf = io.StringIO()
with redirect_stdout(buf):
    assert install.status() is True
rr = install.rootrename_module()
assert rr.pending() is False and rr.forward(False) == 0
rn = install.retirenames_module()
assert rn.forward(False) == 0
assert os.path.isdir(os.environ["NFUA_FIREWALL_ROOT"])
assert install.undo(frozenset({"--leave-on"})) is True
PY
nfua_check $? "empty legacy-names.txt under FAKE_ROOT: install, --helper, --status, --root-rename, --retire-old-names, --undo succeed cleanly"

[ ! -e "$TRAP/called" ]; nfua_check $? "sudo / pkexec / ufw never called"
[ "$(python3 tests/sandbox.py)" = "$HOST_BEFORE" ]; nfua_check $? "the real install (service, D-Bus, polkit, profiles, state folder) and ufw config unchanged"
python3 install.py --bogus >/dev/null 2>&1; [ $? -eq 2 ]; nfua_check $? "unknown flag: usage, exit 2"
nfua_summary
