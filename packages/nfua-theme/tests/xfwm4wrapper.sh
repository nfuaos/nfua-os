#!/bin/bash
# tests/xfwm4wrapper.sh [workdir]: xfwm4-patch/xfwm4-wrapper with stand-in binaries (no X, no real WM).
# Stand-ins print what ran and exit with $FAKE_RC; a "crash" is the exit status a signal would give
# (139 = SIGSEGV), so no process really crashes and nothing reaches the journal (NFUA_XFWM4_NO_JOURNAL).
cd "$(dirname "$(realpath "$0")")/.." || exit 1
# no display at all: nothing here may need one (or reach the real screen). Until 2026-11-27 install.sh's
# "is it patched" probe ran `xfwm4-nfua --version`, which opens the X display first: it passed only when
# the caller exported DISPLAY=:0 (a GTK connection to the real screen) and failed after the cold reboot.
unset DISPLAY WAYLAND_DISPLAY
WR=$PWD/xfwm4-patch/xfwm4-wrapper
W=${1:-$(mktemp -d)}; mkdir -p "$W"; W=$(realpath "$W")
pass=0; fails=0
ok() { if eval "$2"; then echo "PASS $1"; pass=$((pass+1)); else echo "FAIL $1"; fails=$((fails+1)); fi; }
mkdir -p "$W/lib" "$W/run" "$W/cfg"
printf '#!/bin/bash\necho "stock $*"\nexit 0\n' > "$W/stock"; chmod +x "$W/stock"
printf '#!/bin/bash\necho "patched $*"\nexit ${FAKE_RC:-0}\n' > "$W/lib/xfwm4"; chmod +x "$W/lib/xfwm4"
dpkg-query -W -f='${Version}' xfwm4 > "$W/lib/BUILT_FOR"
export NFUA_XFWM4_STOCK=$W/stock NFUA_XFWM4_DIR=$W/lib XDG_RUNTIME_DIR=$W/run XDG_CONFIG_HOME=$W/cfg NFUA_XFWM4_NO_JOURNAL=1
run() { "$WR" "$@" 2>&1; }
ok "patched runs, args passed" '[ "$(run --replace --sm-client-id x)" = "patched --replace --sm-client-id x" ]'
FAKE_RC=0 run >/dev/null; ok "clean exit: status 0" '[ $? = 0 ]'
out=$(FAKE_RC=3 run); rc=$?
ok "other exit status passed through (3)" '[ $rc = 3 ] && [ "$out" = "patched " ]'
ok "--version goes to the patched binary" '[ "$(run --version)" = "patched --version" ]'
out=$(FAKE_RC=139 run); rc=$?
ok "first crash: status 139, recorded, no fallback" '[ $rc = 139 ] && [ -s "$W/run/nfua-xfwm4/crashes" ] && [ ! -e "$W/run/nfua-xfwm4/fallback" ]'
ok "after one crash the patched binary runs again" '[ "$(run)" = "patched " ]'
FAKE_RC=139 run >/dev/null
ok "second crash within 30 s: fallback marker + log line" '[ -e "$W/run/nfua-xfwm4/fallback" ] && grep -q "crashed 2 times" "$W/run/nfua-xfwm4/log"'
ok "after the fallback: stock xfwm4" '[ "$(run --replace)" = "stock --replace" ]'
rm -f "$W/run/nfua-xfwm4/fallback" "$W/run/nfua-xfwm4/crashes"
echo "0:0.0-0" > "$W/lib/BUILT_FOR"
ok "package version differs from BUILT_FOR: stock" '[ "$(run)" = "stock " ]'
ok "version mismatch logged once" 'run >/dev/null; [ "$(grep -c "built for" "$W/run/nfua-xfwm4/log")" = 1 ]'
dpkg-query -W -f='${Version}' xfwm4 > "$W/lib/BUILT_FOR"
mkdir -p "$W/cfg/nfua/xfwm4"; : > "$W/cfg/nfua/xfwm4/use-stock"
ok "manual switch use-stock: stock" '[ "$(run)" = "stock " ]'
rm "$W/cfg/nfua/xfwm4/use-stock"; mv "$W/lib/xfwm4" "$W/lib/xfwm4.off"
ok "patched binary missing: stock" '[ "$(run)" = "stock " ]'
mv "$W/lib/xfwm4.off" "$W/lib/xfwm4"
printf '#!/bin/bash\ntrap "echo got-term; exit 0" TERM\necho started\nwhile :; do sleep 0.1; done\n' > "$W/lib/xfwm4"
"$WR" > "$W/term.out" 2>&1 & wp=$!; sleep 0.5; kill -TERM $wp; wait $wp; rc=$?
ok "SIGTERM to the wrapper reaches the WM, clean exit ($rc)" '[ $rc = 0 ] && grep -q got-term "$W/term.out"'
# install.sh into a throwaway HOME (never the real one), with a build folder holding the patched binary
PATCHED=${XFWM4_PATCHED:-$HOME/.cache/nfua-xfwm4-build/out/xfwm4-nfua}
if [ -x "$PATCHED" ]; then
    mkdir -p "$W/build/out" "$W/home"; cp "$PATCHED" "$W/build/out/xfwm4-nfua"
    dpkg-query -W -f='${Version}' xfwm4 > "$W/build/out/BUILT_FOR"
    I() { HOME=$W/home BUILD_DIR=$W/build "$PWD/xfwm4-patch/install.sh" "$@"; }
    I --dry-run > "$W/dry.txt" 2>&1
    ok "install --dry-run writes nothing" '[ -z "$(ls -A "$W/home")" ] && grep -q "would: install" "$W/dry.txt"'
    I > /dev/null
    ok "install: wrapper + binary + BUILT_FOR in the throwaway HOME" '[ -x "$W/home/.local/bin/xfwm4" ] && [ -x "$W/home/.local/lib/nfua-xfwm4/xfwm4" ] && [ -s "$W/home/.local/lib/nfua-xfwm4/BUILT_FOR" ]'
    ok "install --status reads it" 'I --status | grep -q "built for"'
    printf '#!/bin/sh
