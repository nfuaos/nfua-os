#!/bin/bash
# Sandboxed test of the start menu's outside hooks (--status / --get / --set / --pin, config.json
# watched from outside, look keys re-applied). One command, safe to run any time:
#   tests/sandbox.sh            (nfua-shell --test startmenu calls this)
# Runs inside the shared harness (nfua_common nfua_hidden): private Xvfb, private D-Bus with its
# own runtime folder, throwaway HOME, dry run (nothing is launched). The real config is checked
# to be untouched. Exit 0 = all checks passed.
cd "$(dirname "$(realpath "$0")")/.." || exit 2
. "${NFUA_COMMON:-$(getent passwd "$(id -u)" | cut -d: -f6)/Claude/nfua-common}/nfua_common/testing/hidden.sh"
REAL_CONF="$(getent passwd "$(id -u)" | cut -d: -f6)/.config/nfua/startmenu/config.json"   # sandbox_inner also checks the old-name folder
out=$(nfua_hidden --app nfua-startmenu --no-wm --look fonts --real-bin --timeout 300 \
    --env NFUA_STARTMENU_DRYRUN=1 --env NFUA_STARTMENU_SAVE=1 --env XDG_CURRENT_DESKTOP=XFCE \
    --env W7_REAL_CONF="$REAL_CONF" --env W7_PY="$PWD/nfua-startmenu.py" \
    -- python3 tests/sandbox_inner.py 2>&1)
rc=$?
# the inner result line is for nfua_count only: nfua-shell adds up every result line it sees, so print one (nfua_summary)
printf '%s\n' "$out" | grep -vE '^[0-9]+ passed, [0-9]+ failed$'
nfua_count "$out" "$rc"
# the left pane's looks (2026-11-19 dark pane): pictures of the open menu on hidden screens, light
# pinned and dark by follow (the shell mode unpinned, then switched live through a throwaway theme file),
# checked by tests/leftpane_check.py (palette contrast, pane colours, hover, menus, search focus, no white leftovers)
PICS=$(mktemp -d "${TMPDIR:-/tmp}/w7m-leftpane.XXXXXX")
nfua_hidden --app nfua-startmenu --no-wm --look fonts --real-bin --timeout 180 --env LIVE=1 --env NFUA_SHELL_THEME= --env WIN10SHELL_THEME= \
    -- bash tools/leftpane_pics_inner.sh "$PWD/nfua-startmenu.py" "$PICS" dark >/dev/null 2>&1
nfua_hidden --app nfua-startmenu --no-wm --look fonts --real-bin --timeout 120 --env LEFT=light \
    -- bash tools/leftpane_pics_inner.sh "$PWD/nfua-startmenu.py" "$PICS" light >/dev/null 2>&1
out=$(python3 -W ignore tests/leftpane_check.py "$PICS" 2>&1); rc=$?
printf '%s\n' "$out" | grep -vE '^[0-9]+ passed, [0-9]+ failed$'
nfua_count "$out" "$rc"
case "$PICS" in */w7m-leftpane.*) rm -r -- "$PICS";; esac
# the library's qRound / logical snapping, no copies of its own (nfua_common 0.2.37, Wave C); screenless, Qt-free
out=$(nfua_noscreen python3 tests/lib_helpers_check.py "$PWD/nfua-startmenu.py" 2>&1); rc=$?
printf '%s\n' "$out" | grep -vE '^[0-9]+ passed, [0-9]+ failed$'
nfua_count "$out" "$rc"
# fractional scales (Wave B, 2026-11-26): the real menu window against a stand-in taskbar on every edge
# at 125 / 150 / 175 % and this PC's 200 % (flush, never covering the bar, lined up, size, --status rect)
for sc in 1.25 1.5 1.75 2; do
    out=$(nfua_hidden --app nfua-startmenu --no-wm --look fonts --real-bin --timeout 150 --scale "$sc" \
        -- python3 tests/scale_inner.py "$PWD/nfua-startmenu.py" 2>&1); rc=$?
    printf '%s\n' "$out" | grep -vE '^[0-9]+ passed, [0-9]+ failed$'
    nfua_count "$out" "$rc"
