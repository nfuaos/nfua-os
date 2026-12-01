#!/usr/bin/env python3
"""The Low-RAM memory cap (Part 2 polish, 2026-11-26): setting `memory_cap` (auto / on / off), its
"auto" following NFUA Startup's applied session profile, today's values kept exactly when it is off
(the Full profile, this PC), the capped values reaching every place that holds memory, and what it
saves, measured over a stand-in index in a sandbox HOME.

    tests/memcap_test.py [--files N] [--queries N] [--rounds N]     (tests/all.sh memcap, offscreen)

Sections:
  resolve   memory_cap_state / startup_profile on stand-in NFUA Startup folders (new and old name)
  full      LIMITS' Full column = the constants the code had before the cap; SQLite pragmas, worker
            and pool counts, extractor limit, flyout caches at those values; capped values in force
            with the cap on; config.json itself never changed by the cap
  thispc    this PC's real state, READ ONLY (its search config.json and NFUA Startup's file are read,
            nothing is opened for writing, no service is asked): cap off, every value = today's
  flyout    the flyout's icon / preview caches and its status line under the cap (offscreen Qt)
  pool      idle connection sets kept across a cap change get the new page cache / mapping (reopened)
  reload    searchd + indexer in a sandbox HOME (stand-in NFUA Startup file): the first-ever Low-RAM apply
            (no NFUA Startup folder when searchd started) turns the cap on at once; a lower watch budget
            removes the watches past it, a higher one watches the rest again (kernel watch count read)
  measure   searchd alone over a copy of the sandbox's index, the same query load with the cap off
            and on (auto + a stand-in "low-ram" profile in the sandbox HOME): resident / private
            memory, threads; an index build by the indexer with and without the cap (peak memory)
"""
import copy
import json
import os
import pwd
import random
import shutil
import sqlite3
import sys
import tempfile
import threading
import time
import types

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
from harness import PROJECT, Check, Sandbox  # noqa: E402
from memory import WORDS, copy_db, mem, swap_in  # noqa: E402

sys.path.insert(0, PROJECT)
check = Check()
REAL_HOME = pwd.getpwuid(os.getuid()).pw_dir

# what the code held before the cap existed (db.py, query.py, searchd.py, indexer.py, extract.py,
# flyout.py as of df15c07): the Full profile must keep exactly these
BEFORE = {"pool": 4, "content_workers": 4, "read_cache_kb": 16000, "mmap_mb": 256, "small_cache_kb": 8000,
          "write_cache_kb": 48000, "snippet_cache": 200, "calc_cache": 500, "path_cache": 5000,
          "tool_as_mb": 2048, "thumbs": 80, "icons": 0, "thumb_threads": 2}
BEFORE_SETTINGS = {("watch", "max_watches"): 300000, ("content", "max_text_kb"): 1024, ("content", "max_doc_mb"): 64,
                   ("content", "max_words_kb"): 512, ("content", "pdf_pages"): 400}


def args():
    a = sys.argv[1:]

    def opt(name, default):
        if name in a:
            i = a.index(name)
            v = a[i + 1]
            del a[i:i + 2]
            return type(default)(v)
        return default
    return {"files": opt("--files", 30000), "queries": opt("--queries", 300), "rounds": opt("--rounds", 3),
            "sections": a or ["resolve", "full", "pool", "thispc", "flyout", "reload", "measure"]}


