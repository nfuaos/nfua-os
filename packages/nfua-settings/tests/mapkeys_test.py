#!/usr/bin/env python3
"""SETTINGS-MAP.md's front-end table against the apps' own `--keys --json` (hardening Batch 3 rows: Task Manager, the
clipboard history, NFUA Startup, the Explorer and its copy window; Wave C: the OSD, with its airplane_key row; Part 2
polish: NFUA Startup's session profiles against `--profile list / status --json`, Search's memory_cap row).
No screen, run by tests/all.sh.

Each app is asked from its folder next to Settings (`<apps>` = this tree's parent; $NFUA_MAPKEYS_APPS overrides it):
`--keys` is the apps' read-only word (no window, no socket, no settings file), and the child gets no DISPLAY, no
session bus, its own HOME / XDG folders and runtime folder, so it can never reach a running copy or open a window.
A row whose names, count or command drift from what the app prints fails here.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
assert os.environ.get("NFUA_HARNESS"), "run through tests/all.sh"
APPS = os.environ.get("NFUA_MAPKEYS_APPS") or os.path.dirname(ROOT)
MAP = os.path.join(ROOT, "SETTINGS-MAP.md")
T = tempfile.mkdtemp(prefix="nfua-settings-mapkeys-")
fails = checks = 0


def check(name, cond, extra=""):
    global fails, checks
    checks += 1
    if not cond:
        fails += 1
        print("FAIL", name, extra)


def child_env():
    home = os.path.join(T, "home")
    run = os.path.join(T, "run")
    for d in (home, run):
        os.makedirs(d, mode=0o700, exist_ok=True)
    env = {k: v for k, v in os.environ.items()
           if k not in ("DISPLAY", "WAYLAND_DISPLAY", "SESSION_MANAGER", "DBUS_SESSION_BUS_PID", "XAUTHORITY")}
    env.update(HOME=home, XDG_CONFIG_HOME=home + "/.config", XDG_DATA_HOME=home + "/.local/share",
               XDG_CACHE_HOME=home + "/.cache", XDG_STATE_HOME=home + "/.local/state", XDG_RUNTIME_DIR=run,
               DBUS_SESSION_BUS_ADDRESS=os.environ.get("NFUA_NO_BUS") or "unix:path=" + run + "/no-bus",
               QT_QPA_PLATFORM="offscreen")
    return env


def keys_of(argv):
    """(the parsed --keys --json table or None, a reason)."""
    try:
        p = subprocess.run(argv, cwd=T, env=child_env(), capture_output=True, text=True, timeout=60)
    except subprocess.TimeoutExpired:
        return None, "no answer in 60 s"
    except OSError as e:
        return None, str(e)
    if p.returncode != 0:
        return None, "exit %d: %s" % (p.returncode, p.stderr.strip()[:300])
    try:
        d = json.loads(p.stdout)
    except ValueError:
        return None, "not JSON: %r" % p.stdout[:200]
    return (d if isinstance(d, dict) else None), "not a key table"


def map_row(app):
    """The cells of the app's row in the first table (front ends and --keys)."""
    text = open(MAP, encoding="utf-8").read()
    table = text[text.index("## Front ends and `--keys`"):text.index("## Hook round 2026-11-14")]
    for line in table.splitlines():
        if line.startswith("| %s |" % app):
            return [c.strip() for c in re.split(r"(?<!\\)\|", line)[1:-1]]
    return None


def key_groups(cell):
    """[(count, [names])] of a keys cell: '15: `a`, `b`' or '13 `run.py`: `a`, ...; 6 copy window: `c`, ...'."""
    return [(int(n), re.findall(r"`([^`]+)`", names))
            for n, names in re.findall(r"(\d+)\b[^:;(]*:\s*((?:`[^`]+`, )*`[^`]+`)", cell)]


