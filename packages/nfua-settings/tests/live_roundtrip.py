#!/usr/bin/env python3
"""ONE deliberate live check (not part of all.sh): sends a setting's CURRENT value to the real apps
through their --set front ends (page code), and writes one Search key to its current value in
the Search file, asks Search whether it still accepts its file, then puts the original bytes
back. Net change: none. No window, nothing on the screen is
clicked."""
import json
import os
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.realpath(__file__))))
import pages  # noqa: E402
import store  # noqa: E402

reg = pages.registry()
ok = True


def item(page, key):
    return next(i for i in reg.pages[page].build() if i.key == key)


def roundtrip(page, key, path, status_cmd, wait):
    global ok
    orig = open(path, "rb").read()
    it = item(page, key)
    cur = it.get()
    try:
        it.set(cur)
        time.sleep(wait)
        out = subprocess.run(status_cmd, capture_output=True, text=True, timeout=10).stdout
        err = json.loads(out).get("config_error")
        good = err is None and it.get() == cur and json.load(open(path)) != json.loads(orig)
        print("%s / %s = %r written; app says config_error=%r -> %s" % (page, key, cur, err, "OK" if good else "FAIL"))
        ok = ok and good
    finally:
        tmp = path + ".restore"
        with open(tmp, "wb") as f:
            f.write(orig)
        os.replace(tmp, path)
    time.sleep(wait)
    out = subprocess.run(status_cmd, capture_output=True, text=True, timeout=10).stdout
    same = open(path, "rb").read() == orig and json.loads(out).get("config_error") is None
    print("   restored byte for byte, app still fine -> %s" % ("OK" if same else "FAIL"))
    ok = ok and same


def same_value(page, key):
    """Through the app's own --set: send the value it already has, read it back."""
    global ok
    it = item(page, key)
    cur = it.get()
    try:
        it.set(cur)
        good = it.get() == cur
    except Exception as e:
        good = False
        print("   ", e)
    print("%s / %s = %r sent through --set, still %r -> %s" % (page, key, cur, cur, "OK" if good else "FAIL"))
    ok = ok and good


for page, key in (("taskbar", "tasks.super_number_keys"), ("explorer", "ex.show_ext"), ("explorer", "classic"),
                  ("clipboard", "position"), ("events", "notify_critical"),
                  ("notifications", "ac.low_urgency_toasts"), ("app-options", "tm.confirmEndTask"),
                  ("app-options", "np.wrap"), ("app-options", "pv.loop")):
    same_value(page, key)
roundtrip("search-index", "pause.fullscreen", store.app_config("nfua-search", "config.json"),
          ["/usr/bin/python3", store.project("nfua-search", "searchd.py"), "status"], 2.5)
sys.exit(0 if ok else 1)
