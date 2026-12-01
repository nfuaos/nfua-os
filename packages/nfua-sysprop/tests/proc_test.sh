#!/bin/bash
# The processes: run.py's hooks, --list (read-only, names only unless --values) against the
# stand-ins, one copy with hand-over of tabs and dialogs, --quit, the sign-in importer's command.
# Private hidden screen and buses (nfua_hidden); kills only the pids it started.
cd "$(dirname "$(realpath "$0")")/.." || exit 2
. "$NFUA_COMMON/nfua_common/testing/hidden.sh"
export NFUA_SP_STOP_PID=$$
eval "$(python3 tests/fixture.py "$W/sp")"
trap 'kill $NFUA_SP_FIXTURE_PIDS 2>/dev/null' EXIT
export NFUA_SP_TOOLS_STATE="$W/tools-state" NFUA_SYSPROP_TOOLS_DIR="$PWD/tests/bin"
mkdir -p "$NFUA_SP_TOOLS_STATE" "$HOME/.config/environment.d" "$HOME/.config/nfua/sysprop"
cp tests/fixtures/backups.json "$HOME/.config/nfua/sysprop/"
printf 'DXVK_FRAME_RATE=156\nSECRET_TOKEN=do-not-print-me\n' > "$HOME/.config/environment.d/fps-limit.conf"
python3 tests/fixture.py --host-checks > "$W/host-before.json"
j() { python3 -c "import json,sys; d=json.load(sys.stdin); sys.exit(0 if ($1) else 1)"; }

python3 run.py --help | grep -q "Environment Variables"; nfua_check $? "--help"
python3 run.py --status | j 'd["running"] is False and d["visible"] is False and d["theme"] in ("dark","light")'; nfua_check $? "--status while stopped"
python3 run.py --list --json > "$W/list.json"; nfua_check $? "--list --json exits 0"
j 'd["helper"]["installed"] is True and d["computer"]["name"]=="example-pc" and d["computer"]["workgroup"] is None' < "$W/list.json"; nfua_check $? "--list: computer name (no smb.conf in the stand-in root)"
j 'd["remote"]["sunshine"]["installed"] is False and d["remote"]["moonlight"]["installed"] is False and d["remote"]["ssh"]["state"]=="not_installed"' < "$W/list.json"; nfua_check $? "--list: remote status"
j 'any(e.startswith("Windows Boot Manager") for e in d["boot"]["entries"]) and d["boot"]["default_entry"]=="0" and d["boot"]["menu_forced"] is True' < "$W/list.json"; nfua_check $? "--list: boot menu through the helper"
j 'any(r["name"]=="DXVK_FRAME_RATE" for r in d["user_variables"]) and any(r["name"]=="PATH" for r in d["system_variables"])' < "$W/list.json"; nfua_check $? "--list: variables with their files"
! grep -q "do-not-print-me" "$W/list.json"; nfua_check $? "--list: no values without --values"
python3 run.py --list --json --values | grep -q "do-not-print-me"; nfua_check $? "--list --values shows them"
j '"SECRET_TOKEN" in d["signin_import"]["export"] and len(d["backups"])==2 and d["backups"][0]["on"] is True' < "$W/list.json"; nfua_check $? "--list: sign-in import names, backups"
mkdir -p "$W/no-config"
XDG_CONFIG_HOME="$W/no-config" python3 run.py --list --json > "$W/list-empty.json"; nfua_check $? "--list --json without a backups file"
j 'd["backups"]==[]' < "$W/list-empty.json"; nfua_check $? "--list: no backups file = no backups (nothing personal built in)"
# G-08: without the helper (or with grub.d override), /etc/default/grub.d/*.cfg in sorted order counts
mkdir -p "$W/g08/etc/default/grub.d"
printf 'GRUB_DEFAULT=0\nGRUB_TIMEOUT=5\n' > "$W/g08/etc/default/grub"
printf 'GRUB_DISABLE_OS_PROBER=true\n' > "$W/g08/etc/default/grub.d/10-first.cfg"
printf 'GRUB_DISABLE_OS_PROBER=false\n' > "$W/g08/etc/default/grub.d/50-nfua.cfg"
NFUA_SYSPROP_ROOT="$W/g08" NFUA_SYSPROP_BUS_ADDRESS="unix:path=$W/no-helper.sock" python3 run.py --list --json > "$W/g08.json"; nfua_check $? "G-08: --list --json without helper exits 0"
j 'd["dual_boot"]["os_prober_setting"] == "false" and d["dual_boot"]["os_prober_on"] is True and d["boot"]["values"]["GRUB_DISABLE_OS_PROBER"] == "false"' < "$W/g08.json"; nfua_check $? "G-08: --list --json reads /etc/default/grub.d/*.cfg in sorted order"
python3 run.py --list | grep -q "^Computer name: example-pc"; nfua_check $? "--list text"
calls=$(grep -vc '"io.github.nfuaos.sysprop.read"' "$W/sp/polkit-calls.jsonl" 2>/dev/null); [ "${calls:-0}" -eq 0 ]; nfua_check $? "the command line asked polkit only to read"
python3 run.py --tab nosuch 2>/dev/null; [ $? -eq 2 ]; nfua_check $? "--tab with a bad name: usage"
python3 run.py --frobnicate 2>/dev/null; [ $? -eq 2 ]; nfua_check $? "unknown argument: usage"
python3 run.py --list --frob 2>/dev/null; [ $? -eq 2 ]; nfua_check $? "--list with an unknown option: usage"

