#!/bin/bash
# install.py in the hidden session's throwaway HOME (never the real HOME), over a stand-in of the
# old install (old command, autostart entry, icons, settings folder, install state) and a stand-in
# xfconf-query: new files, old ones retired, the old command kept as a link, the Ctrl+Alt+Del
# binding moved, settings migrated, the resident answers on both socket names; a second install;
# --undo puts every old thing back.
cd "$(dirname "$(realpath "$0")")/.." || exit 2
case "$HOME" in "$REAL_HOME"|/home/*/) echo "FAIL install test needs the throwaway HOME"; exit 1;; esac
[ -n "$W" ] || { echo "FAIL not in the harness"; exit 1; }
export NFUA_COMMON_INSTALL_FENCE="$HOME"
NP=0; NF=0
ok() { if eval "$1"; then NP=$((NP+1)); echo "PASS $2"; else NF=$((NF+1)); echo "FAIL $2${3:+  ($3)}"; fi; }
B=$HOME/.local/bin; A=$HOME/.config/autostart; I=$HOME/.local/share/icons/hicolor
before=$(ls -la "$REAL_HOME/.local/bin/win10cad" "$REAL_HOME/.local/bin/nfua-cad" "$REAL_HOME/.config/autostart/"*cad* \
         "$REAL_HOME/.config/win10cad" "$REAL_HOME/.config/nfua/cad" 2>&1 | md5sum)

# ---- stand-in xfconf-query (one file per property) and the old install
XQ=$W/xq; mkdir -p "$XQ/bin" "$XQ/props"
cat > "$XQ/bin/xfconf-query" <<'XEOF'
#!/usr/bin/python3
import os, sys, urllib.parse
d = os.path.join(os.path.dirname(os.path.dirname(os.path.realpath(__file__))), "props")
a = sys.argv[1:]
open(os.path.join(os.path.dirname(d), "calls"), "a").write(" ".join(a) + "\n")
prop = a[a.index("-p") + 1]
f = os.path.join(d, urllib.parse.quote(prop, safe=""))
if "-r" in a:
    os.path.exists(f) and os.remove(f); sys.exit(0)
if "-s" in a:
    open(f, "w").write(a[a.index("-s") + 1]); sys.exit(0)
if os.path.exists(f):
    print(open(f).read()); sys.exit(0)
sys.exit(1)
XEOF
chmod +x "$XQ/bin/xfconf-query"
export PATH="$XQ/bin:$PATH"
PROP=/commands/custom/%3CPrimary%3E%3CAlt%3EDelete
printf '%s' "$B/win10cad --show" > "$XQ/props/$(python3 -c 'import urllib.parse,sys;print(urllib.parse.quote(sys.argv[1],safe=""))' '/commands/custom/<Primary><Alt>Delete')"
xget() { xfconf-query -c xfce4-keyboard-shortcuts -p '/commands/custom/<Primary><Alt>Delete'; }
ok "[ \"\$(command -v xfconf-query)\" = $XQ/bin/xfconf-query ]" "the stand-in xfconf-query is first on PATH"

mkdir -p "$B" "$A" "$I/16x16/apps" "$I/48x48/apps" "$HOME/.config/win10cad"
printf '#!/bin/sh\nexec /usr/bin/python3 "%s/run.py" "$@"\n' "$PWD" > "$B/win10cad"; chmod 755 "$B/win10cad"
printf '[Desktop Entry]\nType=Application\nName=old\nExec=%s/win10cad --daemon\n' "$B" > "$A/win10cad.desktop"
echo old16 > "$I/16x16/apps/win10cad.png"; echo old48 > "$I/48x48/apps/win10cad.png"
echo '{"ping_ms": 700}' > "$HOME/.config/win10cad/config.json"
python3 - "$HOME" <<'PEOF'
import json, sys
h = sys.argv[1]
files = [h + "/.local/bin/win10cad", h + "/.config/autostart/win10cad.desktop",
         h + "/.local/share/icons/hicolor/16x16/apps/win10cad.png", h + "/.local/share/icons/hicolor/48x48/apps/win10cad.png"]
json.dump({"files": {p: {"before": {"kind": "absent"}, "ours": "x"} for p in files}},
          open(h + "/.config/win10cad/install-state.json", "w"))
PEOF
old_wrapper=$(cat "$B/win10cad"); old_auto=$(md5sum < "$A/win10cad.desktop")

# ---- install over the old one
python3 install.py >$W/inst.log 2>&1; rc=$?
ok "[ $rc = 0 ]" "install.py exits 0" "$(tail -5 $W/inst.log)"
ok "[ -x $B/nfua-cad ] && grep -q run.py $B/nfua-cad" "new launcher ~/.local/bin/nfua-cad"
ok "grep -q 'nfua-cad --daemon' $A/nfua-cad.desktop" "new autostart entry runs nfua-cad --daemon"
ok "[ -e $I/48x48/apps/nfua-cad.png ]" "icon under the new name"
ok "[ ! -e $A/win10cad.desktop ]" "old autostart entry removed (no second resident at login)"
ok "[ ! -e $I/16x16/apps/win10cad.png ] && [ ! -e $I/48x48/apps/win10cad.png ]" "old icon files removed"
ok "[ ! -L $B/win10cad ] && [ \"\$(cat $B/win10cad)\" = \"\$old_wrapper\" ]" "an old command that is still there is left alone (not made, not removed)"
ok "[ \"\$(xget)\" = '$B/nfua-cad --show' ]" "Ctrl+Alt+Del binding now runs nfua-cad --show" "$(xget)"
ok "grep -q '\"ping_ms\": 700' $HOME/.config/nfua/cad/config.json" "settings copied to ~/.config/nfua/cad"
ok "[ ! -e $HOME/.config/win10cad ] && ls -d $HOME/.config/win10cad.migrated-* >/dev/null 2>&1" "old settings folder renamed .migrated-<date> (kept)"
for i in $(seq 60); do $B/nfua-cad --status 2>/dev/null | grep -q '"running": true' && break; sleep 0.1; done
ok "$B/nfua-cad --status | grep -q '\"running\": true'" "resident started by install.py"
ok "[ \"\$($B/nfua-cad --get ping_ms)\" = 700 ]" "the resident reads the migrated settings"
SOCK=$(python3 -c 'import sys; sys.path.insert(0,"."); from nfua_cad import wire; print(wire.SOCK)')
OLDS=$(python3 -c 'import sys; sys.path.insert(0,"."); from nfua_cad import wire; print(wire.OLD_SOCK)')
ok "case $SOCK in */nfua-cad-*.sock) true;; *) false;; esac" "socket has the new name ($(basename $SOCK))"
ok "[ ! -e $OLDS ]" "no socket under the old name"
ok "python3 install.py --status | grep -q '\"running\": true'" "--status says it runs"
python3 install.py --no-start >$W/inst2.log 2>&1; rc=$?
ok "[ $rc = 0 ] && [ \"\$(xget)\" = '$B/nfua-cad --show' ] && [ ! -L $B/win10cad ]" "a second install over the live state works" "$(tail -3 $W/inst2.log)"

