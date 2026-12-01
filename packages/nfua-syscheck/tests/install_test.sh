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

python3 install.py
check $? "install.py user install exits 0"
python3 install.py --status >/dev/null
check $? "install.py --status reports installed"
[ -x "$HOME/.local/bin/nfua-syscheck" ]
check $? "launcher created in ~/.local/bin/nfua-syscheck"
[ -f "$HOME/.local/share/applications/nfua-syscheck.desktop" ]
check $? ".desktop entry created"
[ -f "$HOME/.local/share/icons/hicolor/48x48/apps/nfua-syscheck.png" ]
check $? "48x48 icon created"

python3 install.py --undo
check $? "install.py --undo exits 0"
[ ! -e "$HOME/.local/bin/nfua-syscheck" ]
check $? "launcher removed after --undo"
[ ! -e "$HOME/.local/share/applications/nfua-syscheck.desktop" ]
check $? ".desktop entry removed after --undo"

echo "$PASS passed, $FAIL failed"
[ "$FAIL" -eq 0 ]