echo other
' > "$W/other"; mkdir -p "$W/home2/.local/bin"; cp "$W/other" "$W/home2/.local/bin/xfwm4"
    HOME=$W/home2 BUILD_DIR=$W/build "$PWD/xfwm4-patch/install.sh" > /dev/null 2>&1
    ok "install refuses to overwrite a foreign ~/.local/bin/xfwm4" '[ $? != 0 ] && grep -q other "$W/home2/.local/bin/xfwm4"'
    I --undo > /dev/null
    ok "install --undo removes both" '[ ! -e "$W/home/.local/bin/xfwm4" ] && [ ! -e "$W/home/.local/lib/nfua-xfwm4" ]'
    # the probe tells the patched binary from the stock one, still with no display
    mkdir -p "$W/build-stock/out" "$W/home3"; cp /usr/bin/xfwm4 "$W/build-stock/out/xfwm4-nfua"
    cp "$W/build/out/BUILT_FOR" "$W/build-stock/out/BUILT_FOR"
    out=$(HOME=$W/home3 BUILD_DIR=$W/build-stock "$PWD/xfwm4-patch/install.sh" 2>&1); rc=$?
    ok "install refuses a stock xfwm4 as the patched one (no display needed)" '[ $rc != 0 ] && echo "$out" | grep -q "is not the patched xfwm4" && [ -z "$(ls -A "$W/home3")" ]'
    ok "no display was opened by the install checks" '! grep -q "cannot open display" "$W/dry.txt" && ! echo "$out" | grep -q "cannot open display"'
else
    echo "FAIL no patched binary for the install checks ($PATCHED)"; fails=$((fails+1))
fi
echo "$pass passed, $fails failed"
[ $fails = 0 ]
