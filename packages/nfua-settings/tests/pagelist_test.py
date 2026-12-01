#!/usr/bin/env python3
"""`nfua-settings --list-pages --json` (pagelist.py; the Search app reads it) on a private screen
with a sandbox HOME (run by tests/all.sh): the form, every page of the registry is in it, no Qt is
loaded for it, control words lead to the right page, the text form is as before, and every name
(and alias) really opens with `--page NAME`, the two classic windows included. The mouse window
gets the stand-in tools of the mouse test, so nothing real is read or changed."""
import json
import os
import subprocess
import sys
import time

W = os.environ.get("W", "")
assert W and os.environ["HOME"].startswith(W + "/"), "sandbox HOME required (use tests/all.sh)"
assert os.environ.get("DISPLAY") not in (None, "", ":0", ":0.0"), "never on the real screen"
assert os.environ.get("NFUA_SETTINGS_CALLS", "").startswith(W + "/")
HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)
os.environ["NFUA_SETTINGS_ROOT"] = W + "/root"
os.environ["NFUA_SETTINGS_APPS"] = W + "/home/apps"
os.environ["PATH"] = W + "/bin:" + os.environ["PATH"]
import fixtures  # noqa: E402

fixtures.seed_hooks(W)
fixtures.seed_mouse(W)
import wire  # noqa: E402
import pagelist  # noqa: E402
import pages  # noqa: E402

for s in (wire.SOCK, wire.SYS_SOCK, wire.MOUSE_SOCK):
    assert s.startswith(W + "/"), s
run = [sys.executable, os.path.join(ROOT, "run.py")]
fails, checks = 0, 0


def check(name, cond, extra=""):
    global fails, checks
    checks += 1
    if not cond:
        fails += 1
        print("FAIL", name, extra)


def wait(cond, secs=10):
    end = time.time() + secs
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.05)
    return cond()


def status(*more):
    try:
        return json.loads(subprocess.run(run + list(more) + ["--status"], capture_output=True, text=True,
                                         timeout=10).stdout or "{}")
    except ValueError:
        return {}


# ---------------------------------------------------------------- the form
noscreen = {k: v for k, v in os.environ.items() if k != "DISPLAY"}
noscreen["QT_QPA_PLATFORM"] = "no-such-platform"            # Qt would abort if it were started
t0 = time.time()
r = subprocess.run(run + ["--list-pages", "--json"], capture_output=True, text=True, timeout=20, env=noscreen)
took = time.time() - t0
check("--list-pages --json exits 0 with nothing on stderr", r.returncode == 0 and r.stderr == "", r.stderr)
check("it is fast (under 1 s; no window, no value read)", took < 1.0, "%.2f s" % took)
try:
    data = json.loads(r.stdout)
except ValueError as e:
    data = []
    check("the output is JSON", False, str(e))
check("a JSON list", isinstance(data, list) and data)
r2 = subprocess.run(run + ["--json", "--list-pages"], capture_output=True, text=True, timeout=20, env=noscreen)
check("the order of the two switches does not matter", r2.stdout == r.stdout)
code = ("import sys; sys.argv = ['run.py', '--list-pages', '--json']; sys.path.insert(0, %r); import run; "
        "rc = run.main(); bad = [m for m in sys.modules if m.startswith('PyQt')]; "
        "sys.exit(3 if bad else rc)" % ROOT)
r3 = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=20, env=noscreen)
check("no Qt module is loaded for it", r3.returncode == 0, "%s %s" % (r3.returncode, r3.stderr[-200:]))
check("no window appeared, no instance was started", status().get("running") is False)

