#!/bin/bash
set -u
cd "$(dirname "$(realpath "$0")")/.." || exit 2
PASS=0; FAIL=0
check() {
    if [ "$1" -eq 0 ]; then
        echo "PASS: $2"; PASS=$((PASS + 1))
    else
        echo "FAIL: $2 (${3:-})"; FAIL=$((FAIL + 1))
    fi
}

OLD_AGENT="$HOME/.config/autostart/polkit-mate-authentication-agent-1.desktop"

# 1. Sandbox user-space install, --status, and --undo (clean home)
python3 install.py --install
check $? "install.py --install user install exits 0"
python3 install.py --status >/dev/null
check $? "install.py --status reports installed"
[ -x "$HOME/.local/bin/nfua-polkit-agent" ]
check $? "launcher created in ~/.local/bin/nfua-polkit-agent"
[ -f "$HOME/.config/autostart/nfua-polkit-agent.desktop" ]
check $? "autostart .desktop created"
[ -f "$OLD_AGENT" ] && grep -qx "Hidden=true" "$OLD_AGENT" && grep -qx "OnlyShowIn=XFCE;" "$OLD_AGENT"
check $? "N-09: fallback agent autostart override written with Hidden=true"
[ -f "$HOME/.local/share/icons/hicolor/48x48/apps/nfua-polkit-agent.png" ]
check $? "48x48 icon created"

python3 install.py --undo
check $? "install.py --undo exits 0"
[ ! -e "$HOME/.local/bin/nfua-polkit-agent" ]
check $? "launcher removed after --undo"
[ ! -e "$HOME/.config/autostart/nfua-polkit-agent.desktop" ]
check $? "autostart .desktop removed after --undo"
[ ! -e "$OLD_AGENT" ]
check $? "N-09: fallback agent autostart override removed after --undo"

# 2. N-09: pre-existing fallback agent autostart entry is overridden and restored on --undo
mkdir -p "$(dirname "$OLD_AGENT")"
printf '[Desktop Entry]\nType=Application\nName=PolicyKit Authentication Agent\nHidden=false\n' > "$OLD_AGENT"
python3 install.py --install >/dev/null
check $? "install.py --install succeeds when fallback autostart entry pre-exists"
grep -qx "Hidden=true" "$OLD_AGENT"
check $? "N-09: pre-existing fallback entry overridden with Hidden=true"
python3 install.py --status >/dev/null
check $? "install.py --status reports installed with override"
python3 install.py --undo >/dev/null
check $? "install.py --undo exits 0 with pre-existing override"
[ -f "$OLD_AGENT" ] && grep -qx "Hidden=false" "$OLD_AGENT"
check $? "N-09: pre-existing fallback entry restored by --undo"
rm -f "$OLD_AGENT"

# 3. Agent-session safety gate (refuses real home writes with exit 3)
REAL_HOME=$(getent passwd "$(id -u)" | cut -d: -f6)
PREFIXES=$(PYTHONPATH="${NFUA_COMMON:-}" python3 -c 'from nfua_common import automation; print("\n".join(automation.prefixes()))')
for pfx in $PREFIXES; do
    var="${pfx}TEST=1"
    env -i PATH="$PATH" HOME="$REAL_HOME" NFUA_COMMON="${NFUA_COMMON:-}" "$var" python3 install.py >/dev/null 2>&1
    rc=$?
    [ "$rc" -eq 3 ]
    check $? "agent gate refuses real home install when ${pfx}* is set (rc=$rc)"
    env -i PATH="$PATH" HOME="$REAL_HOME" NFUA_COMMON="${NFUA_COMMON:-}" "$var" python3 install.py --undo >/dev/null 2>&1
    rc=$?
    [ "$rc" -eq 3 ]
    check $? "agent gate refuses real home --undo when ${pfx}* is set (rc=$rc)"
done

echo "$PASS passed, $FAIL failed"
[ "$FAIL" -eq 0 ]
