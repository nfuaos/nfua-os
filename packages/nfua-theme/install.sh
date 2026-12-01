#!/bin/bash
# install.sh          build + copy every scale's theme (setting "scales": NFUA = 200 %, NFUA-100 = 100 %, …)
#                     to ~/.local/share/themes and select NFUA, or reload the one already selected if it is one
#                     of ours. Any legacy alias theme still selected moves to its NFUA name, and any legacy
#                     settings folder is renamed to <legacy>.migrated-<date> once ~/.config/nfua/frames exists
#                     (never deleted).
#                     Command: ~/.local/bin/nfua-frames -> make_theme.py (this folder); a file there that is not a
#                     link is never replaced. No legacy-name command or theme folder is made.
#                     The theme selected before a switch is noted in ~/.local/state/nfua/frames/previous-theme.txt.
# install.sh --copy   build + copy only, select nothing, no commands
# Packaged copy (NFUA OS: /usr/lib/nfua/nfua-frames, read-only, run by `nfua-frames --set / --apply`): the
#                     build goes to ${XDG_CACHE_HOME:-~/.cache}/nfua/frames/build instead of build/ next to
#                     this file, and no ~/.local/bin command link is made (the package has /usr/bin/nfua-frames).
# install.sh --undo   any renamed legacy settings folder is put back; the nfua-frames link is removed (when it
#                     points here); the theme from before (2026-11-12) is copied back and selected from the
#                     private archive (not part of the repository since audit H-12):
#                     $NFUA_FRAMES_ARCHIVE/backup/<name>-theme-before-2026-11-13 (default archive
#                     <apps>/private-archive/nfua-frames). No archive: a clear message, the theme is left
#                     as it is, exit 1.
cd "$(dirname "$(realpath "$0")")" || exit 1
case "$1" in
  --status|--keys|--get|--theme-names|--alias-names|--legacy-app) exec python3 make_theme.py "$@" ;;
esac
python3 -c '
import os, sys
here = os.getcwd()
cands = [os.environ.get("NFUA_COMMON") or "", os.path.join(os.path.dirname(here), "nfua-common")]
for d in cands:
    if d and os.path.isfile(os.path.join(d, "nfua_common", "__init__.py")):
        sys.path.insert(0, d); break
try:
    from nfua_common import automation
    automation.refuse("nfua-frames install.sh")
except ImportError as e:
    print("nfua-frames install.sh: cannot load nfua_common.automation (%s)" % e, file=sys.stderr)
    sys.exit(3)
' || exit $?
case "$1" in
  --set|--set-json|--apply|--sync-accent|--reset|--build-all) exec python3 make_theme.py "$@" ;;
