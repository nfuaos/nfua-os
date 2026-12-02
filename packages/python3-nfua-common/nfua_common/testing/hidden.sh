# Hidden-screen test harness for bash suites. SOURCE this file:
#
#   . "${NFUA_COMMON:-$(getent passwd "$(id -u)" | cut -d: -f6)/<apps>/nfua-common}/nfua_common/testing/hidden.sh"
#
#   nfua_hidden --app nfua-calc -- python3 tests/gui_test.py     # private Xvfb + D-Bus + HOME
#   nfua_offscreen python3 tests/test_ui.py                      # Qt offscreen, no screen at all
#   nfua_noscreen  python3 tests/test_engine.py                  # no display variables at all
#   nfua_key press alt+d                                         # inside nfua_hidden: real keys (testing/keys.py)
#   nfua_shot FILE [WINDOW-ID]                                   # inside nfua_hidden: PNG of the hidden screen
#   nfua_wait_painted WINDOW-ID [SECONDS]                        # inside nfua_hidden: the window shows a picture
#   nfua_kill_session_procs NAME…                                # inside nfua_hidden: end the session's own processes by name
#   nfua_quick_starts -n 40 --app nfua-x -- python3 run.py       # inside nfua_hidden: N starts and quits, no crash
#   nfua_count "$out"; nfua_summary                               # "N passed, M failed", exit code
#
# nfua_hidden takes the options of hidden.py (--app --work --screen --dpi --scale --no-wm
# --xfsettingsd --no-bus --real-home --home DIR --look LIST --allow NAME --env K=V --pass NAME
# --pass-prefix PREFIX --wm-key KEYS=ACTION --path DIR --real-bin --compositor
# --timeout S --keep) and
# returns the command's exit code. Everything it guarantees is written at the top of
# hidden.py; there is ONE implementation (the Python file), this is only its bash face.
#
# All three switch nfua_common.restart to its test mode (NFUA_COMMON_RESTART_TEST: systemd is
# never touched, unit calls are recorded; restart.test_calls()).
# All three pin the regional format of nfua_common.fmt to en_US (NFUA_SHELL_REGION=en_US:en_US)
# and the dark / light mode of nfua_common.theme to dark (NFUA_SHELL_THEME=dark; =light for the
# other look, empty to test the mode FILE), and font smoothing of nfua_common.fonts to off
# (NFUA_SHELL_FONT_SMOOTHING=off; empty to test the setting file),
# so texts in tests do not depend on the machine; set NFUA_SHELL_REGION= (empty) to test the
# region file itself.
#
# Rules it enforces: never :0; the private runtime folder is in the environment of
# dbus-run-session itself; QT_NO_XDG_DESKTOP_PORTAL=1; clean environment; leftovers ended.

_NFUA_TESTING_DIR=$(dirname "$(realpath "${BASH_SOURCE[0]}")")
NFUA_COMMON_ROOT=$(dirname "$(dirname "$_NFUA_TESTING_DIR")")
NFUA_PASSED=0
NFUA_FAILED=0

