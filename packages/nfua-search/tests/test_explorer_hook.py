#!/usr/bin/env python3
"""The Explorer adapter (explorer_hook.py) against a sandbox searchd.  Explorer's own files are
only imported (core.SearchThread / core.make_entry), never changed; no window is created.

    tests/test_explorer_hook.py
"""
import os
import shutil
import sys
import time

import pwd
sys.path.insert(0, os.environ.get("NFUA_COMMON") or os.environ.get("WIN10COMMON") or
                os.path.join(pwd.getpwuid(os.getuid()).pw_dir, "Claude", "nfua-common"))
from nfua_common import testing                    # no screen, platform forced (the shared harness)
from nfua_common.testing import offscreen          # no screen, platform forced (the shared harness)
offscreen.setup(app="nfua-search", scale=None, sandbox=False)   # its own sandbox: harness.Sandbox
sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
from harness import PROJECT, Check, Sandbox

check = Check()


def main():
    sb = Sandbox("explorerhook", files=4000)
    os.environ["WIN10EXPLORER_CONFIG"] = os.path.join(sb.root, "cfg", "explorer.json")
    os.environ["NFUA_SEARCH_SOCKET"] = sb.socket
    from PyQt6.QtCore import QCoreApplication
    app = QCoreApplication([])
    sys.path.append(os.path.join(os.path.dirname(PROJECT), "nfua-explorer"))
    sys.path.insert(0, PROJECT)
    import core
    import explorer_hook

    def run(thread):
        got = []
        thread.found.connect(lambda batch: got.extend(e.path for e in batch))
        t0 = time.perf_counter()
        thread.run()                      # in this thread: results arrive through direct connections
        return set(got), len(got), time.perf_counter() - t0

    def crawl(roots, q, hidden=False):
        return run(core.SearchThread(roots, q, hidden))

    def indexed(roots, q, hidden=False):
        t = explorer_hook.wrap(core.SearchThread(roots, q, hidden), core)
        s, n, dt = run(t)
        return s, n, dt, t

    try:
        check.section("searchd not running")
        t = explorer_hook.wrap(core.SearchThread([sb.home], "report", False), core)
        check(type(t) is core.SearchThread, "without searchd Explorer keeps its own crawl thread")
        sb.start()

        check.section("covered folders")
        home = sb.home
        for q in ("report", "beach", "ort", "*.pdf", "звіт", "img_20*", "a"):
            c, cn, cdt = crawl([home], q)
            # the crawl also walks folders the index leaves out on purpose (node_modules, .git, caches...)
            skip = ("/node_modules", "/__pycache__", "/Games/SomeGame/", "/marked/", "/optout/", ".crdownload", "~$",
                    "/a-pipe")
            c = {p for p in c if not any(s in p for s in skip)}
            i, n, idt, t = indexed([home], q)
            check(i == c, "%r: the index gives what the crawl gives (%d results; crawl %.0f ms, index %.0f ms)" % (
                q, len(c), cdt * 1000, idt * 1000), "missing %s extra %s" % (sorted(c - i)[:3], sorted(i - c)[:3]))
            check(n == len(i), "%r: no result is reported twice" % q, (n, len(i)))
            check(t.from_index == n and not t.crawled, "%r: answered by the index alone" % q, (t.from_index, t.crawled))
        i, n, dt, t = indexed([home], "notes", hidden=True)
        check(any(p.endswith("/.hidden-notes.txt") for p in i), "hidden files on: found")
        i, n, dt, t = indexed([home], "notes", hidden=False)
        check(not any(p.endswith("/.hidden-notes.txt") for p in i), "hidden files off: not found")
        i, n, dt, t = indexed([sb.h("Pictures")], "beach")
        check({os.path.basename(p) for p in i} == {"beach sunset.png", "beach sunrise.png"}, "search inside a sub-folder")

        check.section("not covered -> the old crawl")
        nm = sb.h("projects", "webapp", "node_modules")
        i, n, dt, t = indexed([nm], "index")
        check(any(p.endswith("/leftpad/index.js") for p in i) and t.crawled == [nm] and t.from_index == 0,
              "an excluded folder is crawled as before", (sorted(i)[:2], t.crawled))
        outside = sb.p("cfg")
        i, n, dt, t = indexed([outside], "config")
        check(any(p.endswith("config.json") for p in i) and t.crawled == [outside], "a folder outside every location is crawled")
        i, n, dt, t = indexed([sb.h("Pictures"), nm], "e")
        check(t.crawled == [nm] and t.from_index > 0 and any("/leftpad/" in p for p in i) and
              any("/Pictures/" in p for p in i), "several folders at once: indexed ones from the index, the rest crawled")

        check.section("stop / limits")
        t = explorer_hook.wrap(core.SearchThread([home], "e", False), core)
        t.stop = True
        s, n, dt = run(t)
        check(n == 0 and t._inner.stop, "a stopped search returns nothing and stops the inner crawl too")
        os.unlink(sb.h("Pictures", "Summer Trip", "beach sunset.png"))
        i, n, dt, t = indexed([sb.h("Pictures")], "beach")
        check(not any(p.endswith("beach sunset.png") for p in i), "a file deleted a moment ago is not listed")

        check.section("contents")
        class Cont(core.SearchThread):
            contents = True
        th = Cont([home], "xylophone", False)
        t = explorer_hook.wrap(th, core)
        s, n, dt = run(t)
        check(any(p.endswith("meeting-notes.md") for p in s) and not t.crawled, "content search answered from the index")
        sb.config["content"] = {"enabled": False}
        sb.write_config()
        time.sleep(3)
        sb.wait_idle(60)
        th = Cont([home], "xylophone", False)
        t = explorer_hook.wrap(th, core)
        s, n, dt = run(t)
        check(t.crawled == [home], "content indexing off: the content search is left to Explorer's own crawl")

        check.section("searchd stops mid-session")
        sb.stop()
        i, n, dt, t = indexed([home], "report")
        c, cn, cdt = crawl([home], "report")
        check(i == c and type(t) is core.SearchThread, "searchd gone: plain crawl again, same results as ever")
    finally:
        sb.cleanup()
        if not check.failed:
            shutil.rmtree(sb.root, ignore_errors=True)
    return check.done()


if __name__ == "__main__":
    testing.qt_exit(main())
