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
[ -x "$HOME/.local/bin/nfua-bench" ]
check $? "launcher created in ~/.local/bin/nfua-bench"
[ -f "$HOME/.local/share/applications/nfua-bench.desktop" ]
check $? ".desktop entry created"
for z in 16 24 32 48 64 128 256 512; do
    [ -f "$HOME/.local/share/icons/hicolor/${z}x${z}/apps/nfua-bench.png" ]
    check $? "${z}x${z} icon created"
done

python3 install.py --undo
check $? "install.py --undo exits 0"
[ ! -e "$HOME/.local/bin/nfua-bench" ]
check $? "launcher removed after --undo"
[ ! -e "$HOME/.local/share/applications/nfua-bench.desktop" ]
check $? ".desktop entry removed after --undo"
for z in 16 24 32 48 64 128 256 512; do
    [ ! -e "$HOME/.local/share/icons/hicolor/${z}x${z}/apps/nfua-bench.png" ]
    check $? "${z}x${z} icon removed after --undo"
done

echo "$PASS passed, $FAIL failed"
[ "$FAIL" -eq 0 ]