esac
NAME=NFUA; DATA=${XDG_DATA_HOME:-$HOME/.local/share}; STATE=${XDG_STATE_HOME:-$HOME/.local/state}/nfua/frames/previous-theme.txt
cur=$(xfconf-query -c xfwm4 -p /general/theme)
if [ "$1" = --undo ]; then      # put the 2026-11-12 theme (removed from the themes folder) back and select it
  CFG=${XDG_CONFIG_HOME:-$HOME/.config}
  L=$HOME/.local/bin/nfua-frames
  [ -L "$L" ] && [ "$(readlink -f "$L")" = "$PWD/make_theme.py" ] && rm -f "$L" && echo "removed $L"
  old_app=$(python3 make_theme.py --legacy-app 2>/dev/null)
  if [ -n "$old_app" ]; then
    old=$(ls -d "$CFG"/"$old_app".migrated-* 2>/dev/null | sort | tail -1)
    [ -n "$old" ] && [ ! -e "$CFG/$old_app" ] && mv "$old" "$CFG/$old_app" && echo "old settings folder back: $CFG/$old_app"
  fi
  ARCH=${NFUA_FRAMES_ARCHIVE:-$(dirname "$PWD")/private-archive/nfua-frames}
  SRC=$(ls -d "$ARCH"/backup/*-theme-before-2026-11-13 2>/dev/null | sort | head -1)
  if [ -z "$SRC" ] || [ ! -f "$SRC/xfwm4/themerc" ]; then
    echo "install.sh --undo: the theme from before (2026-11-12) is not part of this repository; no copy found" >&2
    echo "  in $ARCH/backup/<name>-theme-before-2026-11-13 (set NFUA_FRAMES_ARCHIVE to the folder that holds backup/)." >&2
    echo "  xfwm4 theme left as it is: $cur (pick another one in the Window Manager settings)." >&2
    exit 1
  fi
  OLD=$(basename "$SRC"); OLD=${OLD%-theme-before-2026-11-13}
  mkdir -p "$DATA/themes"
  [ -d "$DATA/themes/$OLD" ] || cp -a "$SRC" "$DATA/themes/$OLD"
  if xfconf-query -c xfwm4 -p /general/theme -s "$OLD"; then
    echo "xfwm4 theme: $OLD (from $SRC)"
    rm -rf "$DATA"/themes/"$NAME"-Alt "$DATA"/themes/"$NAME"-[0-9]*-Alt
    exit 0
  fi
  exit 1
fi
PACKAGED=; [ -w . ] || PACKAGED=1        # the package's read-only code folder (a checkout is writable)
BUILDROOT=build; [ -n "$PACKAGED" ] && BUILDROOT=${XDG_CACHE_HOME:-$HOME/.cache}/nfua/frames/build
DESTBUILD=${NFUA_FRAMES_BUILD:-$BUILDROOT}
META=$(python3 make_theme.py --build-all "$DESTBUILD") || exit 1
put() {   # put "$1" (a built xfwm4 folder) into $DATA/themes/$2/xfwm4, swapped in whole
  local DEST=$DATA/themes/$2
  mkdir -p "$DEST"; rm -rf "$DEST/xfwm4.new"; cp -a "$1" "$DEST/xfwm4.new"
  [ -d "$DEST/xfwm4" ] && mv "$DEST/xfwm4" "$DEST/xfwm4.old"
  mv "$DEST/xfwm4.new" "$DEST/xfwm4"; rm -rf "$DEST/xfwm4.old"
  echo "installed $DEST"
}
SEL=; TARGET=; SEL_BUILD=
while IFS='|' read -r T A WROTE; do
  [ -n "$T" ] || continue
  BUILD=$DESTBUILD/$T/xfwm4     # tests build elsewhere
  printf '%s\n' "$WROTE"
  if [ "$1" != --copy ] && [ "$cur" = "$T" ]; then
    put "$BUILD" "${T}-Alt"
    SEL=$T; TARGET="${T}-Alt"; SEL_BUILD=$BUILD
  elif [ "$1" != --copy ] && [ "$cur" = "${T}-Alt" ]; then
    put "$BUILD" "$T"
    SEL=$T; TARGET="$T"; SEL_BUILD=$BUILD
  else
    put "$BUILD" "$T"
    [ "$1" != --copy ] && [ -d "$DATA/themes/${T}-Alt" ] && put "$BUILD" "${T}-Alt" >/dev/null
    [ -n "$A" ] && [ "$cur" = "$A" ] && { SEL=$T; TARGET="$T"; SEL_BUILD=$BUILD; }                  # an old name selected: its NFUA name
  fi
done <<EOF
$META
EOF
[ "$1" = --copy ] && exit
# any legacy settings folder, once the new one exists (copied by make_theme.py through nfua_common.paths.migrate)
CFG=${XDG_CONFIG_HOME:-$HOME/.config}
old_app=$(python3 make_theme.py --legacy-app 2>/dev/null)
if [ -n "$old_app" ] && [ -d "$CFG/$old_app" ] && [ ! -L "$CFG/$old_app" ] && [ -d "$CFG/nfua/frames" ]; then
  mv "$CFG/$old_app" "$CFG/$old_app.migrated-$(date +%Y%m%d)" && echo "old settings folder: $CFG/$old_app.migrated-$(date +%Y%m%d)"
fi
# command: the new name only (wave 2c: no old link is made; one still there is left alone)
BIN=$HOME/.local/bin; mkdir -p "$BIN"
link() {   # NAME: ~/.local/bin/NAME -> this folder's make_theme.py; never replaces a file that is not a link
  if [ -e "$BIN/$1" ] && [ ! -L "$BIN/$1" ]; then echo "$BIN/$1 is not a link: left alone" >&2; return; fi
  [ "$(readlink -f "$BIN/$1" 2>/dev/null)" = "$PWD/make_theme.py" ] && return
  ln -sfn "$PWD/make_theme.py" "$BIN/$1" && echo "command $BIN/$1"
}
[ -n "$PACKAGED" ] || link nfua-frames
SEL=${SEL:-$NAME}
TARGET=${TARGET:-$SEL}
[ -n "$SEL_BUILD" ] || SEL_BUILD=$DESTBUILD/$SEL/xfwm4
if [ "$cur" != "$TARGET" ]; then
  case "$cur" in
    "$SEL"|"${SEL}-Alt") ;;
    *) mkdir -p "$(dirname "$STATE")"; echo "$cur" > "$STATE" ;;
  esac
  xfconf-query -c xfwm4 -p /general/theme -s "$TARGET" || exit 1
  if [ "$TARGET" = "${SEL}-Alt" ]; then
    put "$SEL_BUILD" "$SEL" >/dev/null
  elif [ -d "$DATA/themes/${SEL}-Alt" ]; then
    put "$SEL_BUILD" "${SEL}-Alt" >/dev/null
  fi
fi   # single-switch A/B slot reload + inactive slot sync (zero 0-ms bounce race, zero stale fallback)
echo "xfwm4 theme: $TARGET (before: $(cat "$STATE" 2>/dev/null)); undo: $PWD/install.sh --undo"
