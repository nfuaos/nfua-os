"""Spoken editing (edit.py) and how the daemon applies it (stand-in gdbus / key sender on PATH:
no real window, key or clipboard)."""
from nfua_common.testing import require_harness; require_harness()  # noqa: E702

import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
from nfua_common.testing.check import Checks  # noqa: E402

import edit  # noqa: E402

t = Checks("dictate edit")


def run(pieces):
    prev, out = "", []
    for p in pieces:
        st = edit.plan_piece(p, prev)
        out.append(st)
        if st["kind"] == "text":
            prev = st["text"]
    return out


s = run(["Hello there.", "New line.", "How are you", "Comma", "I think so.", "and you?"])
t.eq([x.get("text") for x in s], ["Hello there. ", "\n", "How are you ", ", ", "I think so. ", "And you? "],
     "line break, a new sentence capitalised, punctuation said alone")
t.eq([x.get("backspace") for x in s], [0, 1, 0, 1, 0, 0], "no space before a line break or punctuation")
t.eq(edit.plan_piece("Fine, thanks", "How are you ")["text"], "fine, thanks ", "a piece that continues a sentence: small letter")
t.eq(edit.plan_piece("NASA said", "Read this ")["text"], "NASA said ", "... acronyms stay")
t.eq(edit.plan_piece("I agree", "Well ")["text"], "I agree ", "... and 'I'")
t.eq(edit.plan_piece("Hello. New paragraph. Bye.", "")["text"], "Hello.\n\nBye. ", "new paragraph inside a piece")
t.eq(edit.plan_piece("Delete that.", "How are you? "), {"kind": "delete", "count": 13}, "delete that = the last piece")
t.eq(edit.plan_piece("Scratch that", "x "), {"kind": "delete", "count": 2}, "scratch that")
t.eq(edit.plan_piece("Undo.", "x "), {"kind": "undo"}, "undo")
t.eq(edit.plan_piece("Видали це.", "Привіт "), {"kind": "delete", "count": 7}, "Ukrainian: видали це")
t.eq(edit.plan_piece("Новий рядок", "Привіт ")["text"], "\n", "Ukrainian: новий рядок")
t.eq(edit.plan_piece("Кома", "Привіт ")["text"], ", ", "Ukrainian: кома")
t.eq(edit.plan_piece("Please delete that file.", "")["kind"], "text", "a sentence that mentions 'delete that' is text")

# the daemon's apply path with stand-in commands
WORK = tempfile.mkdtemp(prefix="nfua-dictate-edit-")
BIN, LOG = os.path.join(WORK, "bin"), os.path.join(WORK, "calls")
os.makedirs(BIN)
for name, body in (("gdbus", 'printf "gdbus %s\\n" "${@: -1}" >> "$FAKE_LOG"; case "$*" in *NameHasOwner*) echo "(true,)";; '
                             '*GetText*) echo "(\'\',)";; *) echo "()";; esac'),
                   ("xdotool", 'echo "xdotool $*" >> "$FAKE_LOG"; case "$1" in getactivewindow) echo 42;; '
                               'getwindowname) echo Target;; esac')):
    with open(os.path.join(BIN, name), "w") as f:
        f.write("#!/bin/bash\n" + body + "\n")
    os.chmod(os.path.join(BIN, name), 0o755)
os.environ.update(PATH=BIN + ":" + os.environ["PATH"], FAKE_LOG=LOG, NFUA_DICTATE_NO_OSD="1",
                  NFUA_DICTATE_CLIP_RESTORE_MS="0", HOME=WORK, XDG_CACHE_HOME=os.path.join(WORK, "cache"))
import dictated  # noqa: E402

d = dictated.DictateDaemon.__new__(dictated.DictateDaemon)      # no model, no threads
d.osd = dictated.OsdClient()
d._paste_obj, d._pasted, d._session_texts = None, [], []
open(LOG, "w").close()
d._apply("Hello there.", "42")
d._apply("How are you", "42")
d._apply("Delete that.", "42")
d._apply("Comma", "42")
calls = [x for x in open(LOG).read().splitlines() if x.startswith(("gdbus Hello", "gdbus How", "gdbus ,", "xdotool key"))]
t.ok("xdotool key --clearmodifiers --repeat 12 --delay 8 BackSpace" in calls,
     "delete that: BackSpace over the last piece ('How are you ' = 12)", calls)
t.ok("xdotool key --clearmodifiers --repeat 1 --delay 8 BackSpace" in calls and "gdbus , " in calls,
     "comma: one BackSpace for the space, then ', '", calls)
t.eq(d._pasted, ["Hello there.", ", "], "what the session pasted, after the edits")
t.eq(d._session_texts, ["Hello there.", ","], "--paste-last has the edited text")
sys.exit(t.finish())