def same_names(name, cell_names, count, got):
    check(name + ": the map's count is the number of names it lists", count == len(cell_names), "%d vs %d" % (count, len(cell_names)))
    check(name + ": the map's names = the app's --keys --json, in its order", got is not None and cell_names == list(got),
          "map %s, app %s" % (cell_names, None if got is None else list(got)))


def source_list(page, name):
    """A constant list of pages/<page>, read from the source (no import: no store paths of this HOME)."""
    import ast
    tree = ast.parse(open(os.path.join(ROOT, "pages", page), encoding="utf-8").read())
    for n in tree.body:
        if isinstance(n, ast.Assign) and any(getattr(t, "id", "") == name for t in n.targets):
            return ast.literal_eval(n.value)
    return []


def settings_power_button():
    return source_list("personalisation.py", "POWER_BUTTON")


def py(*parts):
    return ["/usr/bin/python3", os.path.join(APPS, *parts)]


try:
    # ---------------------------------------------------------------- Task Manager (C++: the build in its folder)
    row = map_row("nfua-taskmgr")
    check("Task Manager: a row in the front-end table, --keys marked yes", row is not None and row[2].startswith("yes"), str(row))
    exe = os.path.join(APPS, "nfua-taskmgr", "build", "nfua-taskmgr")
    if not os.access(exe, os.X_OK):
        exe = shutil.which("nfua-taskmgr")          # not built in the folder: the installed copy (--keys is pure)
    if not exe:
        print("SKIP Task Manager: no build in %s/nfua-taskmgr/build and none installed" % APPS)
    else:
        got, why = keys_of([exe, "--keys", "--json"])
        check("Task Manager: --keys --json answers with a key table", got is not None, why)
        (n, names), = key_groups(row[3]) or [(0, [])]
        same_names("Task Manager", names, n, got)
        check("Task Manager: whiteMode (the older form, not on the pages) is a key of the app", got is not None and "whiteMode" in got)

    # ---------------------------------------------------------------- clipboard history (run.py)
    row = map_row("nfua-clipboard")
    check("clipboard: a row, --keys marked yes", row is not None and row[2].startswith("yes"), str(row))
    got, why = keys_of(py("nfua-clipboard", "run.py") + ["--keys", "--json"])
    check("clipboard: run.py --keys --json answers with a key table", got is not None, why)
    (n, names), = key_groups(row[3]) or [(0, [])]
    same_names("clipboard", names, n, got)

    # ---------------------------------------------------------------- the Start menu (its one script)
    row = map_row("nfua-startmenu")
    check("Start menu: a row, --keys marked yes", row is not None and row[2].startswith("yes"), str(row))
    got, why = keys_of(py("nfua-startmenu", "nfua-startmenu.py") + ["--keys", "--json"])
    check("Start menu: nfua-startmenu.py --keys --json answers with a key table", got is not None, why)
    (n, names), = key_groups(row[3] if row else "") or [(0, [])]
    same_names("Start menu", names, n, got)
    pb = (got or {}).get("power_button") or {}
    text = open(MAP, encoding="utf-8").read()
    check("Start menu: power_button's choices and default (shutdown) = the map's row and Settings' row",
          pb.get("choices") == ["shutdown", "restart", "sleep", "lock", "logoff"] and pb.get("default") == "shutdown"
          and "| Main power button | `power_button` | shutdown / restart / sleep / lock / logoff; default shutdown" in text
          and [v for v, _t in settings_power_button()] == pb.get("choices"),
          str(pb))
    lay_k = (got or {}).get("layout") or {}
    rec_k = (got or {}).get("modern_show_recent") or {}
    check("Start menu: layout & modern_show_recent match SETTINGS-MAP and Settings' START_LAYOUTS",
          lay_k.get("choices") == ["classic", "modern"] and lay_k.get("default") == "classic"
          and rec_k.get("kind") == "bool" and rec_k.get("default") is True
          and "| Start menu layout | `layout` | classic / modern; default classic" in text
          and "| Show Recent row in Modern grid | `modern_show_recent` |" in text
          and [v for v, _t in source_list("personalisation.py", "START_LAYOUTS")] == lay_k.get("choices"),
          str((lay_k, rec_k)))

    # ---------------------------------------------------------------- the Desktop (desktop.py --keys --json)
    row = map_row("nfua-desktop")
    check("Desktop: a row, --keys marked yes", row is not None and row[2].startswith("yes"), str(row))
    got, why = keys_of(py("nfua-desktop", "desktop.py") + ["--keys", "--json"])
    check("Desktop: desktop.py --keys --json answers with a key table", got is not None, why)
    (n, names), = key_groups(row[3] if row else "") or [(0, [])]
    same_names("Desktop", names, n, got)
    hs_k = (got or {}).get("wallpaper_hue_shift") or {}
    check("Desktop: wallpaper_hue_shift choices & default match SETTINGS-MAP and Settings' HUE_SHIFT_CHOICES",
          hs_k.get("choices") == ["off", "slow", "medium", "fast"] and hs_k.get("default") == "off"
          and "| Ambient wallpaper hue shift | `wallpaper_hue_shift` | off / slow / medium / fast; default off" in text
          and [v for v, _t in source_list("personalisation.py", "HUE_SHIFT_CHOICES")] == hs_k.get("choices"),
          str(hs_k))

    # ---------------------------------------------------------------- the Explorer + its copy window
    row = map_row("nfua-explorer")
    check("Explorer: a row, --keys marked yes", row is not None and row[2].startswith("yes"), str(row))
    groups = key_groups(row[3])
    check("Explorer: two key lists in the row (run.py, copy window)", len(groups) == 2, str(groups))
    groups += [(0, [])] * (2 - len(groups))
    got, why = keys_of(py("nfua-explorer", "run.py") + ["--keys", "--json"])
    check("Explorer: run.py --keys --json answers with a key table", got is not None, why)
    same_names("Explorer run.py", groups[0][1], groups[0][0], got)
    got, why = keys_of(py("nfua-explorer", "copydialog.py") + ["keys", "--json"])
    check("copy window: copydialog.py keys --json answers with a key table", got is not None, why)
    same_names("copy window", groups[1][1], groups[1][0], got)

    # ---------------------------------------------------------------- the OSD (volume / brightness / night light / keys)
    row = map_row("nfua-osd")
    check("OSD: a row, --keys marked yes", row is not None and row[2].startswith("yes"), str(row))
    got, why = keys_of(py("nfua-osd", "run.py") + ["--keys", "--json"])
    check("OSD: run.py --keys --json answers with a key table", got is not None, why)
    (n, names), = key_groups(row[3] if row else "") or [(0, [])]
    same_names("OSD", names, n, got)
    air = (got or {}).get("airplane_key") or {}
    text = open(MAP, encoding="utf-8").read()
    sec = text[text.index("## Airplane mode key"):] if "## Airplane mode key" in text else ""
    sec = sec[:sec.find("\n## ", 4)] if "\n## " in sec[4:] else sec
    arow = next((ln for ln in sec.splitlines() if "| `airplane_key` |" in ln), "")
    check("OSD: the map's Airplane mode key section has a row for airplane_key", bool(arow), sec[:200])
    check("OSD: its values = the app's choices, its default = the app's default",
          air.get("choices") == ["auto", "toggle", "show"] and air.get("default") == "auto"
          and [c for c in air.get("choices", []) if "`%s`" % c in arow] == air.get("choices")
          and arow.rstrip(" |").endswith("`%s`" % air.get("default")), "app %s, map %r" % (air, arow))

    # ---------------------------------------------------------------- NFUA Startup: the shape, not a frozen id list
    row = map_row("nfua-startup")
    check("Startup: a row, --keys marked yes", row is not None and row[2].startswith("yes"), str(row))
    got, why = keys_of(py("nfua-startup", "run.py") + ["--keys", "--json"])
    check("Startup: run.py --keys --json answers with a key table", bool(got), why)
    got = got or {}
    check("Startup: every key is an on / off item with a true / false default and its group in the help",
          all(v.get("kind") == "bool" and v.get("takes") == "on/off" and isinstance(v.get("default"), bool)
              and re.search(r"\(.+\)$", v.get("help", "")) for v in got.values()),
          str([k for k, v in got.items() if v.get("kind") != "bool"]))
    cat = open(os.path.join(APPS, "nfua-startup", "catalog.py"), encoding="utf-8").read()
    items = {i: (g, k) for i, g, k in re.findall(r'dict\(id="([^"]+)", group="([^"]+)", kind="([^"]+)"', cat)}
    check("Startup: the catalog of the folder lists its items", len(items) > 10, str(len(items)))
    odd = [k for k in got if k not in items and not k.startswith("other:")]
    check("Startup: every id is a catalog id or other:<file> (a sandbox HOME has no catalog.json of its own)", not odd, str(odd))
    named = re.findall(r"`([a-z][a-z0-9:-]*)`", row[3])
    off = named[named.index("xfce-power-manager") - 2:named.index("xfce-power-manager") + 1] if "xfce-power-manager" in named else []
    check("Startup: the map names three default-off ids", off == ["sys-geoclue", "sys-spice", "xfce-power-manager"], str(named))
    check("Startup: they are kept-off rows of the groups the map names",
          all(items.get(i, ("", ""))[1] == "kept-off" and items[i][0] in ("System items kept off", "Xfce items kept off")
              for i in off) and off, str({i: items.get(i) for i in off}))
    check("Startup: the example ids of the map are catalog ids", all(i in items for i in ("startmenu", "explorer")))
    check("Startup: the map does not freeze the whole id list", len(named) < 12 and "not copied here" in row[3], str(len(named)))

    # ---------------------------------------------------------------- NFUA Startup's session profiles (not keys: --profile)
    def section(title):
        text = open(MAP, encoding="utf-8").read()
        if title not in text:
            return ""
        sec = text[text.index(title):]
        return sec[:sec.find("\n## ", 4)] if "\n## " in sec[4:] else sec

    sec = section("## Session profiles (`nfua-startup --profile`")
    check("Startup: the map has a Session profiles section", bool(sec))
    got, why = keys_of(py("nfua-startup", "run.py") + ["--profile", "list", "--json"])
    ids = [p.get("id") for p in (got or {}).get("profiles", [])]
    check("Startup: --profile list --json lists the profiles", bool(ids), why)
    prow = next((ln for ln in sec.splitlines() if ln.startswith("| Session profile (last applied) |")), "")
    named = re.findall(r"`([a-z][a-z-]*)`", prow.split("|")[4] if prow.count("|") > 5 else "")
    check("Startup: the map's profile values = the app's profile ids, in its order", named == ids and len(ids) == 4,
          "map %s, app %s" % (named, ids))
    st, why = keys_of(py("nfua-startup", "run.py") + ["--profile", "status", "--json"])
    check("Startup: --profile status --json answers", st is not None, why)
    fields = ("applied", "current", "recommended", "reasons", "undo", "backups")
    check("Startup: every status field the map names is in --profile status --json",
          st is not None and all(f in st for f in fields), "missing %s" % [f for f in fields if f not in (st or {})])
    check("Startup: the map names each status field", all("`%s`" % f in sec for f in fields),
          [f for f in fields if "`%s`" % f not in sec])
    check("Startup: the map names every profile command", all(w in sec for w in (
        "--profile apply NAME", "--profile undo", "--profile status --json", "--profile show NAME", "--profile list")))

    # ---------------------------------------------------------------- Search: memory_cap (run.py --keys)
    row = map_row("nfua-search")
    check("Search: a row, --keys marked yes", row is not None and row[2].startswith("yes"), str(row))
    got, why = keys_of(py("nfua-search", "run.py") + ["--keys", "--json"])
    check("Search: run.py --keys --json answers with a key table", got is not None, why)
    if got == {}:
        # the folder's search is older than its memory cap (an empty table): the row is checked once search's main
        # carries it (the coordinator fast-forwards search before settings); $NFUA_MAPKEYS_APPS checks a tree now
        print("SKIP Search: %s/nfua-search has no --keys yet (before search cf09e91)" % APPS)
    else:
        (n, names), = key_groups(row[3] if row else "") or [(0, [])]
        same_names("Search", names, n, got)
        cap = (got or {}).get("memory_cap") or {}
        sec = section("## Search memory cap (`nfua-search`")
        crow = next((ln for ln in sec.splitlines() if "| `memory_cap` |" in ln), "")
        check("Search: the map's memory cap section has a row for memory_cap", bool(crow), sec[:200])
        check("Search: its values = the app's choices, its default = the app's default",
              cap.get("choices") == ["auto", "on", "off"] and cap.get("default") == "auto"
              and [c for c in cap.get("choices", []) if "`%s`" % c in crow] == cap.get("choices")
              and crow.rstrip(" |").endswith("`%s`" % cap.get("default")), "app %s, map %r" % (cap, crow))
        lay = (got or {}).get("flyout.layout") or {}
        sec = section("## Search box layout (`nfua-search`")
        lrow = next((ln for ln in sec.splitlines() if "| `flyout.layout` |" in ln), "")
        check("Search: the map's box layout section has a row for flyout.layout", bool(lrow), sec[:200])
        check("Search: flyout.layout's values = the app's choices, its default = the app's default, Settings' row "
              "offers the same", lay.get("choices") == ["auto", "full", "compact"] and lay.get("default") == "auto"
              and [c for c in lay.get("choices", []) if "`%s`" % c in lrow] == lay.get("choices")
              and lrow.rstrip(" |").endswith("`%s`" % lay.get("default"))
              and [v for v, _t in source_list("others.py", "FLYOUT_LAYOUT")] == lay.get("choices"),
              "app %s, map %r" % (lay, lrow))

    # ---------------------------------------------------------------- taskbar: battery.show_percent (Real-Hardware Polish 2)
    sec = section("## Taskbar: battery percent (`nfua-taskbar`")
    brow = next((ln for ln in sec.splitlines() if "| `battery.show_percent` |" in ln), "")
    check("Taskbar: the map has the battery.show_percent row", bool(brow), sec[:200])
    tb = None
    p = subprocess.run(py("nfua-taskbar", "taskbar.py") + ["--keys", "--json"], cwd=T, env=child_env(),
                       capture_output=True, text=True, timeout=60)
    try:
        tb = {e["key"]: e for e in json.loads(p.stdout)} if p.returncode == 0 else None
    except (ValueError, KeyError, TypeError):
        tb = None
    check("Taskbar: taskbar.py --keys --json answers with its key list", tb is not None, p.stderr[-300:])
    if tb is not None and "battery.show_percent" not in tb:
        # the taskbar's battery icon work adds it (another agent, 2026-11-26): checked once it is on the taskbar's main
        print("SKIP Taskbar: %s/nfua-taskbar has no battery.show_percent yet" % APPS)
    elif tb is not None:
        e = tb["battery.show_percent"]
        check("Taskbar: battery.show_percent is a switch, default false, as the map says",
              e.get("type") == "toggle" and e.get("default") is False and "| true / false | false |" in brow, (e, brow))
finally:
    shutil.rmtree(T, ignore_errors=True)

print("mapkeys: %d checks, %s" % (checks, "ALL OK" if not fails else "%d failed" % fails))
sys.exit(1 if fails else 0)
