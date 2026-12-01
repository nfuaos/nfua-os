#!/usr/bin/env python3
"""Unit + offscreen Qt UI tests for Wave D2 (PSS memory, alttab match, clean hotkeys, UI overhaul, and gates).

Runs cleanly under QT_QPA_PLATFORM=offscreen with no real session mutations (stand-in procfs & mock engine)."""
import os
import shutil
import sys
import tempfile
import time

os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["NFUA_HARNESS"] = "offscreen"
os.environ.pop("DISPLAY", None)
os.environ.pop("QT_SCREEN_SCALE_FACTORS", None)
os.environ.pop("SESSION_MANAGER", None)

HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

import catalog  # noqa: E402
import engine  # noqa: E402
import profiles  # noqa: E402
from nfua_common import automation  # noqa: E402
from nfua_common.testing import qt_exit  # noqa: E402
from nfua_common.testing.check import Checks  # noqa: E402

t = Checks("ui_overhaul")

tmp = tempfile.mkdtemp(prefix="nfua-startup-d2-")
try:
    # ========================================================================== 1. PSS parsing (smaps_rollup + fallbacks)
    proc = os.path.join(tmp, "proc")
    for pid in ("101", "102", "103", "104"):
        os.makedirs(os.path.join(proc, pid))
    with open(os.path.join(proc, "uptime"), "w") as f:
        f.write("1000.00 500.00\n")
    stat_line = "101 (python3) S 1 101 101 0 -1 0 0 0 0 0 150 50 0 0 20 0 1 0 100 0 0\n"
    for pid in ("101", "102", "103", "104"):
        with open(os.path.join(proc, pid, "stat"), "w") as f:
            f.write(stat_line)

    # PID 101: readable smaps_rollup (PSS = 12340 kB, RSS = 88000 kB)
    with open(os.path.join(proc, "101", "smaps_rollup"), "w") as f:
        f.write("0000-1000 ---p 00000000 00:00 0 [rollup]\nRss:               88000 kB\nPss:               12340 kB\nSwapPss:               0 kB\n")
    with open(os.path.join(proc, "101", "status"), "w") as f:
        f.write("Name:\tpython3\nVmRSS:\t   88000 kB\n")
    pi1 = engine.proc_info(101, proc_root=proc)
    t.eq(pi1.get("pss"), 12340 * 1024, "proc_info reads Pss: from smaps_rollup")
    t.eq(pi1.get("rss"), 88000 * 1024, "proc_info preserves VmRSS for inspector detail")
    t.eq(pi1.get("mem_source"), "PSS", "proc_info labels smaps_rollup source as PSS")

    # PID 102: no smaps_rollup -> falls back to status VmRSS
    with open(os.path.join(proc, "102", "status"), "w") as f:
        f.write("Name:\tpython3\nVmRSS:\t    4096 kB\n")
    pi2 = engine.proc_info(102, proc_root=proc)
    t.eq(pi2.get("pss"), 4096 * 1024, "proc_info falls back to VmRSS when smaps_rollup unreadable")
    t.eq(pi2.get("mem_source"), "RSS", "proc_info labels fallback source as RSS")

    # PID 103: neither smaps_rollup nor status -> falls back to statm
    with open(os.path.join(proc, "103", "statm"), "w") as f:
        f.write("2000 500 200 10 0 100 0\n")
    pi3 = engine.proc_info(103, proc_root=proc)
    want_103 = ((500 * os.sysconf("SC_PAGESIZE")) // 1024) * 1024
    t.eq(pi3.get("pss"), want_103, "proc_info falls back to statm when status also unreadable")
    t.eq(pi3.get("mem_source"), "RSS", "proc_info labels statm fallback as RSS")

    # PID 104: smaps_rollup exists but lacks Pss: -> falls back to VmRSS
    with open(os.path.join(proc, "104", "smaps_rollup"), "w") as f:
        f.write("0000-1000 ---p 00000000 00:00 0 [rollup]\n")
    with open(os.path.join(proc, "104", "status"), "w") as f:
        f.write("Name:\tpython3\nVmRSS:\t    2048 kB\n")
    pi4 = engine.proc_info(104, proc_root=proc)
    t.eq(pi4.get("pss"), 2048 * 1024, "proc_info falls back to VmRSS when smaps_rollup lacks Pss")
    t.eq(pi4.get("mem_source"), "RSS", "proc_info labels empty-rollup fallback as RSS")

    # ========================================================================== 2. nfua-alttab matching
    home = os.path.join(tmp, "home")
    cfg = os.path.join(home, ".config")
    proj = os.path.join(home, "apps")
    os.makedirs(os.path.join(cfg, "autostart"))
    os.makedirs(os.path.join(proj, "nfua-alttab"))
    script_py = os.path.join(proj, "nfua-alttab", "nfua_alttab.py")
    with open(script_py, "w") as f:
        f.write("#!/usr/bin/python3\n")
    alttab_desktop = os.path.join(cfg, "autostart", "nfua-alttab.desktop")
    alttab_desktop_bytes = f"[Desktop Entry]\nType=Application\nName=Task switcher (Alt+Tab)\nExec=/usr/bin/python3 {script_py} --start\n".encode()
    with open(alttab_desktop, "wb") as f:
        f.write(alttab_desktop_bytes)
    fake_env = {
        "HOME": home,
        "XDG_CONFIG_HOME": cfg,
        "XDG_DATA_HOME": os.path.join(home, ".local", "share"),
        "XDG_CACHE_HOME": os.path.join(home, ".cache"),
        "XDG_CURRENT_DESKTOP": "XFCE",
        "NFUA_STARTUP_PROJECTS": proj,
        "NFUA_STARTUP_SYSROOT": os.path.join(tmp, "empty_sysroot"),
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
    }
    e = engine.Engine(env=fake_env, readonly=True)
    at = e.item("alttab")
    t.ok(at["script"].endswith("nfua-alttab/nfua_alttab.py"), "alttab script uses nfua_alttab.py", at["script"])
    t.eq(e.matching_pids(at, [(2042, ["/usr/bin/python3", script_py, "--daemon"])]), [2042],
         "alttab matches python3 .../nfua_alttab.py --daemon")
    t.eq(e.matching_pids(at, [(2043, ["nfua-alttab", "--daemon"])]), [2043],
         "alttab matches wrapper nfua-alttab --daemon")
    legacy_folder = catalog.name_variants("nfua-alttab")[-1]
    t.eq(e.matching_pids(at, [(2044, ["/usr/bin/python3", os.path.join(proj, legacy_folder, "nfua_alttab.py"), "--daemon"])]),
         [2044], "alttab matches pre-rename folder variant")
    t.ok("nfua-alttab.service" in (at.get("stop_units") or []), "alttab declares nfua-alttab.service in stop_units")

    # ========================================================================== 3. Personal hotkey & local-repo leaks
    leaked_tokens = ("Alt+X", "Meta+A", "Super+V", "xfce-" + "move")
    bad_leaks = []
    for fname in ("catalog.py", "profiles.py", "app.py", "README.md"):
        txt = open(os.path.join(ROOT, fname), encoding="utf-8").read()
        for tok in leaked_tokens:
            if tok in txt:
                bad_leaks.append(f"{fname}: {tok}")
    for d in catalog.ITEMS:
        for field in ("name", "desc", "off_means", "warn", "warn_on", "confirm"):
            val = d.get(field) or ""
            if "Insert" in val or "F12" in val:
                bad_leaks.append(f"catalog[{d['id']}].{field}: {val!r}")
    t.ok(not bad_leaks, "no personal hotkey or local-repo leaks in catalog/profiles/app/README", bad_leaks)
    t.ok("Win+A" in next(d for d in catalog.ITEMS if d["id"] == "actioncenter")["desc"],
         "actioncenter uses generic Win+A")
    t.ok("Ctrl+Shift+Esc" in next(d for d in catalog.ITEMS if d["id"] == "taskmgr")["desc"],
         "taskmgr uses generic Ctrl+Shift+Esc")
    t.ok("Win+V" in next(d for d in catalog.ITEMS if d["id"] == "clipboard")["desc"],
         "clipboard uses generic Win+V")

    # ========================================================================== 4. Agent-session read-only gate (ALL mutations)
    has_marker = any(automation.is_marker(k) for k in os.environ)
    t.ok(bool(e._agent_readonly_guard()) if has_marker else True,
         "agent-session read-only gate active when agent marker present")
    saved_env = dict(os.environ)
    marker_key = automation.keys()[0]
    try:
        os.environ.pop("NFUA_STARTUP_SANDBOX", None)
        os.environ[marker_key] = "1"
        e_ro_gate = engine.Engine(env=fake_env) if False else engine.Engine(env=fake_env, readonly=True)
        e_ro_gate.readonly = False  # simulate non-readonly Engine created in an agent session without sandbox
        # Verify set_disk, apply, profiles.apply, restore_defaults, start_now, stop_now, restart_now ALL refuse
        try:
            e_ro_gate.set_disk(at, False)
            disk_refused = False
        except RuntimeError as err:
            disk_refused = "refused:" in str(err)
        t.ok(disk_refused, "set_disk refuses autostart write in agent session without sandbox")

        rep_apply = dict(e_ro_gate.apply({"alttab": False}))
        t.ok(rep_apply.get("alttab", "").startswith("failed: refused:"),
             "apply refuses disk/unit write in agent session without sandbox", rep_apply)

        try:
            profiles.apply(e_ro_gate, "low-ram")
            prof_refused = False
        except profiles.ProfileError as err:
            prof_refused = "refused:" in str(err)
        t.ok(prof_refused, "profiles.apply refuses writes in agent session without sandbox")

        rep_def = dict(e_ro_gate.restore_defaults())
        t.ok(rep_def.get("restore_defaults", "").startswith("failed: refused:"),
             "restore_defaults refuses writes in agent session without sandbox", rep_def)

        t.ok(e_ro_gate.start_now(at).startswith("refused:"), "start_now refuses live execution inside agent session")
        t.ok(e_ro_gate.stop_now(at).startswith("refused:"), "stop_now refuses live execution inside agent session")
        t.ok(e_ro_gate.restart_now(at).startswith("refused:"), "restart_now refuses live execution inside agent session")
        t.eq(open(alttab_desktop, "rb").read(), alttab_desktop_bytes,
             "refused mutations left autostart file untouched")
        t.ok(not os.path.exists(e_ro_gate.p.config_file),
             "refused mutations wrote no config.json")

        # Partial sandbox markers (NFUA_STARTUP_SANDBOX without fake_bin or without NFUA_HARNESS) must STILL refuse
        os.environ["NFUA_STARTUP_SANDBOX"] = "fake-tag"
        os.environ.pop("NFUA_HARNESS", None)
        t.ok(bool(e_ro_gate._agent_readonly_guard()),
             "_agent_readonly_guard refuses when fake_bin and NFUA_HARNESS are missing")
    finally:
        os.environ.clear()
        os.environ.update(saved_env)

    # ========================================================================== 5. Offscreen Qt UI Overhaul Tests
    from PyQt6.QtCore import Qt
    from PyQt6.QtTest import QTest
    from PyQt6.QtWidgets import QApplication
    import app as appmod

    qa = QApplication.instance() or QApplication([])
    qa.setFont(appmod.app_font())
    qa.setStyleSheet(appmod.STYLE)

    other_desktop = os.path.join(cfg, "autostart", "nfua-clipboard.desktop")
    with open(other_desktop, "w") as f:
        f.write("[Desktop Entry]\nType=Application\nName=Clipboard\n")
    dropin_conf = os.path.join(cfg, "systemd-dropin.conf")
    with open(dropin_conf, "w") as f:
        f.write("[Service]\nNice=0\n")

    class FakePaths:
        def __init__(self):
            self.home = home
            self.backups = os.path.join(home, ".local", "share", "nfua", "startup", "backups")
            self.sysroot = "/"
            self.fake_bin = None

    class FakeEngine:
        def __init__(self):
            self.p = FakePaths()
            self.interactive = True
            self.actions_log = []
            self.items = [
                dict(id="nfua-taskbar", group="Xfce session", kind="xdg", essential=True,
                     file=other_desktop, name="Taskbar", owner="NFUA OS",
                     desc="The taskbar", off_means="No taskbar"),
                dict(id="alttab", group="Shell & UI", kind="xdg",
                     file=alttab_desktop, name="Alt+Tab task switcher", owner="NFUA OS",
                     desc="Alt+Tab window switcher", off_means="No Alt+Tab"),
                dict(id="clipboard", group="Tray apps", kind="xdg",
                     file=other_desktop, name="Clipboard History (Win+V)", owner="NFUA OS",
                     desc="Win+V clipboard flyout", off_means="Stops daemon"),
                dict(id="nfua-sticky", group="Helpers", kind="xdg",
                     file=other_desktop, name="Sticky Notes", owner="NFUA OS",
                     desc="Reopens Sticky Notes", off_means="No sticky notes"),
                dict(id="test-dropin", group="Helpers", kind="dropin",
                     file=dropin_conf, name="Custom dropin", owner="user",
                     desc="Drop-in override", off_means="Disabled",
                     confirm="Confirm stopping?"),
            ]
            self.cfg = {"choices": {}, "defaults": {i["id"]: True for i in self.items}, "events": []}
            self._units = {}
            self._running = {"nfua-taskbar": True, "alttab": True, "clipboard": False,
                             "nfua-sticky": False, "test-dropin": False}
            self.vanished = False

        def item(self, iid):
            return next(i for i in self.items if i["id"] == iid)

        def name_of(self, iid):
            return self.item(iid)["name"]

        def enabled_on_disk(self, it):
            return it["id"] != "nfua-sticky"

        def installed(self, it):
            return True

        def exec_argv(self, it):
            return ["/usr/bin/python3", script_py, "--daemon"]

        def refresh_units(self):
            pass

        def status(self):
            mem = {
                "nfua-taskbar": (120 * 1048576, 300 * 1048576, 1001),
                "alttab": (33 * 1048576, 95 * 1048576, 2042),
                "clipboard": (8 * 1048576, 40 * 1048576, 3001),
            }
            out = {}
            for it in self.items:
                iid = it["id"]
                is_run = self._running.get(iid, False)
                pids = []
                if is_run:
                    if self.vanished and iid == "alttab":
                        pids = [{"pid": 2042}]
                    else:
                        pss, rss, pid = mem.get(iid, (5 * 1048576, 20 * 1048576, 4000))
                        pids = [{"pid": pid, "pss": pss, "rss": rss, "mem_source": "PSS", "cpu": 1.5, "age": 3600}]
                out[iid] = {"installed": True, "on_disk": self.enabled_on_disk(it), "pids": pids, "desktop": "XFCE"}
            return out

        def start_now(self, it):
            self.actions_log.append(("start", it["id"]))
            self._running[it["id"]] = True
            return "started"

        def stop_now(self, it, standalone=False):
            self.actions_log.append(("stop", it["id"]))
            self._running[it["id"]] = False
            return "stopped"

        def restart_now(self, it):
            self.actions_log.append(("restart", it["id"]))
            return "restarted"

    fake_eng = FakeEngine()
    w = appmod.Window(lambda: (fake_eng, fake_eng.status()))
    w.show()
    w.start_loading()
    end = time.monotonic() + 5
    while time.monotonic() < end and w.eng is None:
        qa.processEvents()
        time.sleep(0.01)

    t.ok(w.eng is fake_eng, "offscreen Window loaded FakeEngine")

    # Single clean bottom footer + top segmented profile bar
    outer_widgets = [w.layout().itemAt(i).widget() for i in range(w.layout().count())]
    t.ok(outer_widgets[0] is w.header and outer_widgets[2] is w.pbar and outer_widgets[-1] is w.bar,
         "layout has Header -> ProfileBar at top -> Splitter -> single bottom bar")
    t.eq(w.pbar.buttons["full"].text(), "Full", "ProfileBar has Full")
    t.eq(w.pbar.buttons["balanced"].text(), "Balanced", "ProfileBar has Balanced")
    t.eq(w.pbar.buttons["low-ram"].text(), "Lite", "ProfileBar has Lite")
    t.eq(w.pbar.buttons["headless"].text(), "Headless", "ProfileBar has Headless")
    t.eq(w.b_revert.text(), "Discard", "footer has Discard")
    t.eq(w.b_apply.text(), "Save & Apply", "footer has Save & Apply")

    # Header shows real PSS total (120 + 33 = 153 MB PSS, NOT 395 MB RSS)
    t.ok("153 MB PSS" in w.header.summary and "RSS" not in w.header.summary,
         "Header summary shows real PSS total", w.header.summary)

    # Search + Filter pills + Sort
    t.eq(w.fbar.search.placeholderText(), "Search 5 items…", "search placeholder includes count")
    w.fbar.search.setText("alttab")
    qa.processEvents()
    t.eq([p["id"] for k, _y, _h, p in w.listw.layout_rows if k == "row"], ["alttab"],
         "search filters by id/name")
    w.fbar.search.clear()
    qa.processEvents()

    w.fbar.filter_buttons["enabled"].click()
    qa.processEvents()
    en_ids = {p["id"] for k, _y, _h, p in w.listw.layout_rows if k == "row"}
    t.eq(en_ids, {"nfua-taskbar", "alttab", "clipboard", "test-dropin"},
         "Enabled filter excludes disabled nfua-sticky")

    w.fbar.filter_buttons["running"].click()
    qa.processEvents()
    run_ids = {p["id"] for k, _y, _h, p in w.listw.layout_rows if k == "row"}
    t.eq(run_ids, {"nfua-taskbar", "alttab"}, "Running filter shows only running items")

    w.fbar.filter_buttons["heaviest"].click()
    qa.processEvents()
    hv_ids = [p["id"] for k, _y, _h, p in w.listw.layout_rows if k == "row"]
    t.eq(hv_ids, ["nfua-taskbar", "alttab"], "Heaviest filter shows RAM > 0 sorted heaviest first")

    w.fbar.filter_buttons["all"].click()
    qa.processEvents()
    w.fbar.sort_box.setCurrentIndex(1)  # Sort: RAM ↓
    qa.processEvents()
    ram_ids = [p["id"] for k, _y, _h, p in w.listw.layout_rows if k == "row"]
    t.eq(ram_ids[:2], ["nfua-taskbar", "alttab"], "Sort RAM ↓ puts 120 MB Taskbar before 33 MB Alt+Tab")

    w.fbar.sort_box.setCurrentIndex(2)  # Sort: Name
    qa.processEvents()
    name_ids = [p["id"] for k, _y, _h, p in w.listw.layout_rows if k == "row"]
    t.eq(name_ids, ["alttab", "clipboard", "test-dropin", "nfua-sticky", "nfua-taskbar"],
         "Sort Name orders alphabetically")

    w.fbar.sort_box.setCurrentIndex(0)  # Sort: Category
    qa.processEvents()

    # Collapsible group headers + per-group PSS totals + Space after collapse (regression test!)
    t.eq(w.listw.group_pss("Xfce session"), 120 * 1048576, "group_pss sums Xfce session PSS")
    t.eq(w.listw.group_pss("Shell & UI"), 33 * 1048576, "group_pss sums Shell & UI PSS")
    t.eq(w.listw.group_pss("Tray apps"), 0, "group_pss is 0 when none running")

    w.listw.select("alttab")
    qa.processEvents()
    hr = w.listw.head_rect("Shell & UI")
    QTest.mouseClick(w.listw, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, hr.center())
    qa.processEvents()
    t.ok(w.listw.is_collapsed("Shell & UI"), "clicking group header collapses Shell & UI")
    t.ok("alttab" not in [p["id"] for k, _y, _h, p in w.listw.layout_rows if k == "row"],
         "collapsed group hides its rows")
    t.ok(w.listw.sel != "alttab", "collapsing selected item's group moves selection to a visible item")
    # Pressing Space now must NOT raise StopIteration
    w.listw.setFocus()
    QTest.keyClick(w.listw, Qt.Key.Key_Space)
    qa.processEvents()
    t.ok(bool(w.pending()), "Space after collapsing selected group toggles new visible selection safely")
    w.b_revert.click()
    qa.processEvents()

    # Collapse ALL groups and press Space -> zero crash, zero toggle
    for g in ("Tray apps", "Helpers", "Xfce session"):
        w.listw.toggle_group(g)
    qa.processEvents()
    t.eq([p for k, _y, _h, p in w.listw.layout_rows if k == "row"], [], "all groups collapsed leaves 0 visible rows")
    QTest.keyClick(w.listw, Qt.Key.Key_Space)
    qa.processEvents()
    t.eq(w.pending(), {}, "Space when all groups are collapsed is a safe no-op")
    for g in ("Shell & UI", "Tray apps", "Helpers", "Xfce session"):
        w.listw.toggle_group(g)
    qa.processEvents()

    # Modern toggle switch interaction
    rr = w.listw.row_rect("clipboard")
    QTest.mouseClick(w.listw, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                     w.listw.toggle_rect(rr.y()).center())
    qa.processEvents()
    t.eq(w.pending(), {"clipboard": False}, "clicking modern toggle creates pending change")
    w.b_revert.click()
    qa.processEvents()
    t.eq(w.pending(), {}, "Discard clears pending changes")

    # Drop repetitive NFUA OS sub-label in list rows
    t.eq(appmod.ItemList.cost_line(fake_eng.item("alttab"), {}), "",
         "cost_line omits repetitive NFUA OS owner")
    t.eq(appmod.ItemList.cost_line({"owner": "me"}, {}), "me",
         "cost_line preserves non-NFUA OS owner")

    # Inspector Impact badge, PSS/RSS detail, vanished PID formatting, dropin Open .conf, Start/Stop/Restart
    w.listw.select("nfua-taskbar")
    qa.processEvents()
    t.ok("Core shell" in w.details.impact_badge.text(), "essential item shows Core shell impact badge")
    t.ok(any("120 MB PSS (300 MB RSS)" in lb.text() for lb in w.details.labels),
         "inspector shows per-process PSS with RSS in detail")

    # Vanished PID (pss=None, rss=None) has clean formatting without double spaces
    fake_eng.vanished = True
    w.status = fake_eng.status()
    w.listw.select("alttab")
    qa.processEvents()
    pid_labels = [lb.text() for lb in w.details.labels if lb.text().startswith("PID 2042:")]
    t.eq(pid_labels, ["PID 2042: 0.00 s CPU"], "vanished PID formats cleanly without double spaces")
    fake_eng.vanished = False
    w.status = fake_eng.status()

    # Drop-in item labels file button "Open .conf"
    w.listw.select("test-dropin")
    qa.processEvents()
    t.ok(w.details.b_open_file is not None and w.details.b_open_file.text() == "Open .conf",
         "dropin item labels file button 'Open .conf'")

    w.listw.select("clipboard")
    qa.processEvents()
    t.ok("Optional" in w.details.impact_badge.text(), "non-essential item shows Optional impact badge")
    t.ok(w.details.b_open_file is not None and w.details.b_open_file.text() == "Open .desktop",
         "xdg item labels file button 'Open .desktop'")
    t.ok(w.details.b_start.isEnabled() and not w.details.b_stop.isEnabled() and not w.details.b_restart.isEnabled(),
         "stopped item: Start enabled, Stop/Restart disabled")
    w.details.b_start.click()
    end = time.monotonic() + 5
    while time.monotonic() < end and w.busy:
        qa.processEvents()
        time.sleep(0.01)
    t.ok(("start", "clipboard") in fake_eng.actions_log and w.details.b_stop.isEnabled(),
         "Inspector Start runs start_now and refreshes action buttons")

    w.details.b_restart.click()
    end = time.monotonic() + 5
    while time.monotonic() < end and w.busy:
        qa.processEvents()
        time.sleep(0.01)
    t.ok(("restart", "clipboard") in fake_eng.actions_log, "Inspector Restart runs restart_now")

    w.details.b_stop.click()
    end = time.monotonic() + 5
    while time.monotonic() < end and w.busy:
        qa.processEvents()
        time.sleep(0.01)
    t.ok(("stop", "clipboard") in fake_eng.actions_log and w.details.b_start.isEnabled(),
         "Inspector Stop runs stop_now and re-enables Start")

    # Inspector Stop on item with `confirm` asks before stopping
    asked_confirm = []
    orig_ask = appmod.Confirm.ask
    appmod.Confirm.ask = staticmethod(lambda _p, title, *_a, **_k: (asked_confirm.append(title), 1)[1])
    try:
        w.listw.select("nfua-taskbar")
        qa.processEvents()
        w.run_item_action("nfua-taskbar", "stop")
        t.eq(asked_confirm, ["Stop Taskbar"], "run_item_action asks before stopping essential item")
        # Non-essential item with `confirm` also asks
        asked_confirm.clear()
        fake_eng.items.append(dict(id="confirm-item", group="Helpers", kind="xdg",
                                   file=other_desktop, name="Confirm Helper", owner="user",
                                   desc="Test", off_means="Test", confirm="Really stop?"))
        fake_eng._running["confirm-item"] = True
        w.run_item_action("confirm-item", "stop")
        t.eq(asked_confirm, ["Stop Confirm Helper"], "run_item_action asks before stopping confirm item")
    finally:
        appmod.Confirm.ask = orig_ask

    # open_desktop_file refuses unsandboxed agent session cleanly and uses sandbox path when enabled
    saved_o = dict(os.environ)
    try:
        os.environ.pop("NFUA_STARTUP_SANDBOX", None)
        os.environ[marker_key] = "1"
        w.msg.setText("")
        w.open_desktop_file(other_desktop)
        t.ok("refused:" in w.msg.text(), "open_desktop_file refuses in unsandboxed agent session", w.msg.text())

        os.environ["NFUA_STARTUP_SANDBOX"] = "offscreen"
        os.environ["NFUA_HARNESS"] = "offscreen"
        fake_eng.p.fake_bin = tmp
        w.msg.setText("")
        w.open_desktop_file(other_desktop)
        t.eq(w.msg.text(), "Opened nfua-clipboard.desktop (sandbox).",
             "open_desktop_file reports sandbox open when explicit sandbox markers are set")
    finally:
        os.environ.clear()
        os.environ.update(saved_o)
        fake_eng.p.fake_bin = None

    w.close()
    qa.processEvents()
finally:
    shutil.rmtree(tmp, ignore_errors=True)

qt_exit(t)
