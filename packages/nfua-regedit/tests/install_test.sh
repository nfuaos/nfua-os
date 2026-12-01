#!/bin/bash
# install.py / --undo in the throwaway HOME of nfua_hidden, over the state the live folder switch
# left (old command + old menu entry + old settings folder of the build before the rename).
set -u
. "${NFUA_COMMON:-$(cd "$(dirname "$(realpath "$0")")/../.." && pwd)/nfua-common}/nfua_common/testing/hidden.sh"
cd "$(dirname "$(realpath "$0")")/.." || exit 2
case "$HOME" in "$(getent passwd "$(id -u)" | cut -d: -f6)") echo "FAIL real HOME"; exit 1;; esac
B="$HOME/.local/bin"; A="$HOME/.local/share/applications"
OLDN=$(python3 -c 'import wire; print(" ".join(wire.old_names()))')
[ "$OLDN" = win10regedit ]; nfua_check $? "the old name comes from the shell's table" "$OLDN"
# What the live switch left: the old launcher script, the old visible menu entry, the old settings.
mkdir -p "$B" "$A" "$HOME/.config/$OLDN"
printf '#!/bin/sh\nexec /usr/bin/python3 %s/run.py "$@"\n' "$PWD" > "$B/$OLDN"; chmod 755 "$B/$OLDN"
printf '[Desktop Entry]\nType=Application\nName=Registry Editor\nExec=%s\n' "$B/$OLDN" > "$A/$OLDN.desktop"
echo '{"last_key": "Computer\\HKEY_CURRENT_USER\\Software\\Xfce"}' > "$HOME/.config/$OLDN/state.json"
before=$(cd "$HOME" && find .local/bin .local/share/applications .config -type f -o -type l | grep -v 'mimeinfo.cache$' | sort | xargs -I{} sh -c 'printf "%s " "{}"; if [ -L "{}" ]; then readlink "{}"; else sha256sum < "{}"; fi')

python3 install.py >/dev/null; nfua_check $? "install.py exits 0"
[ -x "$B/nfua-regedit" ]; nfua_check $? "launcher nfua-regedit installed"
d="$A/nfua-regedit.desktop"
grep -q "^Name=Registry Editor" "$d" && grep -q "regedit.exe" "$d" && grep -q "^Icon=nfua-regedit" "$d" &&
    grep -q "^StartupWMClass=nfua-regedit" "$d" && ! grep -q "NoDisplay" "$d"
nfua_check $? "visible desktop entry nfua-regedit (keyword, icon, window class)"
[ -s "$HOME/.local/share/icons/hicolor/48x48/apps/nfua-regedit.png" ]; nfua_check $? "48 px icon nfua-regedit"
[ ! -e "$HOME/.local/share/icons/hicolor/48x48/apps/$OLDN.png" ]; nfua_check $? "no icon of the old name"
"$B/nfua-regedit" --status | grep -q '"running": false'; nfua_check $? "launcher runs --status"
[ ! -L "$B/$OLDN" ] && grep -q "Claude/nfua-regedit\|$PWD/run.py" "$B/$OLDN" && ! grep -q NoDisplay "$A/$OLDN.desktop"
nfua_check $? "no old name created: the old command / menu entry left by the switch are left alone"
grep -q "Software" "$HOME/.config/nfua/regedit/state.json" && [ -s "$HOME/.config/nfua/regedit/.migrated-from" ]
nfua_check $? "old settings copied to ~/.config/nfua/regedit"
r=$(ls -d "$HOME/.config/$OLDN".migrated-* 2>/dev/null)
[ ! -e "$HOME/.config/$OLDN" ] && [ -s "$r/state.json" ]; nfua_check $? "old settings folder renamed to .migrated-<date>, not deleted" "$r"
python3 install.py >/dev/null; nfua_check $? "a second install.py over the installed state exits 0"
[ -x "$B/nfua-regedit" ] && [ ! -L "$B/$OLDN" ]; nfua_check $? "... and keeps it all, still no old link"

python3 install.py --undo >/dev/null; nfua_check $? "--undo exits 0"
[ ! -e "$B/nfua-regedit" ] && [ ! -e "$d" ] && [ ! -e "$HOME/.local/share/icons/hicolor/48x48/apps/nfua-regedit.png" ]
nfua_check $? "--undo removes the new names"
after=$(cd "$HOME" && find .local/bin .local/share/applications .config -type f -o -type l | grep -v 'mimeinfo.cache$' | grep -v '^\.config/nfua/' | sort | xargs -I{} sh -c 'printf "%s " "{}"; if [ -L "{}" ]; then readlink "{}"; else sha256sum < "{}"; fi')
[ "$before" = "$after" ]; nfua_check $? "--undo puts back the old command, menu entry and settings folder exactly" "$(diff <(echo "$before") <(echo "$after"))"

# Case B: the wave-1 build had installed the old link + hidden old entry (recorded), then the
# clean-up moved them out. A new install must not bring them back; --undo still restores the
# state from before the rename.
rm -f -- "$HOME/.local/bin/$OLDN" "$HOME/.local/share/applications/$OLDN.desktop"
printf '#!/bin/sh\nexec /usr/bin/python3 %s/run.py "$@"\n' "$PWD" > "$B/$OLDN"; chmod 755 "$B/$OLDN"
printf '[Desktop Entry]\nType=Application\nName=Registry Editor\nExec=%s\n' "$B/$OLDN" > "$A/$OLDN.desktop"
pre=$(sha256sum "$B/$OLDN" "$A/$OLDN.desktop")
python3 -c '
import install, wire
i = install.ins()
for o in wire.old_names():                  # what the wave-1 install.py did
    i.link(i.bin(o), i.bin(wire.APP))
    i.desktop_entry(o, Name="Registry Editor", Exec=i.bin(wire.APP), NoDisplay=True)
i.finish()' >/dev/null; nfua_check $? "wave-1 install simulated (old link + hidden entry recorded)"
rm -f -- "$HOME/.local/bin/$OLDN" "$HOME/.local/share/applications/$OLDN.desktop"     # the clean-up moved them out
python3 install.py >/dev/null; nfua_check $? "install.py after the clean-up exits 0"
[ ! -e "$B/$OLDN" ] && [ ! -e "$A/$OLDN.desktop" ]; nfua_check $? "... does not recreate the old command or menu entry"
st=$(python3 install.py --status); nfua_check $? "--status exits 0" "$st"
echo "$st" | grep -q "$OLDN\.desktop\": \"old name (clean-up)\"" && ! echo "$st" | grep -q '"missing"'
nfua_check $? "... shows the moved old names as clean-up, nothing missing" "$st"
python3 install.py --undo >/dev/null; nfua_check $? "--undo exits 0"
[ "$(sha256sum "$B/$OLDN" "$A/$OLDN.desktop" 2>&1)" = "$pre" ] && [ ! -e "$B/nfua-regedit" ]
nfua_check $? "... puts back the old command and menu entry from before the rename"
nfua_summary
