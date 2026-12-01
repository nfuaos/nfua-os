#!/usr/bin/env python3
"""Window tests on a private hidden screen + private D-Bus (nfua_common.testing.hidden), against a sandbox session.

    test_gui.py [SHOTS_DIR]

Part 1 drives the window in-process (clicks, keys, dialogs answered by a stub).
Part 2 starts/quits the real program 30 times (faulthandler, dev mode, signals at random moments)
and measures start-up time."""
import json
import os
import random
import signal
import subprocess
import tempfile
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
APP = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, APP)
import pwd  # noqa: E402,F401
import wire  # noqa: E402,F401  (finds the library)

FAILS = []
COUNT = [0]


def check(c, w):
    COUNT[0] += 1
    print(("  ok   " if c else "  FAIL ") + w, flush=True)
    if not c:
        FAILS.append(w)


# =============================================================================== inner (in-process)
def inner(shots):
    from PyQt6.QtCore import QPoint, Qt, QTimer
    from PyQt6.QtTest import QTest
    from PyQt6.QtWidgets import QApplication
    import app as appmod
    import engine

    answers = []

    def fake_ask(parent, title, lines, buttons, default=0):
        answers.append(title)
        want = ANSWER.get(title, default)
        return want
    ANSWER = {}
    appmod.Confirm.ask = staticmethod(fake_ask)

    qa = QApplication(sys.argv)
    qa.setFont(appmod.app_font())
    qa.setStyleSheet(appmod.STYLE)

    def future():
        e = engine.Engine()
        return e, e.status()
    w = appmod.Window(future)
    w.show()
    w.start_loading()

    def wait(cond, timeout=20):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            qa.processEvents()
            if cond():
                return True
            time.sleep(0.01)
        return False

    check(wait(lambda: w.eng is not None), "window loads the inventory")
    lw = w.listw
    ids = [p["id"] for k, _y, _h, p in lw.layout_rows if k == "row"]
    check(len(ids) == len(w.eng.items) and "clipboard" in ids, f"all {len(ids)} items listed")
    heads = [p for k, _y, _h, p in lw.layout_rows if k == "head"]
    check(heads[:4] == ["Shell & UI", "Tray apps", "Helpers", "System tweaks"], "grouped: " + ", ".join(heads))
    check(w.details.labels and w.details.labels[0].text() == w.eng.item(lw.sel)["name"], "details show the selected item")
    if shots:
        w.grab().save(os.path.join(shots, "1-loaded.png"))

    def click_check(iid):
        r = lw.row_rect(iid)
        w.scroll.ensureVisible(0, r.center().y(), 0, r.height())
        qa.processEvents()
        QTest.mouseClick(lw, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                         QPoint(lw.check_rect(r.y()).center()))
        qa.processEvents()

    # ---- plain toggle + save
    click_check("startmenu")
    check(w.pending() == {"startmenu": False}, "click on the check box → one pending change")
    check(w.b_save.isEnabled() and w.b_save.text() == "Save (1)", "Save enabled with a count")
    w.b_revert.click()
    check(not w.pending(), "Undo changes clears it")
    click_check("startmenu")
    w.b_save.click()
    check(wait(lambda: not w.busy and not w.pending()), "Save finishes")
    check(engine.is_hidden(engine.read(w.eng.item("startmenu")["file"])), "Save wrote Hidden=true")
    check(not w.b_save.isEnabled(), "Save disabled again")
    # ---- essential item: confirmation
    ANSWER["Turn off an essential item?"] = 1
    click_check("ctrlshift")
    check("ctrlshift" not in w.pending(), "essential: 'Keep it on' keeps it")
    ANSWER["Turn off an essential item?"] = 0
    click_check("ctrlshift")
    check(w.pending().get("ctrlshift") is False, "essential: 'Turn off' turns it off (pending)")
    w.revert()
    # ---- keyboard
    lw.setFocus()
    lw.select("imwheel")
    QTest.keyClick(lw, Qt.Key.Key_Down)
    check(lw.sel == ids[ids.index("imwheel") + 1], "Down moves the selection")
    QTest.keyClick(lw, Qt.Key.Key_Up)
    QTest.keyClick(lw, Qt.Key.Key_Space)
    check(w.pending() == {"imwheel": False}, "Space toggles the selected item")
    if shots:
        w.grab().save(os.path.join(shots, "2-pending.png"))
    w.revert()
    # ---- clipboard: a plain autostart switch now
    click_check("clipboard")
    ANSWER["Save"] = 0
    w.b_save.click()
    check(wait(lambda: not w.busy, 60) and not w.eng.enabled_on_disk(w.eng.item("clipboard")), "clipboard off from the window")
    click_check("clipboard")
    w.b_save.click()
    check(wait(lambda: not w.busy, 60) and w.eng.enabled_on_disk(w.eng.item("clipboard")), "…and on again")
    # ---- event watcher (Error Handler retired 2026-11-15: no warning any more)
    click_check("eventwatcher")
    answers.clear()
    ANSWER["Save & Apply"] = 1      # cancel
    w.b_apply.click()
    qa.processEvents()
    check(answers == ["Save & Apply"] and w.pending() == {"eventwatcher": False} and not w.busy,
          "apply now asks first; Cancel leaves it pending")
    lines, _clip = w._change_lines({"eventwatcher": False}, False)
    check(not any("Error Handler" in t for t, _c, _b in lines) and any("tray badge" in t for t, _c, _b in lines),
          "turning the watcher off: no Error Handler warning (retired), says what is lost")
    lines, _clip = w._change_lines({"snipdaemon": False}, False)
    check(any("one-shot" in t for t, _c, _b in lines), "turning Snip's daemon off says Print still works (one-shot)")
    w.revert()
    # ---- restore defaults
    ANSWER["Restore defaults"] = 0
    w.b_defaults.click()
    check(wait(lambda: not w.busy, 60), "restore defaults finishes")
    check(not engine.is_hidden(engine.read(w.eng.item("startmenu")["file"])), "restore defaults: start menu on again")
    check(w.eng.cfg["choices"] == {}, "restore defaults: choices forgotten")
    # ---- search, filter pills, sort, collapsible groups, inspector actions
    w.fbar.search.setText("eventwatcher")
    qa.processEvents()
    vis = [p["id"] for k, _y, _h, p in lw.layout_rows if k == "row"]
    check(vis == ["eventwatcher"], f"search filters rows ({vis})")
    w.fbar.search.clear()
    qa.processEvents()
    w.fbar.filter_buttons["running"].click()
    qa.processEvents()
    vis_run = [p["id"] for k, _y, _h, p in lw.layout_rows if k == "row"]
    check(bool(vis_run) and all(w.status[i].get("pids") or w.status[i].get("active") == "active" for i in vis_run),
          f"Running filter shows running items ({len(vis_run)})")
    w.fbar.filter_buttons["all"].click()
    qa.processEvents()
    w.fbar.sort_box.setCurrentIndex(1)  # RAM descending
    qa.processEvents()
    ram_ids = [p["id"] for k, _y, _h, p in lw.layout_rows if k == "row"]
    ram_vals = [lw.item_pss(i) for i in ram_ids]
    check(ram_vals == sorted(ram_vals, reverse=True), "RAM sort orders by PSS descending")
    w.fbar.sort_box.setCurrentIndex(0)  # back to Category
    qa.processEvents()
    # collapsible group header
    g0 = heads[0]
    hr = lw.head_rect(g0)
    w.scroll.ensureVisible(0, hr.center().y(), 0, hr.height())
    qa.processEvents()
    n_before = len([p for k, _y, _h, p in lw.layout_rows if k == "row"])
    QTest.mouseClick(lw, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, hr.center())
    qa.processEvents()
    n_collapsed = len([p for k, _y, _h, p in lw.layout_rows if k == "row"])
    check(lw.is_collapsed(g0) and n_collapsed < n_before, f"group header {g0!r} collapses ({n_before} -> {n_collapsed})")
    QTest.mouseClick(lw, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, hr.center())
    qa.processEvents()
    check(not lw.is_collapsed(g0) and len([p for k, _y, _h, p in lw.layout_rows if k == "row"]) == n_before,
          f"group header {g0!r} expands back")
    # inspector impact badge + open .desktop + start/stop/restart
    lw.select("clipboard")
    qa.processEvents()
    check(w.details.impact_badge is not None and "Optional" in w.details.impact_badge.text(),
          "inspector shows Optional impact badge for clipboard")
    check(w.details.b_open_file is not None and w.details.b_open_file.isEnabled(),
          "inspector shows Open .desktop button")
    w.details.b_open_file.click()
    qa.processEvents()
    check("clipboard" in w.msg.text().lower(), f"Open .desktop works in sandbox ({w.msg.text()})")
    check(w.details.b_stop.isEnabled() and not w.details.b_start.isEnabled() and w.details.b_restart.isEnabled(),
          "running item enables Stop & Restart, disables Start")
    w.details.b_stop.click()
    check(wait(lambda: not w.busy, 30) and not w.status["clipboard"].get("pids"), "Inspector Stop stops clipboard")
    check(w.details.b_start.isEnabled() and not w.details.b_stop.isEnabled(), "stopped item enables Start, disables Stop")
    w.details.b_start.click()
    check(wait(lambda: not w.busy, 30) and bool(w.status["clipboard"].get("pids")), "Inspector Start starts clipboard")
    lw.select(ids[0])
    qa.processEvents()

    # ---- session profiles: top segmented bar applies profile after asking, Undo goes back
    profile_pass(qa, w, engine, ANSWER, answers, wait, shots)
    # ---- a slow F5 read that started before a Save must not land after it (H-18)
    stale_read(qa, w, engine, click_check, wait)
    # ---- banner after a login check that had to re-apply something
    w.eng.cfg["last_check"] = {"time": "2099-01-01 00:00:00", "fixed": ["snipdaemon"]}
    w.eng.cfg["events"].append({"time": "2099-01-01 00:00:00", "text": "Login check: Snip (resident) was switched on "
                                "outside NFUA Startup (a project reinstall?); saved choice re-applied"})
    w._show_banner()
    qa.processEvents()
    check(w.banner.isVisible() and "Snip" in w.banner.lb.text(), "banner names what the login check re-applied")
    if shots:
        w.grab().save(os.path.join(shots, "3-banner.png"))
    w.dismiss_banner()
    check(not w.banner.isVisible() and w.eng.cfg.get("seen_check") == "2099-01-01 00:00:00", "banner dismissed for good")
    # ---- history + close with pending
    answers.clear()
    w.show_history()
    check(answers == ["History"], "history dialog opens")
    click_check("imwheel")
    ANSWER["Unsaved changes"] = 2      # cancel
    w.close()
    qa.processEvents()
    check(w.isVisible(), "close with unsaved changes → Cancel keeps the window")
    ANSWER["Unsaved changes"] = 1      # don't save
    w.close()
    qa.processEvents()
    check(not w.isVisible(), "…Don't save closes it")
    # real dialog renders (screenshot) and closes
    if shots:
        d = appmod.Confirm(None, "Save", w._change_lines({"clipboard": False, "eventwatcher": False}, True)[0],
                           ["Apply now", "Cancel"])
        d.show()
        qa.processEvents()
        d.grab().save(os.path.join(shots, "4-confirm.png"))
        d.close()
    theme_pass(qa, appmod, future, wait, shots)
    print(f"RESULT {COUNT[0] - len(FAILS)}/{COUNT[0]}", flush=True)
    sys.stdout.flush()
    os._exit(1 if FAILS else 0)


