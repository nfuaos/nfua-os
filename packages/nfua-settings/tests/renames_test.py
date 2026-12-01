#!/usr/bin/env python3
"""Renamed shell commands (2026-11-20: nfua-scroll, nfua-lockscreen, nfua-keys): Settings uses the new name, falls back
to the old one (a compat link) when only that is there, and shows program names in messages. Sandbox HOME only."""
import os
import sys

W = os.environ.get("W", "")
assert W and os.environ["HOME"].startswith(W + "/"), "sandbox HOME required (use tests/all.sh)"
HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)
B = W + "/renamebin"
os.makedirs(B, exist_ok=True)
os.environ["PATH"] = B + ":" + os.environ["PATH"]
import fixtures  # noqa: E402
fixtures.seed(W)
import appnames  # noqa: E402
import mouse  # noqa: E402
import pages.personalisation as pp  # noqa: E402
from pages.common import first_tool  # noqa: E402

fails, checks = 0, 0


def check(name, cond, extra=""):
    global fails, checks
    checks += 1
    if not cond:
        fails += 1
        print("FAIL", name, extra)


def tool(name):
    fixtures.w(os.path.join(B, name), "#!/bin/sh\nexit 0\n", 0o755)


def gone(name):
    p = os.path.join(B, name)
    if os.path.exists(p):
        os.remove(p)


for n in ("nfua-scroll", "win10scroll", "nfua-lockscreen", "win10lockscreen"):
    gone(n)
tool("win10scroll")
tool("win10lockscreen")
check("only the old wheel helper: it is used", mouse.scroll_name() == "win10scroll", str(mouse.scroll_name()))
check("only the old lock screen command: it is used", pp.LOCK.cmd()[0].endswith("/win10lockscreen"), str(pp.LOCK.cmd()))
tool("nfua-scroll")
tool("nfua-lockscreen")
check("both: the new wheel helper first", mouse.scroll_name() == "nfua-scroll")
check("both: the new lock screen command first", pp.LOCK.cmd()[0].endswith("/nfua-lockscreen"), str(pp.LOCK.cmd()))
check("first_tool: new before old", first_tool("nfua-lockscreen", "win10lockscreen").endswith("/nfua-lockscreen"))
gone("win10scroll")
gone("win10lockscreen")
check("only the new names: still found", mouse.scroll_name() == "nfua-scroll" and pp.LOCK.cmd()[0].endswith("/nfua-lockscreen"))
check("display names for the new commands", appnames.plain("nfua-scroll is not installed") ==
      "Wheel scrolling is not installed" and appnames.plain("nfua-lockscreen is not installed") == "Lock screen is not installed"
      and appnames.name("nfua-keys-watch") == "Start key helper")
check("other nfua- names are left as they are", appnames.plain("nfua-network") == "nfua-network")
import cpitems  # noqa: E402
APPS = W + "/home/.local/share/applications"
for n in ("nfua-explorer", "win10explorer"):
    if os.path.exists(os.path.join(APPS, n + ".desktop")):
        os.remove(os.path.join(APPS, n + ".desktop"))
fixtures.w(os.path.join(APPS, "win10explorer.desktop"), "[Desktop Entry]\nType=Application\nName=File Explorer\nExec=%s/old-ex\n" % B)
tool("old-ex")
tool("new-ex")
check("File Explorer: the old launcher id while it is the only one", (cpitems.explorer() or [""])[0].endswith("/old-ex"),
      str(cpitems.explorer()))
fixtures.w(os.path.join(APPS, "nfua-explorer.desktop"), "[Desktop Entry]\nType=Application\nName=File Explorer\nExec=%s/new-ex\n" % B)
check("File Explorer: nfua-explorer.desktop first once it is there", (cpitems.explorer() or [""])[0].endswith("/new-ex"),
      str(cpitems.explorer()))
print("renames: %d checks, %s" % (checks, "ALL OK" if not fails else "%d failed" % fails))
sys.exit(1 if fails else 0)
