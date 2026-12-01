"""Paste: the clipboard is put back after the dictated text was pasted; the clipboard history
service is found by its new D-Bus name first, then the old one. Fake gdbus / key sender on PATH
record every call; no real clipboard, window or key is touched."""
from nfua_common.testing import require_harness; require_harness()  # noqa: E702

import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
from nfua_common import dbus  # noqa: E402
from nfua_common.testing.check import Checks  # noqa: E402

t = Checks("dictate paste")
WORK = tempfile.mkdtemp(prefix="nfua-dictate-paste-")
NEW = dbus.bus_name("Clipboard")
OLD = "net.local.Clipboard"
BIN = os.path.join(WORK, "bin")
LOG = os.path.join(WORK, "calls")
os.makedirs(BIN)
with open(os.path.join(BIN, "gdbus"), "w") as f:
    f.write('''#!/bin/bash
printf 'gdbus %s\\n' "${@: -1}" >> "$FAKE_LOG"
case "$*" in
  *NameHasOwner*) [ "${@: -1}" = "$FAKE_OWNER" ] && echo "(true,)" || echo "(false,)";;
  *GetText*) cat "$FAKE_CLIP";;
  *) echo "()";;
esac
''')
with open(os.path.join(BIN, "xdotool"), "w") as f:
    f.write('''#!/bin/bash
echo "xdotool $*" >> "$FAKE_LOG"
case "$1" in getactivewindow) echo 42;; getwindowname) echo Target;; esac
''')
for n in ("gdbus", "xdotool"):
    os.chmod(os.path.join(BIN, n), 0o755)
os.environ.update(PATH=BIN + ":" + os.environ["PATH"], FAKE_LOG=LOG, FAKE_CLIP=os.path.join(WORK, "clip"),
                  NFUA_DICTATE_NO_OSD="1", NFUA_DICTATE_CLIP_RESTORE_MS="20", HOME=WORK, FAKE_OWNER=OLD)
import paste as paste_mod  # noqa: E402

d = paste_mod.Paster()


def paste(clip_reply, text="hello world "):
    with open(os.environ["FAKE_CLIP"], "w") as f:
        f.write(clip_reply)
    open(LOG, "w").close()
    d.paste(text, "42")
    return [line for line in open(LOG).read().splitlines() if line.startswith(("gdbus", "xdotool key"))]


asked = [n for n, _p, _i in paste_mod.wire.clipboard_services()]
t.eq((asked[0], asked[-1]), (NEW, OLD), "the clipboard service: its new name first, the old one last", asked)
calls = paste("('old clip with \\'quotes\\' and ✓',)\n")
t.eq(calls, ["gdbus " + n for n in asked] + [
             "gdbus " + OLD + ".GetText", "gdbus hello world ",
             "xdotool key --clearmodifiers ctrl+v", "gdbus old clip with 'quotes' and ✓"],
     "only the old service runs: dictated text set, pasted, then the old clipboard text put back")
os.environ["FAKE_OWNER"] = NEW
calls = paste("('before',)\n")
t.eq(calls, ["gdbus " + NEW, "gdbus " + NEW + ".GetText", "gdbus hello world ",
             "xdotool key --clearmodifiers ctrl+v", "gdbus before"],
     "the service under its new name is used first")
t.eq(d._clip, (NEW, dbus.object_path("Clipboard"), NEW), "... at its new object path and interface")
os.environ["FAKE_OWNER"] = "nobody"
calls = paste("('x',)\n")
t.ok(not any(c.startswith("gdbus hello") for c in calls)
     and "xdotool type --clearmodifiers --delay 1 -- hello world " in open(LOG).read(),
     "no clipboard service: the text is typed instead", calls)
os.environ["FAKE_OWNER"] = OLD
calls = paste("('',)\n")
t.eq(calls[-1], "xdotool key --clearmodifiers ctrl+v", "an empty / non-text clipboard is left alone")
calls = paste("('hello world ',)\n")
t.eq(calls[-1], "xdotool key --clearmodifiers ctrl+v", "same text: nothing to put back")
os.environ["NFUA_DICTATE_CLIP_RESTORE_MS"] = "0"
calls = paste("('old',)\n")
t.eq(calls[-1], "xdotool key --clearmodifiers ctrl+v", "NFUA_DICTATE_CLIP_RESTORE_MS=0 turns it off")

# step 4: `nfua-dictate --type TEXT` (Voice Commands' "type ...") pastes through the same path, no daemon
import subprocess  # noqa: E402
open(LOG, "w").close()
os.environ["NFUA_DICTATE_CLIP_RESTORE_MS"] = "20"
os.environ["FAKE_OWNER"] = NEW
r = subprocess.run(["/usr/bin/python3", os.path.join(os.path.dirname(HERE), "nfua-dictate"), "--type", "Hello, World!"],
                   env=dict(os.environ), capture_output=True, text=True, timeout=30)
calls = [line for line in open(LOG).read().splitlines() if line.startswith(("gdbus", "xdotool key"))]
t.ok(r.returncode == 0 and "gdbus Hello, World!" in calls and "xdotool key --clearmodifiers ctrl+v" in calls,
     "--type: the text set on the clipboard and pasted into the active window", (r.stdout + r.stderr, calls))
for marker in ("CLAUDE_TEST_MARK", "ANTIGRAVITY_AGENT", "AGY_SESSION"):
    r = subprocess.run(["/usr/bin/python3", os.path.join(os.path.dirname(HERE), "nfua-dictate"), "--type", "x"],
                       env=dict(os.environ, DISPLAY=":0", **{marker: "1"}), capture_output=True, text=True, timeout=30)
    t.ok(r.returncode == 1 and "real desktop" in r.stderr,
         "--type never writes into :0 from an agent session (%s)" % marker, r.stderr)
sys.exit(t.finish())
