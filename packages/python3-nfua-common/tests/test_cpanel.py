#!/usr/bin/python3
"""0.2.3: nfua_common.cpanel, the Control Panel tree and the address bar's logic (no display)."""
import os as _os, sys as _sys  # noqa: E401
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.realpath(__file__))))
from nfua_common.testing import require_harness; require_harness()  # noqa: E402,E702
import json
import os
import pwd
import shutil
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
BASE = os.path.join(pwd.getpwuid(os.getuid()).pw_dir, ".cache", "nfua-common-test")
os.makedirs(BASE, exist_ok=True)
TMP = tempfile.mkdtemp(prefix="cp-", dir=BASE)
for name, sub in (("HOME", "home"), ("XDG_CONFIG_HOME", "home/.config"), ("XDG_DATA_HOME", "home/.local/share"),
                  ("XDG_CACHE_HOME", "home/.cache"), ("XDG_STATE_HOME", "home/.local/state"), ("XDG_RUNTIME_DIR", "run")):
    os.makedirs(os.path.join(TMP, sub), exist_ok=True)
    os.environ[name] = os.path.join(TMP, sub)

from nfua_common import apps, brand, cpanel  # noqa: E402
from nfua_common.testing.check import Checks  # noqa: E402

t = Checks("cpanel")


def w(path, text, mode=None):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(text)
    if mode:
        os.chmod(path, mode)
    return path


def test_tree():
    tree = cpanel.load()
    t.eq(cpanel.root().title, "Control Panel", "the root")
    t.eq([p.id for p in cpanel.path("fonts")], ["home", "cat:appearance", "fonts"], "path(page): Control Panel > category > page")
    t.eq([p.title for p in cpanel.path("programs")], ["Control Panel", "Programs", "Installed Programs"], "...titles of Installed Programs")
    t.eq([p.id for p in cpanel.path("cat:system")], ["home", "cat:system"], "path(category)")
    t.eq([p.id for p in cpanel.path("all")], ["home", "all"], "path(All Control Panel Items)")
    t.eq(cpanel.children("home")[0].id, "all", "children(Control Panel): All items first, then the categories")
    t.eq(len(cpanel.children("home")), 1 + len(cpanel.categories()), "...every category")
    t.ok([p.title for p in cpanel.children("cat:appearance")] == sorted([p.title for p in cpanel.children("cat:appearance")], key=str.lower)
         and "Fonts" in [p.title for p in cpanel.children("cat:appearance")], "children(category): its pages by title")
    t.eq(cpanel.children("fonts"), [], "children(page): none")
    t.eq(len(cpanel.children("all")), len(cpanel.pages()), "children(All items): every page")
    for pid in ("programs", "fonts", "devices", "network", "sound", "power", "firewall", "users", "system", "sharing", "cleanup", "security"):
        t.ok(pid in tree and tree[pid].kind == "page", "the Control Panel app %r has its page" % pid)
    t.ok(all(p.parent in tree for p in tree.values() if p.parent), "every parent exists")
    t.raises(KeyError, lambda: cpanel.get("nope"), "get(unknown): KeyError")
    t.eq(cpanel.path_text(cpanel.Location("programs", [("Installed Updates", "updates")])),
         "Control Panel\\Programs\\Installed Programs\\Installed Updates", "path_text with the app's own level")
    bad = w(os.path.join(TMP, "bad.json"), json.dumps({"root": {"id": "home", "title": "R", "target": {}}, "all": {"id": "all", "title": "A", "target": {}},
                                                       "categories": [], "pages": [{"id": "x", "title": "X", "category": "none", "target": {}}]}))
    t.raises(ValueError, lambda: cpanel.load(bad), "a page of an unknown category is an error in the data")
    rep = brand.scan_paths(ROOT, ["nfua_common/data/cpanel.json", "nfua_common/cpanel.py", "nfua_common/qt/cpanel.py"])
    t.eq([(h["file"], h["line"], h["term"]) for h in rep["hits"]], [], "the tree and the bar hold no brand words")


def test_up_find():
    L = cpanel.Location
    t.eq(cpanel.up(L("programs", [("Installed Updates", "updates")])), L("programs"), "up: the app's own level first")
    t.eq(cpanel.up(L("programs")), L("cat:programs"), "up: page -> category")
    t.eq(cpanel.up("cat:programs"), L("home"), "up: category -> Control Panel")
    t.eq(cpanel.up("home"), None, "up: nothing above Control Panel")
    f = lambda s: (cpanel.find(s) or cpanel.Place("-", "", "", None, {})).id  # noqa: E731
    t.eq(f("Control Panel\\Appearance and Personalization\\Fonts"), "fonts", "find: a full path with \\")
    t.eq(f("control panel > programs > installed programs"), "programs", "...with > and any case")
    t.eq(f("Appearance and Personalization › Fonts"), "fonts", "...without Control Panel, with ›")
    t.eq(f("Control Panel/Fonts"), "fonts", "...a page right under Control Panel")
    t.eq(f("  fonts "), "fonts", "find: a page title alone")
    t.eq(f("Hardware and Sound"), "cat:hardware", "...a category title")
    t.eq(f("uninstall a program"), "programs", "...an alias")
    t.eq(f("All Control Panel Items"), "all", "...All items")
    t.eq(f("control"), "home", "...control")
    t.eq(cpanel.find("Control Panel\\Programs\\Fonts"), None, "a path whose parts do not follow each other: None")
    t.eq(cpanel.find("frobnicate"), None, "an unknown name: None")
    t.eq(cpanel.find(""), None, "empty: None")