def profile_pass(qa, w, engine, ANSWER, answers, wait, shots):
    import profiles
    def files():
        out = {}
        for n in sorted(os.listdir(w.eng.p.autostart)):
            with open(os.path.join(w.eng.p.autostart, n), "rb") as fh:
                out[n] = fh.read()
        return out
    choices0 = dict(w.eng.cfg["choices"])
    before = files()
    pb = w.pbar
    check(pb.isVisible() and pb.buttons["full"].isChecked(), f"top profile bar shows Full active ({pb.lb.text()})")
    check(all(pb.buttons[k].isEnabled() for k in profiles.ORDER) and not pb.b_undo.isEnabled(),
          "segmented profile pills enabled, Undo profile disabled (nothing to undo)")
    if shots:
        w.grab().save(os.path.join(shots, "7-profile-bar.png"))
    answers.clear()
    ANSWER["Apply Low-RAM"] = 1                                # Cancel at the confirmation
    pb.buttons["low-ram"].click()
    qa.processEvents()
    check(answers == ["Apply Low-RAM"] and files() == before and not w.busy,
          "clicking Lite pill asks with the list of changes; Cancel keeps all")
    lines, _c = w._change_lines(profiles.changes_for(w.eng, "low-ram"), False)
    check(any("Ctrl+Alt+Del" in t for t, _col, _b in lines), "the confirmation names the items it turns off")
    ANSWER["Apply Low-RAM"] = 0
    pb.buttons["low-ram"].click()
    check(wait(lambda: not w.busy, 60), "Low-RAM applied")
    ids = [i for i in profiles.PROFILES["low-ram"]["off"] if i in {it["id"] for it in w.eng.items}]
    check(ids and not any(w.eng.enabled_on_disk(w.eng.item(i)) for i in ids), f"Low-RAM: {', '.join(ids)} off on disk")
    check(pb.buttons["low-ram"].isChecked() and pb.b_undo.isEnabled(), f"Lite pill active, Undo enabled ({pb.lb.text()})")
    check(not w.pending(), "no pending changes after the profile")
    answers.clear()
    ANSWER["Undo profile"] = 0
    pb.b_undo.click()
    check(wait(lambda: not w.busy, 60), "Undo profile finishes")
    check(files() == before and w.eng.cfg["choices"] == choices0, "Undo profile: autostart files and choices exactly as before")
    check(pb.buttons["full"].isChecked() and not pb.b_undo.isEnabled(), "section back to Full, nothing to undo")


