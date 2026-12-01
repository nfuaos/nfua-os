#!/bin/bash
# The C helper follows src/cadx.c (build/ is not in git): a copy of the project in the hidden
# session's work folder, without build/; --list builds it; a broken source makes --restart refuse
# BEFORE stopping the running copy; a fixed source makes --restart rebuild and start the new one.
cd "$(dirname "$(realpath "$0")")/.." || exit 2
[ -n "$W" ] || { echo "FAIL not in the harness"; exit 1; }
NP=0; NF=0
ok() { if eval "$1"; then NP=$((NP+1)); echo "PASS $2"; else NF=$((NF+1)); echo "FAIL $2${3:+  ($3)}"; fi; }
P=$W/proj
mkdir -p "$P"
cp -r run.py nfua_cad src build.sh appicon.py icons "$P"/
rm -rf "$P/nfua_cad/__pycache__"
ok "[ ! -e $P/build/libnfuacadx.so ]" "the copy starts without build/"
out=$(python3 "$P/run.py" --list --json 2>"$W/b1.err"); rc=$?
ok "[ $rc = 0 ] && [ -e $P/build/libnfuacadx.so ]" "--list builds the missing library and works" "$(cat $W/b1.err)"
ok "grep -q 'is missing: built' $W/b1.err" "it says it built it"
python3 "$P/run.py" --daemon >"$W/d1.log" 2>&1 &
for i in $(seq 60); do python3 "$P/run.py" --status 2>/dev/null | grep -q '"running": true' && break; sleep 0.1; done
pid1=$(python3 "$P/run.py" --status | python3 -c 'import json,sys;print(json.load(sys.stdin)["pid"])')
ok "[ -n \"$pid1\" ]" "resident from the copy runs (pid $pid1)"
cp "$P/src/cadx.c" "$W/cadx.c.good"
echo "this is not C;" >> "$P/src/cadx.c"
old=$(stat -c %Y "$P/build/libnfuacadx.so")
python3 "$P/run.py" --restart >"$W/r1.out" 2>&1; rc=$?
ok "[ $rc != 0 ]" "--restart with a source that does not build: refused (exit $rc)"
ok "grep -q 'restart refused' $W/r1.out && grep -q 'left alone' $W/r1.out" "with a clear message" "$(head -3 $W/r1.out)"
pid=$(python3 "$P/run.py" --status | python3 -c 'import json,sys;print(json.load(sys.stdin).get("pid"))')
ok "[ \"$pid\" = \"$pid1\" ]" "the running copy was not stopped (pid $pid)"
ok "[ $(stat -c %Y $P/build/libnfuacadx.so) = $old ] && ! ls $P/build/*.tmp* >/dev/null 2>&1" "the old library is untouched, no temp file left"
cp "$W/cadx.c.good" "$P/src/cadx.c"; touch "$P/src/cadx.c"
sleep 1.1; touch "$P/src/cadx.c"
python3 "$P/run.py" --restart >"$W/r2.out" 2>&1; rc=$?
ok "[ $rc = 0 ]" "--restart after the source was fixed: ok" "$(cat $W/r2.out)"
ok "grep -q 'newer than build/libnfuacadx.so: built' $W/r2.out" "it rebuilt the stale library first"
for i in $(seq 60); do python3 "$P/run.py" --status 2>/dev/null | grep -q '"running": true' && break; sleep 0.1; done
pid2=$(python3 "$P/run.py" --status | python3 -c 'import json,sys;print(json.load(sys.stdin).get("pid"))')
ok "[ -n \"$pid2\" ] && [ \"$pid2\" != \"$pid1\" ]" "a new resident runs (pid $pid2)"
python3 "$P/run.py" --list --json >"$W/l2.out" 2>&1
ok "python3 -c 'import json,sys; sys.exit(0 if json.load(open(sys.argv[1]))[\"xres\"] else 1)' $W/l2.out" "--list works with the rebuilt library (new symbols)" "$(tail -3 $W/l2.out)"
python3 "$P/run.py" --quit >/dev/null 2>&1
echo "nfua-cad build: $NP passed, $NF failed"
[ "$NF" = 0 ]