done
# Wave A 2026-11-27: the power button key power_button (default Shut down, saved value wins, arrow = the
# other four, live --set) and the height clamped to a 566 px logical work area (1366 x 768 at 125 %)
out=$(nfua_hidden --app nfua-startmenu --no-wm --look fonts --real-bin --timeout 200 --screen 1366x768 --scale 1.25 \
    -- python3 tests/fit_power_inner.py "$PWD/nfua-startmenu.py" 2>&1); rc=$?
printf '%s\n' "$out" | grep -vE '^[0-9]+ passed, [0-9]+ failed$'
nfua_count "$out" "$rc"
# Wave B1 G6: Recent Items (.xbel XML text, xdg-open), icon caches on dark <-> light, & in nested folder titles,
# jump-list actions with their launcher's Terminal / Path, Up / Right / Left keys, power actions refused in a
# Claude session, themed confirmation, Switch user; launches only recorded, stand-in power programs on PATH
out=$(nfua_hidden --app nfua-startmenu --no-wm --look fonts --real-bin --timeout 200 \
    -- python3 tests/g6_inner.py "$PWD/nfua-startmenu.py" 2>&1); rc=$?
printf '%s\n' "$out" | grep -vE '^[0-9]+ passed, [0-9]+ failed$'
nfua_count "$out" "$rc"
# install.py keeps the user's on / off lines of the autostart (Low-RAM's Hidden=true), screenless, fake HOME
out=$(nfua_noscreen python3 tests/autostart_keep_check.py "$PWD/install.py" 2>&1); rc=$?
printf '%s\n' "$out" | grep -vE '^[0-9]+ passed, [0-9]+ failed$'
nfua_count "$out" "$rc"
# Wave B2 G17 (X2): no third-party start menu named in --keys / code / docs, no home path in the icon slots;
# screenless, the app icon's source found through a stand-in source root
out=$(nfua_noscreen python3 tests/clean_text_check.py "$PWD/nfua-startmenu.py" 2>&1); rc=$?
printf '%s\n' "$out" | grep -vE '^[0-9]+ passed, [0-9]+ failed$'
nfua_count "$out" "$rc"
# M3 W-FIX f: the Print key's snipping tool looks up nfua-snip before snip (stand-in PATHs; this PC's PATH read only)
out=$(nfua_noscreen python3 tests/snip_cmd_check.py "$PWD/nfua-startmenu.py" 2>&1); rc=$?
printf '%s\n' "$out" | grep -vE '^[0-9]+ passed, [0-9]+ failed$'
nfua_count "$out" "$rc"
# M3 W-DEFAULTS: a fresh user's pins include the Game Library; this PC's own pins (read only) stay (screenless)
out=$(nfua_noscreen python3 tests/pins_default_check.py "$PWD/nfua-startmenu.py" 2>&1); rc=$?
printf '%s\n' "$out" | grep -vE '^[0-9]+ passed, [0-9]+ failed$'
nfua_count "$out" "$rc"
# M-83: Control Panel flyout populates from nfua_common.cpanel + curated NFUA applets, filtering stock Xfce duplicates
out=$(nfua_noscreen python3 tests/cpanel_flyout_check.py "$PWD/nfua-startmenu.py" 2>&1); rc=$?
printf '%s\n' "$out" | grep -vE '^[0-9]+ passed, [0-9]+ failed$'
nfua_count "$out" "$rc"
# M-121 / M-142: Control Panel flyout dark/light surface (#232323), HiDPI icons (round(16 * dpr)), dark contrast boost, <= 85% height clamp, pointer sweep hover tracking
out=$(nfua_hidden --app nfua-startmenu --no-wm --look fonts --real-bin --timeout 150 --screen 1920x1200 --scale 1.5 \
    -- python3 tests/cpanel_visual_inner.py "$PWD/nfua-startmenu.py" 2>&1); rc=$?
