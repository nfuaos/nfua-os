#!/bin/bash
# The tests that need a real X11 screen, on nfua_common's hidden harness (private Xvfb, private
# D-Bus, throwaway HOME; never :0).
#
#   tests/gui.sh hidden_bench [out_dir]               cold start / hand-over times, clipboard, memory
#   tests/gui.sh stress_process [rounds]             quit / signals / resident copy, real processes
#   tests/gui.sh xfce_check                          under xfwm4: class, frame, full screen
#   tests/gui.sh wm_place                            under xfwm4: maximise / restore, raise, saved place
#   tests/gui.sh test_restart                        run.py --restart (detached start: the harness has no user manager)
#   tests/gui.sh filedialog_test                     Open / Make a copy / Copy to / Move to = the shell's file dialog
#                                                    (a stand-in portal on the private bus: --allow lets it own the name)
#
# xfce_check and wm_place run with the window manager (the harness starts xfwm4, compositor off); the others
# without one, as they always did.

_apps=$(dirname "$(dirname "$(realpath "$0")")")   # the folder that holds the shell's project folders
_lib=${NFUA_COMMON:-}
if [ -z "$_lib" ]; then          # the library's folder: the live one first, a development worktree only when there is no other
    for _h in "$_apps"/*/nfua_common/testing/hidden.sh; do
        [ -f "$_h" ] || continue
        _c=$(dirname "$(dirname "$(dirname "$_h")")")
        case $_c in *-dev) [ -n "$_dev" ] || _dev=$_c ;; *) _lib=$_c; break ;; esac
    done
    _lib=${_lib:-$_dev}
fi
. "$_lib/nfua_common/testing/hidden.sh"
cd "$(dirname "$(realpath "$0")")/.." || exit 2
name=${1:?usage: tests/gui.sh hidden_bench|stress_process|xfce_check|wm_place|test_restart|filedialog_test [args]}
shift
case $name in
    hidden_bench|stress_process) wm=--no-wm ;;
    xfce_check|wm_place) wm= ;;
    test_restart) wm=--no-wm ;;
    filedialog_test) wm="--no-wm --allow org.freedesktop.portal.Desktop" ;;
    *) echo "unknown test $name" >&2; exit 2 ;;
esac
nfua_hidden --app nfua-photoviewer $wm --timeout 1800 -- python3 "tests/$name.py" "$@"
