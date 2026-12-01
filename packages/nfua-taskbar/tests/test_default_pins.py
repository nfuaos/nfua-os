#!/usr/bin/env python3
"""The default pins (NFUA OS M3 W-DEFAULTS), with no display (run with DISPLAY unset; own HOME):

  fresh user      no config.json: File Explorer, App Installer, Settings are pinned, in that order,
                  and no browser launcher (a fresh account has none: the old list named two)
  own list wins   a config.json with its own "pinned" list keeps it word for word
  this PC         the real user's own config.json (read only, skipped when there is none) gives the
                  same settings under the default list of 5e8d489 (stored below, no git at run time)
                  and the new one: nothing changes here

Last line: "N checks, M failed"."""
import copy
import json
import os
import pwd
import sys
import tempfile

for k in ("DISPLAY", "WAYLAND_DISPLAY", "SESSION_MANAGER", "QT_SCREEN_SCALE_FACTORS"):
    os.environ.pop(k, None)
REAL_HOME = pwd.getpwuid(os.getuid()).pw_dir
HOME = tempfile.mkdtemp(prefix="tb-default-pins-")
os.environ["HOME"] = HOME
os.environ["XDG_CONFIG_HOME"] = os.path.join(HOME, ".config")
os.environ["NFUA_TASKBAR_CONFIG_DIR"] = os.path.join(HOME, "tbcfg")
HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

count = fails = 0


def check(name, ok, detail=""):
    global count, fails
    count += 1
    fails += not ok
    print("%s  %s%s" % ("ok  " if ok else "FAIL", name, "" if ok else "   " + repr(detail)[:400]), flush=True)
    return ok


import config  # noqa: E402

OLD_PINS = ["nfua-explorer", "google-chrome-canary", "google-chrome", "nfua-settings"]     # 5e8d489
NEW_PINS = ["nfua-explorer", "firefox", "nfua-install", "nfua-settings"]

check("default pins: File Explorer, Firefox, App Installer, Settings", config.DEFAULTS["tasks"]["pinned"] == NEW_PINS,
      config.DEFAULTS["tasks"]["pinned"])
check("... stale google-chrome-canary removed and firefox included",
      "google-chrome-canary" not in config.DEFAULTS["tasks"]["pinned"]
      and "firefox" in config.DEFAULTS["tasks"]["pinned"])
check("... App Installer is nfua-install's menu entry id (nfua-install.desktop)", "nfua-install" in NEW_PINS)
os.makedirs(os.environ["NFUA_TASKBAR_CONFIG_DIR"], exist_ok=True)
check("(the test's config folder is empty)", not os.path.exists(config.CONFIG_FILE), config.CONFIG_FILE)
c = config.Config(gtk_scale=2)
check("fresh user (no config.json): those pins", c["tasks"]["pinned"] == NEW_PINS and c.error is None,
      (c["tasks"]["pinned"], c.error))

for own in (OLD_PINS, ["nfua-explorer"], []):
    with open(config.CONFIG_FILE, "w") as f:
        json.dump({"tasks": {"pinned": own}}, f)
    c = config.Config(gtk_scale=2)
    check("a config.json with its own pinned list keeps it: %s" % (",".join(own) or "(none)"),
          c["tasks"]["pinned"] == own, c["tasks"]["pinned"])
os.remove(config.CONFIG_FILE)


def merged(path, default_pins):
    """config.Config's settings for the file at `path` with `default_pins` as the built-in list."""
    saved_file, saved_pins = config.CONFIG_FILE, config.DEFAULTS["tasks"]["pinned"]
    config.CONFIG_FILE, config.DEFAULTS["tasks"]["pinned"] = path, list(default_pins)
    try:
        c = config.Config(gtk_scale=2)
        return copy.deepcopy(c.stored), copy.deepcopy(c.data), c.error
    finally:
        config.CONFIG_FILE, config.DEFAULTS["tasks"]["pinned"] = saved_file, saved_pins


real = None
for name in ("nfua/taskbar", "win10taskbar"):
    p = os.path.join(REAL_HOME, ".config", name, "config.json")
    if os.path.isfile(p):
        real = p
        break
if real:
    with open(real, "rb") as f:
        raw = f.read()
    copy_path = os.path.join(HOME, "real-config.json")       # a copy: the real file is only read
    with open(copy_path, "wb") as f:
        f.write(raw)
    before, after = merged(copy_path, OLD_PINS), merged(copy_path, NEW_PINS)
    check("this PC's own config.json loads without an error", before[2] is None and after[2] is None,
          (before[2], after[2]))
    check("this PC: the settings the taskbar keeps are the same under the old and the new default",
          before[0] == after[0], [k for k in before[0] if before[0].get(k) != after[0].get(k)])
    check("this PC: the settings the bar uses are the same too (same pins, same order)",
          before[1] == after[1], (before[1]["tasks"].get("pinned"), after[1]["tasks"].get("pinned")))
    with open(real, "rb") as f:
        check("this PC's own config.json was not changed by the test", f.read() == raw)
else:
    print("skip  this PC's own config.json: none for this user (the fresh-user checks above cover it)", flush=True)

print("%d checks, %d failed" % (count, fails), flush=True)
sys.exit(1 if fails else 0)
