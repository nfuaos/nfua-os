#!/bin/bash
# All tests through the shared harness (nfua_common/testing/hidden.sh). Never touches :0 or the
# real settings: the model test runs with no display, the window, the processes and the installer
# run on a private Xvfb + private D-Bus + throwaway HOME. The stand-in machine is built in the
# work folder; the only pass over the real machine is read-only (test_model.py, last part).
cd "$(dirname "$(realpath "$0")")/.." || exit 2
lib() {
    local d
    for d in "${NFUA_COMMON:-}" "$(dirname "$PWD")/nfua-common" "$(dirname "$PWD")"/*/; do
        d=${d%/}
        case "$d" in ""|*-dev) continue;; esac
        [ -f "$d/nfua_common/testing/hidden.sh" ] && { echo "$d"; return; }
    done
}
NFUA_COMMON=$(lib); export NFUA_COMMON
. "$NFUA_COMMON/nfua_common/testing/hidden.sh"
step() {        # step <label> <command...>: one line per suite, every FAIL line shown
    local label=$1; shift
    local out; out=$("$@" 2>&1)
    echo "$out" | grep -E "passed, [0-9]+ failed|quick starts" | tail -1 | sed "s/^\([0-9]\)/$label: \1/"
    echo "$out" | grep '^FAIL'
    nfua_count "$out"
}
python3 -m py_compile *.py service/*.py tests/*.py; nfua_check $? "everything compiles"
! grep -nE '\[\s*"(apt|apt-get|dpkg|sudo|pkexec)"|shell=True|os\.system' drivers.py drvjob.py drvui.py; nfua_check $? "the driver code never runs apt, dpkg, sudo, pkexec or a shell"
python3 -I -c "import ast,sys; t=ast.parse(open('service/devservice.py').read()); bad=[n for n in ast.walk(t) if isinstance(n,(ast.Import,ast.ImportFrom)) and (getattr(n,'module',None) or n.names[0].name).split('.')[0] not in ('json','os','re','sys','threading','time','gi','nfua_common')]; sys.exit(1 if bad else 0)"; nfua_check $? "the root helper imports only the standard library, gi and nfua_common"
! grep -nE "sudo|pkexec|shell=True|os\.system|subprocess" service/devservice.py devctl.py disable.py; nfua_check $? "no sudo, pkexec, shell or subprocess in the helper and the change path"
step model     nfua_noscreen python3 tests/test_model.py
step gui       nfua_hidden --app nfua-devmgr --look fonts,icons,themes --env LC_ALL=uk_UA.UTF-8 --env LANG=uk_UA.UTF-8 --timeout 300 -- python3 tests/gui_test.py
step keys      nfua_hidden --app nfua-devmgr --look fonts --env LC_ALL=uk_UA.UTF-8 --env LANG=uk_UA.UTF-8 --timeout 200 -- python3 tests/keys_test.py
step disable  nfua_noscreen python3 tests/test_disable.py
step bus      nfua_noscreen python3 tests/test_bus.py
step xml      nfua_noscreen python3 tests/xml_check.py
step drivers  nfua_noscreen python3 tests/test_drivers.py
step disgui-dark  nfua_hidden --app nfua-devmgr --look fonts,icons,themes --timeout 300 -- python3 tests/disable_gui_test.py dark
step disgui-light nfua_hidden --app nfua-devmgr --look fonts,icons,themes --timeout 300 -- python3 tests/disable_gui_test.py light
step drvgui-dark  nfua_hidden --app nfua-devmgr --look fonts,icons,themes --timeout 300 -- python3 tests/drivers_gui_test.py dark
step drvgui-light nfua_hidden --app nfua-devmgr --look fonts,icons,themes --timeout 300 -- python3 tests/drivers_gui_test.py light
step fit1366  nfua_hidden --app nfua-devmgr --screen 1366x768 --scale 1 --look fonts,icons,themes --timeout 300 -- python3 tests/fit_test.py   # X5
step light     nfua_hidden --app nfua-devmgr --look fonts,icons,themes --timeout 200 -- python3 tests/theme_test.py light
step themefile nfua_hidden --app nfua-devmgr --look fonts,icons,themes --timeout 200 -- python3 tests/theme_test.py file
step processes nfua_hidden --app nfua-devmgr --look fonts --timeout 300 -- bash tests/proc_test.sh
step install   nfua_hidden --app nfua-devmgr --look fonts --timeout 120 -- bash tests/install_test.sh
step rootrename nfua_hidden --app nfua-devmgr --look fonts --timeout 120 -- bash tests/rootrename_test.sh
step retirenames nfua_hidden --app nfua-devmgr --look fonts --timeout 120 -- bash tests/retirenames_test.sh   # H-02, fake root only
step stage    nfua_noscreen python3 tests/system_stage_test.py   # M3: install.py --system --destdir (helper per plan 3.3) + the user install as before, fake roots only
quick() { nfua_hidden --app nfua-devmgr --look fonts --timeout 400 -- bash -c '. "$NFUA_COMMON/nfua_common/testing/hidden.sh"; nfua_quick_starts "$@"' quick "$@"; }
step quickstart  quick -n 40 --app nfua-devmgr -- python3 run.py
step quickhold   quick -n 40 --hold 0.3 --app nfua-devmgr -- python3 run.py
nfua_summary
