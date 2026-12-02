#!/bin/bash
# Every suite of App Installer through the shared harness. Nothing real is ever installed, removed or updated:
# stand-in apt-get / apt-cache / dpkg-query / check-patches act on a fake package world in each test's own
# folder, the root helper runs on a private bus with a stand-in polkit, and the last step checks that the real
# package database, apt lists and helper folders did not change during the run.
cd "$(dirname "$(realpath "$0")")/.." || exit 2
if [ -z "${NFUA_COMMON:-}" ]; then
    for d in ../nfua-common ../*/; do
        [ -f "$d/nfua_common/testing/hidden.sh" ] && { NFUA_COMMON=$(cd "$d" && pwd); break; }
    done
fi
export NFUA_COMMON="${NFUA_COMMON:-$(dirname "$PWD")/nfua-common}"
. "$NFUA_COMMON/nfua_common/testing/hidden.sh"
step() {        # step <label> <command...>: one line per suite, every FAIL line shown
    local label=$1; shift
    local out rc; out=$("$@" 2>&1); rc=$?
    out=$(echo "$out" | grep -v "propagateSizeHints\|does not support raise")
    echo "$out" | grep -E "passed, [0-9]+ failed" | tail -1 | sed "s/^/$label: /"
    echo "$out" | grep -E '^FAIL|Traceback|Error' | head -20
    nfua_count "$out" "$rc" "$label"
}
before=$(nfua_noscreen python3 tests/real_counts.py)
python3 -m py_compile $(git ls-files "*.py") tests/standins/standin.py 2>&1; nfua_check $? "everything compiles"
bash -n tools/vkcapture-build.sh && bash -n tools/gamecapture-build.sh; nfua_check $? "the build scripts parse"
python3 -I tests/stdlib_only.py; nfua_check $? "names, aptplan, debfile and the helper import only the standard library (and gi)"
! grep -nE "shell=True|os\.system|\[\"(sudo|pkexec)\"|pkexec " nfua_install/*.py nfua_install/ui/*.py service/*.py
nfua_check $? "no shell, sudo or pkexec in the code"
! grep -nE "dist-upgrade|do-release-upgrade|allow-change-held" nfua_install/*.py nfua_install/ui/*.py service/*.py install.py | grep -vE 'FORBIDDEN|Never built|no release upgrade|no dist-upgrade|"--allow-unauthenticated"'
nfua_check $? "no release upgrade, dist-upgrade or hold change anywhere (only in the forbidden list and texts)"
! grep -nE '\.autostart\(|xfce_hotkey|"unattended-upgrade|"pkcon"|"packagekitd?"|setInterval' install.py nfua_install/*.py nfua_install/ui/*.py service/*.py
nfua_check $? "no autostart, unattended-upgrades, PackageKit or repeating check"
[ "$(grep -lE 'OnCalendar=' install.py nfua_install/*.py nfua_install/ui/*.py service/*.py | tr '\n' ' ')" = "nfua_install/autocfg.py nfua_install/makerauto.py " ]
nfua_check $? "the only schedules: the automatic-updates timer (autocfg, switched by the helper) and its user-side twin for makers' version checks (makerauto, there only while automatic updates are on)"
! grep -nE '"enable"' install.py nfua_install/*.py nfua_install/ui/*.py | grep -v "^nfua_install/makerauto.py:"
nfua_check $? "nothing but the helper's SetAuto enables the system timer (install.py ships it disabled); makerauto only the user timer"
! grep -nE 'urlopen|\.download\(' nfua_install/makerauto.py
nfua_check $? "the makers' check timer never downloads (it runs --check: versions only)"
grep -q '"enabled": False' nfua_install/autocfg.py; nfua_check $? "automatic updates are off by default"
step core      nfua_noscreen python3 tests/test_core.py
step cli       nfua_noscreen python3 tests/test_cli.py
step bus       nfua_noscreen python3 tests/test_bus.py
step rootsafety nfua_noscreen python3 tests/test_rootsafety.py
step updates   nfua_noscreen python3 tests/test_updates.py
step engine    nfua_noscreen python3 tests/test_engine.py
step channel   nfua_noscreen python3 tests/test_channel.py
step language  nfua_noscreen python3 tests/test_language.py
step debconf   nfua_noscreen python3 tests/test_debconf.py
step curated   nfua_noscreen python3 tests/test_curated.py
step alternatives nfua_noscreen python3 tests/test_alternatives.py
step applaunch nfua_noscreen python3 tests/test_applaunch.py
step programs  nfua_noscreen python3 tests/test_programs.py
step r7-r8-pro nfua_noscreen python3 tests/test_r7_r8_pro.py
step geproton  nfua_noscreen python3 tests/test_geproton.py
step appicons  nfua_offscreen python3 tests/test_appicons.py
step packages  nfua_noscreen python3 tests/test_packages.py
step appimage  nfua_noscreen python3 tests/test_appimage.py
step extras    nfua_noscreen python3 tests/test_extras.py
step flatpak   nfua_noscreen python3 tests/test_flatpak.py
step stage     nfua_noscreen python3 tests/system_stage_test.py   # M3: the package's staged install (helper folder, timer not enabled), the package's helper version / timer found, --helper refuses where the package is, the user install unchanged
step install   nfua_hidden --app nfua-install --look fonts --timeout 180 -- bash tests/install_test.sh
step ui-dark   nfua_offscreen python3 tests/test_ui.py dark
step ui-light  nfua_offscreen python3 tests/test_ui.py light
step clipcheck nfua_offscreen python3 tests/test_clipcheck.py
step place     nfua_hidden --app nfua-install --look fonts --timeout 120 -- python3 tests/test_place.py   # reopens at its last place (winstate.remember)
step filedialog nfua_hidden --app nfua-install --look fonts --timeout 120 --allow org.freedesktop.portal.Desktop -- python3 tests/test_filedialog.py   # Add an AppImage = the shell's file dialog (stand-in portal)
icons_ok=0; for d in icons/app icons/tabs; do (cd $d && grep -v '^#' SOURCE.txt | awk '{print $1"  "$2}' | sha256sum --quiet -c -) || icons_ok=1; done; nfua_check $icons_ok "the user's App Installer icons are 1:1 copies (SOURCE.txt hashes)"
python3 -c "import sys; sys.path.insert(0, '$NFUA_COMMON'); from nfua_common import assets; m = assets.load('assets/slots.json'); bad = [(s, z) for s in ('install.app', 'install.updates', 'install.browse', 'install.appimage', 'install.flatpak', 'install.extras', 'install.history', 'install.gaming') for z in (16, 24, 32, 48) if not (m.resolve(s, z).path or '').endswith('_%d.png' % z)]; print(bad); sys.exit(1 if bad else 0)"; nfua_check $? "the app and tab slots draw the exact-size picture at 16, 24, 32, 48 (no scaling)"
python3 -c "import sys; sys.path.insert(0, '$NFUA_COMMON'); from nfua_common import assets; m = assets.load('assets/slots.json'); bad = [s for s in m.order if m.resolve(s, 16).kind == 'none']; print(bad); sys.exit(1 if bad else 0)"; nfua_check $? "every icon slot draws (fallback at least)"
after=$(nfua_noscreen python3 tests/real_counts.py)
[ "$before" = "$after" ]; nfua_check $? "the real package database, apt lists and helper folders are unchanged" "$before -> $after"
nfua_summary