# Old names while apps move to the new ones (0.2.0, nfua_common.legacy): the library's own
# nfua_common/data/legacy-names.txt (0.2.28) and any legacy-names.txt in a package folder next to it. Called through the alias's old names
# ($NFUA_LEGACY_MIRROR=1), screenless runs give each new environment name its old names too (the
# same value); hidden.py does the same in Python.
declare -gA _NFUA_OLD_ENV=() _NFUA_OLD_FOLDER=()
_nfua_read_legacy() {
    local f kind new old
    for f in "$NFUA_COMMON_ROOT"/nfua_common/data/legacy-names.txt "$NFUA_COMMON_ROOT"/*/legacy-names.txt; do
        [ -f "$f" ] || continue
        while read -r kind new old; do
            old=${old%%#*}
            [ -n "$old" ] || continue
            case "$kind" in
                env)    _NFUA_OLD_ENV[$new]="${_NFUA_OLD_ENV[$new]:+${_NFUA_OLD_ENV[$new]} }$old";;
                folder) _NFUA_OLD_FOLDER[$new]="${_NFUA_OLD_FOLDER[$new]:+${_NFUA_OLD_FOLDER[$new]} }$old";;
            esac
        done < <(sed 's/#.*//' "$f")
    done
}
_nfua_read_legacy
# eval "$(_nfua_adopt_old [old-wins])" at the top of a function: a new name that is not set
# takes the value of a set old name (with old-wins: also when the new one is set), as a local
# exported variable of that function only (a suite that still sets the old names keeps working).
_nfua_adopt_old() {
    local new o
    for new in "${!_NFUA_OLD_ENV[@]}"; do
        for o in ${_NFUA_OLD_ENV[$new]}; do
            if [ "${!o+set}" = set ] && { [ "${1:-}" = old-wins ] || [ "${!new+set}" != set ]; }; then
                printf 'local -x %s=%q\n' "$new" "${!o}"
                break
            fi
        done
    done
}
# _nfua_mirror_args NAME=VALUE...: prints (NUL-separated) the arguments plus OLD=VALUE for every
# new name that has old names (an argument that is already an old name is kept as it is).
_nfua_mirror_args() {
    local a k o
    for a in "$@"; do
        printf '%s\0' "$a"
        case "$a" in
            *=*) k=${a%%=*}
                 for o in ${_NFUA_OLD_ENV[$k]:-}; do printf '%s\0' "$o=${a#*=}"; done;;
        esac
    done
}

nfua_hidden() {
    eval "$(_nfua_adopt_old)"
    /usr/bin/python3 "$_NFUA_TESTING_DIR/hidden.py" "$@"
}

# The session bus of a screenless run leads nowhere and its runtime folder is a throwaway one
# (0.1.21): only unsetting DBUS_SESSION_BUS_ADDRESS let libdbus / GDBus / xfconf fall back to
# $XDG_RUNTIME_DIR/bus = the REAL session bus. A runtime folder the caller set that is not under
# /run/user is kept. NFUA_NO_BUS is the address (also nfua_common.testing.offscreen.NO_BUS).
NFUA_NO_BUS="unix:path=/nonexistent/nfua-common-no-bus"

# No root for tests (0.1.27; testing.sudo_shim is the Python face): a sudo stand-in first on PATH,
# the shell tools' allow-list shim ($NFUA_TEST_SUDO_SHIM from nfua-shell --test, else its installed
# folder) or the library's refuse-all fallback, and NFUA_TEST_NO_ROOT=1 by default.
_nfua_root_env() {
    eval "$(_nfua_adopt_old)"
    local shim=${NFUA_TEST_SUDO_SHIM:-} apps
    _nfua_root_args=()
    if [ -n "$shim" ] && [ -f "$shim/sudo" ] && [ -x "$shim/sudo" ]; then
        _nfua_root_args=("NFUA_TEST_NO_ROOT=${NFUA_TEST_NO_ROOT:-1}" "NFUA_TEST_SUDO_SHIM=$shim")
        [ "${NFUA_TEST_ROOT+set}" = set ] && _nfua_root_args+=("NFUA_TEST_ROOT=$NFUA_TEST_ROOT")
    else
        apps=${NFUA_APPS_DIR:-$(dirname "$NFUA_COMMON_ROOT")}    # legacy.apps_dir()
        shim=$apps/nfua-shell/tools/test-sudo
        if ! [ -d "$apps/nfua-shell" ]; then
            local o
            for o in ${_NFUA_OLD_FOLDER[nfua-shell]:-}; do
                [ -d "$apps/$o" ] && { shim=$apps/$o/tools/test-sudo; break; }
            done
        fi
        { [ -f "$shim/sudo" ] && [ -x "$shim/sudo" ]; } || shim=$_NFUA_TESTING_DIR/nosudo
        _nfua_root_args=("NFUA_TEST_NO_ROOT=1" "NFUA_TEST_ROOT=" "NFUA_TEST_SUDO_SHIM=$shim")
    fi
    [ -n "${NFUA_TEST_ROOT_LOG:-}" ] && _nfua_root_args+=("NFUA_TEST_ROOT_LOG=$NFUA_TEST_ROOT_LOG")
    _nfua_root_args+=("PATH=$(_nfua_path_with_shim "$shim" "$PATH")")
}
# The shim goes right BEFORE the first PATH folder whose sudo is the real one (first of all when
# there is none): a test's own sudo stand-in earlier on PATH keeps winning (same rule as Python).
_nfua_path_with_shim() {
    local shim=$1 rest=$2 out="" d placed="" real
    real=$(readlink -f /usr/bin/sudo 2>/dev/null)
    local IFS=:
    for d in $rest; do
        [ -z "$d" ] || [ "$d" = "$shim" ] && continue
        if [ -z "$placed" ] && [ -e "$d/sudo" ] && { [ "$(readlink -f "$d/sudo")" = "$real" ] || { [ -u "$d/sudo" ] && [ "$(stat -c %u "$d/sudo")" = 0 ]; }; }; then
            out=${out:+$out:}$shim; placed=1
        fi
        out=${out:+$out:}$d
    done
    [ -n "$placed" ] && echo "$out" || echo "$shim${out:+:$out}"
}

