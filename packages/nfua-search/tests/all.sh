#!/bin/bash
# Every Search suite, each through the shared harness of nfua_common (testing/hidden.sh):
# no screen for the service, offscreen for the Explorer code, a private hidden screen (nfua_hidden,
# through tests/hidden.sh) for the windows.  Prints one count line per test file, then the sum.
#   tests/all.sh [names...]     names: daemon extract explorer-hook explorer-ui flyout pin pause startmenu install reach place layout box fit memory memcap glyph
#                               stress (slow, 120 000 files, only when named)
# The explorer-* suites use the Explorer's code: run them only while the Explorer checkout (nfua-explorer) next to this one is clean.
cd "$(dirname "$(realpath "$0")")/.." || exit 2
. "${NFUA_COMMON:-$(getent passwd "$(id -u)" | cut -d: -f6)/Claude/nfua-common}/nfua_common/testing/hidden.sh"
WANT=${*:-daemon extract explorer-hook explorer-ui flyout pin pause startmenu install reach place memory glyph}
BASE="$HOME/.cache/nfua-search-test"; mkdir -p "$BASE"
total_p=0; total_f=0
count() {      # count NAME OUTPUT: "N checks passed, M failed" (python suites) or ok:/FAIL: lines (bash)
    local name=$1 out=$2 line p f
    line=$(printf '%s\n' "$out" | grep -E "^[0-9]+ checks passed, [0-9]+ failed" | tail -1)
    if [ -n "$line" ]; then p=${line%% *}; f=$(echo "$line" | sed -E 's/.*passed, ([0-9]+) failed.*/\1/')
    else p=$(printf '%s\n' "$out" | grep -c '^  ok:'); f=$(printf '%s\n' "$out" | grep -c '^  FAIL:'); fi
    [ "$p$f" = "00" ] && f=1                       # nothing ran: count it as a failure
    printf '%-22s %4d passed, %d failed\n' "$name" "$p" "$f"
    printf '%s\n' "$out" | grep -E "FAIL|Traceback|Error:" | head -8 | sed 's/^/    /'
    total_p=$((total_p + p)); total_f=$((total_f + f))
}
sandbox() {    # a fresh window-test sandbox (removed again by drop)
    local d; d=$(mktemp -d "$BASE/all-$1-XXXX") && python3 tests/gen_tree.py "$d" --files 1500 >/dev/null && echo "$d"
}
drop() {       # remove a sandbox made by `sandbox` (marker file checked; never a variable rm -rf)
    python3 - "$1" "$BASE" <<'PY'
import os, shutil, sys
p, base = os.path.realpath(sys.argv[1]), os.path.realpath(sys.argv[2])
if p.startswith(base + os.sep) and os.path.exists(os.path.join(p, ".nfua-search-sandbox")):
    shutil.rmtree(p)
PY
}
explorer_clean() {
    if git -C "$(dirname "$PWD")/nfua-explorer" status --short 2>/dev/null | grep -q .; then
        echo "explorer-*: SKIPPED, the nfua-explorer checkout next to this one has uncommitted changes"; total_f=$((total_f + 1)); return 1
    fi
}
box_cases() {      # protocol P1: the taskbar's own search box drives the flyout (BOX / BOXTEXT / BOXKEY / BOXCLOSE)
    local sc
    for sc in 2 1.25; do
        count "box_inner.py@$sc" "$(nfua_hidden --app nfua-search --no-wm --look fonts,icons,themes --timeout 150 \
            --scale "$sc" -- python3 tests/box_inner.py 2>&1)"
    done
}
fit_case() {       # X5: the settings window, the flyout and the box panel fit a 1366 x 768 screen at 100 %
    count "fit_inner.py@1366x768" "$(nfua_hidden --app nfua-search --no-wm --look fonts,icons,themes --timeout 150 \
        --screen 1366x768 --scale 1 -- python3 tests/fit_inner.py 2>&1)"
}
layout_cases() {   # the real flyout Full / Compact (flyout.layout, Wave A item 5) at 5 screen sizes / scales;
                   # pictures into the repo's git-ignored shots/ folder
    local c name scr sc
    for c in "pc 3840x2160 2" "fhd 1920x1080 1" "hd 1366x768 1.25" "wuxga 1920x1200 1.75" "short 1280x612 1"; do
        set -- $c; name=$1; scr=$2; sc=$3
        count "layout_inner.py@$name" "$(nfua_hidden --app nfua-search --no-wm --look fonts,icons,themes --timeout 150 \
            --screen "$scr" --scale "$sc" --env LAYOUT_SHOTS="$PWD/shots" -- python3 tests/layout_inner.py "$name" 2>&1)"
    done
}
for t in $WANT; do
    case $t in
    daemon)        count test_daemon.py "$(nfua_noscreen python3 tests/test_daemon.py 2>&1)"
                   count test_perf_search.py "$(nfua_noscreen python3 tests/test_perf_search.py 2>&1)" ;;
    explorer-hook) explorer_clean && count test_explorer_hook.py "$(nfua_offscreen python3 tests/test_explorer_hook.py 2>&1)" ;;
    explorer-ui)   explorer_clean && count test_explorer_ui.py "$(nfua_offscreen python3 tests/test_explorer_ui.py 2>&1)" ;;
    flyout|pin|pause)
        sb=$(sandbox "$t"); count "${t}_inner.py" "$(tests/hidden.sh "$sb" python3 "tests/${t}_inner.py" 2>&1)"; drop "$sb" ;;
    startmenu)
        sb=$(sandbox sm); count startmenu_inner.sh "$(tests/hidden.sh "$sb" tests/startmenu_inner.sh \
            "$(dirname "$PWD")/nfua-startmenu/nfua-startmenu.py" "$sb/out" 2>&1)"; drop "$sb" ;;
    install)       # install.py in a throwaway HOME with xfconfd (Win+S); no link to the real icons folder
        count install_inner.py "$(nfua_hidden --app nfua-search --look fonts,themes --timeout 300 -- python3 tests/install_inner.py 2>&1)"
        # the launcher's command line: unknown options are a usage error, never sent to the flyout (stand-in socket)
        count cli_test.py "$(nfua_noscreen python3 tests/cli_test.py 2>&1)"
        # the package's staged install (install.py --system --destdir DIR): layout, client, unit without [Install]
        count system_stage_test.py "$(nfua_noscreen python3 tests/system_stage_test.py 2>&1)"
        # Run as administrator through polkit (X1): a stand-in pkexec only, never the real one
        count admin_test.py "$(nfua_noscreen python3 tests/admin_test.py 2>&1)"
        # X2 / X3: fonts by role (no family names), data on menus escaped
        count cleantext_test.py "$(nfua_offscreen python3 tests/cleantext_test.py 2>&1)"
        count appicon_test.py "$(nfua_hidden --app nfua-search --look fonts --timeout 120 -- python3 tests/appicon_test.py 2>&1)"
        count test_install_catalog.py "$(nfua_offscreen python3 tests/test_install_catalog.py 2>&1)"
        count symbols_test.py "$(nfua_offscreen python3 tests/symbols_test.py 2>&1)"     # shared slots, no icon font
        count filedialog_test.py "$(nfua_hidden --app nfua-search --look fonts --timeout 120 --allow org.freedesktop.portal.Desktop -- python3 tests/filedialog_test.py 2>&1)" ;;   # the settings window's folder pickers (stand-in portal)
    glyph)         # the taskbar button's pixel-art magnifier files (every size, both inks)
        count taskbar_glyph_test.py "$(nfua_noscreen python3 tests/taskbar_glyph_test.py 2>&1)" ;;
    extract)       count test_extract_tools.py "$(nfua_noscreen python3 tests/test_extract_tools.py 2>&1)" ;;   # catdoc tools read by /dev/fd/N, not stdin
    place)         count test_place.py "$(nfua_noscreen python3 tests/test_place.py 2>&1)"
        # the real flyout window next to a stand-in taskbar at 125 / 150 / 175 % and this PC's 200 % (Wave B)
        for sc in 1.25 1.5 1.75 2; do
            count "scale_inner.py@$sc" "$(nfua_hidden --app nfua-search --no-wm --look fonts,icons,themes --timeout 150 \
                --scale "$sc" -- python3 tests/scale_inner.py 2>&1)"
        done
        layout_cases       # nfua-shell's apps.toml runs "place": the Full / Compact layout goes with it
        box_cases          # ... and the taskbar box mode (P1)
        fit_case ;;        # ... and every window on a 1366 x 768 screen (X5)
    layout)        layout_cases ;;
    box)           box_cases ;;
    fit)           fit_case ;;
    reach)         count test_reach.py "$(nfua_noscreen python3 tests/test_reach.py 2>&1)"
        # P2: Control Panel items with their own icon from --list-pages (stand-in list), the gear without one
        count pageicon_test.py "$(nfua_noscreen python3 tests/pageicon_test.py 2>&1)" ;;
    stress)        # slow: the big sandbox (120 000 files), timings and recovery; only when named
        count stress.py "$(nfua_noscreen python3 tests/stress.py 2>&1)" ;;
    memory)        # searchd alone over the sandbox's index: many clients, queries, rebuilds; no growth
        count memory.py "$(nfua_noscreen python3 tests/memory.py --rounds 10 --queries 300 2>&1)"
        # + the memory cap (nfua-shell's apps.toml runs "memory" alone: the RSS comparison gets a quiet machine)
        count memcap_test.py "$(nfua_offscreen python3 tests/memcap_test.py 2>&1)" ;;
    memcap)        # the Low-RAM memory cap: auto follows NFUA Startup's profile, Full = today's values exactly (this PC
                   # read only), capped values everywhere; cap off vs on measured over a stand-in index (offscreen: flyout caches)
        count memcap_test.py "$(nfua_offscreen python3 tests/memcap_test.py 2>&1)" ;;
    *) echo "unknown suite: $t"; total_f=$((total_f + 1)) ;;
    esac
done
echo "all: $total_p passed, $total_f failed"
[ "$total_f" = 0 ]