# ---- undo
python3 install.py --undo >>$W/inst.log 2>&1; rc=$?
ok "[ $rc = 0 ]" "--undo exits 0" "$(tail -5 $W/inst.log)"
ok "[ ! -e $B/nfua-cad ] && [ ! -e $A/nfua-cad.desktop ] && [ ! -e $I/48x48/apps/nfua-cad.png ]" "--undo removed the new files"
ok "[ ! -L $B/win10cad ] && [ \"\$(cat $B/win10cad)\" = \"\$old_wrapper\" ]" "old command wrapper back"
ok "[ \"\$(md5sum < $A/win10cad.desktop)\" = \"$old_auto\" ] && [ \"\$(cat $I/48x48/apps/win10cad.png)\" = old48 ]" "old autostart entry and icons back"
ok "[ \"\$(xget)\" = '$B/win10cad --show' ]" "Ctrl+Alt+Del binding back to the old command" "$(xget)"
ok "grep -q 700 $HOME/.config/win10cad/config.json && ! ls -d $HOME/.config/win10cad.migrated-* >/dev/null 2>&1" "old settings folder back under its name"
sleep 0.5
ok "! python3 run.py --status | grep -q '\"running\": true'" "resident stopped"

# ---- the live state since wave 2b: the old command was moved out; nothing brings it back
rm -f "$B/win10cad"
python3 install.py --no-start >$W/inst4.log 2>&1; rc=$?
ok "[ $rc = 0 ] && [ ! -e $B/win10cad ] && [ ! -L $B/win10cad ]" "install with the old command gone: it is not created again" "$(tail -3 $W/inst4.log)"
ok "python3 install.py --status >$W/st.json; python3 -c 'import json,sys; d=json.load(open(sys.argv[1])); sys.exit(0 if d[\"old_names_created\"] == [] and not any(v != \"installed\" for v in d[\"files\"].values()) else 1)' $W/st.json" "--status: nothing missing, no old name created"
ok "! ls $HOME/.local/bin | grep -q win10 && ! ls $A | grep -q win10 && ! find $I -name 'win10*' | grep -q ." "no old-name file anywhere after install"
python3 install.py --undo >>$W/inst4.log 2>&1

# ---- a binding the user gave to something else is left alone
printf '%s' "my-own-thing" > "$XQ/props/$(python3 -c 'import urllib.parse,sys;print(urllib.parse.quote(sys.argv[1],safe=""))' '/commands/custom/<Primary><Alt>Delete')"
python3 install.py --no-start >$W/inst3.log 2>&1
ok "[ \"\$(xget)\" = my-own-thing ] && grep -q 'left as it is' $W/inst3.log" "another program's Ctrl+Alt+Del binding is not taken"
python3 install.py --undo >>$W/inst3.log 2>&1

after=$(ls -la "$REAL_HOME/.local/bin/win10cad" "$REAL_HOME/.local/bin/nfua-cad" "$REAL_HOME/.config/autostart/"*cad* \
        "$REAL_HOME/.config/win10cad" "$REAL_HOME/.config/nfua/cad" 2>&1 | md5sum)
ok "[ '$before' = '$after' ]" "real HOME files unchanged"
ok "! grep -qv -- '-c xfce4-keyboard-shortcuts' $XQ/calls" "every xfconf call went to the stand-in, keyboard shortcuts only"
echo "nfua-cad install: $NP passed, $NF failed"
[ "$NF" = 0 ]
