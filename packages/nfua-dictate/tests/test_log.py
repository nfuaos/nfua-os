"""The log keeps no dictated text or window title (lengths only) unless log_text is switched on;
it is rotated; `--logs` and `--forget-log` work in a throwaway home and refuse the real one from a
Claude session. No model, no microphone, no display."""
from nfua_common.testing import require_harness; require_harness()  # noqa: E702

import json
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
from nfua_common import apps, restart  # noqa: E402
from nfua_common.testing.check import Checks  # noqa: E402

t = Checks("dictate log")
WORK = tempfile.mkdtemp(prefix="nfua-dictate-log-")
os.environ.update(HOME=WORK, XDG_CACHE_HOME=os.path.join(WORK, "cache"), XDG_CONFIG_HOME=os.path.join(WORK, "config"))
os.environ.pop("NFUA_DICTATE_LOG_TEXT", None)
sys.path.insert(0, ROOT)
import dictated  # noqa: E402
import wire  # noqa: E402

LOG = os.path.join(WORK, "cache", "nfua", "dictate", "dictate.log")
t.eq(dictated.LOG_PATH, LOG, "the log is ~/.cache/nfua/dictate/dictate.log")
SECRET = "my bank pin is 4321 and the meeting with Olena"
dictated._log("Transcribed (en, 0.40s, audio 3.0s): " + dictated._private(SECRET))
dictated._log("Recording started (target_wid=42, title=%s)" % dictated._private("Letter to Olena - Notepad"))
text = open(LOG).read()
t.ok("4321" not in text and "Olena" not in text, "no dictated text and no window title in the log", text)
t.ok("<46 chars, 10 words>" in text, "only the length and word count", text)
t.eq(oct(os.stat(LOG).st_mode & 0o777), "0o600", "the log is readable by the user only")

os.makedirs(os.path.dirname(wire.settings_file()), exist_ok=True)
with open(wire.settings_file(), "w") as f:
    json.dump({"log_text": True}, f)
t.eq(dictated._private("hello"), "'hello'", "log_text in the settings file keeps the text (for debugging)")
with open(wire.settings_file(), "w") as f:
    json.dump({"log_text": False}, f)
os.utime(wire.settings_file(), ns=(1, 1))                     # a new signature, so the cache reads it again
t.eq(dictated._private("hello"), "<5 chars, 1 words>", "switched off again without a restart")
os.environ["NFUA_DICTATE_LOG_TEXT"] = "1"
t.eq(dictated._private("hi"), "'hi'", "$NFUA_DICTATE_LOG_TEXT=1 wins over the file")
del os.environ["NFUA_DICTATE_LOG_TEXT"]

dictated.LOG_MAX = 200
for i in range(10):
    dictated._log("line %d %s" % (i, "x" * 40))
t.ok(os.path.exists(LOG + ".1") and os.path.getsize(LOG) <= 200 + 80, "the log is rotated to .1 when too big",
     (os.path.getsize(LOG), os.path.exists(LOG + ".1")))

# an old-named log with text lines from before (the old format)
OLD = (apps.names("nfua-dictate")[1:] or ["old-dictate"])[0]
old_log = os.path.join(WORK, "cache", OLD + ".log")
with open(old_log, "w") as f:
    f.write("[x] Transcribed (en, 0.5s): 'secret words'\n[x] Recording started (target_wid=1, title='Doc')\n[x] Loaded\n")
env = dict(os.environ)
r = subprocess.run(["/usr/bin/python3", os.path.join(ROOT, "nfua-dictate"), "--logs"], env=env,
                   capture_output=True, text=True, timeout=30)
logs = json.loads(r.stdout) if r.returncode == 0 else {}
t.eq(logs.get(old_log, {}).get("text_lines"), 2, "--logs counts the old log's text lines", r.stdout + r.stderr)
t.eq(logs.get(LOG, {}).get("text_lines"), 0, "... and none in the new log")
r = subprocess.run(["/usr/bin/python3", os.path.join(ROOT, "nfua-dictate"), "--forget-log"], env=env,
                   capture_output=True, text=True, timeout=30)
t.ok(r.returncode == 0 and not os.path.exists(old_log) and not os.path.exists(LOG) and not os.path.exists(LOG + ".1"),
     "--forget-log deletes the logs of this (throwaway) home", r.stdout + r.stderr)
real = restart.real_home()
for marker in ("CLAUDE_TEST_MARK", "ANTIGRAVITY_AGENT", "AGY_SESSION"):
    r = subprocess.run(["/usr/bin/python3", os.path.join(ROOT, "nfua-dictate"), "--forget-log"],
                       env=dict(env, HOME=real, XDG_CACHE_HOME=os.path.join(WORK, "cache"), **{marker: "1"}),
                       capture_output=True, text=True, timeout=30)
    t.ok(r.returncode == 1 and "user's own action" in r.stderr,
         "never in the real home from an agent session / harness (%s)" % marker, r.stdout + r.stderr)
shutil.rmtree(WORK, ignore_errors=True)
sys.exit(t.finish())
