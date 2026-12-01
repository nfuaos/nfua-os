#!/bin/bash
# Binds Super+. and Super+; to the emoji picker through xfconf (the coordinator runs this at deploy).
#   apply-emoji-hotkey.sh            backs up the shortcuts file, then sets both keys
#   apply-emoji-hotkey.sh --undo     removes both keys again
set -eu
CH=xfce4-keyboard-shortcuts
BIN=${NFUA_CLIPBOARD_BIN:-$HOME/.local/bin/nfua-clipboard}
if [ "${1:-}" = "--undo" ]; then
    for k in "<Super>period" "<Super>semicolon"; do xfconf-query -c $CH -p "/commands/custom/$k" -r 2>/dev/null || true; done
    echo "emoji hotkeys removed"; exit 0
fi
F=${XDG_CONFIG_HOME:-$HOME/.config}/xfce4/xfconf/xfce-perchannel-xml/$CH.xml
B="$F.before-emoji-$(date +%F)"; if [ -f "$F" ] && [ ! -e "$B" ]; then cp "$F" "$B"; fi
for k in "<Super>period" "<Super>semicolon"; do
    xfconf-query -c $CH -n -t string -p "/commands/custom/$k" -s "$BIN --emoji"
done
echo "bound Super+. and Super+; to: $BIN --emoji"
