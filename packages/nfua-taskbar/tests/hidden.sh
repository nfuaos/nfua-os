#!/bin/bash
# Run a command against a throwaway taskbar on the shared hidden-screen harness of nfua_common
# (private Xvfb + private D-Bus + private runtime folder; never :0, never the real config, real
# volume, real network or real session).
#   hidden.sh <workdir> <command...>     e.g. hidden.sh /tmp/x python3 tests/drive.py
# Inside: DISPLAY (= $NFUA_HIDDEN_DISPLAY, so nfua_common.testing.keys may press keys), a throwaway
# HOME (<workdir>/home) holding a COPY of ~/.config/xfce4 + gtk-3.0 (same theme and fonts as the
# real session; the real icons and themes are only readable through $NFUA_LOOK), xfconfd +
# xfsettingsd + xfwm4 without compositor, GTK scale 2 on a 3840x2160 screen, the stand-ins of
# tests/bin (pactl, parec, nmcli), W=<workdir> and NFUA_TASKBAR_CONFIG_DIR=<workdir>/tbcfg. The
# taskbar itself is started by the command (tests/drive.py does it) so it can be restarted.
# The harness keeps its own short work folder (~/.cache/win10taskbar-test/run-<pid>: runtime folder,
# logs, power stand-ins); <workdir> holds the taskbar's test state and the pictures.
set -u
HERE=$(dirname "$(realpath "$0")")
if [ "${1:-}" = --inner ]; then                      # inside the harness session
    shift; W=$1; shift
    export W HERE
    export NFUA_TASKBAR_CONFIG_DIR="$W/tbcfg" NFUA_TASKBAR_LOG="$W/taskbar.log" FAKE_PACTL_DIR="$W"
    # No test may ever power off, restart or log out this PC: power actions are only written down.
    export NFUA_TASKBAR_POWER_DRYRUN="$W/power.log" REBOOT_TO_DRYRUN=1 SHUTDOWN_DRYRUN=1
    # Nor change the network: `nmcli` is the fake in tests/bin (state = text files in the work dir),
    # and even with a real one the taskbar would only write its network actions into this file.
    export NFUA_TASKBAR_NET_DRYRUN="$W/net.log"
    # Airplane mode's state reads a stand-in /sys (no kernel radios unless a test puts some there),
    # so the real radios of the machine running the tests never change what a test sees.
    mkdir -p "$W/sys/class/rfkill" && export NFUA_TASKBAR_SYSFS="$W/sys"
    # Nor reach the real udisks (removable drives, drives.py): a private address that only the
    # drives section serves (its stand-in tests/fakeudisks.py); everyone else finds nothing there.
    export NFUA_TASKBAR_UDISKS_BUS="unix:path=$W/udisks-bus"
    # Nor the real power mode daemon or the real OSD (battery flyout, batflyout.py): a private bus that
    # only the battery flyout test serves (its stand-in tests/fakeprofiles.py), and an OSD that is not there
    # unless a test names its stand-in (tests/fakeosd.py).
    export NFUA_TASKBAR_PROFILES_BUS="unix:path=$W/profiles-bus" NFUA_TASKBAR_OSD="$W/no-osd"
    # Nor the real logind (lockwatch.py: sleep / Lock close the flyouts): a private address that only the
    # grabs test serves with its stand-in (tests/fakelogind.py); a real suspend never reaches a test bar.
    export NFUA_TASKBAR_LOGIND_BUS="unix:path=$W/logind-bus"
    [ "${TB_LC_ALL-}" ] && export LC_ALL="$TB_LC_ALL" || unset LC_ALL     # the session's own formats
    echo "display $DISPLAY  workdir $W"
    exec "$@"
fi
W=$(realpath -m "${1:?workdir}"); shift
C="$W/home/.config"
mkdir -p "$C" "$W/tbcfg"
if [ ! -d "$C/xfce4" ]; then
    cp -r ~/.config/xfce4 "$C/"
    # no command shortcuts of the real session on the hidden screen (they name real launchers);
    # the test that needs one sets its own in the private xfconf
    rm -f "$C/xfce4/xfconf/xfce-perchannel-xml/xfce4-keyboard-shortcuts.xml"
fi
[ -d "$C/gtk-3.0" ] || cp -r ~/.config/gtk-3.0 "$C/"
[ -e "$C/xfce4-docklike-plugin" ] || cp -rL ~/.config/xfce4-docklike-plugin "$C/" 2>/dev/null
. "${NFUA_COMMON:-${WIN10COMMON:-$(getent passwd "$(id -u)" | cut -d: -f6)/Claude/nfua-common}}/nfua_common/testing/hidden.sh"
PASS=(--pass LANG)
[ -n "${TB_SKIP-}" ] && PASS+=(--env TB_SKIP="$TB_SKIP")      # (all.sh: sections left out of this run)
for v in $(env | sed -n 's/^\(LC_[A-Z]*\)=.*/\1/p'); do [ "$v" = LC_ALL ] || PASS+=(--pass "$v"); done
# The sandbox HOME is prepared above (the harness adds fontconfig and leaves our xfce4 copy alone).
# TB_COMPOSITOR=1: xfwm4 started able to composite (its compositor on; tests/compositor.py turns it
# off and on through the sandbox's xfconf, as F12 does)
nfua_hidden --app nfua-taskbar --home "$W/home" --xfsettingsd --screen "${SCREEN:-3840x2160}" --scale 2 ${TB_COMPOSITOR:+--compositor} \
    --path "$HERE/bin" --env TB_LC_ALL="${LC_ALL-}" "${PASS[@]}" ${HIDDEN_TIMEOUT:+--timeout "$HIDDEN_TIMEOUT"} \
    -- "$HERE/hidden.sh" --inner "$W" "$@"
