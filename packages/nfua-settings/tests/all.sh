#!/bin/bash
# All tests, through the shared harness (nfua_common/testing/hidden.sh). Never touches :0 or the
# real configs: the storage test uses a temp HOME with no display, the live check only READS (no
# display either), the GUI test runs on a private Xvfb + private D-Bus + throwaway HOME without a
# window manager (it drives the window itself). A failed run keeps its work folder
# (~/.cache/nfua-settings-test/run-*) for the logs.
cd "$(dirname "$(realpath "$0")")/.." || exit 2
# the library: $NFUA_COMMON, else the folder wire.py finds ($WIN10COMMON read as a fallback, or the folder next to this app)
[ -n "$NFUA_COMMON" ] || NFUA_COMMON=$(python3 -I -c 'import sys; sys.path.insert(0, "."); import wire; print(wire.LIB)')
export NFUA_COMMON
. "$NFUA_COMMON/nfua_common/testing/hidden.sh"
hidden() {      # hidden <name> <command...>   (a non-zero exit always prints a FAIL line)
    local name="$1" work="$HOME/.cache/nfua-settings-test/run-$$-$1" wm="${NO_WM---no-wm}"; shift
    nfua_hidden --app nfua-settings --work "$work" $wm --look fonts --timeout 400 ${HIDDEN_EXTRA-} \
               --env NFUA_SETTINGS_SERVER="$work/run/settings-test.sock" \
               --env NFUA_SETTINGS_SYSTEM_SERVER="$work/run/system-test.sock" \
               --env NFUA_SETTINGS_MOUSE_SERVER="$work/run/mouse-test.sock" \
               --env NFUA_SETTINGS_CONTROL_SERVER="$work/run/control-test.sock" \
               --env NFUA_SETTINGS_CALLS="$work/calls.log" --env NFUA_GPU_ROOT="$GPUROOT" -- "$@"
    local rc=$?
    # a crash or timeout before the test's own summary prints nothing countable: say it here
    [ "$rc" -ne 0 ] && echo "FAIL $name: the test exited with code $rc (crash, timeout or failed checks)"
    return "$rc"
}
RC=0
# a stand-in GPU tree with NVIDIA's driver active for every sandboxed test: Settings' driver-present rule (H-19)
# reads it instead of this PC's /proc and /sys, so the stand-in nvidia-smi / nvidia-settings are asked on any PC
GPUROOT=$(python3 -I -c 'import sys, tempfile; sys.path.insert(0, sys.argv[1]); from nfua_common.testing import gpu
print(gpu.build(tempfile.mkdtemp(prefix="nfua-settings-gpuroot-"), "nvidia"))' "$NFUA_COMMON") || { RC=1; echo "FAIL gpuroot: no stand-in GPU tree"; }
SNAP="$HOME/.cache/nfua-settings-test/realstate-$$.json"     # this PC's time / language / keyboard state, read only
nfua_noscreen python3 tests/timelang_realstate.py --save "$SNAP" || { RC=1; echo "FAIL timelang_realstate: exited non-zero"; }
LOGSNAP="$HOME/.cache/nfua-settings-test/reallog-$$.json"   # the real account's changes.log, read only
nfua_noscreen python3 tests/reallog_check.py --save "$LOGSNAP" || { RC=1; echo "FAIL reallog_check: exited non-zero"; }
python3 -m py_compile *.py pages/*.py tests/*.py || { RC=1; echo "FAIL py_compile: exited non-zero"; }
nfua_noscreen python3 tests/test_store.py || { RC=1; echo "FAIL test_store: exited non-zero"; }
nfua_noscreen python3 tests/live_readonly.py || { RC=1; echo "FAIL live_readonly: exited non-zero"; }
nfua_noscreen python3 tests/hardening2_test.py || { RC=1; echo "FAIL hardening2_test: exited non-zero"; }   # H-19 NVIDIA tools only with the driver, H-21 effective scale, H-27 floating touchpad (stand-ins)
nfua_noscreen python3 tests/hardening3_test.py || { RC=1; echo "FAIL hardening3_test: exited non-zero"; }   # H-34 display names, per-display check, xrandr reads, card names; H-37 lying battery controller; H-39 fonts by role (stand-ins)
nfua_noscreen python3 tests/mapkeys_test.py || { RC=1; echo "FAIL mapkeys_test: exited non-zero"; }   # SETTINGS-MAP rows of Task Manager, clipboard, Startup (+ session profiles), Explorer + copy window, OSD, Search (memory_cap) = their --keys --json (apps' folders, sandbox HOME, no screen)
nfua_noscreen python3 tests/wavec_test.py || { RC=1; echo "FAIL wavec_test: exited non-zero"; }   # Wave C: Bluetooth scan = nfua_common.hw.bluetooth_adapters, library 0.2.37 required (fake trees, an older library copy)
nfua_noscreen python3 tests/waveb2_test.py || { RC=1; echo "FAIL waveb2_test: exited non-zero"; }   # Wave B2: Notepad font row by role, no Arial literal, Graphics block only with NVIDIA's driver (stand-in GPU trees), no text of one computer on the pages, sudo only for read-only probes
nfua_noscreen python3 tests/gpu_test.py || { RC=1; echo "FAIL gpu_test: exited non-zero"; }      # Display > Graphics: root helper on a private bus + fake root, installer --helper
nfua_noscreen python3 tests/chargelimit_test.py || { RC=1; echo "FAIL chargelimit_test: exited non-zero"; }   # System > Battery charge limit: root helper on a private bus + fake sysfs, --boot, install --helper only where the file exists; this PC read only
nfua_noscreen python3 tests/localehelper_test.py || { RC=1; echo "FAIL localehelper_test: exited non-zero"; }   # Region > Add a format: the formats root helper on a private bus + fake root, the client, install --helper --status
nfua_noscreen python3 tests/helperguards_test.py || { RC=1; echo "FAIL helperguards_test: exited non-zero"; }   # Round 2: the three root helpers fail closed past 128 parents, bound requests at once (Busy), never interleave charge writes (private bus, slow fake sysfs), roll back a lowered start threshold; install --helper / undo reload the bus through a stand-in sudo
nfua_noscreen python3 tests/system_stage_test.py || { RC=1; echo "FAIL system_stage_test: exited non-zero"; }   # M3: the package's staged install (helpers in /usr/libexec/nfua, units not enabled), --helper refuses where the package is
hidden gui python3 tests/gui_test.py || RC=1
hidden system python3 tests/system_test.py || RC=1
hidden network python3 tests/network_test.py || RC=1
hidden region python3 tests/region_test.py || RC=1   # Region for any user: one format, preview, Change data formats, other programs, Add a format (dark)
hidden regionlt env NFUA_SHELL_THEME=light python3 tests/region_test.py || RC=1   # the same, light (look sheets)
hidden wplaces python3 tests/windowplaces_test.py || RC=1   # Multitasking: remembered window places, Forget / Forget all + Undo (sandbox, dark)
hidden wplaceslt env NFUA_SHELL_THEME=light python3 tests/windowplaces_test.py || RC=1   # the same, light
NO_WM= hidden mouse python3 tests/mouse_test.py || RC=1     # with xfwm4: real keys need an active window
hidden pointerthemes python3 tests/pointerthemes_test.py || RC=1   # Pointers: Add from file / Remove, unsafe archives refused (sandbox HOME, no network)
hidden pstore python3 tests/pointerstore_test.py || RC=1   # Get more pointers: stand-in OCS server on 127.0.0.1 (never the real store), downloads checked (dark)
hidden pstorelt env NFUA_SHELL_THEME=light python3 tests/pointerstore_test.py || RC=1   # the same, light (look sheet)
NO_WM= hidden brightness python3 tests/brightness_test.py || RC=1
hidden guard python3 tests/guard_test.py || RC=1        # mouse-flat-guard ends with its own X server / session (private Xvfbs)
hidden colours python3 tests/colours_test.py || RC=1    # Choose your color: sandbox theme file only
hidden listedit python3 tests/listedit_test.py || RC=1  # the list editor by itself: fake setters, real keys and mouse
hidden lists python3 tests/lists_test.py || RC=1        # the list editors on the pages against stand-in apps
hidden display python3 tests/display_test.py || RC=1    # Advanced display against a stand-in screen, driver, gsync, xfconf
hidden project python3 tests/project_test.py || RC=1    # Win+P: stand-in xrandr / driver with 1-3 screens, guard, flyout, hotplug, launcher
hidden defaults python3 tests/defaults_test.py || RC=1  # Default apps by file type / protocol: sandbox MIME world, stand-in apps
hidden fonts python3 tests/fonts_test.py || RC=1        # Fonts page: smoothing switch against a stand-in nfua-fonts
hidden lockscreen python3 tests/lockscreen_test.py || RC=1  # Lock screen page against a stand-in nfua-lockscreen
hidden power python3 tests/power_test.py || RC=1        # Power & sleep page against a stand-in nfua-power
hidden signin python3 tests/signin_test.py || RC=1      # Sign-in options: private system bus + stand-in AccountsService, throwaway lightdm
hidden accounts python3 tests/accounts_test.py || RC=1  # Accounts pages + sign-in switch with a stand-in nfua-accounts
hidden scale python3 tests/scale_test.py || RC=1        # Display > Scale and layout: sandbox scale.json, stand-in sign-out
NO_WM= hidden shortcuts python3 tests/shortcuts_test.py || RC=1  # Keyboard shortcuts: stand-in xfconf channel + record, real key presses
NO_WM= hidden control python3 tests/controlpanel_test.py || RC=1  # the classic Control Panel: stand-in programs for every item
hidden cpicons python3 tests/cpicons_test.py || RC=1    # Control Panel icons: the user's set drawn pixel for pixel at 1x / 1.25x / 1.5x / 2x
hidden settingsicons python3 tests/settingsicons_test.py || RC=1   # Line / Sharp icons in the accent colour, the accent picker, the CLAUDE gate
hidden swatch python3 tests/swatch_test.py || RC=1   # Colours: accent swatches keep their geometry on every pick (2x dark)
hidden swatchlight env NFUA_SHELL_THEME=light python3 tests/swatch_test.py || RC=1   # 2x light
hidden swatch1x env QT_SCREEN_SCALE_FACTORS=1 GDK_SCALE=1 python3 tests/swatch_test.py || RC=1   # 1x dark
hidden swatch1xlight env QT_SCREEN_SCALE_FACTORS=1 GDK_SCALE=1 NFUA_SHELL_THEME=light python3 tests/swatch_test.py || RC=1   # 1x light
hidden tbpage python3 tests/taskbarpage_test.py || RC=1   # Taskbar page rework: old table + --keys --json stand-ins, sections, Advanced, live dependent rows (dark)
hidden tblight env NFUA_SHELL_THEME=light python3 tests/taskbarpage_test.py || RC=1   # the same, light (look sheet)
HIDDEN_EXTRA="--allow org.freedesktop.portal.Desktop" hidden slidefolder python3 tests/slidefolder_test.py || RC=1   # Background slideshow folder: the shell's Select Folder via a stand-in portal (private bus)
hidden wholeapp python3 tests/wholeapp_test.py || RC=1   # every page: no Windows / win10 words, no technical lines unless Show technical details
NO_WM= hidden strays python3 tests/strays_test.py || RC=1   # every page + dependent rows: never a second window, not even for a moment (user bug 2026-11-20)
NO_WM= hidden winicons python3 tests/winicons_test.py || RC=1   # every Settings window: _NET_WM_ICON >= 64 px, WM_CLASS with its own launcher (user bug 2026-11-20)
hidden appicon python3 tests/appicon_test.py || RC=1      # the app icon = the user's "Apps & Admin Tools" app-settings (carried bytes, slot, install / undo in the sandbox HOME)
nfua_offscreen python3 tests/symbols_test.py || { RC=1; echo "FAIL symbols_test: exited non-zero"; }     # every sign = the library's shared slot (or the user's Settings picture), no icon font
nfua_offscreen python3 tests/slider_pointers_test.py || { RC=1; echo "FAIL slider_pointers_test: exited non-zero"; }   # M-65 & M-66: laptop brightness floor 5 / click-to-jump sliders + Pointers tab clipcheck
nfua_offscreen python3 tests/wavec2_test.py || { RC=1; echo "FAIL wavec2_test: exited non-zero"; }                     # Wave C2: M-89 display link, M-93 HiDPI launcher_pixmap, M-08 palette, M-106/M-107 hubs
nfua_offscreen python3 tests/wave_m132_test.py || { RC=1; echo "FAIL wave_m132_test: exited non-zero"; }               # M-149, M-129 (150% DPI), M-132..M-136, M-126, M-152 smoke
nfua_offscreen python3 tests/beta1_gaming_test.py || { RC=1; echo "FAIL beta1_gaming_test: exited non-zero"; }           # Beta 1: M-196/M-176 compositor/F12 cleanup, M-199 Steam Shader Pre-Caching, M-177 opt-in overlay hotkeys
hidden wavec6a python3 tests/wavec6a_test.py || RC=1       # Wave C6a: VRR toggle/Xorg block/portrait rotation, HDMI 2.1 SCDC/EDID/FRL math, laptop power/lid, GeoClue2 availability
hidden beta13w1 python3 tests/beta13_wave1_test.py || RC=1 # Beta 1.3 Wave 1: R12 Snip key 9, R20 WINIT_X11_SCALE_FACTOR, R28 Middle-click paste, R35 Start presets & About Community card
hidden beta13w1_1x env QT_SCREEN_SCALE_FACTORS=1 GDK_SCALE=1 python3 tests/beta13_wave1_test.py || RC=1 # same at 100% DPI
hidden beta13w2 python3 tests/beta13_wave2_test.py || RC=1 # Beta 1.3 Wave 2: R11 Update Patch Notes link, R18 Background wallpaper_hue_shift, R36 Start layout & Full-grid toggle
hidden beta13w2_1x env QT_SCREEN_SCALE_FACTORS=1 GDK_SCALE=1 python3 tests/beta13_wave2_test.py || RC=1 # same at 100% DPI
hidden sound python3 tests/sound_test.py || RC=1      # Sound page against a stand-in pactl / parec: never the real sound server
hidden theme python3 tests/theme_test.py || RC=1      # light pass (contrast), live change of a sandbox theme file
HIDDEN_EXTRA="--screen 1366x768 --scale 1" hidden smallscreen python3 tests/smallscreen_test.py || RC=1   # Wave B2 X5: every window and dialog fits 1366 x 768 at 100 % (each in its own process)
hidden pagelist python3 tests/pagelist_test.py || RC=1  # --list-pages --json: form, words, every name opens
hidden links python3 tests/links_test.py || RC=1      # Update / Apps & features / Backup / Control Panel links into App Installer and Backup and Restore (stand-ins)
hidden nullsettings python3 tests/nullsettings_test.py || RC=1   # a source that says null / nothing never crashes a page (links_test crash 2026-11-20)
hidden renames python3 tests/renames_test.py || RC=1   # renamed commands: nfua-scroll / nfua-lockscreen first, the old names as fallback
hidden phase4 python3 tests/phase4_test.py || RC=1   # rebrand phase 4: old folders copied once, install over the old names, --undo back to them, old sockets asked
hidden visualfx python3 tests/visualfx_test.py || RC=1  # Visual effects: xfwm4 compositor / opacity / box keys in a stand-in xfconf
hidden update python3 tests/update_test.py || RC=1      # Update page against a stand-in App Installer update engine (JSON lines)
hidden laptop python3 tests/laptop_test.py || RC=1
hidden chargecombo python3 tests/chargecombo_test.py || RC=1   # Battery > Charge limit combo chosen for real while the page is asked to rebuild (stand-in helper, private bus): no crash, rebuilt after the write
hidden hwgap python3 tests/hwgap_test.py || RC=1        # Bluetooth adapter without a driver (fake sysfs trees), Battery charge limit rows; this PC: both left out
hidden fingerprint python3 tests/fingerprint_test.py || RC=1   # Sign-in options > Fingerprint: stand-in fprintd bus-activated on a private bus, fake hwdb / sysfs / PAM      # Touchpad / Battery / laptop brightness against stand-ins; this PC: both pages hidden
hidden nightlight python3 tests/nightlight_test.py || RC=1  # Display > Night light against a stand-in nfua-osd (never the real gamma)
hidden windowkeys python3 tests/windowkeys_test.py || RC=1  # Explorer folder_icons / menu_tools + edge-grab settings.json switches (stand-ins, sandbox)
hidden timelang python3 tests/timelang_test.py || RC=1  # Date & time, Language, Keyboard, account formats: private bus with stand-in AccountsService / timedate1 / GeoClue, stand-in xkb / App Installer
hidden quick bash tests/quickstarts.sh || RC=1          # 5 x 40 starts and quits, none may crash
hidden look python3 tests/look_test.py || RC=1          # icons + drop-down arrows under the real font settings
nfua_noscreen python3 tests/timelang_realstate.py --compare "$SNAP" || { RC=1; echo "FAIL timelang_realstate: exited non-zero"; }   # nothing above changed this PC
nfua_noscreen python3 tests/reallog_check.py --compare "$LOGSNAP" || { RC=1; echo "FAIL reallog_check: exited non-zero"; }    # no test wrote into the real changes.log
python3 -I -c 'import os, shutil, sys, tempfile
r = os.path.dirname(sys.argv[1]); t = os.path.realpath(tempfile.gettempdir())
if os.path.basename(r).startswith("nfua-settings-gpuroot-") and os.path.realpath(r).startswith(t + "/"):
    shutil.rmtree(r)' "$GPUROOT"
[ $RC = 0 ] && echo "ALL TESTS PASSED" || echo "TESTS FAILED"
exit $RC