_nfua_screenless() {           # _nfua_screenless ENV-ARGS... -- COMMAND...
    eval "$(_nfua_adopt_old)"
    local run="" rc args=() _nfua_root_args=()
    _nfua_root_env
    while [ "$#" -gt 0 ] && [ "$1" != "--" ]; do args+=("$1"); shift; done
    shift
    case "${XDG_RUNTIME_DIR:-}" in
        ""|/run/user/*)
            run=$(mktemp -d "${TMPDIR:-/tmp}/nfua-run-XXXXXX") || return 70
            chmod 700 "$run"
            args+=("XDG_RUNTIME_DIR=$run");;
    esac
    args+=("${_nfua_root_args[@]}")
    if [ "${NFUA_LEGACY_MIRROR:-}" = 1 ]; then       # called through the alias's old names (0.2.0)
        local mirrored=() m
        while IFS= read -r -d '' m; do mirrored+=("$m"); done < <(_nfua_mirror_args "${args[@]}")
        args=("${mirrored[@]}")
    fi
    local _p _v _drop_agent=()
    while read -r _p; do
        eval 'for _v in "${!'"$_p"'@}"; do _drop_agent+=(-u "$_v"); done'
    done < <(awk '$1 == "prefix" && $2 ~ /^[A-Za-z_][A-Za-z0-9_]*$/ {print $2}' "$NFUA_COMMON_ROOT/nfua_common/data/automation.txt" 2>/dev/null)
    args+=("GIO_USE_VFS=${GIO_USE_VFS:-local}")     # 0.1.28: no gvfs (it may start wsdd, which we cannot end)
    local nocore=()                         # 0.1.29: RLIMIT_CORE 1 byte (ulimit -c 1 would be 1 KB)
    command -v prlimit >/dev/null 2>&1 && nocore=(prlimit --core=1:1 --)
    env -u DBUS_SESSION_BUS_PID "${_drop_agent[@]}" "${args[@]}" DBUS_SESSION_BUS_ADDRESS="$NFUA_NO_BUS" "${nocore[@]}" "$@"
    rc=$?
    case "$run" in
        "${TMPDIR:-/tmp}"/nfua-run-??????) rm -rf -- "$run";;
    esac
    return $rc
}

# Qt offscreen: platform forced (the agent shell exports xcb + DISPLAY=:0), session variables
# dropped. No private HOME here: a Python test gets one from testing.offscreen.setup().
nfua_offscreen() {
    eval "$(_nfua_adopt_old)"
    _nfua_screenless -u DISPLAY -u WAYLAND_DISPLAY -u QT_SCREEN_SCALE_FACTORS -u QT_AUTO_SCREEN_SCALE_FACTOR \
        -u WINIT_X11_SCALE_FACTOR \
        -u SESSION_MANAGER -u DESKTOP_STARTUP_ID -u XDG_ACTIVATION_TOKEN \
        -u QT_QPA_PLATFORMTHEME \
        QT_QPA_PLATFORM=offscreen QT_NO_XDG_DESKTOP_PORTAL=1 XDG_CURRENT_DESKTOP=XFCE NFUA_HARNESS=offscreen \
        NFUA_SHELL_REGION="${NFUA_SHELL_REGION-en_US:en_US}" \
        NFUA_LANGUAGE="${NFUA_LANGUAGE-en}" \
        NFUA_SHELL_THEME="${NFUA_SHELL_THEME-dark}" \
        NFUA_SHELL_SCALE_DEFAULT="${NFUA_SHELL_SCALE_DEFAULT-2}" \
        NFUA_SHELL_FONT_SMOOTHING="${NFUA_SHELL_FONT_SMOOTHING-off}" \
        NFUA_SYSTEM_XFCONF_DIR="${NFUA_SYSTEM_XFCONF_DIR-}" \
        NFUA_COMMON_RESTART_TEST="${NFUA_COMMON_RESTART_TEST-/dev/null}" \
        PYTHONPATH="$NFUA_COMMON_ROOT${PYTHONPATH:+:$PYTHONPATH}" NFUA_COMMON="$NFUA_COMMON_ROOT" -- "$@"
}

# No GUI at all: for engine / logic tests that must not even find a display.
nfua_noscreen() {
    eval "$(_nfua_adopt_old)"
    _nfua_screenless -u DISPLAY -u WAYLAND_DISPLAY -u WINIT_X11_SCALE_FACTOR -u SESSION_MANAGER NFUA_HARNESS=noscreen \
        NFUA_SHELL_REGION="${NFUA_SHELL_REGION-en_US:en_US}" \
        NFUA_LANGUAGE="${NFUA_LANGUAGE-en}" \
        NFUA_SHELL_THEME="${NFUA_SHELL_THEME-dark}" \
        NFUA_SHELL_SCALE_DEFAULT="${NFUA_SHELL_SCALE_DEFAULT-2}" \
        NFUA_SHELL_FONT_SMOOTHING="${NFUA_SHELL_FONT_SMOOTHING-off}" \
        NFUA_SYSTEM_XFCONF_DIR="${NFUA_SYSTEM_XFCONF_DIR-}" \
        NFUA_COMMON_RESTART_TEST="${NFUA_COMMON_RESTART_TEST-/dev/null}" \
        PYTHONPATH="$NFUA_COMMON_ROOT${PYTHONPATH:+:$PYTHONPATH}" NFUA_COMMON="$NFUA_COMMON_ROOT" -- "$@"
}

# Picture of the hidden screen (or of one window by X id) as PNG, device pixels. Only inside
# nfua_hidden; refuses the real screen.   nfua_shot shots/main.png [WINDOW-ID]
nfua_shot() {
    eval "$(_nfua_adopt_old)"
    python3 "$_NFUA_TESTING_DIR/hidden.py" --shot "$@"
}

# Wait until a window shows a picture (mapped is not painted). Only inside nfua_hidden.
#   nfua_wait_painted WINDOW-ID [SECONDS]      exit 0 = painted, 1 = not within the time
nfua_wait_painted() {
    eval "$(_nfua_adopt_old)"
    python3 "$_NFUA_TESTING_DIR/hidden.py" --wait-painted "$@"
}

# Real key presses on the hidden screen (never xdotool key). Only inside nfua_hidden; refuses any
# other display.   nfua_key press alt+d | type TEXT | hold alt | release alt | layouts us,ua | group 1
#                  nfua_key --window ID press F11      nfua_key --title Notepad press ctrl+s
# N quick starts and quits of an app, none may crash (testing/startquit.py). Inside nfua_hidden
# (or nfua_offscreen for an app with a socket):   nfua_quick_starts -n 40 --app nfua-x -- python3 run.py
nfua_quick_starts() {
    eval "$(_nfua_adopt_old)"
    PYTHONPATH="$NFUA_COMMON_ROOT${PYTHONPATH:+:$PYTHONPATH}" /usr/bin/python3 -m nfua_common.testing.startquit "$@"
}

# End this hidden session's processes by exact name (TERM, then KILL after 2 s). Never reaches a
# process outside the session, whatever its name.   nfua_kill_session_procs xfce4-session explorer.py
nfua_kill_session_procs() {
    eval "$(_nfua_adopt_old)"
    /usr/bin/python3 "$_NFUA_TESTING_DIR/sessionkill.py" session "$@"
}

nfua_key() {
    eval "$(_nfua_adopt_old)"
    python3 -m nfua_common.testing.keys "$@"
}

# Real mouse input on the hidden screen, same guard (device pixels).
#   nfua_mouse move X Y | click [X Y] [--button N] [--count N] | drag X1 Y1 X2 Y2 | scroll N | position
nfua_mouse() {
    eval "$(_nfua_adopt_old)"
    python3 -m nfua_common.testing.mouse "$@"
}

# One check from bash:  nfua_check $? "what was checked" ["detail when it fails"]
nfua_check() {
    if [ "$1" = 0 ]; then
        echo "PASS $2"; NFUA_PASSED=$((NFUA_PASSED + 1))
    else
        echo "FAIL $2${3:+  ($3)}"; NFUA_FAILED=$((NFUA_FAILED + 1))
    fi
}

# Add the PASS / FAIL lines of a captured output (or of a results file with -f) to the totals.
# nfua_count TEXT [RC [NAME]]   /   nfua_count -f FILE [RC [NAME]]
# Adds the PASS / FAIL lines of a step's output to the totals. Since 0.1.27 a step that ended
# badly is ONE more failure, with a FAIL line saying why (a crashed step used to count as passed:
# a run that crashed inside hidden.py still showed PASS 142/0):
#   - RC (the step's exit status) is not 0 while the step reported no FAIL of its own; pass it:
#         out=$(nfua_hidden ... -- python3 tests/x.py); rc=$?; ...; nfua_count "$out" "$rc"
#     (it cannot be taken from $? here: suites run a grep between the step and this line);
#   - its output holds "Traceback (most recent call last)", "Segmentation fault", "core dumped"
#     or "Fatal Python error" on a line that is not a PASS / FAIL line (a check may name them)
#     (put 2>&1 on the step to have stderr looked at too);
#   - it printed no result line: "N passed, M failed" (check.Checks, nfua_summary) or a
#     nfua_quick_starts line.
nfua_count() {
    local text rc name p f why=() crash
    if [ "$1" = -f ]; then text=$(cat "$2" 2>/dev/null); rc=${3-}; name=${4-}; else text=$1; rc=${2-}; name=${3-}; fi
    p=$(printf '%s\n' "$text" | grep -c '^PASS')
    f=$(printf '%s\n' "$text" | grep -c '^FAIL')
    NFUA_PASSED=$((NFUA_PASSED + p)); NFUA_FAILED=$((NFUA_FAILED + f))
    if [ -n "$rc" ] && [ "$rc" != 0 ] && [ "$f" = 0 ]; then
        why+=("exit $rc without a FAIL of its own")
    fi
    crash=$(printf '%s\n' "$text" | grep -v -E '^(PASS|FAIL)' | grep -m1 -E 'Traceback \(most recent call last\)|Segmentation fault|core dumped|Fatal Python error')
    [ -n "$crash" ] && why+=("crash text in its output: ${crash:0:120}")
    if ! printf '%s\n' "$text" | grep -qE '[0-9]+ passed, [0-9]+ failed|[0-9]+ quick starts and quits in'; then
        why+=("no result line (last line: $(printf '%s\n' "$text" | grep -v '^\s*$' | tail -1 | cut -c1-100))")
    fi
    if [ "${#why[@]}" -gt 0 ]; then
        local IFS=';'
        echo "FAIL ${name:+$name: }the step ended badly: ${why[*]}"
        NFUA_FAILED=$((NFUA_FAILED + 1))
        return 1
    fi
    return 0
}
nfua_summary() {             # the result line; non-zero when anything failed (a step that ended badly too)
    echo "$NFUA_PASSED passed, $NFUA_FAILED failed"
    [ "$NFUA_FAILED" = 0 ]
}

# Hidden X servers of this user that are still running (to report leftovers; kills nothing).
nfua_leftover_screens() {
    pgrep -u "$(id -u)" -a Xvfb 2>/dev/null
}
