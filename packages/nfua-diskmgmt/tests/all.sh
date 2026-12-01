#!/bin/bash
# All tests through the shared harness (nfua_common/testing/hidden.sh). Never touches :0, a real
# disk, udisks or the real settings: every suite runs on the stand-in disks (tests/fixture.py,
# a read-only copy of this PC's layout plus made-up cases) with every disk tool on PATH a trap.
cd "$(dirname "$(realpath "$0")")/.." || exit 2
lib() {
    local d
    for d in "${NFUA_COMMON:-}" "$(dirname "$PWD")/nfua-common" "$(dirname "$PWD")"/*/; do
        d=${d%/}
        case "$d" in ""|*-dev) continue;; esac
        [ -f "$d/nfua_common/testing/hidden.sh" ] && { echo "$d"; return; }
    done
}
NFUA_COMMON=$(lib); export NFUA_COMMON
. "$NFUA_COMMON/nfua_common/testing/hidden.sh"
step() {        # step <label> <command...>: one line per suite, every FAIL line shown
    local label=$1; shift
    local out; out=$("$@" 2>&1)
    echo "$out" | grep -E "passed, [0-9]+ failed|quick starts" | tail -1 | sed "s/^\([0-9]\)/$label: \1/"
    echo "$out" | grep '^FAIL'
    nfua_count "$out"
}
python3 -m py_compile *.py tests/*.py; nfua_check $? "everything compiles"
# every stand-in bus / udisks / helper pid of this run (tests/fixture.py Bus) goes here; checked at the end
PIDDIR=$(mktemp -d "${XDG_CACHE_HOME:-$HOME/.cache}/nfua-diskmgmt-pids.XXXXXX")
export NFUA_DISKMGMT_PIDLOG="$PIDDIR/pids"; : > "$NFUA_DISKMGMT_PIDLOG"
step model     nfua_noscreen python3 tests/test_model.py
step actions   nfua_noscreen python3 tests/test_actions.py
step ntfs      nfua_noscreen python3 tests/test_ntfs.py
step writer    nfua_noscreen python3 tests/test_writer.py
step wipe      nfua_noscreen python3 tests/test_wipe.py
step reap      nfua_noscreen python3 tests/reap_test.py
step dialogsclip nfua_noscreen python3 tests/test_dialogs_clip.py
step stage7b   nfua_noscreen python3 tests/test_stage7b.py
step systemstage nfua_noscreen python3 tests/system_stage_test.py   # M3: the package's staged install (helper in /usr/libexec/nfua), this PC's user install unchanged, install_helper.py refuses where the package is
step ntfsgui   nfua_hidden --app nfua-diskmgmt --pass NFUA_DISKMGMT_PIDLOG --look fonts,icons,themes --timeout 200 -- python3 tests/ntfs_gui_test.py
step gui       nfua_hidden --app nfua-diskmgmt --pass NFUA_DISKMGMT_PIDLOG --look fonts,icons,themes --timeout 300 -- python3 tests/gui_test.py
step dark      nfua_hidden --app nfua-diskmgmt --pass NFUA_DISKMGMT_PIDLOG --look fonts,icons,themes --timeout 200 -- python3 tests/theme_test.py dark
step light     nfua_hidden --app nfua-diskmgmt --pass NFUA_DISKMGMT_PIDLOG --look fonts,icons,themes --timeout 200 -- python3 tests/theme_test.py light
step themefile nfua_hidden --app nfua-diskmgmt --pass NFUA_DISKMGMT_PIDLOG --look fonts,icons,themes --timeout 200 -- python3 tests/theme_test.py file
step processes nfua_hidden --app nfua-diskmgmt --pass NFUA_DISKMGMT_PIDLOG --look fonts --timeout 300 -- bash tests/proc_test.sh
step writergui   nfua_hidden --app nfua-diskmgmt --pass NFUA_DISKMGMT_PIDLOG --look fonts,icons,themes --timeout 300 -- python3 tests/writer_gui_test.py gui
step writerdark  nfua_hidden --app nfua-diskmgmt --pass NFUA_DISKMGMT_PIDLOG --look fonts,icons,themes --timeout 200 -- python3 tests/writer_gui_test.py dark
step writerlight nfua_hidden --app nfua-diskmgmt --pass NFUA_DISKMGMT_PIDLOG --look fonts,icons,themes --timeout 200 -- python3 tests/writer_gui_test.py light
step wipegui   nfua_hidden --app nfua-diskmgmt --pass NFUA_DISKMGMT_PIDLOG --look fonts,icons,themes --timeout 200 -- python3 tests/wipe_gui_test.py gui
step wipedark  nfua_hidden --app nfua-diskmgmt --pass NFUA_DISKMGMT_PIDLOG --look fonts,icons,themes --timeout 200 -- python3 tests/wipe_gui_test.py dark
step wipelight nfua_hidden --app nfua-diskmgmt --pass NFUA_DISKMGMT_PIDLOG --look fonts,icons,themes --timeout 200 -- python3 tests/wipe_gui_test.py light
step embed    nfua_hidden --app nfua-diskmgmt --pass NFUA_DISKMGMT_PIDLOG --look fonts,icons,themes --timeout 200 -- python3 tests/embed_test.py
step install   nfua_hidden --app nfua-diskmgmt --pass NFUA_DISKMGMT_PIDLOG --look fonts --timeout 120 -- bash tests/install_test.sh
step appicon   nfua_hidden --app nfua-diskmgmt --pass NFUA_DISKMGMT_PIDLOG --look fonts --timeout 120 -- python3 tests/appicon_test.py
step filedialog nfua_hidden --app nfua-diskmgmt --pass NFUA_DISKMGMT_PIDLOG --look fonts --timeout 120 --allow org.freedesktop.portal.Desktop -- python3 tests/filedialog_test.py   # Browse = the shell's folder dialog (stand-in portal)
step quickstart  nfua_hidden --app nfua-diskmgmt --pass NFUA_DISKMGMT_PIDLOG --look fonts --timeout 400 -- bash tests/quick.sh -n 30 --app nfua-diskmgmt -- python3 run.py
step quickhold   nfua_hidden --app nfua-diskmgmt --pass NFUA_DISKMGMT_PIDLOG --look fonts --timeout 400 -- bash tests/quick.sh -n 30 --hold 0.3 --app nfua-diskmgmt -- python3 run.py
left=$(python3 tests/leftovers.py "$NFUA_DISKMGMT_PIDLOG" 2>&1); rc=$?
nfua_check $rc "no stand-in bus / udisks / helper outlives the run ($(wc -l < "$NFUA_DISKMGMT_PIDLOG") started)" "$left"
[ $rc = 0 ] && rm -f "$NFUA_DISKMGMT_PIDLOG" && rmdir "$PIDDIR"
nfua_summary