python3 run.py --tab advanced & PID=$!
for i in $(seq 1 100); do python3 run.py --status 2>/dev/null | j 'd.get("visible") is True' && break; sleep 0.1; done
python3 run.py --status | j 'd["running"] and d["visible"] and d["tab"]=="advanced" and d["helper_installed"] is True and d["changes_allowed"] is True'; nfua_check $? "running: Advanced tab, helper found"
python3 run.py --tab remote; nfua_check $? "--tab remote hands over"
python3 run.py --status | j 'd["tab"]=="remote"'; nfua_check $? "same window, Remote tab"
python3 run.py --env; nfua_check $? "--env hands over"
for i in $(seq 1 50); do python3 run.py --status | j '"envvars" in d["dialogs"]' && break; sleep 0.1; done
python3 run.py --status | j '"envvars" in d["dialogs"]'; nfua_check $? "Environment Variables open in the same process"
[ "$(python3 run.py --get theme)" = '"follow"' ]; nfua_check $? "--get theme"
python3 run.py --set theme=light && [ "$(python3 run.py --get theme)" = '"light"' ]; nfua_check $? "--set theme=light"
python3 run.py --status | j 'd["theme"]=="light"'; nfua_check $? "the window follows the setting"
python3 run.py --set import_all=false && python3 run.py --get import_all | grep -q false; nfua_check $? "--set import_all=false"
python3 signin.py --check | j 'd["import_all"] is False and d["export"]==[]'; nfua_check $? "the importer reads import_all"
python3 run.py --set import_all=true >/dev/null
python3 run.py --set theme=purple 2>/dev/null; [ $? -eq 1 ]; nfua_check $? "bad value refused (1)"
python3 run.py --set nosuch=1 2>/dev/null; [ $? -eq 1 ]; nfua_check $? "unknown key refused (1)"
timeout 10 python3 run.py; nfua_check $? "a second start hands over and ends"
python3 run.py --status | j "d['pid']==$PID"; nfua_check $? "still the first copy"
python3 run.py --quit
for i in $(seq 1 50); do kill -0 $PID 2>/dev/null || break; sleep 0.1; done
! kill -0 $PID 2>/dev/null; nfua_check $? "--quit ends it"
wait $PID; nfua_check $? "it ended cleanly (exit 0)"
python3 run.py --startup & PID=$!
for i in $(seq 1 100); do python3 run.py --status 2>/dev/null | j '"startup" in d.get("dialogs", [])' && break; sleep 0.1; done
python3 run.py --status | j '"startup" in d["dialogs"] and d["tab"] is None'; nfua_check $? "--startup on a cold start: the dialog on its own"
python3 run.py --quit
for i in $(seq 1 50); do kill -0 $PID 2>/dev/null || break; sleep 0.1; done
! kill -0 $PID 2>/dev/null; nfua_check $? "--quit with only a dialog open ends it"
python3 signin.py --sh > "$W/sh.txt"; nfua_check $? "nfua-sysprop-signin --sh exits 0"
grep -q "^export DXVK_FRAME_RATE='156'$" "$W/sh.txt"; nfua_check $? "--sh prints shell exports"
python3 signin.py --bogus 2>/dev/null; [ $? -eq 2 ]; nfua_check $? "importer: unknown option = usage"
python3 tests/fixture.py --host-checks > "$W/host-after.json"
cmp -s "$W/host-before.json" "$W/host-after.json" || diff "$W/host-before.json" "$W/host-after.json" | head -5
cmp -s "$W/host-before.json" "$W/host-after.json"; nfua_check $? "the real install (helper, D-Bus, polkit, /var/lib/win10sysprop, launchers) and /etc, /boot did not change"
nfua_summary
