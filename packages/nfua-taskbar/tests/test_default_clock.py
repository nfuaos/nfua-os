#!/usr/bin/env python3
"""The default clock (NFUA OS M3 W-FIX a), with no display (run with DISPLAY unset; own HOME):

  fresh user      no config.json: the bar shows the system clock + calendar ("clock"), not the solar
                  clock's sunrise / sunset countdown ("solarclock")
  own list wins   a config.json that names "items" keeps it word for word (solarclock or clock)
  this PC         the real user's own config.json (read only, skipped when there is none) gives the
                  same settings under the old default list and the new one: nothing changes here
  turned back on  `--set system_icons.clock true` with neither clock in "items" puts the default one back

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
HOME = tempfile.mkdtemp(prefix="tb-default-clock-")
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
import items  # noqa: E402

OLD_ITEMS = ["start", "tasks", "tray", "network", "volume", "layout", "solarclock", "actioncenter", "peek"]
NEW_ITEMS = ["start", "tasks", "tray", "network", "volume", "layout", "clock", "actioncenter", "peek"]

check("default items: the system clock in the solar clock's old place, nothing else moved",
      config.DEFAULTS["items"] == NEW_ITEMS, config.DEFAULTS["items"])
os.makedirs(os.environ["NFUA_TASKBAR_CONFIG_DIR"], exist_ok=True)
check("(the test's config folder is empty)", not os.path.exists(config.CONFIG_FILE), config.CONFIG_FILE)
c = config.Config(gtk_scale=2)
shown = items.placed(c["items"], c.data)
check("fresh user (no config.json): the bar shows the system clock", "clock" in shown and c.error is None,
      (shown, c.error))
check("... and not the solar clock's countdown", "solarclock" not in shown, shown)

for own in (OLD_ITEMS, ["start", "tasks", "tray", "volume", "clock", "actioncenter"]):
    with open(config.CONFIG_FILE, "w") as f:
        json.dump({"items": own}, f)
    c = config.Config(gtk_scale=2)
    check("a config.json that names items keeps its own list: %s" % ",".join(own), c["items"] == own, c["items"])
os.remove(config.CONFIG_FILE)


def merged(path, default_items):
    """config.Config's settings for the file at `path` with `default_items` as the built-in list."""
    saved_file, saved_items = config.CONFIG_FILE, config.DEFAULTS["items"]
    config.CONFIG_FILE, config.DEFAULTS["items"] = path, list(default_items)
    try:
        c = config.Config(gtk_scale=2)
        return copy.deepcopy(c.stored), copy.deepcopy(c.data), c.error
    finally:
        config.CONFIG_FILE, config.DEFAULTS["items"] = saved_file, saved_items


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
    before, after = merged(copy_path, OLD_ITEMS), merged(copy_path, NEW_ITEMS)
    check("this PC's own config.json loads without an error", before[2] is None and after[2] is None, (before[2], after[2]))
    check("this PC: the settings the taskbar keeps are the same under the old and the new default",
          before[0] == after[0], [k for k in before[0] if before[0].get(k) != after[0].get(k)])
    check("this PC: the settings the bar uses are the same too (same parts, same order)",
          before[1] == after[1] and items.placed(before[1]["items"], before[1]) == items.placed(after[1]["items"], after[1]),
          (before[1].get("items"), after[1].get("items")))
    with open(real, "rb") as f:
        check("this PC's own config.json was not changed by the test", f.read() == raw)
else:
    print("skip  this PC's own config.json: none for this user (the fresh-user checks above cover it)", flush=True)

names = [n for n in NEW_ITEMS if n not in ("clock", "solarclock")]
back = items.with_system_icon(names, "clock", config.DEFAULTS["items"])
check("Clock turned back on with neither clock listed: the system clock returns at its default place",
      back == NEW_ITEMS, back)
check("... a list that still has the solar clock keeps it",
      items.with_system_icon(OLD_ITEMS, "clock", config.DEFAULTS["items"]) == OLD_ITEMS)

print("%d checks, %d failed" % (count, fails), flush=True)
sys.exit(1 if fails else 0)