printf '%s\n' "$out" | grep -vE '^[0-9]+ passed, [0-9]+ failed$'
nfua_count "$out" "$rc"
# M-147: HiDPI app icons at 150% and 200% scale (physical size @ dpr=1.0, smallest available >= phys downscaled, backing px + DPR)
for sc in 1.5 2; do
    out=$(nfua_hidden --app nfua-startmenu --no-wm --look fonts --real-bin --timeout 120 --screen 1920x1200 --scale "$sc" \
        -- python3 tests/hidpi_icons_inner.py "$PWD/nfua-startmenu.py" 2>&1); rc=$?
    printf '%s\n' "$out" | grep -vE '^[0-9]+ passed, [0-9]+ failed$'
    nfua_count "$out" "$rc"
done
# NFUA OS M3: the package's staged install (install.py --system --destdir, nfua_common.testing.stage), its
# package.toml, and the user install unchanged against the commit before (throwaway HOMEs); screenless
out=$(nfua_noscreen python3 tests/system_stage_check.py "$PWD/install.py" 2>&1); rc=$?
printf '%s\n' "$out" | grep -vE '^[0-9]+ passed, [0-9]+ failed$'
nfua_count "$out" "$rc"
# M-172: hide xfce4-mail-reader.desktop when no mail client is installed; screenless
out=$(nfua_noscreen python3 tests/mail_reader_check.py "$PWD/nfua-startmenu.py" 2>&1); rc=$?
printf '%s\n' "$out" | grep -vE '^[0-9]+ passed, [0-9]+ failed$'
nfua_count "$out" "$rc"
# LockWatch + AUD-21: clean nfua-*.directory / startmenu.menu categories + lock/sleep closes and blocks open
out=$(nfua_hidden --app nfua-startmenu --no-wm --look fonts --real-bin --timeout 150 \
    -- python3 tests/lockwatch_aud21_inner.py "$PWD/nfua-startmenu.py" 2>&1); rc=$?
printf '%s\n' "$out" | grep -vE '^[0-9]+ passed, [0-9]+ failed$'
nfua_count "$out" "$rc"
# Item 13: System resolves to nfua-administrative-tools while Settings stays on system (distinct category icons)
out=$(nfua_noscreen python3 tests/system_settings_icon_check.py "$PWD/nfua-startmenu.py" 2>&1); rc=$?
printf '%s\n' "$out" | grep -vE '^[0-9]+ passed, [0-9]+ failed$'
nfua_count "$out" "$rc"
# Item 10 + R35: Help / info.desktop (TeXInfo) removed; NFUA OS Links pinned at bottom with all 6 URL launchers & crisp icons
out=$(nfua_noscreen python3 tests/links_submenu_check.py "$PWD/nfua-startmenu.py" 2>&1); rc=$?
printf '%s\n' "$out" | grep -vE '^[0-9]+ passed, [0-9]+ failed$'
nfua_count "$out" "$rc"
# R17: immediate debounced reload, stale Qt6 QIcon theme cache flush, hicolor disk fallback, .desktop dedup in Files
out=$(nfua_noscreen python3 tests/r17_reload_search_check.py "$PWD/nfua-startmenu.py" 2>&1); rc=$?
printf '%s\n' "$out" | grep -vE '^[0-9]+ passed, [0-9]+ failed$'
nfua_count "$out" "$rc"
# R35: size_preset (compact | normal | large), dynamic ROW_LIST / ICON_LIST, live --set reload, explicit key interop
out=$(nfua_hidden --app nfua-startmenu --no-wm --look fonts --real-bin --timeout 180 \
    -- python3 tests/r35_presets_inner.py "$PWD/nfua-startmenu.py" 2>&1); rc=$?
printf '%s\n' "$out" | grep -vE '^[0-9]+ passed, [0-9]+ failed$'
nfua_count "$out" "$rc"
# R36: Modern Grid Start Menu layout (classic | modern), Full-grid mode, 2x2 pinned folders, All apps, instant search, right-click menus, footer, smart positioning
out=$(nfua_hidden --app nfua-startmenu --no-wm --look fonts --real-bin --timeout 200 \
    -- python3 tests/r36_modern_inner.py "$PWD/nfua-startmenu.py" 2>&1); rc=$?
printf '%s\n' "$out" | grep -vE '^[0-9]+ passed, [0-9]+ failed$'
nfua_count "$out" "$rc"
nfua_summary
