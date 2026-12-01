#!/usr/bin/env python3
"""Doctor: scaled frame theme names, the session profile of nfua-startup, and an own status that says
nothing about a process -- all on stand-ins in a throwaway folder (no real xfconf, nfua-startup or app).

2026-11-27 (Round 2 wave A, item 10):
  * a scaled machine selects NFUA-125 / -150 / -175 / -100 (nfua-frames' per-scale themes): the doctor said
    "frames: not selected";
  * a Low-RAM / Headless profile turns warm-standby residents off on purpose: the doctor listed them as
    PROBLEMs ("autostart ... is off", "stopped", "part not running: flyout");
  * nfua-phonelink's not-running JSON had no "running" field: "unknown (process not found but own status
    says up)"."""
import json, os, stat, sys, tempfile, tomllib
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import nfua_shell as S

fails = total = 0


def check(name, ok, detail=""):
    global fails, total
    total += 1
    fails += not ok
    print("%s %s%s" % ("PASS" if ok else "FAIL", name, "  (%s)" % (detail,) if not ok else ""))


def exe(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(text)
    os.chmod(path, os.stat(path).st_mode | stat.S_IXUSR)
    return path


with open(os.path.join(S.HERE, "apps.toml"), "rb") as f:
    TOML = {a["id"]: a for a in tomllib.load(f)["app"]}

work = tempfile.mkdtemp(prefix="nfua-doctor-profile-")
real_path = os.environ.get("PATH", "/usr/bin:/bin")

# ---------------------------------------------------------------- 1. frame theme names (stand-in xfconf-query)
frames = dict(TOML["frames"], path=work, autostart=[], procs=[])
frames.pop("status", None)                       # the theme branch reads xfconf only
xf_bin = os.path.join(work, "xf-bin")
exe(os.path.join(xf_bin, "xfconf-query"),
    "#!/bin/sh\n[ \"$*\" = \"-c xfwm4 -p /general/theme\" ] || exit 9\ncat \"$XF_THEME_FILE\"\n")
os.environ["PATH"] = xf_bin + ":" + real_path
os.environ["XF_THEME_FILE"] = os.path.join(work, "theme.txt")
want = {"NFUA": "selected", "NFUA-100": "selected", "NFUA-125": "selected", "NFUA-150": "selected",
        "NFUA-175": "selected", "NFUA-250": "selected", "Default": "not selected", "NFUA-130": "not selected",
        "NFUA-1500": "not selected", "Windows10-Toss": "not selected"}
for name, state in want.items():
    with open(os.environ["XF_THEME_FILE"], "w") as f:
        f.write(name + "\n")
    r = S.app_status(frames, [])
    check("xfwm4 theme %s: frames %s" % (name, state), r["state"] == state and r["own_status_detail"] == name,
          (r["state"], r["own_status_detail"]))
os.environ["PATH"] = real_path

# every name nfua-frames can install (its theme_name(): NFUA = 200 %, NFUA-<p> for 100..300 in steps of 25)
installable = ["NFUA"] + ["NFUA-%d" % p for p in range(100, 301, 25) if p != 200]
check("apps.toml frames: theme + theme_scaled = every name nfua-frames can install",
      sorted(S.theme_names(TOML["frames"])) == sorted(installable), S.theme_names(TOML["frames"]))
APPS_DIR = os.environ.get("WIN10SHELL_ROOT") or os.environ.get("NFUA_APPS_DIR") or os.path.dirname(S.HERE)
frames_src = os.path.join(APPS_DIR, "nfua-frames", "make_theme.py")
if os.path.isfile(frames_src):
    text = open(frames_src, encoding="utf-8").read()
    check("nfua-frames' make_theme.py still names its themes NAME-<percent> (100..300, step 25) with NAME = NFUA",
          "NAME = 'NFUA'" in text and "f'{base}-{p}'" in text and "100 <= p <= 300 or p % 25" in text, frames_src)
else:
    print("NOT TESTED nfua-frames' make_theme.py not found beside this repo (%s)" % frames_src)

# ---------------------------------------------------------------- 2. the session profile (stand-in nfua-startup)
STANDIN = r'''#!/usr/bin/env python3
import json, os, sys
mode = open(os.environ["STARTUP_MODE"]).read().strip()
log = open(os.environ["STARTUP_LOG"], "a")
log.write(" ".join(sys.argv[1:]) + " DISPLAY=%s QT=%s\n" % (os.environ.get("DISPLAY", "-"), os.environ.get("QT_QPA_PLATFORM", "-")))
a = sys.argv[1:]
if a == ["--profile", "status", "--json"]:
    if mode == "broken":
        print("not json"); sys.exit(0)
    if mode == "fail":
        sys.exit(1)
    cur = {"lowram": "low-ram", "lowram-noshow": "low-ram"}.get(mode, mode)
    print(json.dumps({"current": cur, "applied": cur, "recommended": "full", "reasons": [], "undo": None, "backups": 1}))
    sys.exit(0)
if a[:2] == ["--profile", "show"] and a[3:] == ["--json"]:
    if mode == "lowram-noshow":
        sys.exit(2)
    off = {"low-ram": ["startmenu", "explorer", "photoviewer", "searchflyout", "taskmgr", "snipdaemon", "snipwatch",
                       "nfua-osd", "nfua-cad"],
           "headless": ["searchd", "searchflyout", "nfua-desktop", "photoviewer", "nfua-phonelink", "eventwatcher"]}[a[2]]
    ids = off + ["clipboard", "nfua-taskbar"]
    title = {"low-ram": "Low-RAM", "headless": "Headless server"}[a[2]]
    print(json.dumps({"id": a[2], "title": title,
                      "items": [{"id": i, "name": i, "now": i not in off, "profile": i not in off} for i in ids]}))
    sys.exit(0)
sys.exit(2)
'''
standin = exe(os.path.join(work, "bin", "nfua-startup"), STANDIN)
mode_file, log_file = os.path.join(work, "mode"), os.path.join(work, "startup.log")
os.environ.update(STARTUP_MODE=mode_file, STARTUP_LOG=log_file, DISPLAY=":0", WAYLAND_DISPLAY="wayland-0",
                  QT_QPA_PLATFORM="xcb")


def profile(mode):
    with open(mode_file, "w") as f:
        f.write(mode)
    return S.startup_profile(standin)


p = profile("lowram")
check("low-ram: id, title from --profile show, the 9 items it turns off",
      p and p["id"] == "low-ram" and p["title"] == "Low-RAM" and len(p["off"]) == 9 and "startmenu" in p["off"]
      and "clipboard" not in p["off"] and not p["error"], p)
calls = open(log_file).read().splitlines()
check("nfua-startup runs without a display: DISPLAY / WAYLAND_DISPLAY dropped, QT_QPA_PLATFORM=offscreen",
      calls and all(c.endswith("DISPLAY=- QT=offscreen") for c in calls), calls)
check("it asks --profile status --json, then --profile show low-ram --json (read-only words only)",
      [c.split(" DISPLAY=")[0] for c in calls] == ["--profile status --json", "--profile show low-ram --json"], calls)
p = profile("headless")
check("headless: Headless server, 6 items off", p and p["title"] == "Headless server" and len(p["off"]) == 6, p)
for mode in ("full", "custom"):
    p = profile(mode)
    check("%s: nothing off (today's rules)" % mode, p and p["id"] == mode and p["off"] == set(), p)
for mode in ("broken", "fail"):
    check("%s answer: no profile (today's rules)" % mode, profile(mode) is None)
p = profile("lowram-noshow")
check("low-ram but --profile show fails: nothing off, the error is said", p and p["off"] == set() and p["error"], p)
check("no nfua-startup at all: no profile", S.startup_profile(os.path.join(work, "nope")) is None)
os.environ["PATH"] = real_path
for k in ("DISPLAY", "WAYLAND_DISPLAY", "QT_QPA_PLATFORM"):
    os.environ.pop(k, None)

# checks 4 and 5 on stand-in apps (the real apps.toml rows) in a throwaway HOME
home = os.path.join(work, "home")
real_home, real_autostart = S.HOME, S.AUTOSTART
S.HOME, S.AUTOSTART = home, os.path.join(home, ".config", "autostart")
os.makedirs(S.AUTOSTART)
try:
    ids = ["startmenu", "search", "snip", "clipboard", "desktop", "phonelink"]
    apps = []
    for i in ids:
        a = dict(TOML[i], path=work, autostart=TOML[i].get("autostart", []), kind="resident")
        a.pop("launcher", None)
        apps.append(a)
    for a in apps:
        for n in a["autostart"]:
            hidden = n in ("nfua-startmenu.desktop", "nfua-search-flyout.desktop", "snip-daemon.desktop",
                           "snip-print-watch.desktop", "nfua-clipboard.desktop")
            with open(os.path.join(S.AUTOSTART, n), "w") as f:
                f.write("[Desktop Entry]\nType=Application\nName=x\nExec=/bin/true\n%s" % ("Hidden=true\n" if hidden else ""))
    lowram = profile("lowram")
    bad0, off0 = S.start_file_findings(apps, None)
    check("no profile: every hidden start file is a problem (today's rules)",
          len(bad0) == 5 and off0 == [], bad0)
    bad, off = S.start_file_findings(apps, lowram)
    check("low-ram: start menu, search flyout, snip daemon + print watcher are off by profile",
          sorted(off) == sorted(["startmenu (nfua-startmenu.desktop)", "search (nfua-search-flyout.desktop)",
                                 "snip (snip-daemon.desktop)", "snip (snip-print-watch.desktop)"]), off)
    check("low-ram: the clipboard's hidden start file is still a problem (not in the profile)",
          bad == ["clipboard: autostart nfua-clipboard.desktop is off"], bad)
    custom = profile("custom")
    check("custom: today's rules (5 problems, nothing off by profile)",
          S.start_file_findings(apps, custom) == (bad0, []), S.start_file_findings(apps, custom))

    def row(i, state, missing=()):
        return {"id": i, "state": state, "missing_parts": list(missing), "own_status_detail": "x"}
    rows = [row("startmenu", "stopped"), row("search", "running", ["flyout"]), row("snip", "running", ["print watcher"]),
            row("clipboard", "stopped"), row("desktop", "running", ["keeper"]), row("phonelink", "unknown")]
    bad, off = S.resident_findings(apps, rows, lowram)
    check("low-ram: stopped start menu, search's flyout, snip's print watcher = off by profile",
          sorted(off) == sorted(["startmenu", "search flyout", "snip print watcher"]), off)
    check("low-ram: a stopped clipboard, the desktop's keeper and an unknown state stay problems",
          bad == ["clipboard: stopped", "desktop: part not running: keeper", "phonelink: unknown (x)"], bad)
    bad0, off0 = S.resident_findings(apps, rows, None)
    check("no profile: all six are problems", len(bad0) == 6 and off0 == [], bad0)
    headless = profile("headless")
    rows = [row("search", "stopped"), row("desktop", "stopped"), row("phonelink", "stopped"), row("startmenu", "stopped")]
    bad, off = S.resident_findings(apps, rows, headless)
    check("headless: search service, desktop and phone link off by profile; the start menu (not in it) is a problem",
          sorted(off) == ["desktop", "phonelink", "search"] and bad == ["startmenu: stopped"], (off, bad))
    # every startup_items entry names a real nfua-startup catalog item with that autostart file
    cat = os.path.join(APPS_DIR, "nfua-startup", "catalog.py")
    if os.path.isfile(cat):
        src = open(cat, encoding="utf-8").read()
        wrong = []
        for a in TOML.values():
            roles = {p.get("role", "main") for p in a.get("procs", [])}
            for e in a.get("startup_items", []):
                if 'id="%s"' % e["item"] not in src:
                    wrong.append("%s: item %s not in nfua-startup's catalog" % (a["id"], e["item"]))
                if e.get("autostart") and "/autostart/%s\"" % e["autostart"] not in src:
                    wrong.append("%s: %s not a catalog file" % (a["id"], e["autostart"]))
                if e.get("autostart") and e["autostart"] not in a.get("autostart", []):
                    wrong.append("%s: %s not in its own autostart list" % (a["id"], e["autostart"]))
                if e.get("role") not in roles:
                    wrong.append("%s: role %s not one of its procs" % (a["id"], e.get("role")))
        check("apps.toml startup_items match nfua-startup's catalog and each app's own files / roles", not wrong, wrong)
        prof_src = open(os.path.join(os.path.dirname(cat), "profiles.py"), encoding="utf-8").read()
        mapped = {e["item"] for a in TOML.values() for e in a.get("startup_items", [])}
        import re
        listed = set()
        for m in re.finditer(r'off=\[([^\]]*)\]', prof_src):
            listed |= set(re.findall(r'"([^"]+)"', m.group(1)))
        check("every item a profile turns off is mapped to an app (startup_items)", listed <= mapped, sorted(listed - mapped))
    else:
        print("NOT TESTED nfua-startup's catalog.py not found beside this repo (%s)" % cat)

finally:
    S.HOME, S.AUTOSTART = real_home, real_autostart

# ---------------------------------------------------------------- 3. an own status that says nothing about a process
def status_app(text, rc=0):
    script = exe(os.path.join(work, "st-%d" % (abs(hash(text)) % 10 ** 8)), "#!/bin/sh\ncat <<'EOF'\n%s\nEOF\nexit %d\n" % (text, rc))
    return {"id": "x", "name": "x", "kind": "resident", "path": work, "autostart": [], "dir": "x",
            "procs": [{"script": os.path.join(work, "no-such-program"), "role": "main"}],
            "status": [script], "status_kind": "json"}


r = S.app_status(status_app(json.dumps({"app": "x", "daemon": False, "devices": []})), [])
check('no process + JSON without "running" (old Phone Link): stopped, not "unknown (... own status says up)"',
      r["state"] == "stopped" and r["own_status"] == "info" and "running" in r["own_status_detail"], r)
r = S.app_status(status_app(json.dumps({"running": False, "pid": None})), [])
check('no process + "running": false (Phone Link now): stopped, own status down', r["state"] == "stopped" and r["own_status"] == "down", r)
r = S.app_status(status_app(json.dumps({"running": True, "pid": 4})), [])
check('no process + "running": true: still unknown (a real disagreement)', r["state"] == "unknown"
      and "process not found but own status says up" in r["own_status_detail"], r)
r = S.app_status(status_app(json.dumps({"version": "1", "pid": 4, "ok": True})), [])
check('no process + an answer naming a pid with no "running" field (Search): still unknown', r["state"] == "unknown", r)

import shutil
shutil.rmtree(work, ignore_errors=True)
print("%d passed, %d failed" % (total - fails, fails))
sys.exit(1 if fails else 0)
