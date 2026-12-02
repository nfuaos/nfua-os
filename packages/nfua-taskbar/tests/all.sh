#!/bin/bash
# All taskbar tests on a private hidden screen (never :0).   tests/all.sh [workdir] [section...]
# Sections: basics tasks solar calendar pin keys reorder menu attention tray xembed iconsize drives clock camera presets volume mixer network layout dnd crowd fullscreen edge settings hooks power reload taskview options sizes edges unlocked win11 topedge patterns searchglyph taskviewicon winicon nomargins chevron presetglow progress lifecycle theme glow logo
# and "peek" (tests/peekstress.py, 60 mixed Peek cycles), "compositor" (tests/compositor.py), "scaleicons" (tests/scaleicons.py; also with "looks"), "guards" (tests/test_bar_guards.py; also with "golden") and "golden" (tests/golden.py: the default bar pixel for pixel as before the options work; runs
# after the others in its own taskbar; only when named: the suite taskbar:golden).
HERE=$(dirname "$(realpath "$0")")
W=${1:-$(mktemp -d "${TMPDIR:-/tmp}/win10taskbar-test.XXXXXX")}; shift
case "$(realpath "$W")" in "$(realpath "$HERE/..")"|"$HERE") echo "work dir must not be the project folder"; exit 2;; esac
rm -rf "$W/tbcfg" "$W/taskbar.log"
RC=0
SECTIONS=()
GOLDEN=0
PEEK=0
COMPOSITOR=0
# (golden + peek, ~3.5 min, run as their own suite, taskbar:golden = tests/all.sh "" golden peek, so that
# taskbar:all stays inside its time: the e5bd301 run took 896 of its 900 s)
# "looks": the sections added on 2026-11-20 (edge line, Task View glyph, window / No Margins icons,
# the ^ and Show desktop in every state, the preset glow) as their own suite (taskbar:looks), so
# taskbar:all stays inside its time; with no section named they are left out of that run.
LOOKS="topedge patterns searchglyph taskviewicon winicon nomargins chevron presetglow startsettings traypitch winxnames mixerplace taskstep taskcount renamed"
[ $# -eq 0 ] && export TB_SKIP="$LOOKS"
# "compositor": tests/compositor.py on a screen whose xfwm4 can composite (XEmbed icons while F12
# turns the compositor on and off, geometry.json at 150 %; ~15 s). It also runs with "golden"
# (the suite taskbar:golden), so an official run has it without a suite of its own.
SCALEICONS=0
GUARDS=0
for s in "$@"; do case "$s" in golden) GOLDEN=1; COMPOSITOR=1; GUARDS=1;; peek) PEEK=1;; compositor) COMPOSITOR=1;; guards) GUARDS=1;; looks) SECTIONS+=($LOOKS); SCALEICONS=1;; scaleicons) SCALEICONS=1;; *) SECTIONS+=("$s");; esac; done
# (test_logo / test_symbols / test_release_files / test_battery / test_battery_icon / test_airplane / test_ui_words / test_scale / test_default_clock / test_default_pins / test_net_svg_glyph / test_system_stage / test_crash_fallback below: only with no section named)
# Start logo files (no display): the user's exact-size renders, SVG only for other sizes
# (no GTK; still a throwaway HOME and runtime folder, never the real ones)
if [ $# -eq 0 ]; then
    mkdir -p "$W/logo-home" && mkdir -p -m 700 "$W/logo-run"
    env -u DISPLAY -u DBUS_SESSION_BUS_ADDRESS HOME="$W/logo-home" XDG_RUNTIME_DIR="$W/logo-run" python3 "$HERE/test_logo.py" || RC=1
    env -u DISPLAY -u DBUS_SESSION_BUS_ADDRESS HOME="$W/logo-home" XDG_RUNTIME_DIR="$W/logo-run" python3 "$HERE/test_solar.py" || RC=1
    env -u DISPLAY -u DBUS_SESSION_BUS_ADDRESS HOME="$W/logo-home" XDG_RUNTIME_DIR="$W/logo-run" python3 "$HERE/test_symbols.py" || RC=1   # close / pin / unpin = shared slots
    env -u DISPLAY -u DBUS_SESSION_BUS_ADDRESS HOME="$W/logo-home" XDG_RUNTIME_DIR="$W/logo-run" python3 "$HERE/test_release_files.py" || RC=1   # design mock-ups are made locally, never kept in git (H-12)
    env -u DISPLAY -u DBUS_SESSION_BUS_ADDRESS HOME="$W/logo-home" XDG_RUNTIME_DIR="$W/logo-run" python3 "$HERE/test_battery.py" || RC=1   # laptop battery part (stand-in power_supply folder)
    env -u DISPLAY -u DBUS_SESSION_BUS_ADDRESS HOME="$W/logo-home" XDG_RUNTIME_DIR="$W/logo-run" python3 "$HERE/test_battery_icon.py" || RC=1   # the battery icon drawn in code: pixels per step / scale / look; this machine's real power_supply (read only)
    env -u DISPLAY -u DBUS_SESSION_BUS_ADDRESS HOME="$W/logo-home" XDG_RUNTIME_DIR="$W/logo-run" python3 "$HERE/test_airplane.py" || RC=1   # Airplane mode = nfua_common.airplane (stand-in sysfs, rfkill, nmcli; own HOME)
    env -u DISPLAY -u DBUS_SESSION_BUS_ADDRESS HOME="$W/logo-home" XDG_RUNTIME_DIR="$W/logo-run" python3 "$HERE/test_ui_words.py" || RC=1   # no other vendor's product or font named in UI text (H-39)
    env -u DISPLAY -u DBUS_SESSION_BUS_ADDRESS HOME="$W/logo-home" XDG_RUNTIME_DIR="$W/logo-run" python3 "$HERE/test_scale.py" || RC=1   # fractional shell scale against the real library (H-20; own throwaway HOME)
    env -u DISPLAY -u DBUS_SESSION_BUS_ADDRESS HOME="$W/logo-home" XDG_RUNTIME_DIR="$W/logo-run" python3 "$HERE/test_lockwatch_seat.py" || RC=1   # release() on a display without a default seat (stand-in display)
    env -u DISPLAY -u DBUS_SESSION_BUS_ADDRESS HOME="$W/logo-home" XDG_RUNTIME_DIR="$W/logo-run" python3 "$HERE/test_iconsnap.py" || RC=1   # icon sizes snapped to native ones at 125 / 150 / 175 %, unchanged at 100 / 200 % (stand-in icon themes; own HOME)
    env -u DISPLAY -u DBUS_SESSION_BUS_ADDRESS HOME="$W/logo-home" XDG_RUNTIME_DIR="$W/logo-run" python3 "$HERE/test_glyphs.py" || RC=1   # the ^ / network / speaker / bubble / magnifier drawn in code: hard pixels, one height per scale, centred (M-36 / M-38)
    env -u DISPLAY -u DBUS_SESSION_BUS_ADDRESS HOME="$W/logo-home" XDG_RUNTIME_DIR="$W/logo-run" python3 "$HERE/test_net_svg_glyph.py" || RC=1   # network icon = the user's icons/net SVGs at the harmonised glyph height (drawn glyphs), the other glyphs unchanged
    env -u DISPLAY -u DBUS_SESSION_BUS_ADDRESS HOME="$W/logo-home" XDG_RUNTIME_DIR="$W/logo-run" python3 "$HERE/test_accent.py" || RC=1   # the accent bar's colours: WCAG contrast over very dark .. very light accents, bar-only names
    env -u DISPLAY -u DBUS_SESSION_BUS_ADDRESS HOME="$W/logo-home" XDG_RUNTIME_DIR="$W/logo-run" python3 "$HERE/test_config_guards.py" || RC=1   # Start runs on the bar's own display, "battery" part (this PC's real power_supply, read only), move / resize Esc, 0 monitors
    env -u DISPLAY -u DBUS_SESSION_BUS_ADDRESS HOME="$W/logo-home" XDG_RUNTIME_DIR="$W/logo-run" python3 "$HERE/test_group3_guards.py" || RC=1   # AUD-13 broken config/calendars guards, M-79 new_icons default, M-86 hover-intent, M-87 xembed repark_all
    env -u DISPLAY -u DBUS_SESSION_BUS_ADDRESS HOME="$W/logo-home" XDG_RUNTIME_DIR="$W/logo-run" python3 "$HERE/test_wall_unit.py" || RC=1   # R25 Taskbar Wall: game/resident/tray classification, PID starttime & protection guards
    env -u DISPLAY -u DBUS_SESSION_BUS_ADDRESS python3 "$HERE/test_default_clock.py" || RC=1   # a fresh user's bar shows the system clock; an own "items" list (this PC's config.json, read only) keeps what it has
    env -u DISPLAY -u DBUS_SESSION_BUS_ADDRESS python3 "$HERE/test_default_pins.py" || RC=1    # a fresh user's pins: Explorer, App Installer, Settings (no browser); this PC's own list (read only) keeps what it has
    # NFUA OS M3: the package's staged install (install.py --system --destdir; nfua_common.testing.stage), the K2
    # package.toml, and this PC's user install unchanged (install / --status / --undo against the commit before)
    env -u DISPLAY -u DBUS_SESSION_BUS_ADDRESS python3 "$HERE/test_system_stage.py" || RC=1
    # the launcher's crash rule: the panel on a PC that has one (this PC, as before), else / packaged: restart
    # with a growing pause + one notification (stand-ins only)
    env -u DISPLAY -u DBUS_SESSION_BUS_ADDRESS python3 "$HERE/test_crash_fallback.py" || RC=1
fi
if [ $# -eq 0 ]; then       # the battery part as a widget (private screen, stand-in power_supply folder)
    mkdir -p "$W/battery"
    HIDDEN_TIMEOUT=200 "$HERE/hidden.sh" "$W/battery" python3 "$HERE/test_battery_widget.py" || RC=1
    # the battery flyout: power mode (stand-in daemon on a private bus), brightness (stand-in OSD, stand-in /sys)
    mkdir -p "$W/batflyout"
    HIDDEN_TIMEOUT=200 "$HERE/hidden.sh" "$W/batflyout" python3 "$HERE/test_battery_flyout.py" || RC=1
    # flyouts / menus / the Shut Down box against hardware keys and the lock screen: a real taskbar, a stand-in
    # key owner, a stand-in logind on a private bus, the lock screen's grab tried after each (~30 s)
    mkdir -p "$W/grabs"
    HIDDEN_TIMEOUT=200 "$HERE/hidden.sh" "$W/grabs" python3 "$HERE/test_grabs.py" || RC=1
    # no X display at the start: exit 75 + one line (no GTK abort, no core), the launcher's bounded retry,
    # and a normal start on the harness display (~10 s)
    mkdir -p "$W/displaywait"
    HIDDEN_TIMEOUT=200 "$HERE/hidden.sh" "$W/displaywait" python3 "$HERE/test_display_wait.py" || RC=1
    # M-69 & M-70: live Wi-Fi wrong-password recovery + Forget, and Airplane tray icon + tile highlight
    mkdir -p "$W/netflow"
    HIDDEN_TIMEOUT=200 "$HERE/hidden.sh" "$W/netflow" python3 "$HERE/test_net_flow.py" || RC=1
    # Wave C2-1 Group 5: M-90 multi-window indicator, M-15 per-app mixer/routing, M-14 BT profile, M-21 BIOS/UEFI, M-43 layout menu
    mkdir -p "$W/c2g5"
    HIDDEN_TIMEOUT=200 "$HERE/hidden.sh" "$W/c2g5" python3 "$HERE/test_wave_c2_g5.py" || RC=1
    # Wave C2-2 Stage C2-2B: M-113 Classic Centered + style menu, M-116 Search + assets override, M-122 gestures, M-47 VPN, M-123 Copy IP, M-110 gate
    mkdir -p "$W/c2b"
    HIDDEN_TIMEOUT=200 "$HERE/hidden.sh" "$W/c2b" python3 "$HERE/test_wave_c2b.py" || RC=1
    # Beta 1: M-189 Modern search pill vertical inset, M-197 Start 9-cube 0-px shift on timer start
    mkdir -p "$W/beta1"
    HIDDEN_TIMEOUT=200 "$HERE/hidden.sh" "$W/beta1" python3 "$HERE/test_beta1_fixes.py" || RC=1
    # R25: Taskbar Wall live tests (vanished games & non-tray GUI apps, tray/resident skip, Bring to front & Force close)
    mkdir -p "$W/wall"
    HIDDEN_TIMEOUT=200 "$HERE/hidden.sh" "$W/wall" python3 "$HERE/test_wall_live.py" || RC=1
fi
if [ $# -eq 0 ] || [ ${#SECTIONS[@]} -gt 0 ]; then
    # (|| RC=1: a failure of the file checks above must not be overwritten by a passing drive.py)
    HIDDEN_TIMEOUT=900 "$HERE/hidden.sh" "$W" python3 "$HERE/drive.py" "${SECTIONS[@]}" || RC=1
fi
# "peek": Show desktop with Peek under stress (stand-in windows: minimized, transient dialog,
# maximized, fullscreen; slow / fast / bounce / click / an app raising a window mid-peek): every
# cycle all windows back, same order, same focus. Runs after the others, also when no section is named.
if [ $PEEK = 1 ]; then
    mkdir -p "$W/peek"
    HIDDEN_TIMEOUT=600 "$HERE/hidden.sh" "$W/peek" python3 "$HERE/peekstress.py" 60 || RC=1
fi
# "scaleicons" (also with "looks", the suite taskbar:looks): tests/scaleicons.py, icons at 100 / 125 / 150 / 175 /
# 200 % (stand-in icon theme with only some PNG sizes, a stand-in tray app) and the accent-coloured bar
# (classic / modern, dark / light, a mid, a very light and a very dark accent), measured on the screen (~2 min)
if [ $SCALEICONS = 1 ]; then
    mkdir -p "$W/scaleicons"
    HIDDEN_TIMEOUT=400 "$HERE/hidden.sh" "$W/scaleicons" python3 "$HERE/scaleicons.py" || RC=1
    # (also with "looks"): tests/test_bar_layouts.py, Wave B2's bar layouts: the pill beside its tile on a wide
    # side bar, a full centred modern row, the pager's line, three rows (~1 min)
    mkdir -p "$W/layouts"
    HIDDEN_TIMEOUT=300 "$HERE/hidden.sh" "$W/layouts" python3 "$HERE/test_bar_layouts.py" || RC=1
    # tests/test_searchbox.py: typing in the bar's search box against a stand-in flyout socket (P1, M-39; ~40 s)
    mkdir -p "$W/searchbox"
    HIDDEN_TIMEOUT=300 "$HERE/hidden.sh" "$W/searchbox" python3 "$HERE/test_searchbox.py" || RC=1
fi
# "guards" (also with "golden", the suite taskbar:golden, which has the time to spare): tests/test_bar_guards.py,
# calendar / network flyouts keep their foot on the bar and fit the screen, a menu over a flyout gives its grab
# back, no Explorer for drive letters without a removable drive, resize Esc, RandR output off / on, and the
# geometry / Action Center proxy / glow timer / no-monitor guards in process (~40 s)
if [ $GUARDS = 1 ]; then
    mkdir -p "$W/guards"
    HIDDEN_TIMEOUT=300 "$HERE/hidden.sh" "$W/guards" python3 "$HERE/test_bar_guards.py" || RC=1
fi
if [ $GOLDEN = 1 ]; then
    mkdir -p "$W/golden"
    HIDDEN_TIMEOUT=200 "$HERE/hidden.sh" "$W/golden" python3 "$HERE/golden.py" || RC=1
fi
if [ $COMPOSITOR = 1 ]; then
    mkdir -p "$W/compositor"
    TB_COMPOSITOR=1 HIDDEN_TIMEOUT=200 "$HERE/hidden.sh" "$W/compositor" python3 "$HERE/compositor.py" || RC=1
fi
echo "work dir: $W   (taskbar log: $W/taskbar.log)"
exit $RC