def stale_read(qa, w, engine, click_check, wait):
    """F5 reads the state, then is held (a slow systemctl); Save is pressed meanwhile. The Save must not run
    beside the held read (both use the engine's unit table), and the held read's answer (the state from
    before the Save) must not replace the saved state when it lands. Before: the Save ran at once, and the
    late read put startmenu back to "on" in self.disk, so the saved change showed as pending again."""
    import threading
    eng = w.eng
    real = eng.status
    gate = {"armed": False, "answers": []}
    held, entered = threading.Event(), threading.Event()

    def slow(*a, **k):                  # stand-in: reads now, answers when released
        st = real(*a, **k)
        if gate["armed"]:
            gate["armed"] = False
            gate["held"] = st
            entered.set()
            held.wait(20)
        gate["answers"].append(st)
        return st

    def startmenu_off():
        return engine.is_hidden(engine.read(eng.item("startmenu")["file"]))

    eng.status = slow
    try:
        check(not startmenu_off() and w.disk.get("startmenu") is True, "start menu on before the race")
        gate["armed"] = True
        w.refresh()
        check(wait(entered.is_set, 10), "an F5 read is held after reading the state (start menu on)")
        click_check("startmenu")
        check(w.pending() == {"startmenu": False}, "start menu turned off in the window (pending)")
        w.b_save.click()
        check(w.busy, "Save started while the read is held")
        wait(lambda: False, 0.5)
        check(not startmenu_off(), "the Save waits for the held read (one scan at a time, never beside it)")
        held.set()
        check(wait(lambda: not w.busy, 60), "Save finishes after the held read ends")
        wait(lambda: False, 0.5)        # the held read's answer reaches the window (queued signal)
        check(startmenu_off(), "Save wrote Hidden=true")
        check(w.disk.get("startmenu") is False and w.status["startmenu"]["on_disk"] is False and not w.pending(),
              "the late read did not put the state from before the Save back (disk, status, nothing pending)")
        check(not w.b_save.isEnabled() and not w.b_revert.isEnabled(), "Save / Undo stay disabled")
        # two F5 reads: the older one lands last and is dropped, the newer one is shown
        held.clear()
        entered.clear()
        gate["answers"].clear()
        gate["armed"] = True
        w.refresh()
        check(wait(entered.is_set, 10), "an older F5 read is held")
        w.refresh()
        wait(lambda: False, 0.3)
        held.set()
        check(wait(lambda: len(gate["answers"]) == 2, 10), "both reads answered")
        wait(lambda: False, 0.5)
        newer = [a for a in gate["answers"] if a is not gate["held"]]
        check(len(newer) == 1 and w.status is newer[0], "the newer read is shown, the older one (held) dropped")
        # back as before for the rest of the tests
        click_check("startmenu")
        w.b_save.click()
        check(wait(lambda: not w.busy and not w.pending(), 60) and not startmenu_off(), "start menu on again")
    finally:
        eng.status = real
        held.set()


