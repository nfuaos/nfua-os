#!/bin/bash
# The processes: run.py's hooks, --list / --scan (read-only) against the stand-in service, single
# instance and hand-over of pages, --quit. Private hidden screen and bus (nfua_hidden); the stand-in
# service runs real ufw in the unshare sandbox.
cd "$(dirname "$(realpath "$0")")/.." || exit 2
. "$NFUA_COMMON/nfua_common/testing/hidden.sh"
export NFUA_FW_STOP_PID=$$
eval "$(python3 tests/fixture.py "$W/fw")"
trap 'kill $NFUA_FW_FIXTURE_PIDS 2>/dev/null' EXIT
mkdir -p "$HOME/.config/qBittorrent"; printf '[BitTorrent]\nSession\\Port=51413\n' > "$HOME/.config/qBittorrent/qBittorrent.conf"
printf 'tcp   LISTEN 0      50           0.0.0.0:51413      0.0.0.0:*    users:(("torrent-client",pid=7,fd=9))\n' > "$W/ss.txt"
export NFUA_FIREWALL_LISTENERS="$W/ss.txt"
printf '{"enp1s0": {"name": "enp1s0", "networks": ["10.1.2.0/24"], "addresses": ["10.1.2.111"], "state": "UP", "gateway": "10.1.2.1"}}' > "$W/net.json"
export NFUA_FIREWALL_NETINFO="$W/net.json"
j() { python3 -c "import json,sys; d=json.load(sys.stdin); sys.exit(0 if ($1) else 1)"; }

python3 run.py --status | j 'd["running"] is False and d["visible"] is False and d["theme"] in ("dark","light")'; nfua_check $? "--status while stopped"
python3 run.py --list --json > "$W/list.json"; nfua_check $? "--list --json exits 0"
j 'd["inbound"] is not None and any(r["name"].startswith("DHCP") for r in d["inbound"]) and d["enabled"] is False and d["service"]=="1.0"' < "$W/list.json"; nfua_check $? "--list --json: read through the service"
env -u NFUA_FIREWALL_BUS_ADDRESS python3 run.py --list --json > "$W/list-fallback.json" 2> "$W/list-fallback.err"; nfua_check $? "G-14: --list --json fallback (Refused in harness) still exits 0"
[ ! -s "$W/list-fallback.err" ] && j 'd["read_error"]=="Refused" and "enabled" in d' < "$W/list-fallback.json"; nfua_check $? "G-14: --list --json fallback writes valid JSON and empty stderr"
python3 run.py --list | grep -q "NFUA Firewall: Off"; nfua_check $? "--list text"
python3 run.py --scan --json | j 'd["proposed"][0]["key"]=="torrent" and d["now"][0]["why"]=="the firewall is off" and d["if_turned_on"][0]["verdict"]=="allowed"'; nfua_check $? "--scan --json"
calls=$(grep -c '"io.github.nfuaos.firewall.change"\|"org.win10shell.firewall.change"\|firewall.switch' "$W/fw/polkit-calls.jsonl" 2>/dev/null); [ "${calls:-0}" -eq 0 ]; nfua_check $? "the command line asked polkit only to read"
python3 run.py --page nosuch 2>/dev/null; [ $? -eq 2 ]; nfua_check $? "--page with a bad name: usage"
python3 run.py --frobnicate 2>/dev/null; [ $? -eq 2 ]; nfua_check $? "unknown argument: usage"