def test_targets():
    base = os.path.join(TMP, "apps")
    w(os.path.join(base, "nfua-shell", "legacy-names.txt"), "folder nfua-fontmgr old-fontmgr\nfolder nfua-search old-search\n")
    w(os.path.join(base, "old-search", "settings.py"), "")
    os.makedirs(os.path.join(base, "old-fontmgr"))
    binp = os.path.join(TMP, "bin")
    w(os.path.join(binp, "old-fontmgr"), "#!/bin/sh\n", 0o755)
    w(os.path.join(binp, "nfua-settings"), "#!/bin/sh\n", 0o755)
    w(os.path.join(binp, "plainprog"), "#!/bin/sh\n", 0o755)
    env = {"PATH": binp, "HOME": os.path.join(TMP, "home")}
    saved = {k: os.environ.get(k) for k in ("PATH", "HOME", "NFUA_APPS_DIR")}
    os.environ.update(env, NFUA_APPS_DIR=base)
    try:
        t.eq(cpanel.argv("fonts"), [os.path.join(binp, "old-fontmgr")], "argv(page with an app): the command that exists now (old name)")
        t.eq(cpanel.argv("cat:system"), [os.path.join(binp, "nfua-settings"), "--control", "system"], "argv(category): the Control Panel window")
        t.eq(cpanel.argv("backup"), [os.path.join(binp, "nfua-settings"), "--page", "storage"], "argv(settings page)")
        t.eq(cpanel.argv("network"), [os.path.join(binp, "nfua-settings"), "--page", "network"], "argv(first): the fallback when the app is missing")
        t.eq(cpanel.argv("indexing")[1:], [os.path.join(base, "old-search", "settings.py")], "argv(script): python3 <apps>/<folder>/FILE")
        t.eq(cpanel.argv("devices"), None, "argv: None when nothing is installed")
        started = []
        t.eq(cpanel.open_place("fonts", started.append), [os.path.join(binp, "old-fontmgr")], "open_place: returns what it started")
        t.eq(started, [[os.path.join(binp, "old-fontmgr")]], "...through the launch callable")
        t.eq(cpanel.open_place("devices", started.append), None, "open_place: None (nothing started) when not installed")
        t.eq(cpanel.command("plainprog --x 'a b'"), [os.path.join(binp, "plainprog"), "--x", "a b"], "command(): a program on PATH with its arguments")
        t.eq(cpanel.command("nosuchprog"), None, "command(): None for an unknown program")
        t.eq(cpanel.command("'unclosed"), None, "...and for text that does not split")
        t.raises(ValueError, lambda: cpanel.argv({"odd": 1}), "an unknown target kind is an error")
    finally:
        for k, v in saved.items():
            os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)


def test_history():
    L = cpanel.Location
    h = cpanel.History()
    t.eq((h.current, h.can_back(), h.can_forward(), h.back()), (None, False, False, None), "empty history")
    for p in ("programs", "fonts", "programs"):
        h.visit(L(p))
    h.visit(L("programs"))
    t.eq(len(h.items), 3, "visiting the current location again adds nothing")
    t.eq((h.back(), h.back(), h.back()), (L("fonts"), L("programs"), None), "back twice, then the start")
    t.eq(h.forward(), L("fonts"), "forward")
    h.visit(L("programs", [("Installed Updates", "updates")]))
    t.eq((h.can_forward(), len(h.items)), (False, 3), "a visit drops the forward part")
    t.eq([loc.title() for _i, loc in h.recent()], ["Installed Updates", "Fonts", "Installed Programs"], "recent(): newest first, each once")
    t.eq(h.jump(0), L("programs"), "jump(i)")
    t.eq(h.jump(9), None, "jump(out of range): None")
    s = cpanel.History(limit=3)
    for p in ("home", "all", "fonts", "programs"):
        s.visit(L(p))
    t.eq([x.place for x in s.items], ["all", "fonts", "programs"], "the history keeps its limit")


def test_available_0213():
    """0.2.13: a page whose app is not installed can be left out (opt-in)."""
    import tempfile
    home = tempfile.mkdtemp(prefix="cp-avail-", dir=os.environ.get("XDG_CACHE_HOME") or None)
    bind = os.path.join(home, "bin")
    os.makedirs(bind)
    env = {"HOME": home, "PATH": bind}
    t.eq(cpanel.available("security", env), False, "no nfua-security command: not available")
    t.ok(cpanel.available("cat:system", env) and cpanel.available("home", env), "categories and the root always are")
    allp = [p.id for p in cpanel.pages("system")]
    t.ok("security" in allp and "security" not in [p.id for p in cpanel.pages("system", only_available=True, environ=env)],
         "pages(only_available=True) leaves it out; the default still lists every page")
    exe = os.path.join(bind, "nfua-security")
    with open(exe, "w") as f:
        f.write("#!/bin/sh\n")
    os.chmod(exe, 0o755)
    t.eq(cpanel.available("security", env), True, "with the command on PATH: available")
    t.ok("security" in [p.id for p in cpanel.children("cat:system", only_available=True, environ=env)],
         "children(only_available=True) lists it then")
    shutil_rm = __import__("shutil").rmtree
    if os.path.realpath(home).startswith(os.path.realpath(os.environ.get("XDG_CACHE_HOME") or "/nonexistent") + os.sep):
        shutil_rm(home, ignore_errors=True)


for fn in (test_tree, test_up_find, test_targets, test_history, test_available_0213):
    t.section(fn)
rc = t.finish()
if rc == 0 and os.path.realpath(TMP).startswith(os.path.realpath(BASE) + os.sep):
    shutil.rmtree(TMP, ignore_errors=True)
else:
    print("kept:", TMP)
sys.exit(rc)
