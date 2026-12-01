#!/bin/bash
# All tests. Never touches :0, the real /etc, /boot, /var, the system or session bus, or the
# real ~/.config/environment.d:
#  - the root helper's logic runs on a throwaway root with a stand-in update-grub;
#  - the helper over a private dbus-daemon with a stand-in polkit, hostnamed and systemd (tests/svc_main.py,
#    tests/stand_ins.py); environment.d against systemd's real generator on throwaway folders (read-only);
#  - windows on a private hidden screen + private D-Bus + throwaway HOME (nfua_hidden, :100 and up);
#  - the installer against a fake root with a trap sudo; install.py itself refuses sudo inside a
#    harness or with a throwaway HOME; the real install is fingerprinted before / after each suite.
cd "$(dirname "$(realpath "$0")")/.." || exit 2
lib() {
    local d
    for d in "${NFUA_COMMON:-}" "$(dirname "$PWD")/nfua-common" "$(getent passwd "$(id -u)" | cut -d: -f6)/Claude/nfua-common" "$(dirname "$PWD")"/*/; do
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
HOST_BEFORE=$(python3 tests/fixture.py --host-checks)
python3 -m py_compile *.py service/*.py tests/*.py; nfua_check $? "everything compiles"
python3 -I -c "import ast,sys; t=ast.parse(open('service/spservice.py').read()); bad=[n.names[0].name for n in ast.walk(t) if isinstance(n,(ast.Import,ast.ImportFrom)) and (getattr(n,'module',None) or n.names[0].name).split('.')[0] not in ('difflib','glob','hashlib','json','os','re','shlex','shutil','subprocess','sys','tempfile','threading','time','gi')]; sys.exit(1 if bad else 0)"; nfua_check $? "the root helper imports only the standard library and gi"
python3 -I -c "import ast,sys; t=ast.parse(open('signin.py').read()+open('envd.py').read()); bad=[n for n in ast.walk(t) if isinstance(n,(ast.Import,ast.ImportFrom)) and (getattr(n,'module',None) or n.names[0].name).split('.')[0] in ('PyQt6','gi','nfua_common','wire','spservice','sysbus')]; sys.exit(1 if bad else 0)"; nfua_check $? "the sign-in importer loads no Qt, gi or library"
! grep -nE "[\"'](sudo|pkexec)[\"']|shell=True|os\.system|os\.popen" service/spservice.py sysbus.py envmodel.py envdlg.py props.py restore.py startup.py perf.py profiles.py sysinfo.py app.py run.py signin.py envd.py ui.py; nfua_check $? "no sudo / pkexec call and no shell in the app, the helper and the importer"
python3 -c "
import re,sys; sys.path.insert(0,'service'); import spservice as sp
pol=open('system/io.github.nfuaos.sysprop.policy').read()
used={v for k,v in vars(sp).items() if k.startswith('ACTION_')}
sys.exit(0 if all('id=\"%s\"' % a in pol for a in used) else 1)"; nfua_check $? "the polkit policy has every action the helper asks for"
! grep -nE "Arial|DejaVu Sans|Proton|NVIDIA|Chrome|Chromium|Electron|Ubuntu always|claude-chrome" *.py; nfua_check $? "no fixed font family, third-party name or this PC's own files in the app's code (X2)"
! grep -rn "use_compositing" --include=*.py . | grep -v "tests/gui_test.py"; nfua_check $? "nothing writes the xfwm4 compositor key"
step policy    python3 -I tests/policy_check.py      # every polkit allow_* value is valid, every helper action listed (H-33)
step service   nfua_noscreen python3 tests/test_service.py
step envd      nfua_noscreen python3 tests/test_envd.py
step bus       nfua_noscreen python3 tests/test_bus.py
step remote    nfua_offscreen python3 tests/remote_test.py
step gui       nfua_hidden --app nfua-sysprop --look fonts,icons,themes --timeout 500 -- python3 -u tests/gui_test.py
step place     nfua_hidden --app nfua-sysprop --look fonts --timeout 200 -- python3 -u tests/place_test.py   # reopens at its last place (winstate.remember)
step processes nfua_hidden --app nfua-sysprop --look fonts --timeout 300 -- bash tests/proc_test.sh
step install   nfua_hidden --app nfua-sysprop --look fonts --timeout 120 -- bash tests/install_test.sh
step rootrename nfua_hidden --app nfua-sysprop --look fonts --timeout 120 -- bash tests/rootrename_test.sh   # install.py --root-rename [--undo] on fake roots (wave 3)
step appicon   nfua_hidden --app nfua-sysprop --look fonts --timeout 120 -- bash -c 'NFUA_SYSPROP_INSTALL_ROOT="$HOME/fake-root" python3 tests/appicon_test.py'
step adminshield nfua_noscreen python3 tests/adminshield_test.py
step b2        nfua_hidden --app nfua-sysprop --look fonts --timeout 300 -- python3 -u tests/b2_test.py   # UTC keeps Startup open, late callbacks, access keys, font roles, Dark <-> Light icons
step fit       nfua_hidden --app nfua-sysprop --look fonts --screen 1366x728 --scale 1 --timeout 200 -- python3 -u tests/fit_test.py   # 1366x768 at 100 % minus a taskbar: every window fits
step fit720    nfua_hidden --app nfua-sysprop --look fonts --screen 1280x680 --scale 1 --timeout 200 -- python3 -u tests/fit_test.py   # 1280x720: Startup clamped, its body scrolls
step stage     nfua_noscreen python3 tests/system_stage_test.py   # M3: the package's staged install (helper in /usr/libexec/nfua, Xsession.d importer hook), install.py refuses where the package is, the user install unchanged
step filedialog nfua_hidden --app nfua-sysprop --look fonts --timeout 120 --allow org.freedesktop.portal.Desktop -- python3 tests/filedialog_test.py   # Save / Browse = the shell's file dialog (stand-in portal)
quick() { nfua_hidden --app nfua-sysprop --look fonts --timeout 400 -- bash -c '. "$NFUA_COMMON/nfua_common/testing/hidden.sh"; export NFUA_SP_STOP_PID=$$; eval "$(python3 tests/fixture.py "$W/sp")"; trap "kill \$NFUA_SP_FIXTURE_PIDS 2>/dev/null" EXIT; export NFUA_SP_TOOLS_STATE="$W" NFUA_SYSPROP_TOOLS_DIR="$PWD/tests/bin"; nfua_quick_starts "$@"' quick "$@"; }
step quickstart  quick -n 30 --app nfua-sysprop -- python3 run.py
step quickhold   quick -n 20 --hold 0.4 --app nfua-sysprop -- python3 run.py --tab advanced
[ "$HOST_BEFORE" = "$(python3 tests/fixture.py --host-checks)" ]; nfua_check $? "after the whole run: the real install, /etc, /boot, environment.d, ~/.xsessionrc unchanged"
nfua_summary
