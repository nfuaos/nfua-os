#!/usr/bin/env python3
"""Protocol P2 (Wave B2, M-46): `nfua-settings --list-pages` gives every Control Panel item and classic
window its own "icon" (an icon theme name; nfua-settings also adds "icon_file", a 48 px picture).
catalog.py uses it, so Search and the Start menu show the item's real icon, not the gear; a page without
one (or an icon that is nowhere) keeps the gear.  Against a STAND-IN Settings command (a script printing
a fixed list) and a throwaway data folder with its own hicolor theme: nothing real is read.

    python3 tests/pageicon_test.py      (tests/all.sh reach, through nfua_noscreen)
"""
import json
import os
import shutil
import sys
import tempfile

TESTS = os.path.dirname(os.path.realpath(__file__))
W = os.path.dirname(TESTS)
sys.path.insert(0, TESTS)
sys.path.insert(0, W)
from harness import Check   # noqa: E402

check = Check()
TMP = tempfile.mkdtemp(prefix="nfua-search-pageicon.")
DATA = os.path.join(TMP, "data")
os.makedirs(os.path.join(DATA, "applications"))
os.makedirs(os.path.join(DATA, "icons", "hicolor", "48x48", "apps"))
open(os.path.join(DATA, "icons", "hicolor", "48x48", "apps", "nfua-settings-cp-power.png"), "wb").close()
PIC = os.path.join(TMP, "sound-48.png")
open(PIC, "wb").close()
with open(os.path.join(DATA, "applications", "nfua-settings.desktop"), "w") as f:
    f.write("[Desktop Entry]\nType=Application\nName=Settings\nExec=/bin/true\nIcon=nfua-settings\n")
PAGES = [
    {"name": "display", "title": "Display", "group": "System", "aliases": [], "keywords": "screen",
     "exec": ["nfua-settings", "--page", "display"], "kind": "page"},
    {"name": "cpl-power", "title": "Power Options", "group": "Control Panel", "aliases": ["powercfg.cpl"],
     "keywords": "power plan", "exec": ["nfua-settings", "--control", "--item", "power"], "kind": "control-item",
     "icon": "nfua-settings-cp-power", "icon_file": os.path.join(TMP, "not-there.png")},
    {"name": "cpl-sound", "title": "Sound", "group": "Control Panel", "aliases": [], "keywords": "speakers",
     "exec": ["nfua-settings", "--control", "--item", "sound"], "kind": "control-item",
     "icon": "nfua-settings-cp-sound", "icon_file": PIC},
    {"name": "cpl-ghost", "title": "Ghost Item", "group": "Control Panel", "aliases": [], "keywords": "",
     "exec": ["nfua-settings", "--control", "--item", "ghost"], "kind": "control-item", "icon": "nfua-no-such-icon"},
    {"name": "cpl-odd", "title": "Odd Item", "group": "Control Panel", "aliases": [], "keywords": "",
     "exec": ["nfua-settings", "--control", "--item", "odd"], "kind": "control-item", "icon": 42},
]
LIST = os.path.join(TMP, "pages.json")
STAND_IN = os.path.join(TMP, "nfua-settings")


def write_list(pages):
    with open(LIST, "w") as f:
        json.dump(pages, f)


with open(STAND_IN, "w") as f:
    f.write('#!/bin/sh\n[ "$1" = "--list-pages" ] && exec cat "%s"\nexit 1\n' % LIST)
os.chmod(STAND_IN, 0o755)
os.environ.update(XDG_DATA_HOME=DATA, XDG_DATA_DIRS=os.path.join(TMP, "none"), NFUA_SEARCH_SETTINGS_BIN=STAND_IN,
                  NFUA_SEARCH_RUN_NAMES=os.path.join(TMP, "no-names.toml"))
import catalog   # noqa: E402


def icons():
    cat = catalog.Catalog(W)
    cat.refresh(force=True)
    return {it.name: it.icon for it in cat.items if it.key.startswith("set:page:")}


check.section("P2: each Control Panel item's own icon")
write_list(PAGES)
got = icons()
check(got.get("Power Options") == "nfua-settings-cp-power", "an icon name the hicolor theme has: that name",
      got.get("Power Options"))
check(got.get("Sound") == PIC, "an icon name not installed yet, with an icon_file picture: the picture", got.get("Sound"))
check(got.get("Display") == "nfua-settings", "a page without an icon: the Settings app's own (gear) icon", got.get("Display"))
check(got.get("Ghost Item") == "nfua-settings" and got.get("Odd Item") == "nfua-settings",
      "an icon that is nowhere / not a name: the gear", (got.get("Ghost Item"), got.get("Odd Item")))
check(catalog.page_icon({"icon": "x"}, "gear", known={"x"}) == "x" and catalog.page_icon({}, "gear", known=set()) == "gear",
      "page_icon: the name when known, the fallback when the key is missing")

check.section("an older nfua-settings without the key")
write_list([{k: v for k, v in p.items() if k not in ("icon", "icon_file")} for p in PAGES])
got = icons()
check(got and all(v == "nfua-settings" for v in got.values()), "every entry keeps the gear (as before P2)", got)
os.unlink(os.path.join(DATA, "applications", "nfua-settings.desktop"))
got = icons()
check(got and all(v == "preferences-system" for v in got.values()), "no Settings launcher either: the stock gear", got)

shutil.rmtree(TMP)
sys.exit(check.done())