python3 run.py & PID=$!
for i in $(seq 1 100); do python3 run.py --status 2>/dev/null | j 'd.get("visible") is True' && break; sleep 0.1; done
python3 run.py --status | j 'd["running"] and d["visible"] and d["page"]=="status" and d["installed"] is True and d["changes_allowed"] is True'; nfua_check $? "running: status page, service found"
python3 run.py --page advanced; nfua_check $? "--page advanced hands over"
for i in $(seq 1 50); do python3 run.py --status | j 'd["windows"].get("advanced") is True' && break; sleep 0.1; done
python3 run.py --status | j 'd["windows"]=={"cpl": True, "advanced": True} and d["node"]=="root"'; nfua_check $? "wf.msc opened in the same process"
python3 run.py --page apps; python3 run.py --status | j 'd["page"]=="apps"'; nfua_check $? "--page apps"
[ "$(python3 run.py --get theme)" = '"follow"' ]; nfua_check $? "--get theme"
python3 run.py --set theme=light && [ "$(python3 run.py --get theme)" = '"light"' ]; nfua_check $? "--set theme=light"
python3 run.py --status | j 'd["theme"]=="light"'; nfua_check $? "the window follows the setting"
python3 run.py --set theme=purple 2>/dev/null; [ $? -eq 1 ]; nfua_check $? "bad value refused (1)"
python3 run.py --set nosuch=1 2>/dev/null; [ $? -eq 1 ]; nfua_check $? "unknown key refused (1)"
python3 run.py --set notify_public=false && python3 run.py --get notify_public | grep -q false; nfua_check $? "--set notify_public"
python3 run.py --do refresh; nfua_check $? "--do refresh"
python3 run.py --page apps --allow-port tcp/51413 --name torrent-client --program /usr/bin/torrent-client; nfua_check $? "--allow-port hands over"
for i in $(seq 1 50); do python3 run.py --status | j '"addApp" in d["dialogs"]' && break; sleep 0.1; done
python3 run.py --status | j 'd["page"]=="apps" and "addApp" in d["dialogs"]'; nfua_check $? "--allow-port: Allowed apps with Add an app open"
python3 run.py --allow-port tcp/0 2>/dev/null; [ $? -eq 2 ]; nfua_check $? "--allow-port with a bad port: usage"
python3 run.py --page status --allow-port tcp/80 2>/dev/null; [ $? -eq 2 ]; nfua_check $? "--allow-port with another page: usage"
python3 run.py --allow-port icmp/80 2>/dev/null; [ $? -eq 2 ]; nfua_check $? "--allow-port with another protocol: usage"
python3 run.py --name x 2>/dev/null; [ $? -eq 2 ]; nfua_check $? "--name without --allow-port: usage"
python3 -c 'import sys; sys.path.insert(0, "."); import run; sys.exit(0 if run.parse_page(["--page", "apps", "--allow-port", "any/1714-1764", "--name", "Phone Link"]) == ("apps", {"proto": "any", "port": "1714:1764", "name": "Phone Link", "program": ""}) else 1)'; nfua_check $? "NFUA Phone Link's button: --page apps --allow-port any/1714-1764 --name \"Phone Link\" is TCP and UDP 1714-1764"
timeout 10 python3 run.py; nfua_check $? "a second start hands over and ends"
python3 run.py --status | j "d['pid']==$PID"; nfua_check $? "still the first copy (the second one handed over)"
python3 run.py --quit
for i in $(seq 1 50); do kill -0 $PID 2>/dev/null || break; sleep 0.1; done
! kill -0 $PID 2>/dev/null; nfua_check $? "--quit ends it"
wait $PID; nfua_check $? "it ended cleanly (exit 0)"
python3 run.py --status | j 'd["running"] is False'; nfua_check $? "stopped again"
python3 run.py --allow-port udp/27036 --name game-store & PID=$!
for i in $(seq 1 100); do python3 run.py --status 2>/dev/null | j '"addApp" in d.get("dialogs", [])' && break; sleep 0.1; done
python3 run.py --status | j 'd["page"]=="apps" and "addApp" in d["dialogs"]'; nfua_check $? "--allow-port on a cold start"
python3 run.py --quit
for i in $(seq 1 50); do kill -0 $PID 2>/dev/null || break; sleep 0.1; done
! kill -0 $PID 2>/dev/null; nfua_check $? "--quit with the dialog open ends it"
nfua_summary
