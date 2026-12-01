#!/usr/bin/env python3
"""A settings source that says nothing must not crash a page (2026-11-20: links_test died on
AttributeError 'NoneType' has no attribute 'get'): a Hook whose --status has settings null, no settings key, or
is no object reads as {} (a row then says what is missing); a JsonApp file that is absent or holds null gives
the app's defaults, and a change to a null file writes a proper object. Sandbox only."""
import json
import os
import sys

W = os.environ.get("W", "")
assert W and os.environ["HOME"].startswith(W + "/"), "sandbox HOME required (use tests/all.sh)"
HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)
import fixtures  # noqa: E402
fixtures.seed(W)
import store  # noqa: E402
from pages.common import Hook, JsonApp  # noqa: E402

fails, checks = 0, 0


def check(name, cond, extra=""):
    global fails, checks
    checks += 1
    if not cond:
        fails += 1
        print("FAIL", name, extra)


def standin(answer):
    path = W + "/bin/nullhook"
    fixtures.w(path, "#!/bin/sh\ncat <<'EOF'\n%s\nEOF\n" % answer, 0o755)

    def cmd():
        return [path]
    cmd.shown = "nullhook"
    return Hook(cmd)


for label, answer in (("settings null", '{"running": true, "settings": null}'),
                      ("no settings key", '{"running": true}'),
                      ("settings not an object", '{"running": true, "settings": [1, 2]}')):
    h = standin(answer)
    s = h.settings()
    try:
        h.get("drives", "autoplay")
        res = "no error"
    except store.Missing as e:
        res = "missing: %s" % e
    except Exception as e:
        res = "CRASH %s: %s" % (type(e).__name__, e)
    check("Hook, %s: settings() = {}, get() says the key is missing (no crash)" % label,
          s == {} and res.startswith("missing"), "%r %s" % (s, res))

cfg = W + "/nullapp.json"
app = JsonApp(lambda: cfg, fallbacks={"a": 1})
check("JsonApp, no file: the default", app.get("a") == 1)
fixtures.w(cfg, "null\n")
check("JsonApp, a file holding null: the default", app.get("a") == 1)
app.set(("a",), 5)
check("JsonApp, a change to a null file writes an object", json.load(open(cfg)) == {"a": 5})

# a real page with its source answering null: it builds, rows say what is missing
import pages  # noqa: E402
import pages.personalisation as pp  # noqa: E402
fixtures.hook(W, "nfua-taskbar", None, command="nfua-taskbar")
st = json.load(open(W + "/hooks/nfua-taskbar.json"))
st["settings"] = None
with open(W + "/hooks/nfua-taskbar.json", "w") as f:
    json.dump(st, f)
pp.TASKBAR._at = 0.0
errs = []
for pid in ("autoplay", "taskbar"):
    try:
        items = pages.registry().find(pid).build()
        for it in items:
            if it.get:
                try:
                    it.get()
                except store.Missing:
                    pass
    except Exception as e:
        errs.append("%s: %s %s" % (pid, type(e).__name__, e))
check("AutoPlay and Taskbar pages build and read with the taskbar's settings null (no crash)", not errs, str(errs))
print("nullsettings: %d checks, %s" % (checks, "ALL OK" if not fails else "%d failed" % fails))
sys.exit(1 if fails else 0)