class Env:
    """os.environ changes for one block, undone afterwards (this process only)."""

    def __init__(self, **kw):
        self.kw, self.old = kw, {}

    def __enter__(self):
        for k, v in self.kw.items():
            self.old[k] = os.environ.get(k)
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        return self

    def __exit__(self, *exc):
        for k, v in self.old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def write_json(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(obj if isinstance(obj, str) else json.dumps(obj))


# ------------------------------------------------------------------------------------------- resolve
def resolve(work):
    import config as C
    check.section("resolve")
    xdg = os.path.join(work, "xdg")
    new = os.path.join(xdg, "nfua", "startup", "config.json")
    old = os.path.join(xdg, "autorunstuner", "config.json")
    with Env(XDG_CONFIG_HOME=xdg):
        check(C.startup_config_file() == new, "NFUA Startup's file: ~/.config/nfua/startup/config.json", C.startup_config_file())
        check(C.startup_profile() is None, "no NFUA Startup folder: no profile")
        st = C.memory_cap_state({"memory_cap": "auto"})
        check(st["on"] is False and st["setting"] == "auto", "auto without NFUA Startup: off", st)
        cases = [({"version": 3, "choices": {}}, False, None), ({"profile": "full"}, False, "full"),
                 ({"profile": "headless"}, False, "headless"), ({"profile": "low-ram"}, True, "low-ram"),
                 ({"profile": ["low-ram"]}, False, None), ("{ broken", False, None), ([], False, None)]
        for content, on, prof in cases:
            write_json(new, content)
            st = C.memory_cap_state({"memory_cap": "auto"})
            check(st["on"] is on and st["profile"] == prof, "auto, NFUA Startup's file %r: cap %s"
                  % (str(content)[:30], "on" if on else "off"), st)
        write_json(new, {"profile": "low-ram"})
        for setting, on in (("on", True), ("off", False), ("auto", True), ("bogus", True), (None, True)):
            st = C.memory_cap_state({} if setting is None else {"memory_cap": setting})
            check(st["on"] is on, "memory_cap %r with Low-RAM applied: %s" % (setting, "on" if on else "off"), st)
        write_json(new, {"profile": "full"})
        st = C.memory_cap_state({"memory_cap": "on"})
        check(st["on"] and "memory_cap is on" in st["why"], "memory_cap on with Full applied: on (the setting wins)", st)
        os.unlink(new)
        os.rmdir(os.path.dirname(new))
        write_json(old, {"profile": "low-ram"})
        check(C.startup_config_file() == old and C.startup_profile() == "low-ram",
              "only the old-name folder there: it is read (like Search's own folders)")
        write_json(new, {})
        check(C.startup_config_file() == new and C.startup_profile() is None, "both there: the new folder wins")
        shutil.rmtree(os.path.join(xdg, "autorunstuner"))


# ------------------------------------------------------------------------------------------- full
def full(work):
    import config as C
    import db
    import extract
    import query
    check.section("full")
    check(C.FULL_LIMITS == BEFORE, "Full column of LIMITS = the values the code had before the cap", C.FULL_LIMITS)
    check({k: C.DEFAULTS[s][k] for s, k in C.CAPPED_SETTINGS} == {k: v for (s, k), v in BEFORE_SETTINGS.items()},
          "the defaults the cap lowers are unchanged", {k: C.DEFAULTS[s][k] for s, k in C.CAPPED_SETTINGS})
    check(C.DEFAULTS["memory_cap"] == "auto", "memory_cap defaults to auto")
    check(all(C.CAPPED_LIMITS[k] <= v or (k == "icons" and v == 0) for k, v in BEFORE.items()),
          "every capped value is at most today's", C.CAPPED_LIMITS)
    check(all(v < BEFORE_SETTINGS[k] for k, v in C.CAPPED_SETTINGS.items()), "every capped setting is below today's default")
    # module defaults (a process that never calls configure) = today's values
    check(db.CACHE_KB == {"read": 16000, "write": 48000, "small": 8000} and db.MMAP_BYTES == 268435456,
          "db module defaults = today's pragmas")
    check(extract.TOOL_AS == 2 << 30 and query.CALC_MAX == 500, "extractor limit 2 GB, calculator cache 500 by default")

    xdg = os.path.join(work, "xdg")
    cfg_dir = os.path.join(work, "cfg")
    startup = os.path.join(xdg, "nfua", "startup", "config.json")
    user = {"content": {"max_text_kb": 2048, "max_doc_mb": 8}, "watch": {"max_watches": 5000}, "nightly": ""}
    write_json(os.path.join(cfg_dir, "config.json"), user)
    db_path = os.path.join(work, "pragma.db")
    sqlite3.connect(db_path).execute("CREATE TABLE t(x)").connection.close()

    def pragmas():
        out = {}
        for name, ro, big in (("read", True, True), ("small_ro", True, False), ("write", False, True),
                              ("small_rw", False, False)):
            c = db.connect(db_path, readonly=ro, big_cache=big)
            out[name] = c.execute("PRAGMA cache_size").fetchone()[0]
            if ro:
                out[name + "_mmap"] = c.execute("PRAGMA mmap_size").fetchone()[0]
            c.close()
        return out

    def engine(cfg):
        return query.Engine(cfg, None, None, os.path.join(work, "none.db"), os.path.join(work, "none2.db"))

    with Env(XDG_CONFIG_HOME=xdg):
        for prof, on in (("full", False), (None, False), ("headless", False), ("low-ram", True)):
            if prof is None:
                if os.path.exists(startup):
                    os.unlink(startup)
            else:
                write_json(startup, {"profile": prof})
            cfg = C.Config(os.path.join(cfg_dir, "config.json"))
            raw = json.load(open(cfg.path))
            check(cfg.cap["on"] is on, "profile %s: cap %s" % (prof, "on" if on else "off"), cfg.cap)
            check(raw == user and cfg.user == user, "profile %s: config.json and the user's settings untouched" % prof, raw)
            want = C.CAPPED_LIMITS if on else BEFORE
            check(cfg.limits == want, "profile %s: limits in force = the %s column" % (prof, "capped" if on else "Full"), cfg.limits)
            eff = {"max_text_kb": cfg["content"]["max_text_kb"], "max_doc_mb": cfg["content"]["max_doc_mb"],
                   "max_words_kb": cfg["content"]["max_words_kb"], "pdf_pages": cfg["content"]["pdf_pages"],
                   "max_watches": cfg["watch"]["max_watches"]}
            exp = ({"max_text_kb": 256, "max_doc_mb": 8, "max_words_kb": 128, "pdf_pages": 100, "max_watches": 5000} if on else
                   {"max_text_kb": 2048, "max_doc_mb": 8, "max_words_kb": 512, "pdf_pages": 400, "max_watches": 5000})
            check(eff == exp, "profile %s: settings in force (the smaller of config.json and the cap)" % prof, eff)
            e = engine(cfg)
            got = pragmas()
            exp_p = ({"read": -2000, "read_mmap": 0, "small_ro": -1000, "small_ro_mmap": 0, "write": -8000, "small_rw": -1000}
                     if on else {"read": -16000, "read_mmap": 268435456, "small_ro": -8000, "small_ro_mmap": 0,
                                 "write": -48000, "small_rw": -8000})
            check(got == exp_p, "profile %s: SQLite page cache / mapping of new connections" % prof, got)
            check((e.POOL, e.workers, e.pool._max_workers) == ((1, 1, 1) if on else (4, 4, 4)),
                  "profile %s: idle connection sets / content look-up threads" % prof, (e.POOL, e.workers))
            check(extract.TOOL_AS == ((512 << 20) if on else (2 << 30)) and query.CALC_MAX == (50 if on else 500),
                  "profile %s: extractor address space, calculator answers kept" % prof, (extract.TOOL_AS, query.CALC_MAX))
            e.pool.shutdown(wait=True)
        # switching the setting changes what is in force at once, and back
        write_json(startup, {"profile": "low-ram"})
        cfg = C.Config(os.path.join(cfg_dir, "config.json"))
        cfg.set("memory_cap", "off")
        check(not cfg.cap["on"] and cfg["content"]["max_text_kb"] == 2048 and cfg["watch"]["max_watches"] == 5000
              and cfg.limits == BEFORE, "memory_cap off under Low-RAM: today's values again, no restart", cfg.cap)
        check(json.load(open(cfg.path)) == dict(user, memory_cap="off"), "config.json gets only the key")
        cfg.set("memory_cap", "auto")
        check(cfg.cap["on"] and cfg["content"]["max_text_kb"] == 256, "back to auto: capped again", cfg.cap)
        # an engine re-applies limits after a reload: the pool shrinks, the workers follow
        cfg.set("memory_cap", "off")
        e = engine(cfg)
        check((e.POOL, e.workers) == (4, 4), "an engine built with the cap off: 4 / 4")
        cfg.set("memory_cap", "on")
        e.apply_limits(cfg.limits)
        check((e.POOL, e.workers, e.pool._max_workers) == (1, 1, 1), "apply_limits after the cap is turned on: 1 / 1")
        e.pool.shutdown(wait=True)
        cfg.set("memory_cap", "auto")
        os.unlink(startup)
        db.configure(C.FULL_LIMITS)
        extract.configure(C.FULL_LIMITS)
        query.CALC_MAX = 500


# ------------------------------------------------------------------------------------------- pool
def pool(work):
    """Wave B1 G9: apply_limits kept the first idle set(s) as they were, so under a cap turned on while
    searchd runs the set it kept still mapped 256 MB of index.db with a 16 MB page cache."""
    import config as C
    import db
    import query
    check.section("pool (idle connection sets across a cap change)")
    idx, con = os.path.join(work, "pool-index.db"), os.path.join(work, "pool-content.db")
    db.open_index(idx).close()
    db.open_content(con).close()
    cfg = types.SimpleNamespace(limits=C.FULL_LIMITS)
    e = query.Engine(cfg, None, None, idx, con)

    def held(cn):
        return (cn.idx.execute("PRAGMA mmap_size").fetchone()[0], cn.idx.execute("PRAGMA cache_size").fetchone()[0])
    sets = []
    for _ in range(3):                         # three requests at once, then all idle: three sets in the pool
        cn = query._Conn()
        e.tl.cn = cn
        e.conn()
        sets.append(cn)
    for cn in sets:
        e.tl.cn = cn
        e.release()
    check(len(e._pool) == 3 and all(held(cn) == (268435456, -16000) for cn in e._pool),
          "cap off: 3 idle sets, each with today's 256 MB mapping / 16 MB cache", [held(cn) for cn in e._pool])
    e.apply_limits(C.CAPPED_LIMITS)
    check(len(e._pool) == 0 and all(cn.idx is None for cn in sets),
          "cap turned on: every idle set made with the old values is closed (none kept with them)",
          [(cn.idx is not None) for cn in sets])
    e.conn()
    got = held(e.tl.cn)
    check(got == (0, -2000), "... the next request opens with the capped values (no mapping, 2 MB cache)", got)
    e.release()
    check(len(e._pool) == 1, "... and that set is kept (capped pool = 1)", len(e._pool))
    kept = e._pool[0]
    e.apply_limits(C.CAPPED_LIMITS)            # a settings reload that changes nothing
    check(e._pool == [kept] and kept.idx is not None, "a reload with the same limits keeps the idle set open")
    e.apply_limits(C.FULL_LIMITS)
    check(not e._pool and kept.idx is None, "cap turned off again: the capped set is closed")
    e.conn()
    check(held(e.tl.cn) == (268435456, -16000), "... the next one has today's values again", held(e.tl.cn))
    # a set busy in a request while the cap changes goes back to the pool only with the new values
    busy = e.tl.cn
    e.apply_limits(C.CAPPED_LIMITS)
    e.release()
    check(busy.idx is None and not e._pool, "a set in use during the change is closed when its request ends")
    e.pool.shutdown(wait=True)
    db.configure(C.FULL_LIMITS)


# ------------------------------------------------------------------------------------------- thispc
def thispc():
    """This PC's real files, read only: the cap is off and every value is today's."""
    import config as C
    check.section("thispc (read only)")
    real_startup = os.path.join(REAL_HOME, ".config", "nfua", "startup", "config.json")
    if not os.path.exists(real_startup):
        real_startup = os.path.join(REAL_HOME, ".config", "autorunstuner", "config.json")
    prof = C.startup_profile(real_startup)
    check(prof in (None, "full"), "this PC: NFUA Startup has applied no profile or Full", prof)
    real_cfg = os.path.join(REAL_HOME, ".config", "nfua", "search", "config.json")
    real_cfg = real_cfg if os.path.exists(real_cfg) else None
    user = {}
    if real_cfg:
        with open(real_cfg, encoding="utf-8") as f:       # read only: never C.Config(real path) (it keeps a copy)
            user = json.load(f)
    check(user.get("memory_cap", "auto") == "auto", "this PC's search config.json does not set memory_cap", user.get("memory_cap"))
    data = C._merge(copy.deepcopy(C.DEFAULTS), copy.deepcopy(user))
    before = copy.deepcopy(data)
    st = C.memory_cap_state(data, profile=prof)
    check(st["on"] is False, "this PC (Full): the cap is off", st)
    c = C.Config.__new__(C.Config)                       # the cap step alone, on this PC's settings (no file access)
    c.data, c.user = data, user
    with Env(XDG_CONFIG_HOME=os.path.join(REAL_HOME, ".config"), HOME=REAL_HOME):
        c._cap()
    check(c.cap["on"] is False and c.limits == BEFORE, "this PC: every limit in force = today's value", c.limits)
    check(c.data == before, "this PC: no setting in force changes (watches %s, text %s KB, documents %s MB)"
          % (c.data["watch"]["max_watches"], c.data["content"]["max_text_kb"], c.data["content"]["max_doc_mb"]))
    # Wave B1 G9 changes, on this PC's values (stand-in objects, nothing real touched): a reload with
    # the Full budget removes no watch, and the Full limits reopen no connection
    import indexer
    import inotify as ino
    import query
    budget = min(int(c.data["watch"]["max_watches"]), int(ino.kernel_limit() * 0.8))
    fake = types.SimpleNamespace(watch_budget=budget, wd2dir={i: i for i in range(1, 15930)}, dir2wd={},
                                 watch_full=False, unwatched_ids=indexer.IdSet(), inotify=None, roots={},
                                 poll_unwatched_at=0.0)
    fake.dir2wd = dict(fake.wd2dir)
    indexer.Indexer.fit_watches(fake, budget)
    check(len(fake.wd2dir) == 15929 and not fake.watch_full and len(fake.unwatched_ids) == 0,
          "this PC: a settings reload with its budget (%d) keeps all 15 929 watches" % budget,
          (len(fake.wd2dir), fake.watch_full))
    ids = indexer.IdSet()
    for i in (5, 5, 9, 70000, 3):
        ids.add(i)
    ids.discard(9)
    ids.discard(12345678)
    check(len(ids) == 3 and 5 in ids and 70000 in ids and 9 not in ids and len(ids.bits) < 16 * 1024,
          "the unwatched-folder set counts each id once, a bit per id", (len(ids), len(ids.bits)))
    e = types.SimpleNamespace(_dbkey=None, gen=0, _pool=[], _pool_lock=threading.Lock(), workers=4, pool=None,
                              _close=lambda cn: None, POOL=4)
    e._dbkey = tuple(C.FULL_LIMITS[k] for k in ("read_cache_kb", "small_cache_kb", "mmap_mb"))
    e.pool = types.SimpleNamespace(shutdown=lambda wait=False: None)
    query.Engine.apply_limits(e, c.limits)
    check(e.gen == 0 and e.POOL == 4, "this PC: a reload with its limits reopens no connection, keeps 4 sets", (e.gen, e.POOL))
    import db
    import extract
    db.configure(C.FULL_LIMITS)
    extract.configure(C.FULL_LIMITS)
    query.CALC_MAX = 500


# ------------------------------------------------------------------------------------------- flyout
def flyout_caches(work):
    import config as C
    check.section("flyout (offscreen)")
    if os.environ.get("QT_QPA_PLATFORM") != "offscreen" or os.environ.get("DISPLAY"):
        check(False, "the flyout section runs offscreen only (tests/all.sh memcap)")
        return
    from PyQt6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])  # noqa: F841
    import flyout
    for lim, name in ((None, "Full (no limits passed)"), (C.FULL_LIMITS, "Full"), (C.CAPPED_LIMITS, "capped")):
        ic = flyout.Icons(lim)
        on = lim is C.CAPPED_LIMITS
        check((ic.pool.maxThreadCount(), ic.max_thumbs, ic.max_icons) == ((1, 8, 200) if on else (2, 80, 0)),
              "%s: preview threads / previews kept / icons kept" % name, (ic.pool.maxThreadCount(), ic.max_thumbs, ic.max_icons))
        for size in range(1, 301):
            ic.get({"type": "calc"}, size, 1.0)
        check(len(ic.cache) <= 200 if on else len(ic.cache) == 300,
              "%s: icon pictures kept after 300 different ones: %d" % (name, len(ic.cache)), len(ic.cache))
        for i in range(100):
            ic._thumb_done("/x/%d.jpg" % i, None)
        check(len(ic.thumbs) <= (9 if on else 81), "%s: previews kept after 100: %d" % (name, len(ic.thumbs)))
    import types
    for cap_on, svc_on, want in ((False, None, ""), (True, None, " • memory cap on"), (False, True, " • memory cap on")):
        ns = types.SimpleNamespace(cfg=types.SimpleNamespace(cap={"on": cap_on}),
                                   status={"indexer": {"state": "idle", "entries": 1234},
                                           **({"memory_cap": {"on": svc_on}} if svc_on is not None else {})})
        ns._index_text = lambda ns=ns: flyout.Flyout._index_text(ns)
        txt = flyout.Flyout._status_text(ns)
        base = ns._index_text()
        check(base.startswith("Indexing complete • 1") and txt == base + want, "flyout status line, cap %s / service %s: %r" % (cap_on, svc_on, txt))
    # the Search settings window's counts: the memory cap line stays when the watch budget is used up too
    # (Wave B1 G9: `extra =` replaced it), and the heading is NFUA OS's own
    import settings

    class Label:
        def __init__(self):
            self.t = ""

        def setText(self, t):
            self.t = t

        def setEnabled(self, _):
            pass

        def hasFocus(self):
            return True
    w = types.SimpleNamespace(cfg=types.SimpleNamespace(changed_on_disk=lambda: False), editors={}, state=Label(),
                              counts=Label(), b_pause=Label(), b_rescan=Label(), b_rebuild=Label(), locs=Label())
    for cap_on, full in ((True, True), (True, False), (False, True), (False, False)):
        st = {"indexer": {"state": "idle", "watches": 20000, "watch_full": full, "unwatched": 4321},
              "stats": {"entries": 99}, "memory_cap": {"on": cap_on, "why": "stand-in", "watch_budget": 20000}}
        old_call = settings.client.call
        settings.client.call = lambda *a, st=st, **k: st
        try:
            settings.Settings.poll(w)
        finally:
            settings.client.call = old_call
        t = w.counts.t
        check(("Memory cap on (stand-in)" in t) is cap_on and (settings.num(4321) + " more are re-checked" in t) is full,
              "settings window counts, cap %s / watch budget used up %s: both lines as they apply" % (cap_on, full), t)
    sw = settings.Settings()
    from PyQt6.QtWidgets import QLabel
    h1 = [lb.text() for lb in sw.findChildren(QLabel) if lb.objectName() == "h1"]
    check(h1 == ["NFUA Search"], "the settings window's heading is \"NFUA Search\"", h1)
    texts = " ".join(lb.text() for lb in sw.findChildren(QLabel)) + sw.windowTitle()
    check("Windows" not in texts, "... and no label of the window names another system", texts[:200])
    sw.close()
    sw.deleteLater()
    # the admin confirmation: own words, No by default
    box = flyout.admin_box({"name": "Stand-in app", "argv": ["/usr/bin/true", "--flag"]})
    words = " ".join((box.windowTitle(), box.text(), box.informativeText()))
    check(box.windowTitle() == "Run as administrator" and "User Account Control" not in words and
          "Do you want to allow this app" not in words and "Stand-in app" in words and "/usr/bin/true --flag" in words,
          "the Run as administrator question has NFUA OS's own words and names the app and command", words)
    from PyQt6.QtWidgets import QMessageBox
    check(box.defaultButton() is box.button(QMessageBox.StandardButton.No), "... No is the default")
    box.deleteLater()


