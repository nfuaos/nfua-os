#!/bin/bash
# The installer inside the harness's throwaway HOME (nfua_hidden): files appear, --undo removes them;
# then over a stand-in of the live state before the rename (old settings folder + old install
# record, old command, old autostart entry, volume keys running the old command in a stand-in
# xfconf store): the move to the new names, a second run, and the undo.
set -u
cd "$(dirname "$(realpath "$0")")/.." || exit 2
real=$(getent passwd "$(id -u)" | cut -d: -f6)
[ "$HOME" != "$real" ] || { echo "FAIL real HOME"; exit 1; }
case "${XDG_CONFIG_HOME:-$HOME/.config}" in "$real/.config"|"$real/.config/"*) echo "FAIL real config folder"; exit 1;; esac
export PATH="$PWD/tests/stubs:$PATH"
export NFUA_OSD_XFCONF_STORE="$HOME/xfconf-keys.json"
CFG=${XDG_CONFIG_HOME:-$HOME/.config}
B=$HOME/.local/bin
OLD=win10osd                                   # the name before the rename (stand-in of the live state)
pass=0; fail=0
check() { if eval "$1"; then echo "PASS $2"; pass=$((pass+1)); else echo "FAIL $2"; fail=$((fail+1)); fi; }
key() { python3 -c 'import json,sys; print(json.load(open(sys.argv[1])).get(sys.argv[2], ""))' "$NFUA_OSD_XFCONF_STORE" "/commands/custom/$1"; }

# --- fresh account
echo '{}' > "$NFUA_OSD_XFCONF_STORE"
python3 install.py >/dev/null
check '[ -x "$B/nfua-osd" ]' "launcher installed"
check '! [ -e "$B/$OLD" ] && ! [ -L "$B/$OLD" ]' "no old-name command"
check '! [ -e "$CFG/autostart/nfua-osd.desktop" ] && ! [ -e "$CFG/autostart/$OLD.desktop" ]' "no autostart without --autostart"
check '"$B/nfua-osd" --keys | grep -q "\`timeout\`"' "launcher runs run.py"
check '[ "$(key XF86AudioMute)" = "" ]' "fresh: no key bound without --keys"
check '[ "$(key XF86AudioNext)" = "" ] && [ "$(key XF86AudioPlay)" = "" ]' "fresh: no media key bound without --keys"
python3 install.py --autostart >/dev/null
check 'grep -q "^Exec=$B/nfua-osd --daemon" "$CFG/autostart/nfua-osd.desktop"' "--autostart writes the entry"
check '[ -f "$CFG/nfua/osd/install-state.json" ]' "install record in ~/.config/nfua/osd"
python3 install.py --status | grep -q '"kept_old_names": {}'; check '[ $? = 0 ]' "--status: no old names kept"
python3 install.py --status | grep -q nfua-osd; check '[ $? = 0 ]' "--status lists the files"
python3 install.py --undo >/dev/null
check '! [ -e "$B/nfua-osd" ] && ! [ -e "$B/$OLD" ] && ! [ -e "$CFG/autostart/nfua-osd.desktop" ]' "--undo removes all"
python3 -c 'import shutil,sys; shutil.rmtree(sys.argv[1], ignore_errors=True)' "$CFG/nfua/osd"   # the fresh run's settings folder

# --- the live state before the rename: what the old install.py wrote, with its record in the old folder
python3 - "$CFG/$OLD" "$PWD" "$OLD" <<'EOF'
import json, os, sys
old, here, name = sys.argv[1], sys.argv[2], sys.argv[3]
sys.path.insert(0, here)
import wire  # noqa: F401
from nfua_common import installer
ins = installer.Installer(name, here=here, state_file=os.path.join(old, "install-state.json"), quiet=True)
ins.launcher(name, ["/usr/bin/python3", os.path.join(here, "run.py")])
ins.autostart(name, Name="Volume and brightness indicator", Exec="%s --daemon" % ins.bin(name))
ins.finish()
with open(os.path.join(old, "config.json"), "w") as f:
    json.dump({"timeout": 5000, "position": "top-right"}, f)
EOF
python3 - "$NFUA_OSD_XFCONF_STORE" "$B/$OLD" <<'EOF'
import json, sys
p = "/commands/custom/"
json.dump({p + "XF86AudioRaiseVolume": sys.argv[2] + " volume up", p + "XF86AudioLowerVolume": sys.argv[2] + " volume down",
           p + "XF86AudioMute": sys.argv[2] + " volume mute", p + "<Alt>q": "/somewhere/brightness-toggle"},
          open(sys.argv[1], "w"))
EOF
python3 install.py >/dev/null
check '[ "$("$B/nfua-osd" --get timeout)" = 5000 ] && [ "$("$B/nfua-osd" --get position)" = "\"top-right\"" ]' "settings moved to ~/.config/nfua/osd"
check '[ -f "$CFG/nfua/osd/.migrated-from" ] && [ -f "$CFG/nfua/osd/config.json" ]' "migration recorded"
check '! [ -e "$CFG/$OLD" ] && ls -d "$CFG/$OLD".migrated-* >/dev/null 2>&1' "old folder renamed to .migrated-<date>"
check 'grep -q "^Exec=$B/nfua-osd --daemon" "$CFG/autostart/nfua-osd.desktop" && ! [ -e "$CFG/autostart/$OLD.desktop" ]' "autostart carried over under the new name"
check '[ "$(key XF86AudioRaiseVolume)" = "$B/nfua-osd volume up" ] && [ "$(key XF86AudioLowerVolume)" = "$B/nfua-osd volume down" ] && [ "$(key XF86AudioMute)" = "$B/nfua-osd volume mute" ]' "volume keys run nfua-osd"
check '[ "$(key "<Alt>q")" = "/somewhere/brightness-toggle" ]' "other keys untouched"
check '[ -f "$B/$OLD" ] && ! [ -L "$B/$OLD" ] && grep -q run.py "$B/$OLD"' "old command an earlier install made: left alone"
python3 install.py >/dev/null; rc=$?
check '[ $rc = 0 ] && [ "$(ls -d "$CFG/$OLD".migrated-* | wc -l)" = 1 ] && [ "$(key XF86AudioMute)" = "$B/nfua-osd volume mute" ]' "second run: same state"
# the coordinator moves the old command out: the next run does not bring it back, --status is clean
mv "$B/$OLD" "$HOME/moved-out-$OLD"
python3 install.py >/dev/null
check '! [ -e "$B/$OLD" ] && ! [ -L "$B/$OLD" ]' "old command moved out: not created again"
check '! python3 install.py --status | grep -q missing' "--status lists nothing missing"
python3 install.py --undo >/dev/null
check '! [ -e "$B/nfua-osd" ] && ! [ -e "$B/$OLD" ] && ! [ -e "$CFG/autostart/nfua-osd.desktop" ]' "undo removes the installed files"
check '[ "$(key XF86AudioMute)" = "$B/$OLD volume mute" ] && [ "$(key XF86AudioRaiseVolume)" = "$B/$OLD volume up" ]' "undo puts the old key commands back"
check '[ -f "$CFG/$OLD/config.json" ] && ! ls -d "$CFG/$OLD".migrated-* >/dev/null 2>&1' "undo puts the old settings folder back"
echo "install: $pass passed, $fail failed"
[ "$fail" = 0 ]