def theme_pass(qa, appmod, future, wait, shots):
    """Dark / light: the table's contrast, then a theme FILE changed while a window is open."""
    from nfua_common import theme
    from PyQt6.QtGui import QColor
    lo = []
    for mode in ("light",):          # dark = the pre-switch look, kept exactly
        c = appmod.colours(mode)
        pairs = [(t, b) for b in ("bg", "pane", "title", "hover", "sel", "sel_unfocused", "bar", "dialog")
                 for t in ("text", "dim", "dim2")]
        pairs += [("primary_text", "accent"), ("text", "button"), ("text", "button_hover"), ("text", "button_down"),
                  ("banner_text", "banner"), ("heading", "bg"), ("green", "pane"), ("red", "dialog"),
                  ("amber", "pane"), ("amber", "dialog"), ("text", "tooltip"), ("check_tick", "accent"),
                  ("text", "input_bg"), ("text", "pill_bg"), ("text", "pill_hover"),
                  ("badge_low_fg", "badge_low_bg"), ("badge_med_fg", "badge_med_bg"),
                  ("badge_high_fg", "badge_high_bg"), ("badge_info_fg", "badge_info_bg")]
        lo += [f"{mode} {a}/{b} {theme.contrast(c[a], c[b]):.2f}" for a, b in pairs
               if theme.contrast(c[a], c[b]) < (4.45 if b == "accent" else 4.5)]   # white on #0078d7 = 4.497
    check(not lo, "light: text and glyph contrast >= 4.5 (white on the accent 4.497)" + ("\n    " + "\n    ".join(lo) if lo else ""))
    check(all(len(v) == 2 for v in appmod.PAIRS.values()), f"{len(appmod.PAIRS)} roles, each a dark/light pair")
    d = tempfile.mkdtemp(prefix="art-theme-")
    tf = os.path.join(d, "theme.json")
    with open(tf, "w") as fh:
        json.dump({"apps": "dark", "shell": "dark"}, fh)
    os.environ["NFUA_SHELL_THEME"] = ""
    os.environ["NFUA_SHELL_THEME_FILE"] = tf
    w = appmod.Window(future)
    w.resize(1080, 700)
    w.show()
    w.start_loading()
    stop = appmod.follow_theme(qa)
    check(wait(lambda: w.eng is not None), "theme window loads")
    lw = w.listw
    ids = [p["id"] for k, _y, _h, p in lw.layout_rows if k == "row"]
    lw.select(ids[3])
    lw.state[ids[5]] = not lw.state.get(ids[5])
    qa.processEvents()
    check(appmod.C_BG.name() == "#202020", "file says dark: dark look")
    if shots:
        w.grab().save(os.path.join(shots, "5-dark.png"))
    with open(tf + ".tmp", "w") as fh:
        json.dump({"apps": "light", "shell": "dark"}, fh)
    os.replace(tf + ".tmp", tf)
    check(wait(lambda: appmod.C_BG.name() == "#ffffff", 5), "file changed to light while open: window follows live")
    qa.processEvents()
    check(lw.sel == ids[3] and w.pending(), "selection and pending change kept across the switch")
    limg = lw.grab().toImage()
    px = limg.pixelColor(2, 2).name()
    check(px == "#ffffff" or px == appmod.colours("light")["hover"] or px == appmod.colours("light")["sel"],
          f"list area painted light ({px})")
    img = w.grab().toImage()
    cols = {img.pixelColor(x, y).name() for x in range(0, img.width(), 7) for y in range(0, img.height(), 7)}
    check(len(cols) > 8, f"light window is not one flat colour ({len(cols)} colours)")
    lab = w.details.labels[0]
    check(QColor(lab.styleSheet().split("color:")[1].strip(" ;")).name() == "#000000", "details text black in light")
    check(appmod.C_TEXT.name() == "#000000" and "#f0f0f0" in qa.styleSheet(), "style sheet rebuilt for light")
    if shots:
        w.grab().save(os.path.join(shots, "6-light.png"))
    with open(tf + ".tmp", "w") as fh:
        json.dump({"apps": "dark", "shell": "light"}, fh)
    os.replace(tf + ".tmp", tf)
    check(wait(lambda: appmod.C_BG.name() == "#202020", 5), "…and back to dark (only the apps key counts)")
    check(appmod.STYLE == appmod.style_sheet("dark"), "dark style sheet = the pre-switch one")
    stop()
    w.ui_state = dict(w.disk)
    w.close()
    qa.processEvents()


