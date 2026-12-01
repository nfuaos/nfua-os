#!/bin/bash
# All tests. Never touches :0, the real /etc/ufw, the host's netfilter or the system bus:
#  - real ufw runs only inside `unshare -rnm` (own user, network and mount namespaces) on
#    throwaway copies of /etc/ufw, /etc/default/ufw and /usr/lib/ufw built from the package's
#    templates (tests/sandbox.py); every suite checks the host's ufw files, sysctls and netns after;
#  - the service code runs on a private dbus-daemon with a stand-in polkit (tests/svc_main.py);
#  - windows on a private hidden screen + private D-Bus + throwaway HOME (nfua_hidden);
#  - the installer against a fake root with a trap sudo.
cd "$(dirname "$(realpath "$0")")/.." || exit 2
. "${NFUA_COMMON:-$(getent passwd "$(id -u)" | cut -d: -f6)/Claude/nfua-common}/nfua_common/testing/hidden.sh"
step() {        # step <label> <command...>: one line per suite, every FAIL line shown
    local label=$1; shift
    local out; out=$("$@" 2>&1)
    echo "$out" | grep -E "passed, [0-9]+ failed|quick starts" | tail -1 | sed "s/^\([0-9]\)/$label: \1/"
    echo "$out" | grep '^FAIL'
    nfua_count "$out"
}
HOST_BEFORE=$(python3 tests/sandbox.py)
python3 -m py_compile *.py service/*.py tests/*.py; nfua_check $? "everything compiles"
python3 -I tests/xml_check.py; nfua_check $? "every XML file install.py writes (and every *.xml / *.conf / *.policy in the repo) is well-formed"
python3 -I -c "import ast,sys; t=ast.parse(open('service/fwservice.py').read()); bad=[n.names[0].name for n in ast.walk(t) if isinstance(n,(ast.Import,ast.ImportFrom)) and (getattr(n,'module',None) or n.names[0].name).split('.')[0] not in ('configparser','glob','hashlib','ipaddress','json','os','re','shutil','subprocess','sys','threading','time','gi')]; sys.exit(1 if bad else 0)"; nfua_check $? "the root service imports only the standard library and gi"
! grep -nE "[\"'](sudo|pkexec)[\"']|shell=True|os\.system|os\.popen" service/fwservice.py model.py ctrl.py app.py cpl.py wfmsc.py dialogs.py run.py; nfua_check $? "no sudo / pkexec call and no shell in the app and the service"
step firewall  nfua_noscreen python3 tests/test_firewall.py
step bus       nfua_noscreen python3 tests/test_bus.py
step hardening nfua_noscreen python3 tests/test_hardening.py   # wave B0 / H5: stand-in ufw (no ufw program runs)
step apprename nfua_noscreen python3 tests/test_apprename.py   # wave B1: generic app profile names, rules follow (real ufw, sandbox)
step gui       nfua_hidden --app nfua-firewall --look fonts,icons,themes --timeout 500 -- python3 -u tests/gui_test.py
step polish    nfua_hidden --app nfua-firewall --look fonts,icons,themes --screen 1366x768 --scale 1 --timeout 300 -- python3 -u tests/polish_test.py   # wave B2: 1366x768 at 100 %, & in user names, font roles
step processes nfua_hidden --app nfua-firewall --look fonts --timeout 300 -- bash tests/proc_test.sh
step install   nfua_hidden --app nfua-firewall --look fonts --timeout 120 -- bash tests/install_test.sh
step systemstage nfua_noscreen python3 tests/system_stage_test.py   # M3: the package's staged install (service in /usr/libexec/nfua, ufw profiles in /etc), this PC's user install unchanged, --helper refuses where the package is
step rootrename nfua_hidden --app nfua-firewall --look fonts --timeout 300 -- bash tests/rootrename_test.sh   # phase 4 wave 3, fake root only
step retirenames nfua_hidden --app nfua-firewall --look fonts --timeout 120 -- bash tests/retirenames_test.sh   # H-02, fake root only
step appicon   nfua_hidden --app nfua-firewall --look fonts --timeout 120 -- bash -c 'NFUA_FIREWALL_ROOT="$HOME/fake-root" python3 tests/appicon_test.py'
step adminshield nfua_noscreen python3 tests/adminshield_test.py
step filedialog nfua_hidden --app nfua-firewall --look fonts --timeout 120 --allow org.freedesktop.portal.Desktop -- python3 tests/filedialog_test.py   # Browse / Export / Import = the shell's file dialog (stand-in portal)
quick() { nfua_hidden --app nfua-firewall --look fonts --timeout 400 -- bash -c '. "$NFUA_COMMON/nfua_common/testing/hidden.sh"; export NFUA_FW_STOP_PID=$$; eval "$(python3 tests/fixture.py "$W/fw")"; trap "kill \$NFUA_FW_FIXTURE_PIDS 2>/dev/null" EXIT; nfua_quick_starts "$@"' quick "$@"; }
step quickstart  quick -n 30 --app nfua-firewall -- python3 run.py
step quickhold   quick -n 20 --hold 0.4 --app nfua-firewall -- python3 run.py
[ "$(python3 tests/sandbox.py)" = "$HOST_BEFORE" ]; nfua_check $? "after every suite: the real install and ufw config unchanged"
nfua_summary
