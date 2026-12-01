#!/usr/bin/env python3
"""File Explorer options > Folder icons / right-click menu tools (the Explorer's folder_icons and menu_tools through a
stand-in run.py --set) and Multitasking > edge-grab's no_invisible_borders / keep_size_on_compositor_switch (its
settings.json in the sandbox XDG_CONFIG_HOME). Run by tests/all.sh with a sandbox HOME; nothing real is read or written."""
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
os.environ["XDG_CONFIG_HOME"] = W + "/xdgconf"
import pages  # noqa: E402
import pages.system  # noqa: E402

fails, checks = 0, 0


def check(name, cond, extra=""):
    global fails, checks
    checks += 1
    if not cond:
        fails += 1
        print("FAIL", name, extra)


def items(page):
    return {it.key: it for it in pages.registry().find(page).build()}


EG = W + "/xdgconf/nfua/edge-grab/settings.json"
check("edge-grab file is the sandbox one", pages.system.EDGE.path == EG, pages.system.EDGE.path)
m = items("multitasking")
nb, ks = m.get("no_invisible_borders"), m.get("keep_size_on_compositor_switch")
check("Multitasking: both edge-grab switches", nb is not None and ks is not None and nb.kind == ks.kind == "toggle")
check("defaults on with no file", not os.path.exists(EG) and nb.get() is True and ks.get() is True)
check("stored line names the file", "edge-grab/settings.json" in nb.stored, nb.stored)
check("reload text says when edge-grab reads it", "compositor switch" in nb.reload and "compositor switch" in ks.reload)
nb.set(False)
check("off writes only that key", json.load(open(EG)) == {"no_invisible_borders": False}, open(EG).read())
check("read back off, other still on", nb.get() is False and ks.get() is True)
ks.set(False)
nb.set(True)
check("both keys kept", json.load(open(EG)) == {"no_invisible_borders": True, "keep_size_on_compositor_switch": False})

e = items("explorer")
fi, mt = e.get("ex.folder_icons"), e.get("ex.menu_tools")
check("Explorer: Folder icons choice + menu tools toggle", fi is not None and mt is not None and fi.kind == "choice"
      and mt.kind == "toggle", str(sorted(e)))
check("folder sets", [v for v, _t in fi.options] == ["classic", "esports"], str(fi.options))
check("current values", fi.get() == "classic" and mt.get() is True)
fi.set("esports")
mt.set(False)
st = json.load(open(W + "/hooks/explorer.json"))["settings"]
check("set through the Explorer's --set", st["folder_icons"] == "esports" and st["menu_tools"] is False, str(st))
calls = open(os.environ["NFUA_SETTINGS_CALLS"]).read()
check("calls recorded", "folder_icons" in calls and "menu_tools" in calls)

print("windowkeys: %d checks, %d failed" % (checks, fails))
sys.exit(1 if fails else 0)