# ------------------------------------------------------------------------------------------- reload
def kernel_watches(pid):
    """Inotify watches the process really holds (the kernel's fdinfo lines), or None."""
    n = 0
    try:
        for fd in os.listdir("/proc/%d/fdinfo" % pid):
            try:
                with open("/proc/%d/fdinfo/%s" % (pid, fd)) as f:
                    n += sum(1 for ln in f if ln.startswith("inotify wd:"))
            except OSError:
                pass
    except OSError:
        return None
    return n


def reload_live():
    """searchd + indexer over a small sandbox: what a settings reload / a profile applied does at once."""
    check.section("reload (sandbox HOME, stand-in NFUA Startup file)")
    sb = Sandbox("memcap-reload", files=3000)
    startup = sb.h(".config", "nfua", "startup", "config.json")
    try:
        check(not os.path.exists(os.path.dirname(startup)) and not os.path.exists(sb.h(".config", "nfua")),
              "the sandbox HOME has no NFUA Startup folder (as on a machine where no profile was ever applied)")
        sb.start(wait=True, timeout=300)

        def until(fn, timeout=20):
            t0 = time.time()
            while time.time() - t0 < timeout:
                st = sb.status()
                if fn(st):
                    return st
                time.sleep(0.2)
            return sb.status()
        st = sb.status()
        ix = st.get("indexer") or {}
        ipid, w0 = ix.get("pid"), ix.get("watches") or 0
        check(not (st.get("memory_cap") or {}).get("on") and ix.get("memory_cap") is False and w0 > 60
              and not ix.get("watch_full"), "start: cap off, %d folders watched, budget not used up" % w0, ix.get("watches"))
        check(kernel_watches(ipid) == w0, "... the kernel holds the same number of watches", (kernel_watches(ipid), w0))

        # a lower budget: the watches past it go at once
        sb.config["watch"] = {"max_watches": 40}
        sb.write_config()
        st = until(lambda s: (s.get("indexer") or {}).get("watch_budget") == 40 and (s.get("indexer") or {}).get("watches") == 40)
        ix = st.get("indexer") or {}
        check(ix.get("watches") == 40 and ix.get("watch_full") and ix.get("unwatched", 0) >= w0 - 40,
              "watch.max_watches 40 while running: 40 watches kept, the rest removed and counted as unwatched",
              (ix.get("watches"), ix.get("watch_full"), ix.get("unwatched")))
        check(kernel_watches(ipid) == 40, "... the kernel holds 40 watches now (were %d)" % w0, kernel_watches(ipid))
        # a higher budget again: the rest are watched again without a restart
        sb.config.pop("watch")
        sb.write_config()
        st = until(lambda s: (s.get("indexer") or {}).get("watches") == w0 and not (s.get("indexer") or {}).get("watch_full"), 60)
        ix = st.get("indexer") or {}
        check(ix.get("watches") == w0 and not ix.get("watch_full") and ix.get("unwatched") == 0 and ix.get("pid") == ipid,
              "budget back to the default: all %d folders watched again, not \"full\" any more, same indexer" % w0,
              (ix.get("watches"), ix.get("watch_full"), ix.get("unwatched"), ix.get("pid"), ipid))
        check(kernel_watches(ipid) == w0, "... the kernel holds them all again", kernel_watches(ipid))
        new = sb.h("Documents", "made-after-rewatch.txt")
        with open(new, "w") as f:
            f.write("x")
        t0 = time.time()
        while time.time() - t0 < 10 and "made-after-rewatch.txt" not in sb.names("made-after-rewatch"):
            time.sleep(0.2)
        check("made-after-rewatch.txt" in sb.names("made-after-rewatch"), "... and a new file there is found live")

        # the first-ever Low-RAM apply: NFUA Startup creates its folder and writes the profile (stand-in)
        os.makedirs(os.path.dirname(startup))
        tmp = startup + ".tmp"
        with open(tmp, "w") as f:
            json.dump({"version": 3, "profile": "low-ram"}, f)
        os.replace(tmp, startup)
        st = until(lambda s: (s.get("memory_cap") or {}).get("on") and (s.get("indexer") or {}).get("memory_cap") is True, 15)
        check((st.get("memory_cap") or {}).get("on") and (st.get("memory_cap") or {}).get("profile") == "low-ram",
              "the first-ever Low-RAM apply turns searchd's cap on at once (no restart)", st.get("memory_cap"))
        check((st.get("indexer") or {}).get("memory_cap") is True and (st.get("indexer") or {}).get("watch_budget") <= 20000,
              "... and the indexer's (budget %s)" % (st.get("indexer") or {}).get("watch_budget"), st.get("indexer"))
        # undone (NFUA Startup drops the key): off again
        with open(tmp, "w") as f:
            json.dump({"version": 3}, f)
        os.replace(tmp, startup)
        st = until(lambda s: (s.get("memory_cap") or {}).get("on") is False and (s.get("indexer") or {}).get("memory_cap") is False, 15)
        check((st.get("memory_cap") or {}).get("on") is False and (st.get("indexer") or {}).get("memory_cap") is False,
              "the profile undone: the cap is off again in both", st.get("memory_cap"))
        # a budget used up from the start (the scan ran out of it), then raised while running; compared with
        # what a start over the built index watches (its light catch-up; the first build also watched a few
        # folders that only a full scan walks)
        sb.stop()
        sb.start(wait=True, timeout=300)
        w0 = (sb.status().get("indexer") or {}).get("watches") or 0
        sb.stop()
        sb.config["watch"] = {"max_watches": 40}
        sb.write_config()
        sb.start(wait=True, timeout=300)
        ix = sb.status().get("indexer") or {}
        ipid = ix.get("pid")
        check(ix.get("watches") == 40 and ix.get("watch_full"), "restarted with a budget of 40: used up at the start",
              (ix.get("watches"), ix.get("watch_full")))
        u0 = ix.get("unwatched")
        check(u0 == w0 - 40, "... every other folder counted once as unwatched (%s = %d - 40)" % (u0, w0), (u0, w0))
        # the 15-minute re-check of unwatched folders = a light scan of every location: the same folders
        # are visited again, the count must not grow (Wave B2: before, every visit added one)
        for _round in range(2):
            sb.call("rescan", deep=False)
            time.sleep(0.5)
            sb.wait_idle(120)
        ix = sb.status().get("indexer") or {}
        check(ix.get("unwatched") == u0 and ix.get("watches") == 40,
              "two light re-checks later: still %s unwatched folders (each counted once), 40 watches" % u0,
              (ix.get("unwatched"), u0, ix.get("watches")))
        mk = sb.h("Documents", "new-unwatched-folder")
        os.makedirs(mk)
        sb.call("rescan", deep=False)
        time.sleep(0.5)
        sb.wait_idle(120)
        check((sb.status().get("indexer") or {}).get("unwatched") == u0 + 1, "a new folder found by the re-check: one more",
              (sb.status().get("indexer") or {}).get("unwatched"))
        os.rmdir(mk)
        sb.call("rescan", deep=False)
        time.sleep(0.5)
        sb.wait_idle(120)
        check((sb.status().get("indexer") or {}).get("unwatched") == u0, "... and one less once it is deleted",
              (sb.status().get("indexer") or {}).get("unwatched"))
        sb.config.pop("watch")
        sb.write_config()
        st = until(lambda s: (s.get("indexer") or {}).get("watches") == w0 and not (s.get("indexer") or {}).get("watch_full"), 60)
        ix = st.get("indexer") or {}
        check(ix.get("watches") == w0 and not ix.get("watch_full") and ix.get("unwatched") == 0,
              "... budget raised while running: all %d folders watched again (it stayed \"full\" until a restart)" % w0,
              (ix.get("watches"), ix.get("watch_full"), ix.get("unwatched")))
        check(kernel_watches(ipid) == w0, "... the kernel holds them all", kernel_watches(ipid))
    finally:
        sb.cleanup()
        if not check.failed:
            shutil.rmtree(sb.root, ignore_errors=True)