FIELDS = {"name": str, "title": str, "group": str, "aliases": list, "keywords": str, "exec": list, "kind": str}
ICON_FIELDS = {"icon", "icon_file"}                     # P2 (Wave B2 M-46): classic windows + Control Panel items
for e in data:
    extra = set(e) - set(FIELDS) if isinstance(e, dict) else set()
    ok = isinstance(e, dict) and set(FIELDS) <= set(e) and all(isinstance(e[k], t) for k, t in FIELDS.items()) and \
        (not extra if e.get("kind") == "page" else "icon" in e and extra <= ICON_FIELDS)
    check("entry %s has exactly the agreed fields" % (e.get("name") if isinstance(e, dict) else e), ok, str(e)[:200])
    if not ok:
        continue
    check("%s: name, title, group and keywords are filled" % e["name"],
          all(e[k].strip() for k in ("name", "title", "group", "keywords")))
    check("%s: aliases and exec are lists of text" % e["name"],
          all(isinstance(x, str) and x for x in e["aliases"] + e["exec"]) and e["exec"])
    check("%s: keywords are lower-case words, each once" % e["name"],
          e["keywords"] == e["keywords"].lower() and len(set(e["keywords"].split())) == len(e["keywords"].split()))
by = {e["name"]: e for e in data}
check("names are unique", len(by) == len(data))
every = [n.lower() for e in data for n in [e["name"]] + e["aliases"]]
check("no name or alias is used twice", len(set(every)) == len(every), str(sorted(x for x in every if every.count(x) > 1)))

# ---------------------------------------------------------------- every page is in it
reg = pages.registry()
want = [(p.id, p.title, c.title, list(p.aliases)) for c in reg.categories for p in c.pages]
got = [(e["name"], e["title"], e["group"], e["aliases"]) for e in data if e["kind"] == "page"]
check("every page of the registry, in home-page order, with title, group and aliases", got == want,
      str(set(map(str, want)) ^ set(map(str, got))))
check("at least the 27 pages", len(got) >= 27, str(len(got)))
check("page entries open with nfua-settings --page NAME",
      all(e["exec"] == ["nfua-settings", "--page", e["name"]] for e in data if e["kind"] == "page"))
classic = [e for e in data if e["kind"] == "classic"]
items = [e for e in data if e["kind"] == "control-item"]
check("the classic windows are listed after the pages, then the Control Panel items",
      [e["name"] for e in classic] == ["system-classic", "mouse-properties", "control"]
      and [e["kind"] for e in data] == ["page"] * (len(data) - len(classic) - len(items)) + ["classic"] * 3 + ["control-item"] * len(items))
check("their titles, group and commands", [(e["title"], e["group"], e["exec"]) for e in classic] ==
      [("System", "Control Panel", ["nfua-settings", "--system"]),
       ("Mouse Properties", "Control Panel", ["nfua-settings", "--mouse"]),
       ("Control Panel", "Control Panel", ["nfua-settings", "--control"])], str(classic)[:300])
check("the Control Panel items: group Control Panel, each opened by --control --item ID", items and all(
      e["group"] == "Control Panel" and e["name"].startswith("cpl-") and e["exec"] == ["nfua-settings", "--control", "--item", e["name"][4:]]
      for e in items), str(items[:2]))
check("only these kinds", {e["kind"] for e in data} == {"page", "classic", "control-item"})
# ---- P2 (Wave B2 M-46): every Control Panel item names its own picture (Start / Search show it, not the gear)
import cpitems  # noqa: E402
themed = cpitems.theme_icons()
by_item = {it[0]: it for it in cpitems.shown_items()}
bad = []
for e in items:
    it = by_item.get(e["name"][4:])
    own = it[2] if it else ""
    want = (own[len("launcher:"):] if own.startswith("launcher:") else cpitems.THEME_PREFIX + own)
    if e.get("icon") != want and not (own.startswith("launcher:") and e.get("icon")):
        bad.append((e["name"], e.get("icon"), want))
    elif not own.startswith("launcher:") and (e["icon"] not in themed or not os.path.isfile(e.get("icon_file", ""))
                                              or not e["icon_file"].endswith("/%s-48.png" % own)):
        bad.append((e["name"], e.get("icon"), e.get("icon_file")))
