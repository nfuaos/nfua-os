#!/usr/bin/env python3
"""The real Explorer window code (offscreen, throwaway HOME) searching through Windows 10 Search.

A sandbox searchd indexes the throwaway home; an Explorer window is created without a display and
its own search path is used (navigate to a search location), as a user's typing would.  Checks
that covered folders are answered from the index, that the rest is crawled, and that Explorer
behaves as before when searchd is gone or the feature is switched off.

    tests/test_explorer_ui.py
"""
import os
import shutil
import sys
import time

import pwd
sys.path.insert(0, os.environ.get("NFUA_COMMON") or os.environ.get("WIN10COMMON") or
                os.path.join(pwd.getpwuid(os.getuid()).pw_dir, "Claude", "nfua-common"))
from nfua_common.testing import offscreen          # no screen, platform forced (the shared harness)
offscreen.setup(app="nfua-search", scale="2", sandbox=False)    # its own sandbox HOME, below
sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
from harness import PROJECT, Check, Sandbox

check = Check()
sb = Sandbox("explorerui", files=3000)
H = sb.home
os.environ.update(HOME=H, XDG_DATA_HOME=H + "/.local/share", XDG_CONFIG_HOME=H + "/.config",
                  XDG_CACHE_HOME=H + "/.cache-explorer",
                  WIN10EXPLORER_CONFIG=sb.root + "/cfg/explorer.json", WIN10EXPLORER_SERVER="w10s-explorerui",
                  NFUA_SEARCH_SOCKET=sb.socket)
sys.path.insert(0, os.path.join(os.path.dirname(PROJECT), "nfua-explorer"))
import json

json.dump({"pins": [H], "view": "details"}, open(sb.root + "/cfg/explorer.json", "w"))
import core
import explorer as X
import widgets as W
from PyQt6.QtWidgets import QApplication, QMenu

# fence: this test only searches; any file job would be a bug
def _no_jobs(self, *a, **k):
    raise RuntimeError("file job in a search test")
core.FileJob.__init__ = _no_jobs
QMenu.exec = lambda self, *a: None
app = QApplication([])
app.setStyle("Fusion")
app.setStyleSheet(W.STYLE)
core.init_async()
cfg = core.load_config()
X.__dict__["CFG"] = cfg
W.THUMB_DIR = sb.root + "/thumbs"


def pump(t=0.3, cond=None):
    e = time.time() + t
    while time.time() < e:
        app.processEvents()
        time.sleep(0.01)
        if cond and cond():
            break


def search(w, base, text, contents=False):
    w.pane.search_contents = contents
    w.navigate(("dir", base))
    pump(0.3)
    w.navigate(("search", base, text))
    t = w.search_thread
    pump(15, lambda: not (w.search_thread and w.search_thread.isRunning()))
    pump(0.4)
    return t, {e.path for e in w.model.rows}


def crawl(base, text, raw=False):
    """What Explorer's own crawl finds; raw=False leaves out what the index excludes on purpose."""
    out = set()
    t = core.SearchThread([base], text, False)
    t.found.connect(lambda b: out.update(e.path for e in b))
    t.run()
    if raw:
        return out
    skip = ("/node_modules", "/__pycache__", "/Games/SomeGame/", "/marked/", "/optout/", ".crdownload", "~$", "/a-pipe",
            "/.cache-explorer")
    return {p for p in out if not any(s in p for s in skip)}


def plain(t):
    return isinstance(t, core.SearchThread) and type(t).__name__ != "IndexSearchThread"


def main():
    try:
        w = X.open_window(cfg, ("dir", H))
        w.resize(1100, 650)
        pump(1)
        check.section("searchd not running")
        t, got = search(w, H, "report")
        check(plain(t) and got == crawl(H, "report", raw=True), "Explorer crawls as before (%d results)" % len(got),
              (type(t).__name__, len(got), len(crawl(H, "report", raw=True))))
        sb.start()

        check.section("indexed folder")
        for q in ("report", "beach", "*.pdf", "звіт"):
            t, got = search(w, H, q)
            exp = crawl(H, q)
            check(type(t).__name__ == "IndexSearchThread", "%r: the window's search thread is the index-backed one" % q,
                  type(t).__name__)
            check(got == exp, "%r: the window lists what the crawl would list (%d)" % (q, len(exp)),
                  "missing %s extra %s" % (sorted(exp - got)[:3], sorted(got - exp)[:3]))
            check(getattr(t, "from_index", 0) == len(got) and not getattr(t, "crawled", None),
                  "%r: all of it came from the index" % q, (getattr(t, "from_index", None), getattr(t, "crawled", None)))
        t, got = search(w, H, "xylophone", contents=True)
        check(any(p.endswith("meeting-notes.md") for p in got) and not t.crawled, "Search in contents: answered from the index")
        t, got = search(w, sb.h("Pictures"), "beach")
        check({os.path.basename(p) for p in got} == {"beach sunset.png", "beach sunrise.png"}, "search inside a sub-folder")

        check.section("folder that is not indexed")
        nm = sb.h("projects", "webapp", "node_modules")
        t, got = search(w, nm, "index")
        check(any(p.endswith("/leftpad/index.js") for p in got) and t.crawled == [nm], "an excluded folder is crawled as before",
              (sorted(got)[:2], getattr(t, "crawled", None)))

        check.section("stop while searching, typing on")
        w.navigate(("search", H, "e"))
        w.navigate(("search", H, "ex"))
        w.navigate(("search", H, "report"))
        pump(15, lambda: not (w.search_thread and w.search_thread.isRunning()))
        pump(0.4)
        check({e.path for e in w.model.rows} == crawl(H, "report"), "three searches in a row: only the last one's results show")
        w.navigate(("dir", H))
        pump(0.5)
        check(len(w.model.rows) > 5 and w.loc[0] == "dir", "leaving the search shows the folder again")

        check.section("switch off / searchd gone")
        cfg["index_search"] = False
        t, got = search(w, H, "report")
        check(plain(t) and got == crawl(H, "report", raw=True), '"index_search": false: plain crawl')
        cfg.pop("index_search")
        sb.stop()
        t, got = search(w, H, "report")
        check(plain(t) and got == crawl(H, "report", raw=True), "searchd stopped: plain crawl again")
        w.close()
        pump(0.5)
    finally:
        sb.cleanup()
        if not check.failed:
            shutil.rmtree(sb.root, ignore_errors=True)
    return check.done()


if __name__ == "__main__":
    rc = main()
    sys.stdout.flush()
    os._exit(rc)