# ------------------------------------------------------------------------------------------- measure
def measure(o):
    check.section("measure (stand-in index, sandbox HOME)")
    import client as CL
    sb = Sandbox("memcap", files=o["files"])
    cache, seed = sb.p("cache"), sb.p("seed")
    startup = sb.h(".config", "nfua", "startup", "config.json")
    rows = {}
    try:
        def build(label):
            for name in os.listdir(cache):
                os.unlink(os.path.join(cache, name))
            t0 = time.time()
            sb.start(wait=False)
            ipid = None
            peak = {"VmHWM": 0}
            ok = False
            while time.time() - t0 < 900:
                st = sb.status()
                ix = st.get("indexer") or {}
                ipid = ix.get("pid") or ipid
                if ipid:
                    try:
                        with open("/proc/%d/status" % ipid) as f:
                            for line in f:
                                if line.startswith("VmHWM:"):
                                    peak["VmHWM"] = max(peak["VmHWM"], int(line.split()[1]))
                    except OSError:
                        pass
                busy = ix.get("state") != "idle" or ix.get("jobs") or ix.get("pending_content") or not ix.get("roots")
                if not busy and ix.get("roots") and all(r["state"] == "complete" for r in ix["roots"] if r["online"]):
                    ok = True
                    break
                time.sleep(0.3)
            st = sb.status()
            took = time.time() - t0
            sb.stop()
            check(ok, "%s: the index is built" % label, (st.get("indexer") or {}).get("state"))
            return st, peak["VmHWM"], took

        # ---- an index build: the indexer's peak memory, cap off (a stand-in "full" record, so both
        # builds see the same files) then on
        write_json(startup, {"version": 3, "profile": "full"})
        st_full, hwm_full, t_full = build("build, cap off")
        check(not st_full.get("memory_cap", {}).get("on") and st_full["indexer"].get("memory_cap") is False,
              "cap off: searchd and the indexer say so", st_full.get("memory_cap"))
        os.makedirs(seed, exist_ok=True)
        for name in ("index.db", "content.db"):
            os.replace(copy_db(os.path.join(cache, name), os.path.join(seed, name)), os.path.join(seed, name))
        write_json(startup, {"version": 3, "profile": "low-ram"})      # NFUA Startup's record, stand-in
        st_cap, hwm_cap, t_cap = build("build, cap on (auto, Low-RAM profile)")
        mc = st_cap.get("memory_cap") or {}
        check(mc.get("on") and mc.get("setting") == "auto" and mc.get("profile") == "low-ram",
              "cap on: searchd's status says so, and why", mc)
        check(st_cap["indexer"].get("memory_cap") is True and st_cap["indexer"]["watch_budget"] <= 20000,
              "cap on: the indexer says so; watch budget at most 20 000", (st_cap["indexer"].get("memory_cap"),
                                                                            st_cap["indexer"]["watch_budget"]))
        check(st_cap["stats"]["entries"] == st_full["stats"]["entries"],
              "cap on: the same entries are indexed (%d)" % st_full["stats"]["entries"],
              (st_cap["stats"]["entries"], st_full["stats"]["entries"]))
        rows["indexer peak (VmHWM) during a build"] = (hwm_full / 1024, hwm_cap / 1024)
        rows["build time (s)"] = (t_full, t_cap)

        # ---- searchd alone over the same copy, the same query load
        def load(label):
            swap_in(seed, cache)
            env0 = sb.env

            def env(**kw):
                e = env0(**kw)
                e["NFUA_SEARCH_NO_INDEXER"] = "1"
                return e
            sb.env = env
            sb.start(wait=False)
            pid = sb.proc.pid
            rnd = random.Random(11)
            seq = []
            for _ in range(o["queries"] * o["rounds"]):
                w = rnd.choice(WORDS)
                seq.append(w[:rnd.randint(1, len(w))] if rnd.random() < 0.3 else w)
            residents = [CL.Client(sb.socket, timeout=30) for _ in range(4)]
            answers = {}

            def burst(part, c):
                for i, q in enumerate(part):
                    if i % 3 == 0:
                        s = CL.Client(sb.socket, timeout=30)
                        s.request("search", q=q)
                        s.close()
                    else:
                        c.request("search", q=q)
            for r in range(o["rounds"]):
                chunk = seq[r * o["queries"]:(r + 1) * o["queries"]]
                ts = [threading.Thread(target=burst, args=(chunk[i::4], residents[i])) for i in range(4)]
                for t in ts:
                    t.start()
                for t in ts:
                    t.join()
            for q in ("report", "annual report", "photo", "invoice", "reprot", "beach", "settings", "звіт"):
                r = residents[0].request("search", q=q, flat=True, limit=20) or {}
                # name matches only: words found inside files come from a look-up with a 4 ms deadline,
                # so which of them make the list depends on timing (also between two runs with the cap off)
                answers[q] = [i.get("path") or i.get("name") for i in r.get("items") or [] if i.get("match") != "content"]
            m = mem(pid)
            with open("/proc/%d/status" % pid) as f:
                hwm = next(int(ln.split()[1]) for ln in f if ln.startswith("VmHWM:"))
            st = sb.call("status") or {}
            for c in residents:
                c.close()
            sb.stop()
            sb.env = env0
            return m, hwm, st, answers

        write_json(startup, {"version": 3, "profile": "full"})
        m_full, h_full, s_full, a_full = load("cap off")
        write_json(startup, {"version": 3, "profile": "low-ram"})
        m_cap, h_cap, s_cap, a_cap = load("cap on")
        check(not (s_full.get("memory_cap") or {}).get("on") and (s_cap.get("memory_cap") or {}).get("on"),
              "searchd alone: cap off / on as the profile says")
        check(a_full == a_cap and sum(map(len, a_full.values())) > 20, "the same name matches with the cap on (8 searches)",
              [(q, len(a_full[q]), len(a_cap.get(q) or []), [os.path.basename(x) for x in a_full[q] if x not in a_cap.get(q, [])],
                [os.path.basename(x) for x in a_cap.get(q, []) if x not in a_full[q]]) for q in a_full if a_full[q] != a_cap.get(q)])
        rows["searchd resident (VmRSS) after the load"] = (m_full["VmRSS"] / 1024, m_cap["VmRSS"] / 1024)
        rows["searchd private (RssAnon)"] = (m_full["RssAnon"] / 1024, m_cap["RssAnon"] / 1024)
        rows["searchd mapped files (RssFile)"] = (m_full["RssFile"] / 1024, m_cap["RssFile"] / 1024)
        rows["searchd peak resident (VmHWM)"] = (h_full / 1024, h_cap / 1024)
        rows["searchd threads"] = (m_full["Threads"], m_cap["Threads"])
        check(m_cap["VmRSS"] < m_full["VmRSS"], "searchd resident memory is lower with the cap",
              (m_full["VmRSS"], m_cap["VmRSS"]))
        check(h_cap < h_full, "searchd peak resident memory is lower with the cap", (h_full, h_cap))
        check(m_cap["Threads"] < m_full["Threads"], "searchd runs fewer threads with the cap",
              (m_full["Threads"], m_cap["Threads"]))
        # the indexer's caches only fill as far as the index is big: on a small stand-in the two builds are
        # within noise, so this only says "never more" (the README has the numbers of a big one)
        check(hwm_cap <= hwm_full + 2048, "the indexer's peak memory during a build is not higher with the cap",
              (hwm_full, hwm_cap))
        idx_mb = os.path.getsize(os.path.join(seed, "index.db")) / 1e6
        con_mb = os.path.getsize(os.path.join(seed, "content.db")) / 1e6
        print("\nstand-in index: %d entries, index.db %.1f MB, content.db %.1f MB; %d x %d queries from 4 resident "
              "and short clients" % (st_full["stats"]["entries"], idx_mb, con_mb, o["rounds"], o["queries"]))
        print("%-42s %10s %10s" % ("", "cap off", "cap on"))
        for k, (a, b) in rows.items():
            print("%-42s %10.1f %10.1f" % (k, a, b) if isinstance(a, float) else "%-42s %10d %10d" % (k, a, b))
    finally:
        sb.cleanup()
        if not check.failed:
            shutil.rmtree(sb.root, ignore_errors=True)


def main():
    o = args()
    work = tempfile.mkdtemp(prefix="nfua-search-memcap.")
    try:
        with Env(NFUA_SEARCH_CONFIG_DIR=os.path.join(work, "cfg"), NFUA_SEARCH_CACHE_DIR=os.path.join(work, "cache"),
                 NFUA_SEARCH_DATA_DIR=os.path.join(work, "data"), NFUA_SEARCH_RUNTIME_DIR=work,
                 NFUA_SEARCH_FENCE=work, NFUA_SEARCH_LOG=os.path.join(work, "log.txt")):
            if "resolve" in o["sections"]:
                resolve(work)
            if "full" in o["sections"]:
                full(work)
            if "pool" in o["sections"]:
                pool(work)
            if "flyout" in o["sections"]:
                flyout_caches(work)
        if "thispc" in o["sections"]:
            thispc()
        if "reload" in o["sections"]:
            reload_live()
        if "measure" in o["sections"]:
            measure(o)
    finally:
        if work.startswith(os.path.join(tempfile.gettempdir(), "nfua-search-memcap.")):
            shutil.rmtree(work, ignore_errors=True)
    return check.done()


if __name__ == "__main__":
    import libpath  # noqa: F401
    from nfua_common import testing
    testing.qt_exit(main())