check("each Control Panel item: icon = its own picture's theme name (+ the 48 px file)", items and not bad, str(bad[:4]))
check("no item falls back to the Settings gear", not [e for e in items if e.get("icon") in ("nfua-settings", "", None)])
check("the power, sound and firewall items name their own pictures", {by["cpl-" + i]["icon"] for i in
      ("power", "sound", "firewall") if "cpl-" + i in by} <= {"nfua-settings-cp-power", "nfua-settings-cp-sound",
                                                               "nfua-settings-cp-firewall"} and "cpl-power" in by)
# N-23: launcher:nfua-security resolves hicolor/128x128/apps/nfua-security when 48x48 is absent
fixtures.tool(W + "/bin", "nfua-security")
fixtures.w(W + "/home/.local/share/applications/nfua-security.desktop",
           "[Desktop Entry]\nType=Application\nName=NFUA Security\nExec=nfua-security\nIcon=nfua-security\n")
sec_128 = W + "/home/.local/share/icons/hicolor/128x128/apps/nfua-security.png"
fixtures.w(sec_128, "png")
check("N-23 launcher:nfua-security resolves hicolor/128x128/apps/nfua-security.png",
      cpitems.icon_file("launcher:nfua-security") == sec_128, str(cpitems.icon_file("launcher:nfua-security")))
sec_entry = next((e for e in pagelist.entries(reg) if e["name"] == "cpl-security"), None)
check("N-23 --list-pages cpl-security carries icon_file",
      sec_entry is not None and sec_entry.get("icon") == "nfua-security" and sec_entry.get("icon_file") == sec_128,
      str(sec_entry))
check("the classic windows name their launcher icons", [(e["name"], e["icon"]) for e in classic] ==
      [("system-classic", "nfua-settings-system"), ("mouse-properties", "nfua-settings-mouse"),
       ("control", "nfua-settings-control")] and all(os.path.isfile(e.get("icon_file", "")) for e in classic))
check("pages carry no icon (the reader shows the Settings icon)", not [e for e in data if e["kind"] == "page" and "icon" in e])
for c in reg.categories:                       # every control's title and keywords are in the page's words
    for p in c.pages:
        have = set(by.get(p.id, {}).get("keywords", "").split())
        missing = []
        for it in p.build():
            if it.kind != "note":
                missing += [x for x in pagelist.words(it.label, it.keywords).split() if x not in have]
        check("%s: the words of all its controls are in keywords" % p.id,
              not missing and set(pagelist.words(p.keywords).split()) <= have, str(missing[:8]))


# ---------------------------------------------------------------- control words lead to the right page
def find(text):
    """Entries whose title + keywords hold every word (what a search program would do)."""
    ws = text.lower().split()
    return [e["name"] for e in data
            if all(x in (e["title"].lower() + " " + e["keywords"]).split() for x in ws)]


for text, page in (("brightness", "display"), ("g-sync", "advanced-display"), ("freesync", "advanced-display"), ("compositor", "advanced-display"),
                   ("focus assist", "notifications"), ("wallpaper", "background"),
                   ("recycle bin", "desktop-icons"), ("word wrap", "app-options"),
                   ("gateway", "network"), ("decimal", "region"), ("smart", "storage"),
                   ("hidden items", "explorer"), ("snap assist", "multitasking"), ("thumbnails", "alttab"), ("caps lock", "typing"),
                   ("wheel", "mouse"), ("wheel", "mouse-properties"), ("pointer trails", "mouse-properties"),
                   ("workgroup", "system-classic"), ("processor", "system-classic"), ("processor", "about")):
    check("%r finds %s" % (text, page), page in find(text), str(find(text)))
for text, page in (("brightness", "display"), ("wallpaper", "background"), ("gateway", "network"),
                   ("workgroup", "system-classic"), ("pointer trails", "mouse-properties")):
    check("%r finds only %s" % (text, page), find(text) == [page], str(find(text)))
check("a word of no page finds nothing", find("xyzzy-no-such-setting") == [])