# =============================================================================== outer
def main():
    from sandbox import Sandbox
    from nfua_common.testing import hidden
    shots = sys.argv[1] if len(sys.argv) > 1 else ""
    if shots:
        os.makedirs(shots, exist_ok=True)
    sb = Sandbox()
    rc = 1
    ses = None
    try:
        sb.enter()
        sb.login(check=False)
        se = sb.env()
        # the shared harness: private Xvfb, private D-Bus with its own runtime folder, clean
        # environment; the engine's sandbox (fake HOME, fake systemctl) is laid over it
        keep = ("HOME", "XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_CACHE_HOME", "NFUA_STARTUP_FAKE_BIN",
                "NFUA_STARTUP_SANDBOX", "FAKE_STATE", "FAKE_LOG", "PYTHONDONTWRITEBYTECODE", "XDG_CURRENT_DESKTOP",
                "NFUA_STARTUP_SYSTEM_BUS")
        extra = {k: se[k] for k in keep if k in se}
        extra.update(QT_XCB_GL_INTEGRATION="none", QT_QPA_PLATFORMTHEME="generic", PYTHONDEVMODE="1")
        ses = hidden.Session(app="nfua-startup", wm=False, env=extra, path=(sb.bin,), quiet=True).start()
        env = ses.env
        print("== part 1: window driven in-process")
        # output to files, not pipes: services the private bus activates (xdg-desktop-portal under
        # Xfce) outlive the test and would keep a pipe open forever
        with tempfile.TemporaryFile("w+") as fo, tempfile.TemporaryFile("w+") as fe:
            p = ses.popen(["python3", __file__, "--inner", shots], stdout=fo, stderr=fe, text=True)
            try:
                rc = p.wait(600)
            except subprocess.TimeoutExpired:
                rc = -9
            try:
                os.killpg(p.pid, signal.SIGKILL)     # leftovers of the private bus
            except OSError:
                pass
            fo.seek(0)
            fe.seek(0)
            out, err = fo.read(), fe.read()
        sys.stdout.write(out)
        noise = ("portal", "dbus-daemon", "locale", "UTF-8", "Qt depends", "for more information", "PipeWire",
                 "A connection to the bus", "No session bus")
        errs = [l for l in err.splitlines() if l.strip() and not any(n in l for n in noise)]
        check(rc == 0, "in-process window tests pass")
        check(not errs, "no warnings / tracebacks on stderr" + ("\n" + "\n".join(errs[:15]) if errs else ""))
        sb.login(check=False)

        print("== part 2: real program, 30 launches with quits/signals at random moments")
        rnd = random.Random(11)
        times = []
        bad = []
        cores_before = set(os.listdir("/var/lib/systemd/coredump")) if os.path.isdir("/var/lib/systemd/coredump") else set()
        own_pids = set()       # every process of these 30 launches: only their cores count (other suites
                               # may run at the same time and leave cores of their own)

        def session_pids(sid):
            return {int(x) for x in subprocess.run(["pgrep", "-s", str(sid)], capture_output=True,
                                                   text=True).stdout.split()}
        for i in range(30):
            e2 = dict(env, NFUA_STARTUP_TIMING="1")
            mode = ["term", "int", "hup", "quit_after", "term_early"][i % 5]
            if mode == "quit_after":
                e2["NFUA_STARTUP_QUIT_AFTER"] = str(rnd.randint(50, 800))
            t0 = time.monotonic()
            fo, fe = tempfile.TemporaryFile("w+"), tempfile.TemporaryFile("w+")   # files: see part 1
            p = subprocess.Popen(ses.command(["python3", "-X", "faulthandler", os.path.join(APP, "run.py")]),
                                 env=e2, stdout=fo, stderr=fe, text=True, start_new_session=True,
                                 stdin=subprocess.DEVNULL)
            own_pids.add(p.pid)
            if mode != "quit_after":
                # the program itself (not dbus-run-session or the harness inside it); the random
                # delay counts from when it exists, as it did before the harness sat in between
                def prog():
                    return subprocess.run(["pgrep", "-s", str(p.pid), "-f", "^python3 -X faulthandler "],
                                          capture_output=True, text=True).stdout.split()
                for _ in range(200):
                    if prog() or p.poll() is not None:
                        break
                    time.sleep(0.01)
                time.sleep(rnd.uniform(0.01, 0.08) if mode == "term_early" else rnd.uniform(0.25, 0.9))
                kids = prog()
                own_pids.update(session_pids(p.pid))
                for k in kids:
                    try:
                        os.kill(int(k), {"term": signal.SIGTERM, "term_early": signal.SIGTERM, "int": signal.SIGINT,
                                         "hup": signal.SIGHUP}[mode])
                    except OSError:
                        pass
            if mode == "quit_after":
                for _ in range(400):            # until it quits by itself (20 s at most)
                    own_pids.update(session_pids(p.pid))
                    if p.poll() is not None:
                        break
                    time.sleep(0.05)
            try:
                p.wait(20)
                hung = False
            except subprocess.TimeoutExpired:
                hung = True
            try:
                os.killpg(p.pid, signal.SIGKILL)       # the private bus's leftovers
            except OSError:
                pass
            p.wait()
            fo.seek(0)
            fe.seek(0)
            out, err = fo.read(), fe.read()
            fo.close()
            fe.close()
            if hung:
                bad.append(f"run {i} ({mode}) hung")
                continue
            for line in out.splitlines():
                if line.startswith("window shown") and " at " in line:
                    times.append(("shown", (float(line.rsplit(" ", 1)[1]) - t0) * 1000))
                if line.startswith("loaded") and " at " in line:
                    times.append(("loaded", (float(line.rsplit(" ", 1)[1]) - t0) * 1000))
            noise = ("portal", "dbus-daemon", "locale", "UTF-8", "Qt depends", "for more information", "PipeWire",
                     "A connection to the bus", "No session bus")
            errl = [l for l in err.splitlines() if l.strip() and not any(n in l for n in noise)]
            if p.returncode not in (0,) and not (mode == "term_early" and p.returncode in (-15, 143)):
                bad.append(f"run {i} ({mode}) exit {p.returncode}: {errl[-3:]}")
            elif errl:
                bad.append(f"run {i} ({mode}) stderr: {errl[-3:]}")
        cores_after = set(os.listdir("/var/lib/systemd/coredump")) if os.path.isdir("/var/lib/systemd/coredump") else set()
        def core_pid(name):        # core.<comm>.<uid>.<boot id>.<pid>.<usec>[.zst]
            parts = name.split(".")
            return int(parts[4]) if len(parts) > 5 and parts[4].isdigit() else None
        new_cores = [c for c in cores_after - cores_before if core_pid(c) in own_pids]
        check(not bad, "30 launches: clean exits, nothing on stderr" + ("\n    " + "\n    ".join(bad[:8]) if bad else ""))
        check(not new_cores, f"no core dumps {new_cores[:3]}")
        shown = sorted(t for k, t in times if k == "shown")
        loaded = sorted(t for k, t in times if k == "loaded")
        if shown:
            print(f"  start-up (spawn → window shown): median {shown[len(shown) // 2]:.0f} ms, "
                  f"min {shown[0]:.0f}, max {shown[-1]:.0f} ({len(shown)} runs)")
        if loaded:
            print(f"  start-up (spawn → list filled):  median {loaded[len(loaded) // 2]:.0f} ms, "
                  f"min {loaded[0]:.0f}, max {loaded[-1]:.0f}")
        rc = 0 if not FAILS else 1
    finally:
        if ses:
            ses.stop(ok=True)
        sb.leave()
        leaks = sb.cleanup()
    check(not leaks, f"nothing outlives the test: every sandbox process stopped {leaks[:3]}")
    if FAILS:
        rc = 1
    print(f"\n{COUNT[0] - len(FAILS)}/{COUNT[0]} checks passed")
    return rc


if __name__ == "__main__":
    if "--inner" in sys.argv:
        args = [a for a in sys.argv[1:] if a != "--inner"]
        inner(args[0] if args else "")
    else:
        sys.exit(main())
