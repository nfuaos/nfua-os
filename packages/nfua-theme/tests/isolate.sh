# tests/isolate.sh: source at the top of every frames suite, right after `cd` to the repo, BEFORE
# tests/env.sh (2026-11-20: suites built the theme from the user's live settings, so main failed 15 checks
# once the user picked corner_radius 8).
#  - the theme settings of the test: NFUA_FRAMES_SETTINGS points to a private,
#    absent file (= the default look) unless the suite already set its own;
#  - a fingerprint of the real state a frames test could touch, taken now with the real HOME / config /
#    bus: both settings files, every file of the installed NFUA* / Windows10-Toss* themes, and the two
#    xfconf keys frames writes (/general/theme, /general/title_font; other xfwm4 keys may change during a
#    run on purpose: F12, presets);
#  - isolate_unchanged: true when that fingerprint is still the same (each suite checks it at its end);
#    isolate_diff prints what changed.
ISO_CFG=${XDG_CONFIG_HOME:-$HOME/.config}
ISO_DATA=${XDG_DATA_HOME:-$HOME/.local/share}
ISO_BUS=$DBUS_SESSION_BUS_ADDRESS
ISO_DIR=$(mktemp -d "${TMPDIR:-/tmp}/frames-isolate.XXXXXX")
export NFUA_FRAMES_SETTINGS=${NFUA_FRAMES_SETTINGS:-$ISO_DIR/settings.json}
unset WIN10FRAMES_SETTINGS          # the old name (read fallback of make_theme.py) never steers a test
isolate_state() {
    local f
    for f in "$ISO_CFG/nfua/frames/settings.json" "$ISO_CFG/win10frames/settings.json"; do
        if [ -e "$f" ]; then sha256sum "$f"; else echo "absent $f"; fi
    done
    find "$ISO_DATA/themes" -mindepth 1 -maxdepth 1 \( -name 'NFUA*' -o -name 'Windows10-Toss*' \) -print0 2>/dev/null |
        xargs -0 -r -I{} find {} -type f -print0 | sort -z | xargs -0 -r sha256sum
    if [ -n "$ISO_BUS" ]; then
        for k in /general/theme /general/title_font; do
            echo "$k=$(env DBUS_SESSION_BUS_ADDRESS="$ISO_BUS" timeout 5 xfconf-query -c xfwm4 -p "$k" 2>/dev/null)"
        done
    fi
}
isolate_state > "$ISO_DIR/before"
isolate_unchanged() { isolate_state > "$ISO_DIR/after"; cmp -s "$ISO_DIR/before" "$ISO_DIR/after"; }
isolate_diff() { diff "$ISO_DIR/before" "$ISO_DIR/after" | head -8; }
ISO_LABEL="real frames settings, installed themes and xfwm4 theme / title_font keys unchanged"
