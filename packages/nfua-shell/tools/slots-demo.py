#!/usr/bin/python3
"""Demo: two `nfua-shell --test` runs at once, and what each one's processes see.
    tools/slots-demo.py APP_A APP_B [LOG]
Starts both runs (each retries while its slots are busy), then every 2 s lists the processes that
belong to the process tree of every run that holds a test slot (these two and other chats') and run on a hidden screen, with their DISPLAY, HOME, session bus and runtime folder.
The log shows the two runs overlapping on different screens, buses and HOMEs."""
import collections, os, subprocess, sys, time
import psutil
sys.path.insert(0, os.path.join(os.path.dirname(os.path.realpath(__file__)), ".."))

a, b = sys.argv[1], sys.argv[2]
log = open(sys.argv[3] if len(sys.argv) > 3 else os.path.expanduser("~/.cache/nfua-shell/slots-demo.log"), "w")
W = os.path.join(os.path.dirname(os.path.dirname(os.path.realpath(__file__))), "nfua_shell.py")


def say(*x):
    line = time.strftime("%H:%M:%S ") + " ".join(str(v) for v in x)
    print(line, flush=True)
    log.write(line + "\n"); log.flush()


def start(app):
    return subprocess.Popen(["bash", "-c", 'for i in $(seq 240); do out=$(/usr/bin/python3 "%s" --test %s 2>&1); '
                             'echo "$out" | grep -q "another .* is running" || { echo "$out"; exit; }; sleep 15; done' % (W, app)],
                            stdout=subprocess.PIPE, text=True)


runs = {a: start(a), b: start(b)}
both_seen = 0
while any(p.poll() is None for p in runs.values()):
    seen = collections.defaultdict(set)
    import nfua_shell as S
    for h in S.slot_holders():
        app = "%s (slot %s, pid %s)" % (h.get("what"), h.get("slot"), h.get("pid"))
        try:
            tree = psutil.Process(int(h["pid"])).children(recursive=True)
        except psutil.Error:
            continue
        for c in tree:
            try:
                env = c.environ()
            except psutil.Error:
                continue
            if env.get("DISPLAY") and env.get("HOME", "").startswith(os.path.expanduser("~/.cache")) or \
                    (env.get("DISPLAY") and env.get("DISPLAY") != os.environ.get("DISPLAY")):
                seen[app].add((env.get("DISPLAY"), env.get("HOME"), env.get("DBUS_SESSION_BUS_ADDRESS", "")[:60],
                               env.get("XDG_RUNTIME_DIR")))
    if len(seen) >= 2:
        both_seen += 1
    for mark, rows in sorted(seen.items()):
        for disp, home, bus, rt in sorted(rows):
            say("%-42s DISPLAY=%-4s HOME=%s BUS=%s RUNTIME=%s" % (mark, disp, home, bus, rt))
    say("--- %d run(s) with processes on a screen" % len(seen))
    time.sleep(2)
for app, p in runs.items():
    out = p.stdout.read()
    say("== %s" % app)
    for l in out.splitlines():
        if l.startswith(("logs:", "TOTAL")) or " PASS " in l or " FAIL " in l:
            say("   " + l)
say("samples with both runs on screen at once: %d" % both_seen)