# ---------------------------------------------------------------- the text form is as before
r = subprocess.run(run + ["--list-pages"], capture_output=True, text=True, timeout=20, env=noscreen)
lines = []
for c in reg.categories:
    lines.append(c.title)
    for p in c.pages:
        lines.append("  %-22s %s%s" % (p.id, p.title, ("   (also: %s)" % ", ".join(p.aliases)) if p.aliases else ""))
check("--list-pages alone prints the old text form, nothing more", r.returncode == 0 and r.stdout == "\n".join(lines) + "\n",
      r.stdout[:300])
check("the text form has no JSON and no classic window", "{" not in r.stdout and "system-classic" not in r.stdout)

# ---------------------------------------------------------------- every name opens with --page NAME
first = subprocess.Popen(run, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
check("the Settings window starts", wait(lambda: status().get("visible") is True, 20), str(status()))
for e in data:
    if e["kind"] != "page":
        continue
    for name in [e["name"]] + e["aliases"] + ["ms-settings:" + e["name"]]:
        subprocess.run(run + ["--page", "home"], capture_output=True, text=True, timeout=10)
        r = subprocess.run(run + ["--page", name], capture_output=True, text=True, timeout=10)
        check("--page %s opens %s" % (name, e["name"]),
              r.returncode == 0 and wait(lambda: status().get("page") == e["name"], 5),
              "%s %s %s" % (r.returncode, r.stderr.strip(), status().get("page")))
r = subprocess.run(run + ["--page", "no-such-page"], capture_output=True, text=True, timeout=10)
check("an unknown name is still refused with code 2", r.returncode == 2, str(r.returncode))
check("no classic window was opened by the page names",
      status("--system").get("running") is False and status("--mouse").get("running") is False)

for e in classic:
    flag = e["exec"][1]
    for n, name in enumerate([e["name"]] + e["aliases"] + ["ms-settings:" + e["name"]]):
        r = subprocess.run(run + ["--page", name], capture_output=True, text=True, timeout=30) if n else None
        p = None if n else subprocess.Popen(run + ["--page", name], stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        check("--page %s opens the classic %s window" % (name, e["title"]),
              wait(lambda: status(flag).get("visible") is True, 20) and (r is None or r.returncode == 0),
              "%s %s" % (status(flag), r.stderr.strip() if r else ""))
        if p:
            own = p
    check("%s: one instance, the first process" % e["name"], status(flag).get("pid") == own.pid and own.poll() is None)
    check("%s: the main window stayed on its page" % e["name"], status().get("running") is True
          and status().get("page") not in (None, e["name"]))
    subprocess.run(run + [flag, "--quit"], timeout=10)
    try:
        own.wait(8)
    except subprocess.TimeoutExpired:
        own.kill()
    check("%s: closed again" % e["name"], own.returncode == 0 and status(flag).get("running") is False,
          "%s %s" % (own.returncode, own.stdout.read().decode(errors="replace")[-3000:]))
r = subprocess.run([run[0], run[1]] + classic[0]["exec"][1:] + ["--status"], capture_output=True, text=True, timeout=10)
check("exec of a classic entry is a real switch of the launcher", r.returncode == 0 and '"running"' in r.stdout)

subprocess.run(run + ["--quit"], timeout=10)
try:
    first.wait(8)
except subprocess.TimeoutExpired:
    first.kill()
check("the Settings window quits", first.returncode == 0, str(first.returncode))
try:
    with open(os.environ["NFUA_SETTINGS_CALLS"]) as f:
        log = f.read()
except OSError:
    log = ""
check("nothing was written anywhere (no --set, no set-prop in the call log)",
      " --set " not in log and "set-prop" not in log and "xfconf-query -c pointers -p" not in log.replace(" -l", ""), log[-300:])

print("pagelist: %d checks, %s" % (checks, "ALL OK" if not fails else "%d failed" % fails))
sys.exit(1 if fails else 0)
