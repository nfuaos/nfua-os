"""The window offscreen at scale 2 on the stand-in world, with the stand-in helper on a private bus:
Updates (list, Check for updates, Update selected, Update all, the hooks and Fix patches), Browse apps
(featured, search, details, Install), the red confirmation (removal, autoremove), a package file, Cancel,
History, the Claude gate, no helper. Pictures in ~/.cache/nfua-install-test/shots/ui-*-<look>.png.
    python3 tests/test_ui.py dark|light"""
import json
import os
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.realpath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, REPO)
from nfua_common.testing import offscreen          # noqa: E402
LOOK = (sys.argv[1:] or ["dark"])[0]
os.environ["NFUA_SHELL_THEME"] = LOOK
offscreen.setup(app="nfua-install")
from nfua_common.testing import require_harness    # noqa: E402
require_harness()
from nfua_common import testing                    # noqa: E402
from nfua_common.testing.check import Checks       # noqa: E402

import pwd                                         # noqa: E402
import busfix                                      # noqa: E402
import fixture                                     # noqa: E402

t = Checks("ui " + LOOK)
W = tempfile.mkdtemp(prefix="nfua-install-ui-")
fx = fixture.build(W)
SHOTS = os.environ.get("NFUA_INSTALL_SHOTS") or os.path.join(pwd.getpwuid(os.getuid()).pw_dir, ".cache",
                                                             "nfua-install-test", "shots")
os.makedirs(SHOTS, exist_ok=True)
fx.apply_env(NFUA_INSTALL_NO_MODAL="1", NFUA_INSTALL_GEPROTON_API="https://127.0.0.1:1/offline")
bus = busfix.start(fx)
os.environ["NFUA_INSTALL_BUS_ADDRESS"] = bus.address

from PyQt6.QtCore import Qt                          # noqa: E402
from nfua_install.ui import app as ui                # noqa: E402

qapp = ui.build()
seen = []          # every confirmation dialog shown
answers = []       # what the "user" answers: True / False / "tick" (tick the red box, then Continue)


def confirm(dlg):
    seen.append(dlg)
    a = answers.pop(0) if answers else False
    if callable(a):
        return a(dlg)
    if a == "tick":
        t.ok(not dlg.ok.isEnabled(), "Continue is greyed until the red box is ticked")
        dlg.tick.setChecked(True)
        t.ok(dlg.ok.isEnabled(), "... and enabled after")
        shot(dlg, "confirm-autoremove" if "no longer needed" in dlg.windowTitle() else "confirm-red")
        return True
    return bool(a)


app = ui.App(qapp, confirm=confirm)
win = app.win
win.show()


def spin(sec, cond):
    end = time.time() + sec
    while time.time() < end:
        qapp.processEvents()
        if cond():
            return True
        time.sleep(0.02)
    qapp.processEvents()
    return cond()


def shot(w, name):
    w.show()
    spin(0.3, lambda: False)
    w.grab().save(os.path.join(SHOTS, "ui-%s-%s.png" % (name, LOOK)))


def real_runs():
    return [c["args"] for c in fx.calls("apt-get") if "-s" not in c["args"]]


def wait_job(n_before, sec=40):
    ok = spin(sec, lambda: len(app.jobs) > n_before and app.jobs[-1]["result"] is not None)
    return app.jobs[-1] if ok else None


def wait_hooks(job, sec=20):
    return spin(sec, lambda: job.get("hooks") is not None)


def s_updates():
    t.ok(spin(10, lambda: app.helper is not None), "the helper is looked for")
    t.eq(app.helper, True, "the stand-in helper is found on the private bus")
    t.ok(not win.banner.isVisible(), "no banner when the helper is there")
    win.show_page("updates")
    page = win.pages["updates"]
    t.ok(spin(20, lambda: page.data is not None), "the updates list loads")
    t.eq(page.tree.topLevelItemCount(), 4, "3 updates + 1 new package")
    t.eq(page.tree.topLevelItem(0).text(0), "libfoo1", "the security update first")
    t.ok("3 updates waiting, 1 for security" in page.note.text(), "count and security", page.note.text())
    t.ok("heldpkg" in page.note.text() and "phasedpkg" in page.note.text(), "held and phased are named")
    t.ok(page.last.text().startswith("Last checked: ") and "never" not in page.last.text(), page.last.text())
    t.ok(page.review.isVisibleTo(page) and "1 package is no longer needed" in page.unneeded.text(), "unneeded packages")
    t.ok(page.all.isEnabled() and not page.some.isEnabled(), "Update all on, Update selected off until a tick")
    t.ok("only looked for and installed when you click" in page.sub.text(), "the page says nothing runs by itself")
    t.ok(spin(20, lambda: page.engine is not None), "automatic updates / update sets read")
    t.ok("Automatic updates are off." in page.auto_text.text() and not page.auto_b.isEnabled() and
         page.clean_b.isEnabled(),
         "live helper 1.2 from GetInfo: Remove old enabled; auto button stays off until timer exists",
         page.auto_text.text())
    t.eq(real_runs(), [], "opening the window ran nothing for real")
    shot(win, "updates")


def s_check():
    fx.set(pending={"editor-classic": "1.1-1"})
    n = len(app.jobs)
    confirmations = len(seen)
    app.check_updates()
    job = wait_job(n)
    t.ok(job and job["result"]["ok"], "Check for updates ran", job and job["result"])
    t.eq(real_runs()[-1][-1], "update", "only apt-get update ran")
    t.eq(len(seen), confirmations, "no confirmation for a check")
    page = win.pages["updates"]
    t.ok(spin(20, lambda: page.data is not None and page.tree.topLevelItemCount() == 5), "the list is read again",
         page.tree.topLevelItemCount())
    t.eq(fx.pkgs()["editor-classic"]["installed"], "1.0-1", "the check installed nothing")
    t.eq(job["hooks"], None, "no hooks after a check")


def s_update_selected():
    page = win.pages["updates"]
    page.tree.topLevelItem(0).setCheckState(0, Qt.CheckState.Checked)
    t.ok(page.some.isEnabled(), "a tick enables Update selected")
    answers.append(True)
    n = len(app.jobs)
    page.some.click()
    job = wait_job(n)
    dlg = seen[-1]
    t.eq(list(dlg.groups), ["Will be updated"], "the confirmation lists the update")
    t.eq(dlg.tick, None, "no red box for a plain update")
    t.ok(job and job["result"]["ok"], "update selected ran")
    t.eq(fx.pkgs()["libfoo1"]["installed"], "1.1-1", "libfoo1 updated")
    t.eq(fx.pkgs()["foo-tools"]["installed"], "1.0-1", "foo-tools left alone")
    t.ok(wait_hooks(job), "the hooks ran after the change")
    t.eq([(h["name"], h["rc"]) for h in job["hooks"]], [("check-patches", 0)], "check-patches OK")
    t.ok("check-patches: OK" in job["dialog"].after.text(), "shown in the progress window", job["dialog"].after.text())
    t.ok(job["dialog"].close_b.isEnabled() and not job["dialog"].stop.isEnabled(), "Close on, Cancel off at the end")
    job["dialog"].accept()


def s_update_all_and_fix():
    fx.set(patches="overwritten")
    answers.append(True)
    n = len(app.jobs)
    app.update(None)
    job = wait_job(n)
    dlg = seen[-1]
    t.eq(sorted(dlg.groups), ["Will be installed", "Will be updated"], "update all: updates and the new package")
    t.eq(sorted(n_ for n_, _v in dlg.groups["Will be updated"]), ["barview", "editor-classic", "foo-tools"],
         "every update but held and phased")
    t.ok(job and job["result"]["ok"], "update all ran")
    t.eq(fx.pkgs()["heldpkg"]["installed"], "5.0-1", "held stays")
    t.ok(wait_hooks(job), "hooks ran")
    d = job["dialog"]
    t.ok(d.fix.isVisibleTo(d) and "needs fixing" in d.after.text(), "check-patches needs fixing: Fix patches offered",
         d.after.text())
    shot(d, "job-fix")
    d.fix.click()
    t.ok(spin(10, lambda: job.get("fix") is not None), "Fix patches ran")
    t.eq(fx.world()["patches"], "ok", "patches fixed (stand-in)")
    d.accept()


def s_browse_install():
    win.show_page("browse")
    b = win.pages["browse"]
    t.ok(spin(20, lambda: b.tree.topLevelItemCount() == 2 and b.find_row("streamstudio") is not None),
         "Apps + Recommended unified groups")
    apps_g = b.tree.topLevelItem(0)
    rec_g = b.tree.topLevelItem(1)
    t.eq(apps_g.text(0), "Apps", "unified Apps group first")
    t.eq(rec_g.text(0), "Recommended", "the curated entries section")
    rec = rec_g.child(0)
    t.ok(rec.text(0) == "Core test fonts" and rec.text(1).startswith("Test fonts"), "our title and subtitle")
    app_keys = [apps_g.child(i).data(0, Qt.ItemDataRole.UserRole) for i in range(apps_g.childCount())]
    t.ok("streamstudio" in app_keys and "mediaplayer" in app_keys and "snapbrowser" not in app_keys and
         "no-such-app" not in app_keys, "featured apps included; snap wrapper and missing left out", app_keys)
    b.tree.setCurrentItem(b.find_row("streamstudio"))
    t.ok(spin(10, lambda: "30.0-1" in b.d_facts.text()), "details of streamstudio", b.d_facts.text())
    t.ok(b.b_install.isVisibleTo(b) and not b.b_remove.isVisibleTo(b), "Install offered, Remove not")
    shot(win, "browse")
    answers.append(True)
    n = len(app.jobs)
    b.b_install.click()
    job = wait_job(n)
    t.eq(sorted(x for x, _ in seen[-1].groups["Will be installed"]), ["libstream0", "streamstudio"],
         "the dependency is listed")
    t.ok(job and job["result"]["ok"] and fx.pkgs()["streamstudio"]["installed"] == "30.0-1", "installed")
    t.ok(spin(10, lambda: b.b_remove.isVisibleTo(b)), "after the install the details offer Remove")
    job["dialog"].accept()
    b.field.setText("editor")
    b.go.click()
    t.ok(spin(10, lambda: "result" in b.status.text()), "search results", b.status.text())
    t.ok("2 results" in b.status.text() and b.tree.topLevelItemCount() == 2, b.status.text())


def s_red_removal():
    answers.append(False)
    app.change("install", ["editor-new"])
    t.ok(spin(10, lambda: seen and "Will be REMOVED" in seen[-1].groups), "a conflict shows the removal")
    dlg = seen[-1]
    t.ok(dlg.tick is not None and not dlg.ok.isEnabled(), "red box, Continue greyed")
    t.ok(dlg.cancel.isDefault(), "Cancel is the default button when something is removed")
    t.eq(fx.pkgs()["editor-classic"]["installed"], "1.1-1", "Cancel: nothing changed")
    n = len(app.jobs)
    answers.append("tick")
    app.change("install", ["editor-new"])
    job = wait_job(n)
    t.ok(job and job["result"]["ok"], "ticked and continued: done", job and job["result"])
    t.eq((fx.pkgs()["editor-new"]["installed"], fx.pkgs()["editor-classic"]["installed"]), ("2.0-1", None), "replaced")
    job["dialog"].accept()


def s_autoremove():
    win.show_page("updates")
    page = win.pages["updates"]
    t.ok(spin(20, lambda: page.data is not None and page.review.isEnabled()), "Review... for unneeded packages")
    answers.append("tick")
    seen_before = len(seen)
    n = len(app.jobs)
    page.review.click()
    t.ok(spin(10, lambda: len(seen) > seen_before), "autoremove confirmation")
    job = wait_job(n)
    dlg = seen[-1]
    t.eq(dlg.windowTitle(), "Remove packages that are no longer needed", "its own title")
    t.ok("exact list" in dlg.findChildren(ui.QLabel)[1].text() or any("exact list" in l.text() for l in
                                                                       dlg.findChildren(ui.QLabel)), "says exact list")
    t.ok(job and job["result"]["ok"] and fx.pkgs()["oldlib"]["installed"] is None, "oldlib removed")
    job["dialog"].accept()


def s_deb():
    deb = fx.deb("localtool", "1.0-1", depends="libstream0")
    app.open_file(deb)
    d = win.pages["deb"]
    t.eq(win.page(), "deb", "the package file page")
    t.ok(spin(10, lambda: d.b_install.isEnabled()), "read and ready")
    t.ok("localtool 1.0-1" == d.name.text() and "SHA-256" in d.facts.text(), "name, version, checksum", d.facts.text())
    t.ok(d.trust.isVisibleTo(d), "the warning about package files from strangers")
    shot(win, "deb")
    answers.append(True)
    n = len(app.jobs)
    d.b_install.click()
    job = wait_job(n)
    t.ok(job and job["result"]["ok"] and fx.pkgs()["localtool"]["installed"] == "1.0-1", "the file is installed")
    job["dialog"].accept()
    bad = os.path.join(W, "notes.txt")
    open(bad, "w").write("x")
    app.open_file(bad)
    t.ok(app.messages and "is neither" in app.messages[-1], "another file type: a message")
    app.last_box.close()


def s_appimage():
    url = "https://updates.example.invalid/Pixelpad.AppImage.zsync"
    a1 = fixture.appimage(fx, "Pixelpad", "1.0", update="zsync|" + url)
    a2 = fixture.appimage(fx, "Pixelpad", "2.0", update="zsync|" + url, file_name="Pixelpad-new.AppImage")
    os.environ["CLAUDE_TEST_MARK"] = "1"
    try:
        app.open_file(a1)
        p = win.pages["appimage"]
        t.ok(spin(10, lambda: p.b_install.isEnabled()), "the AppImage page is read")
        n = len(app.messages)
        p.b_install.click()
        t.ok(len(app.messages) == n + 1 and "automation session" in app.messages[-1], "Install refused from an automation session")
        app.last_box.close()
    finally:
        del os.environ["CLAUDE_TEST_MARK"]
    t.eq(win.page(), "appimage", "the AppImage page")
    t.ok(p.name.text() == "Pixelpad 1.0" and "publisher" in p.facts.text() and "Applications" in p.facts.text(),
         "name, version, update source, target folder", p.facts.text())
    t.ok(p.icon.pixmap() is not None and not p.icon.pixmap().isNull(), "its own icon is shown")
    t.ok("without a sandbox" in p.trust.text() and p.trust.isVisibleTo(p), "the no-sandbox warning")
    shot(win, "appimage")
    n = len(app.messages)
    p.b_install.click()
    t.ok(spin(10, lambda: len(app.messages) > n), "installed")
    t.ok("is installed" in app.messages[-1], app.messages[-1])
    app.last_box.close()
    t.ok(not os.path.exists(os.path.join(W, "APPRUN-WAS-RUN")), "the AppImage was never run")
    win.show_page("appimages")
    t.eq(win.page(), "sources", "appimages opens Sources & History")
    q = win.pages["sources"].appimages
    t.eq(q.tree.topLevelItemCount(), 1, "listed under AppImages")
    q.tree.setCurrentItem(q.tree.topLevelItem(0))
    t.ok(q.b_update.isEnabled() and q.b_remove.isEnabled(), "Check for update and Remove on")
    shot(win, "appimages")
    fixture.zsync_source(fx, url, a2)
    answers.append(True)
    n = len(app.messages)
    import socket as _socket
    _real_gai = _socket.getaddrinfo
    _socket.getaddrinfo = lambda h, p, *a, **kw: (
        [(_socket.AF_INET, _socket.SOCK_STREAM, 6, "", ("93.184.216.34", p or 443))]
        if str(h).endswith(".example.invalid") else _real_gai(h, p, *a, **kw)
    )
    try:
        q.b_update.click()
        t.ok(spin(15, lambda: len(app.messages) > n), "update finished")
    finally:
        _socket.getaddrinfo = _real_gai
    t.ok(url in getattr(seen[-1], "text", ""), "the download address was shown before")
    t.ok("publisher" in seen[-1].text and seen[-1].warn is None, "said to come from the publisher; https: no red")
    t.ok("updated to 2.0" in app.messages[-1], app.messages[-1])
    app.last_box.close()
    t.eq(q.tree.topLevelItem(0).text(1), "2.0", "the list shows 2.0")
    a3 = fixture.appimage(fx, "Oldsite", "1.0", update="zsync|http://plain.example.invalid/Oldsite.zsync")
    app.open_file(a3)
    t.ok(spin(10, lambda: p.b_install.isEnabled() and "plain http" in p.trust.text()), "plain http: red note on the page")
    p.b_install.click()
    t.ok(spin(10, lambda: app.messages and "Oldsite is installed" in app.messages[-1]), "installed")
    app.last_box.close()
    win.show_page("appimages")
    old = [q.tree.topLevelItem(i) for i in range(q.tree.topLevelItemCount()) if q.tree.topLevelItem(i).text(0) == "Oldsite"]
    q.tree.setCurrentItem(old[0])
    n_msg0 = len(app.messages)
    n_seen0 = len(seen)
    q.b_update.click()
    t.ok(spin(10, lambda: len(app.messages) > n_msg0), "plain http AppImage update refuses with message")
    t.ok("HTTPS" in app.messages[-1] and len(seen) == n_seen0,
         "never invites confirmation on plain http update URL", app.messages[-1])
    app.last_box.close()
    import shutil
    real_which = shutil.which
    shutil.which = lambda cmd, *a, **kw: None if cmd == "zsync" else real_which(cmd, *a, **kw)
    try:
        n_msg = len(app.messages)
        n_seen = len(seen)
        q.b_update.click()
        t.ok(spin(10, lambda: len(app.messages) > n_msg), "missing zsync + plain http refuses with HTTPS message")
        t.ok("HTTPS" in app.messages[-1] and len(seen) == n_seen,
             "never asks or invokes zsync when absent on plain http", app.messages[-1])
        app.last_box.close()
    finally:
        shutil.which = real_which
    answers.append(True)
    q.b_remove.click()
    q.tree.setCurrentItem([q.tree.topLevelItem(i) for i in range(q.tree.topLevelItemCount())
                           if q.tree.topLevelItem(i).text(0) == "Pixelpad"][0])
    answers.append(False)
    q.b_remove.click()
    t.eq(q.tree.topLevelItemCount(), 1, "No: kept")
    answers.append(True)
    q.b_remove.click()
    t.eq(q.tree.topLevelItemCount(), 0, "Yes: removed")
    t.ok(any(n_.startswith("Pixelpad") for n_ in fixture.trashed(fx)), "to the Recycle Bin")


def s_cancel():
    fx.set(slow=3)
    answers.append(True)
    n = len(app.jobs)
    app.change("install", ["gamelauncher"])
    t.ok(spin(15, lambda: len(app.jobs) > n and app.jobs[-1]["dialog"].step.text().startswith("Retrieving")),
         "downloading", app.jobs[-1]["dialog"].step.text() if len(app.jobs) > n else None)
    d = app.jobs[-1]["dialog"]
    t.ok(d.stop.isEnabled(), "Cancel is on while downloading")
    d.stop.click()
    job = wait_job(n)
    t.ok(job and job["result"]["cancelled"], "cancelled", job and job["result"])
    t.ok("Nothing was installed" in d.what.text(), d.what.text())
    t.eq(fx.pkgs()["gamelauncher"]["installed"], None, "nothing installed")
    fx.set(slow=0)
    d.accept()


def s_flatpak():
    win.show_page("flatpak")
    t.eq(win.page(), "sources", "flatpak opens Sources & History")
    f = win.pages["sources"].flatpak
    t.ok(spin(10, lambda: f.state is not None), "Flatpak page read")
    t.ok(f.b_on.isVisibleTo(f) and not f.body.isVisibleTo(f) and "off" in f.off.text(), "off: Turn on Flatpak")
    shot(win, "flatpak-off")
    answers.append(True)
    jobs = len(app.jobs)
    f.b_on.click()
    t.ok(spin(30, lambda: len(app.jobs) > jobs and app.jobs[-1]["result"] is not None), "the package job ran")
    t.eq(seen[-1].groups.get("Will be installed"), [("flatpak", "1.16.6-1")], "the plan showed the package")
    app.jobs[-1]["dialog"].accept()
    t.ok(spin(10, lambda: f.b_hub.isVisibleTo(f)), "on: Add Flathub offered, nothing added by itself")
    answers.append(True)
    f.b_hub.click()
    t.ok("dl.flathub.org" in seen[-1].text, "the address is shown before")
    t.ok(spin(10, lambda: f.body.isVisibleTo(f)), "Flathub added: search and the list")
    f.field.setText("paint")
    f.go.click()
    t.ok(spin(10, lambda: f.results.topLevelItemCount() == 1), "search result")
    f.results.setCurrentItem(f.results.topLevelItem(0))
    answers.append(True)
    # M-16: the catalog lists this app as a Chromium-based browser for the install below
    import copy as _c
    progs = _c.deepcopy(fixture.PROGRAMS)
    progs["programs"].append({"id": "painter-web", "title": "Painter", "names": ["painter"], "publisher": "P",
                              "about": "A browser", "route": {"via": "flathub", "id": "org.example.Painter",
                                                              "browser_flags": "painter-flags.conf"}})
    fx.set_programs(progs)
    hw = len(fx.hwsetup_calls())
    f.b_install.click()
    t.ok(spin(15, lambda: getattr(app, "local_jobs", []) and app.local_jobs[-1]["result"] is not None), "installed")
    t.ok("your whole home folder" in seen[-1].text and "for you only" in seen[-1].text, "permissions shown first",
         seen[-1].text)
    calls = fx.hwsetup_calls()[hw:]
    t.eq([c["argv"] for c in calls], [["--user", "--browser", "org.example.Painter=painter-flags.conf"]],
         "M-16: after a catalog browser's install the job runs Hardware setup for its flags file", calls)
    t.ok("stand-in hardware setup" in app.local_jobs[-1]["dialog"].log.toPlainText(),
         "M-16: Hardware setup's lines are in the job window", app.local_jobs[-1]["dialog"].log.toPlainText()[-400:])
    fx.set_programs(fixture.PROGRAMS)
    app.local_jobs[-1]["dialog"].accept()
    t.ok(spin(10, lambda: f.mine.topLevelItemCount() == 1), "listed under Installed for you")
    shot(win, "flatpak")
    fp_path = os.path.join(fx.root, "standin", "flatpak.json")
    import json as _j
    fp = _j.load(open(fp_path))
    fp["catalog"]["org.example.Painter"]["version"] = "2.1"
    _j.dump(fp, open(fp_path, "w"))
    f.b_check.click()
    t.ok(spin(10, lambda: f.b_update.isEnabled() and f.mine.topLevelItem(0).text(2) == "2.1"), "update found")
    n = len(app.local_jobs)
    f.b_update.click()
    t.ok(spin(15, lambda: len(app.local_jobs) > n and app.local_jobs[-1]["result"] is not None), "updated")
    app.local_jobs[-1]["dialog"].accept()
    t.ok(spin(10, lambda: f.mine.topLevelItemCount() == 1 and f.mine.topLevelItem(0).text(1) == "2.1"), "now 2.1")
    f.mine.setCurrentItem(f.mine.topLevelItem(0))
    answers.append(True)
    n = len(app.local_jobs)
    f.b_remove.click()
    t.ok(spin(15, lambda: len(app.local_jobs) > n and app.local_jobs[-1]["result"] is not None), "removed")
    app.local_jobs[-1]["dialog"].accept()
    t.ok(spin(10, lambda: f.mine.topLevelItemCount() == 0), "gone from the list")


def s_extras():
    win.show_page("extras")
    e = win.pages["extras"]
    t.ok(spin(15, lambda: e.data is not None), "Components & Extras is read")
    gb, gc = e.tree.topLevelItem(0), e.tree.topLevelItem(1)
    t.eq((gb.text(0), gc.text(0)), ("Bundles", "Components"), "two groups")
    names_ = [gc.child(i).text(0) for i in range(gc.childCount())]
    t.ok("Fake game part" in names_ and "Not pinned" in names_, names_)
    row = {gc.child(i).text(0): gc.child(i) for i in range(gc.childCount())}
    t.eq(row["Not pinned"].text(1), "not available", "a part that is not ready says so")
    e.tree.setCurrentItem(row["Not pinned"])
    t.ok(not e.b_install.isEnabled() and "not pinned" in e.d_plan.text(), "and cannot be installed", e.d_plan.text())
    e.tree.setCurrentItem(gb.child(0))
    t.ok("1. Open the studio." in e.d_guide.text(), "a bundle shows its guide")
    shot(win, "extras")
    e.tree.setCurrentItem(row["Fake game part"])
    t.ok("extra-codec" in e.d_plan.text() and "install.py" in e.d_plan.text(), "packages, then the installer",
         e.d_plan.text())
    os.environ["CLAUDE_TEST_MARK"] = "1"
    try:
        n = len(app.messages)
        e.b_install.click()
        t.ok(len(app.messages) == n + 1 and "automation session" in app.messages[-1], "refused from an automation session")
        app.last_box.close()
    finally:
        del os.environ["CLAUDE_TEST_MARK"]
    answers.extend([True, True])          # the installers to run, then the package plan
    jobs = len(app.jobs)
    e.b_install.click()
    t.ok(spin(30, lambda: getattr(app, "extras_jobs", []) and app.extras_jobs[-1]["result"] is not None),
         "packages, then the part's installer ran")
    t.ok(len(app.jobs) == jobs + 1 and app.jobs[-1]["result"]["ok"], "the package job went through the helper")
    t.eq(fx.pkgs()["extra-codec"]["installed"], "1.0-1", "extra-codec installed (fake world)")
    t.ok(app.extras_jobs[-1]["result"]["ok"], "the installer ended well", app.extras_jobs[-1]["result"])
    t.ok(os.access(os.path.join(fx.home, ".local", "bin", "nfua-fakegame"), os.X_OK), "the part's command exists")
    t.ok(spin(10, lambda: e.data is not None and any(
        e.tree.topLevelItem(1).child(i).text(0) == "Fake game part" and e.tree.topLevelItem(1).child(i).text(1) ==
        "installed" for i in range(e.tree.topLevelItem(1).childCount()))), "the page shows it installed")
    app.extras_jobs[-1]["dialog"].accept()
    gc = e.tree.topLevelItem(1)
    e.tree.setCurrentItem([gc.child(i) for i in range(gc.childCount()) if gc.child(i).text(0) == "Fake game part"][0])
    t.ok(e.b_remove.isEnabled(), "Remove offered")
    answers.append(True)
    e.b_remove.click()
    t.ok(spin(20, lambda: app.extras_jobs[-1]["result"] is not None and "nfua-fakegame" in
                          " ".join(app.extras_jobs[-1]["steps"][0]["argv"])), "removed with its own --undo")
    t.ok(not os.path.exists(os.path.join(fx.home, ".local", "bin", "nfua-fakegame")), "its command is gone")
    t.eq(fx.pkgs()["extra-codec"]["installed"], "1.0-1", "the package it needed stays (said in the question)")
    app.extras_jobs[-1]["dialog"].accept()


def s_select():
    """--page extras --select: rows ticked, unknown ids in a note, the plan of the ticked ones; nothing runs."""
    e = win.pages["extras"]
    runs, jobs, xjobs, hist = len(real_runs()), len(app.jobs), len(getattr(app, "extras_jobs", [])), len(history_rows())
    win.show_page("updates")
    t.eq(app.command("SELECT\tstreamer\tcodec\tnope\t<b>bold</b>\tstreamer"), "OK", "SELECT from a second start")
    t.eq(win.page(), "extras", "Components & Extras is shown")
    t.ok(spin(15, lambda: e.ticked() == ["streamer", "codec"]), "the known bundle and part are ticked", e.ticked())
    ticked_rows = [it.text(0) for it in e.rows() if it.checkState(0) == Qt.CheckState.Checked]
    t.eq(ticked_rows, ["Fake streamer", "Fake game part"], "ticked rows by name")
    t.ok(e.note.isVisibleTo(win) and "Not known here, left out: nope, <b>bold</b>." in e.note.text(),
         "unknown ids are named in a note", e.note.text())
    t.eq(e.note.textFormat(), Qt.TextFormat.PlainText, "the note shows ids as plain text")
    t.ok("Ticked for you: Fake streamer, Fake game part." in e.note.text() and "press Install" in e.note.text(),
         "the note says nothing installs before Install", e.note.text())
    t.eq(e.b_install.text().replace("&", ""), "Install ticked (2)", "Install names the ticked count")
    t.ok(e.b_install.isEnabled(), "Install is offered")
    t.ok(all(x in e.d_plan.text() for x in ("nfua-fakeoverlay/install.py", "rec-build.sh",
                                            "nfua-fakegame/install.py")), "the plan covers every ticked part", e.d_plan.text())
    t.eq(e.current(), "streamer", "the first ticked row is the current one")
    shot(win, "extras-select")
    t.eq((len(real_runs()), len(app.jobs), len(getattr(app, "extras_jobs", [])), len(history_rows())),
         (runs, jobs, xjobs, hist), "nothing ran: no apt job, no installer, no history row")
    e.select(["onlyunknown"])
    t.ok(spin(5, lambda: e.ticked() == []), "a later --select replaces the ticks", e.ticked())
    t.eq(e.note.text(), "Not known here, left out: onlyunknown.", "only the note when no id is known")
    t.eq(e.b_install.text().replace("&", ""), "Install", "nothing ticked: Install acts on the current row again")
    e.select(["codec"])
    gc = e.tree.topLevelItem(1)
    other = [gc.child(i) for i in range(gc.childCount()) if gc.child(i).data(0, Qt.ItemDataRole.UserRole) == "overlay"][0]
    other.setCheckState(0, Qt.CheckState.Checked)
    t.eq(e.ticked(), ["overlay", "codec"], "the user can tick more by hand")
    e.data = None
    e.shown()
    t.ok(spin(15, lambda: e.data is not None) and e.ticked() == ["overlay", "codec"], "ticks survive a refresh",
         e.ticked())
    os.environ["CLAUDE_TEST_MARK"] = "1"
    try:
        n = len(app.messages)
        e.b_install.click()
        t.ok(len(app.messages) == n + 1 and "automation session" in app.messages[-1], "Install ticked: still refused from "
                                                                                  "an automation session")
        app.last_box.close()
    finally:
        del os.environ["CLAUDE_TEST_MARK"]
    answers.append(False)                 # the user says No to the installers
    e.b_install.click()
    t.ok(seen and seen[-1].text.startswith("These installers run as you") and "nfua-fakeoverlay" in seen[-1].text
         and "nfua-fakegame" in seen[-1].text, "Install asks first, naming every ticked part's installer",
         seen[-1].text if seen else None)
    t.eq((len(real_runs()), len(app.jobs), len(getattr(app, "extras_jobs", []))), (runs, jobs, xjobs),
         "No: nothing ran")
    # a real second start: run.py --page extras --select ... hands the line to this window's socket
    sock = os.path.join(W, "second.sock")
    os.environ["NFUA_INSTALL_SERVER"] = sock
    from nfua_common.qt.instance import QtLineServer
    srv = QtLineServer(sock, lambda l, _pid: app.command(l), parent=qapp)
    srv.listen()
    try:
        win.show_page("history")
        env = dict(os.environ)
        env.pop("DISPLAY", None)
        p = subprocess.Popen([sys.executable, os.path.join(REPO, "run.py"), "--page", "extras", "--select", "streamer",
                              "ghost"], env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        t.ok(spin(30, lambda: p.poll() is not None), "the second start hands over and ends")
        t.eq(p.returncode, 0, "... with 0", p.stdout.read())
        t.ok(spin(15, lambda: win.page() == "extras" and e.ticked() == ["streamer"]),
             "the running window shows Components & Extras with the bundle ticked", e.ticked())
        t.eq(e.note.text().splitlines()[-1], "Not known here, left out: ghost.", "and the note")
    finally:
        srv.close()
        del os.environ["NFUA_INSTALL_SERVER"]
    t.eq((len(real_runs()), len(app.jobs), len(getattr(app, "extras_jobs", [])), len(history_rows())),
         (runs, jobs, xjobs, hist), "still nothing ran")
    e.select([])
    spin(5, lambda: e.ticked() == [])


def history_rows():
    from nfua_install import history
    return history.read()


def s_history():
    win.show_page("history")
    t.eq(win.page(), "sources", "history opens Sources & History")
    h = win.pages["sources"].history
    t.ok(h.tree.topLevelItemCount() >= 7, "history rows", h.tree.topLevelItemCount())
    t.eq(h.tree.topLevelItem(0).text(1), "Flatpak", "the newest first")
    shot(win, "history")



def s_gate():
    for var in ("CLAUDE_TEST_MARK", "ANTIGRAVITY_AGENT", "AGY_SESSION"):
        os.environ[var] = "1"
        try:
            runs = len(real_runs())
            n = len(app.messages)
            app.check_updates()
            app.change("install", ["gamelauncher"])
            app.update(None)
            t.eq(len(app.messages), n + 3, "%s: three refusals" % var)
            t.ok(all("automation session" in m for m in app.messages[-3:]), "%s: each says automation session" % var)
            t.eq(len(real_runs()), runs, "%s: nothing ran" % var)
            app.helper_known(True)
            t.ok(win.banner.isVisibleTo(win) and "Read-only" in win.banner.text(), "%s: read-only banner" % var)
            if var == "CLAUDE_TEST_MARK":
                shot(win, "readonly")
            if app.last_box:
                app.last_box.close()
        finally:
            del os.environ[var]


def s_no_helper():
    os.environ["NFUA_INSTALL_BUS_ADDRESS"] = "unix:path=%s/no-bus" % W
    try:
        app.helper_known(False)
        t.ok(win.banner.isVisibleTo(win) and "not installed" in win.banner.text(), "banner without the helper")
        n = len(app.messages)
        app.change("install", ["gamelauncher"])
        t.ok(len(app.messages) == n + 1 and "not installed" in app.messages[-1], "a change says the helper is missing")
        if app.last_box:
            app.last_box.close()
    finally:
        os.environ["NFUA_INSTALL_BUS_ADDRESS"] = bus.address


def s_second_start():
    t.eq(app.command("PAGE browse"), "OK", "PAGE from a second start")
    t.eq(win.page(), "browse", "the page is shown")
    t.eq(app.command("NOPE"), None, "unknown line: None")


def s_engine():
    """Automatic updates, update sets with Undo and Remove old: the same --updates engine Settings drives."""
    import shutil
    R = fx.root
    os.makedirs(os.path.join(R, "usr/local/libexec/nfua-install"), exist_ok=True)
    open(os.path.join(R, "usr/local/libexec/nfua-install/nfua-install-helper"), "w").write('VERSION = "1.1"\n')
    os.makedirs(os.path.join(R, "etc/systemd/system"), exist_ok=True)
    for u in ("nfua-update.timer", "nfua-update.service"):
        shutil.copy(os.path.join(REPO, "system", u), os.path.join(R, "etc/systemd/system"))
    fx.reset()
    shutil.rmtree(os.path.join(R, "var/lib/nfua-install/rollback"), ignore_errors=True)   # sets of the tests above
    cache = os.path.join(R, "var/cache/apt/archives")
    os.makedirs(cache, exist_ok=True)
    shutil.copy(fx.deb("libfoo1", "1.0-1"), os.path.join(cache, "libfoo1_1.0-1_amd64.deb"))
    app.helper_known(True)                                 # the banner of s_no_helper goes
    win.show_page("updates")
    page = win.pages["updates"]
    page.engine = None
    app.load_updates()
    t.ok(spin(20, lambda: page.engine is not None and page.auto_b.isEnabled()), "helper 1.1: Automatic updates on")
    t.ok(page.clean_b.isEnabled() and not page.sets.isVisibleTo(page), "Remove old on; no update sets yet")

    def set_auto(dlg):
        t.ok(not dlg.day.isEnabled(), "Day greyed while off / daily")
        dlg.on.setChecked(True)
        dlg.schedule.setCurrentIndex(1)
        t.ok(dlg.day.isEnabled(), "Day on for weekly")
        dlg.day.setCurrentIndex(6)
        dlg.mode.setCurrentIndex(1)
        shot(dlg, "auto")
        return True
    answers.append(set_auto)
    n = len(app.jobs)
    app.auto_settings()
    job = wait_job(n, 60)
    t.ok(job and job["rc"] == 0, "automatic updates switched on through the engine", job and job["result"])
    t.ok(json.load(open(os.path.join(R, "standin/systemd.json")))["enabled"] == ["nfua-update.timer"],
         "the timer is enabled (stand-in systemctl)")
    t.ok(spin(20, lambda: "on: every Sunday at 03:30" in page.auto_text.text()), "the page says so",
         page.auto_text.text())
    job["dialog"].accept()

    answers.append(True)
    n = len(app.jobs)
    app.update(["libfoo1"])
    job = wait_job(n, 60)
    t.ok(job and job["result"].get("set"), "an update makes an update set", job and job["result"])
    job["dialog"].accept()
    t.ok(spin(20, lambda: page.sets.topLevelItemCount() == 1 and page.undo_b.isEnabled()),
         "Recent updates: the set, Undo on")
    t.ok("libfoo1 1.1-1" in page.sets.topLevelItem(0).text(2) and page.sets.topLevelItem(0).text(1) == "you",
         "the set's row", page.sets.topLevelItem(0).text(2))
    shot(win, "updates-engine")
    answers.append("tick")
    n = len(app.jobs)
    page.undo_b.click()
    job = wait_job(n, 60)
    t.eq(list(seen[-1].groups), ["Will be DOWNGRADED"], "Undo: the downgrade in red, ticked to continue")
    t.ok(job and job["rc"] == 0, "undone", job and job["result"])
    t.eq(fx.pkgs()["libfoo1"]["installed"], "1.0-1", "libfoo1 back at 1.0-1")
    t.ok(any("check-patches" in (h.get("name") or "") for h in job["hooks"] or []), "hooks ran after the undo")
    job["dialog"].accept()
    t.ok(spin(20, lambda: page.sets.topLevelItemCount() == 1 and "undone" in page.sets.topLevelItem(0).text(3)
              and not page.undo_b.isEnabled()), "the set is shown as undone; Undo off")

    shutil.copy(fx.deb("libfoo1", "0.9-1"), os.path.join(cache, "libfoo1_0.9-1_amd64.deb"))

    def clean(dlg):
        t.ok(set(dlg.ticks) >= {"cache", "autoremove"}, "Remove old: the kinds", list(dlg.ticks))
        t.ok("cache" in dlg.kinds() and "autoremove" not in dlg.kinds(), "unneeded packages are not ticked at first")
        dlg.ticks["autoremove"].setCheckState(0, Qt.CheckState.Checked)
        t.ok(not dlg.ok.isEnabled(), "Remove greyed until the red tick")
        dlg.red_tick.setChecked(True)
        t.ok(dlg.ok.isEnabled() and dlg.total.text().startswith("Space freed: "), "then on, with the space freed")
        shot(dlg, "clean")
        return True
    answers.append(clean)
    n = len(app.jobs)
    app.remove_old()
    job = wait_job(n, 90)
    t.ok(job and job["rc"] == 0, "Remove old ran", job and job["result"])
    t.ok(not os.path.exists(os.path.join(cache, "libfoo1_0.9-1_amd64.deb")) and
         os.path.exists(os.path.join(cache, "libfoo1_1.0-1_amd64.deb")), "the old cached file went, the installed one stayed")
    t.eq(fx.pkgs()["oldlib"]["installed"], None, "the unneeded package was removed (ticked + red tick)")
    job["dialog"].accept()
    fx.reset()


def s_licence():
    """Browse > Install of a package that asks for its licence while it is set up (helper 1.2)."""
    R = fx.root
    open(os.path.join(R, "usr/local/libexec/nfua-install/nfua-install-helper"), "w").write('VERSION = "1.2"\n')
    qs = [{"name": "fonts-core/present-eula", "type": "note", "description": "Licence of the core fonts",
           "extended": "END-USER LICENCE\n\nYou may use these fonts.\nYou may not sell them."},
          {"name": "fonts-core/accepted-eula", "type": "boolean", "description": "Do you accept the licence terms?",
           "default": "false"}]
    for accept in (False, True):
        fx.reset()
        w = fx.world()
        w["packages"]["fonts-core-installer"] = fixture.pkg(None, "3.8-1", "Installer for core fonts", debconf=qs,
                                                            needs_true="fonts-core/accepted-eula")
        fx._write(w)

        def answer(dlg, accept=accept):
            t.ok(dlg.licence and dlg.windowTitle() == "Licence agreement", "the licence dialog")
            txt = dlg.findChild(ui.QPlainTextEdit, "q-text")
            t.ok(txt is not None and "You may not sell them." in txt.toPlainText(), "the package's own licence text")
            t.ok(dlg.licence_only and dlg.decline_b.isDefault() and not dlg.accept_b.isDefault(),
                 "one click: Accept or Decline, Decline is the default button")
            if accept:
                shot(dlg, "licence")
                dlg.accept_b.click()
            else:
                dlg.decline_b.click()
            return True
        answers.extend([True, answer])
        n = len(app.jobs)
        app.change("install", ["fonts-core-installer"])
        job = wait_job(n, 60)
        res = job and job["result"]
        if accept:
            t.ok(res and res["ok"] and fx.pkgs()["fonts-core-installer"]["installed"] == "3.8-1",
                 "accepted in the window: installed", res)
            t.ok(wait_hooks(job), "the after-change checks ran")
        else:
            t.ok(res and res.get("declined") and fx.pkgs()["fonts-core-installer"]["installed"] is None and
                 "not accepted" in job["dialog"].what.text(), "declined in the window: stopped cleanly, said why",
                 job and job["dialog"].what.text())
        job["dialog"].accept()
    fx.reset()


def s_curated():
    """Browse apps > Recommended > the curated entry: deep link, the archive part turned on in the same install,
    Install -> Accept (two clicks), a download that fails -> Retry / Remove, Remove."""
    import glob
    R = fx.root
    FOLDER = R + "/usr/share/fonts/truetype/corefonts-test"
    Q = "fonts-core/accepted-eula"

    def world(component_on, results):
        fx.reset()
        sd = os.path.join(R, "etc/apt/sources.list.d")
        os.makedirs(sd, exist_ok=True)
        open(os.path.join(sd, "ubuntu.sources"), "w").write(
            "Types: deb\nURIs: http://archive.ubuntu.com/ubuntu\nSuites: resolute\nComponents: main universe%s\n" %
            (" multiverse" if component_on else ""))
        for f in glob.glob(FOLDER + "/*"):
            os.unlink(f)
        w = fx.world()
        pkg = fixture.pkg(None, "3.8-1", "Installer for core fonts", needs_true=Q, decline_exit=0,
                          debconf=[{"name": "fonts-core/present-eula", "type": "note", "description": "Core fonts licence",
                                    "extended": "You may use these fonts."},
                                   {"name": Q, "type": "boolean", "description": "Do you accept the licence terms?",
                                    "default": "false"}],
                          data_download={"folder": "/usr/share/fonts/truetype/corefonts-test", "count": 12,
                                         "results": list(results), "seconds": 1})
        w["components"] = {"multiverse": {"fonts-core-installer": pkg}}
        if component_on:
            w["packages"]["fonts-core-installer"] = pkg
        fx._write(w)

    def accept(dlg):
        dlg.accept_b.click()
        return True

    helper_file = os.path.join(R, "usr/local/libexec/nfua-install/nfua-install-helper")
    open(helper_file, "w").write('VERSION = "1.1"\n')
    world(False, ["ok"])
    old_bus = os.environ.get("NFUA_INSTALL_BUS_ADDRESS")
    bus11 = busfix.start(fx, version="1.1", name="bus11")
    os.environ["NFUA_INSTALL_BUS_ADDRESS"] = bus11.address
    try:
        n = len(app.jobs)
        msgs = len(app.messages)
        app.install_entry("core-fonts")
        t.ok(spin(5, lambda: len(app.messages) > msgs) and "older" in app.messages[-1] and len(app.jobs) == n,
             "helper 1.1: the entry is not installed half (no licence, no font check): said so", app.messages[-1:])
        app.retry_entry("core-fonts")
        t.ok(len(app.jobs) == n and "older" in app.messages[-1], "Retry with helper 1.1: the same")
    finally:
        if old_bus is None:
            os.environ.pop("NFUA_INSTALL_BUS_ADDRESS", None)
        else:
            os.environ["NFUA_INSTALL_BUS_ADDRESS"] = old_bus
        bus11.stop()
    if app.last_box:
        app.last_box.close()
    open(helper_file, "w").write('VERSION = "1.2"\n')
    win.show_page("browse")
    b = win.pages["browse"]
    b.loaded = False
    t.eq(app.command("ENTRY\tcore-fonts"), "OK", "a second start's ENTRY line (the deep link)")
    t.ok(spin(20, lambda: b.entry_id == "core-fonts" and b.b_install.isVisible()), "the entry is picked, Install on",
         (b.entry_id, b.status.text()))
    t.ok(b.d_name.text() == "Core test fonts" and "multiverse" in b.d_facts.text(), "our title; the archive part is "
         "named", b.d_facts.text())
    shot(win, "curated")
    n_conf = len(seen)
    answers.extend([True, accept])                      # "turn on multiverse and install?" -> yes; licence -> Accept
    n = len(app.jobs)
    b.b_install.click()
    job = wait_job(n, 60)
    t.ok(job and job["result"]["ok"], "installed with multiverse turned on in the same job", job and job["result"])
    t.eq(len(seen) - n_conf, 2, "two answers from the user: the archive part, Accept")
    t.eq(len(glob.glob(FOLDER + "/*.ttf")), 12, "the fonts arrived")
    t.ok(wait_hooks(job), "after-change checks")
    job["dialog"].accept()

    world(True, ["timeout", "ok"])
    b.pick(b.tree.currentItem())
    t.ok(spin(20, lambda: b.b_install.isVisible()), "Install on (the archive part is already on)")
    n_conf = len(seen)
    answers.append(accept)                              # no plan dialog: nothing red
    n = len(app.jobs)
    b.b_install.click()
    job = wait_job(n, 60)
    t.eq(len(seen) - n_conf, 1, "two clicks: Install, then Accept (no plan dialog when nothing is removed)")
    d = job["dialog"]
    t.ok(not job["result"]["ok"] and "could not be downloaded" in d.what.text(), "a failed download: said plainly",
         d.what.text())
    t.ok(d.retry.isVisibleTo(d) and d.remove.isVisibleTo(d), "Retry and Remove offered")
    from nfua_install import history
    t.ok(history.read()[-1]["ok"] is False and history.read()[-1].get("entry") == "core-fonts",
         "history: a failed install, not a success")
    shot(d, "curated-failed")
    n = len(app.jobs)
    d.retry.click()
    job = wait_job(n, 60)
    t.ok(job and job["result"]["ok"] and len(glob.glob(FOLDER + "/*.ttf")) == 12, "Retry: the fonts arrived",
         job and job["result"])
    job["dialog"].accept()
    t.ok(spin(20, lambda: b.b_remove.isVisible() and not b.b_retry.isVisible()), "installed: Remove on, no Retry")
    answers.append(True)
    n = len(app.jobs)
    b.b_remove.click()
    job = wait_job(n, 60)
    t.ok(job and job["result"]["ok"] and fx.pkgs()["fonts-core-installer"]["installed"] is None,
         "Remove works like any package")
    job["dialog"].accept()
    fx.reset()


def s_smart_search():
    """Search for a program that is not made for Linux: the card above the results, its rows, Open in browser,
    Pin as app; a packaged name gets no card."""
    fx.reset()
    win.show_page("browse")
    b = win.pages["browse"]
    b.field.setText("pixelshp")
    b.go.click()
    t.ok(spin(20, lambda: b.tree.topLevelItemCount() >= 1 and getattr(b, "card", None) is not None),
         "a typo of a known name: the card", b.status.text())
    g = b.tree.topLevelItem(0)
    t.eq(g.text(0), "Pixelshop isn't made for Linux. Similar:", "the card's line, first")
    t.eq([g.child(i).text(0) for i in range(g.childCount())], ["streamstudio", "Web Editor", "Paid Web Editor",
                                                               "Maker Studio"], "its rows")
    t.eq([g.child(i).text(2) for i in range(1, g.childCount())], ["Web · Free", "Web · Paid plan", "Maker's site · Free"],
         "badges in the third column")
    shot(win, "smart-search")
    b.tree.setCurrentItem(g.child(1))
    t.ok(b.b_open.isVisibleTo(b) and b.b_pin.isVisibleTo(b) and not b.b_install.isVisibleTo(b) and
         "web.example.invalid" in b.d_facts.text(), "a web app: Open in browser + Pin as app", b.d_facts.text())
    n = len(fx.calls("xdg-open"))
    b.b_open.click()
    t.ok(spin(5, lambda: len(fx.calls("xdg-open")) == n + 1) and fx.calls("xdg-open")[-1]["args"] ==
         ["https://web.example.invalid/"], "Open in browser: through the stand-in")
    b.b_pin.click()
    desk = os.path.join(fx.home, ".local/share/applications/nfua-webapp-webedit.desktop")
    t.ok(os.path.isfile(desk) and "--app=https://web.example.invalid/" in open(desk).read(),
         "Pin as app: the menu entry in the test HOME")
    t.ok("Unpin" in b.b_pin.text().replace("&", ""), "the button now unpins")
    b.b_pin.click()
    t.ok(not os.path.exists(desk), "Unpin removes it")
    b.tree.setCurrentItem(g.child(3))
    t.ok(b.b_open.text().replace("&", "") == "Open download page" and not b.b_pin.isVisibleTo(b) and
         "Linux build" in b.d_desc.text(), "the maker's page: Open download page + its how-to")
    b.tree.setCurrentItem(g.child(0))
    t.ok(spin(10, lambda: b.b_install.isVisibleTo(b)), "a package row: the usual Install")
    b.field.setText("streamstudio")
    b.go.click()
    t.ok(spin(20, lambda: "result" in b.status.text() and getattr(b, "card", 1) is None), "a packaged name: no card")
    t.ok(b.find_row("streamstudio") is not None and not any(
        b.tree.topLevelItem(i).text(0).endswith("Similar:") for i in range(b.tree.topLevelItemCount())),
        "just the results (and the program entry)")


def s_programs():
    """Well-known programs on top of the search (stand-in table): the maker's .deb (size and checks asked first,
    the download stand-in, then the usual plan and install), Flathub with Flatpak off (Set up Flatpak), the archive
    route; apps grouped first with their AppStream names and icons, developer packages folded; the Claude gate."""
    from nfua_install import programs
    fx.reset()
    win.show_page("browse")
    b = win.pages["browse"]
    b.field.setText("stream")
    b.go.click()
    t.ok(spin(20, lambda: "result" in b.status.text()), "searched", b.status.text())
    tops = [b.tree.topLevelItem(i).text(0) for i in range(b.tree.topLevelItemCount())]
    t.eq(tops, ["Programs", "Apps (1)", "Developer packages (1)"], "programs, apps, developer packages", tops)
    apps = b.tree.topLevelItem(1)
    t.ok(apps.child(0).text(0) == "Stream Studio" and apps.child(0).data(0, Qt.ItemDataRole.UserRole) ==
         "streamstudio" and not apps.child(0).icon(0).isNull(), "the AppStream name and icon; the package behind it")
    t.ok(apps.isExpanded() and not b.tree.topLevelItem(2).isExpanded(), "apps open, developer packages folded")
    shot(win, "search-groups")
    b.field.setText("chatter")
    b.go.click()
    t.ok(spin(20, lambda: "program is above" in b.status.text()), "no package of that name", b.status.text())
    g = b.tree.topLevelItem(0)
    t.eq((g.text(0), g.child(0).text(0), g.child(0).text(2)), ("Programs", "Chatter", "Maker's package"), "on top")
    b.tree.setCurrentItem(g.child(0))
    t.ok(b.b_install.isVisibleTo(b) and "Publisher: Chatter Inc." in b.d_facts.text() and
         "update source" in b.d_facts.text() and "no checksum" in b.d_desc.text(), "details: publisher, source, "
         "no checksum said", b.d_facts.text())
    shot(win, "program-deb")
    deb = fx.deb("chatter", "2.0-1")
    calls = []
    real = (programs.probe, programs.download)
    programs.probe = lambda pid, data=None: calls.append(("probe", pid)) or {
        "size": 123456, "host": "localhost", "digest": False, "url": "https://localhost/x", "sha256": None}

    def fake_download(pid, data=None, on_progress=None, **kw):
        calls.append(("download", pid))
        on_progress(123456, 123456)
        return {"path": deb, "sha256": "0" * 64, "size": 123456, "fields": {"Package": "chatter"}, "checked": "none",
                "maintainer": "Test", "version": "2.0-1"}
    programs.download = fake_download
    try:
        n_seen = len(seen)
        answers.append(False)
        b.b_install.click()
        t.ok(spin(10, lambda: len(seen) > n_seen), "asked first")
        ask = seen[-1]
        t.ok("Download: 120.6 KB" in ask.text.replace("\u00a0", " ") or "Download:" in ask.text, ask.text)
        t.ok("Publisher: Chatter Inc." in ask.text and "the maker publishes none" in ask.text and ask.warn,
             "size, publisher, checksum and the full-rights warning", ask.text)
        shot(ask, "program-ask")
        ask.close()
        t.eq(calls, [("probe", "chatter")], "No: nothing downloaded")
        answers.extend([True, True])
        n = len(app.jobs)
        b.b_install.click()
        job = wait_job(n)
        t.eq(calls[-1], ("download", "chatter"), "Yes: downloaded")
        t.ok(job and job["req"]["op"] == "deb" and job["result"]["ok"] and fx.pkgs()["chatter"]["installed"] ==
             "2.0-1", "then the package-file install (plan, password)", job and job["req"])
        job["dialog"].accept()
        os.environ["CLAUDE_TEST_MARK"] = "1"
        try:
            k = len(calls)
            app.install_program("chatter")
            t.ok("automation session" in app.messages[-1] and len(calls) == k, "automation gate: refused, nothing asked")
            app.last_box.close()
        finally:
            del os.environ["CLAUDE_TEST_MARK"]
    finally:
        programs.probe, programs.download = real
    b.field.setText("painter")
    b.go.click()
    t.ok(spin(20, lambda: b.find_row("prog:painter") is not None), "the Flathub program")
    b.tree.setCurrentItem(b.find_row("prog:painter"))
    t.ok(b.b_setup.isVisibleTo(b) and not b.b_flathub.isVisibleTo(b) and "Turn on Flatpak" in b.d_desc.text(),
         "Flatpak off: Set up Flatpak", b.d_desc.text())
    shot(win, "program-flathub")
    b.b_setup.click()
    t.eq(win.page(), "sources", "Set up Flatpak opens Sources & History (Flatpak)")


def s_gaming():
    """Legacy --page gaming opens Apps tab pre-filtered to Gaming with de-duplicated program tiles
    and archive packages."""
    fx.reset()
    win.show_page("gaming")
    t.eq(win.page(), "browse", "Gaming routes cleanly to Apps tab")
    b = win.pages["browse"]
    t.ok(spin(20, lambda: b.find_card("streamstudio") is not None and b.find_card("prog:chatter") is not None),
         "Gaming cards loaded inside Apps", list(b.cards))
    t.eq(b.active_category, "gaming", "Gaming category pill active")
    t.ok(b.cat_buttons["gaming"].isChecked(), "Gaming pill checked")
    t.ok(b.find_card("mediaplayer") is None, "non-gaming video app filtered out under Gaming")
    b._select_key("prog:chatter")
    t.ok(spin(5, lambda: b.b_install.isVisibleTo(b) and "Publisher: Chatter Inc." in b.d_facts.text()),
         "Gaming program card details shown")
    shot(win, "gaming")
    b._select_key("streamstudio")
    answers.append(True)
    n = len(app.jobs)
    b.b_install.click()
    job = wait_job(n)
    t.ok(job and job["req"]["op"] == "install" and job["req"]["packages"] == ["streamstudio"] and
         job["result"]["ok"], "Install: the archive package, the usual way", job and job["req"])
    job["dialog"].accept()
    win.show_page("gaming")
    t.ok(spin(20, lambda: b.find_card("streamstudio") is not None and
              b.find_card("streamstudio").action_btn.text() == "Installed \u2713"),
         "shown again: streamstudio card shows Installed ✓")
    fx.reset()


def s_maker_updates():
    """Check for updates also asks the makers of programs installed as their own package (stand-in answer), lists
    them under Updates; Update program = the same verified download -> package-file install."""
    from nfua_install import programs
    fx.reset()
    fx.set(packages=dict(fx.pkgs(), chatter=fixture.pkg("2.0-1", "2.0-1", "voice and text chat")))
    d = json.load(open(fx.programs))
    d["programs"][2]["route"]["version"] = {"from": "redirect", "pattern": r"/x64/([0-9.]+)/Chatter\.deb$"}
    fx.set_programs(d)
    real = (programs.latest_version, programs.probe, programs.download)
    deb = fx.deb("chatter", "2.1-1")
    asked = []
    programs.latest_version = lambda pid, data=None: asked.append(pid) or "2.1-1"
    programs.probe = lambda pid, data=None: {"size": 4000, "host": "localhost", "digest": False, "url": "x",
                                             "sha256": None}
    programs.download = lambda pid, data=None, on_progress=None, **kw: {
        "path": deb, "sha256": "0" * 64, "size": 4000, "fields": {"Package": "chatter"}, "checked": "none",
        "maintainer": "Test", "version": "2.1-1"}
    try:
        win.show_page("updates")
        u = win.pages["updates"]
        t.ok(not u.maker.isVisibleTo(u), "nothing checked: no makers' list")
        n = len(app.jobs)
        u.check.click()
        job = wait_job(n)
        t.ok(spin(20, lambda: u.maker.topLevelItemCount() == 1), "after Check: the maker's update is listed")
        row = u.maker.topLevelItem(0)
        t.eq((row.text(0), row.text(1), row.text(2)), ("Chatter", "2.0-1", "2.1-1"), "program, installed, new")
        t.eq(asked, ["chatter"], "only the installed maker's program was asked")
        job["dialog"].accept()
        shot(win, "maker-updates")
        answers.extend([True, True])
        n = len(app.jobs)
        u.maker_b.click()
        job = wait_job(n)
        t.ok(job and job["req"]["op"] == "deb" and job["result"]["ok"] and fx.pkgs()["chatter"]["installed"] ==
             "2.1-1", "Update program: downloaded, checked, installed as a package file")
        t.ok("Update Chatter" in [x.windowTitle() for x in seen][-2], "the question says Update")
        job["dialog"].accept()
        t.ok(spin(20, lambda: u.maker.topLevelItemCount() == 0), "updated: gone from the list")
        from nfua_install import programs as P2
        programs.latest_version = lambda pid, data=None: None
        fx.set(packages=dict(fx.pkgs(), chatter=fixture.pkg("2.0-1", "2.0-1", "voice and text chat")))
        app.check_makers()
        t.ok(spin(20, lambda: u.maker.topLevelItemCount() == 1 and u.maker.topLevelItem(0).text(2) == "can't check"),
             "a version that cannot be read: can't check on the row")
        t.ok(not u.maker_b.isEnabled(), "... and it cannot be updated from there")
        shot(win, "maker-cant-check")
    finally:
        programs.latest_version, programs.probe, programs.download = real
        fx.reset()
        fx.set_programs(fixture.PROGRAMS)


def s_package_link():
    """--package NAME (a deep link from NFUA Security): the package's details, or a search pre-filled with it."""
    fx.reset()
    from nfua_install import cli
    t.eq((cli.parse(["--page", "browse", "--package", "streamstudio"])["package"],
          cli.parse(["--package", "streamstudio"])["page"]), ("streamstudio", "browse"), "--package parses")
    for bad in (["--package"], ["--package", "Bad Name"], ["--page", "updates", "--package", "x"],
                ["--package", "a", "--entry", "b"], ["--list", "--package", "a"]):
        try:
            cli.parse(bad)
            ok = False
        except SystemExit:
            ok = True
        t.ok(ok, "usage error: %s" % " ".join(bad))
    b = win.pages["browse"]
    runs = len(real_runs())
    n_conf = len(seen)
    t.eq(app.command("PACKAGE\tstreamstudio"), "OK", "a second start's PACKAGE line")
    t.ok(spin(20, lambda: b.current == "streamstudio" and "30.0-1" in b.d_facts.text() and b.b_install.isVisibleTo(b)),
         "its details are open, Install offered", (b.current, b.status.text()))
    t.eq(b.field.text(), "streamstudio", "the search field shows it")
    t.ok(len(real_runs()) == runs and len(seen) == n_conf, "nothing installed, nothing asked by itself")
    shot(win, "package-link")
    t.eq(app.command("PACKAGE\tstream"), "OK", "no package called exactly that")
    t.ok(spin(20, lambda: "result" in b.status.text() and b.field.text() == "stream" and b.current is None),
         "a search pre-filled with it, nothing picked", (b.status.text(), b.current))
    t.eq(app.command("PACKAGE\tBad Name"), None, "a bad name is not taken")


def s_wave_b1():
    """Wave B1 G16: (1) a search with the "not made for Linux" card AND package groups keeps every group's own
    title (the card's item was found through the loop variable, which by then was the last group); (2) a job the
    helper answers PlanChanged is planned again and its `then` step still runs after the retried job; (3) after a
    job Browse apps and Gaming redraw by themselves: the Installed column and the program card are current."""
    fx.reset()
    win.show_page("browse")
    b = win.pages["browse"]
    card = {"title": "Pixelshop", "text": "Pixelshop isn't made for Linux. Similar:",
            "items": [{"kind": "web", "id": "webedit", "title": "Web Editor", "badge": "Web · Free"}]}
    rows = [{"name": "pix-a", "summary": "a"}, {"name": "libpix-dev", "summary": "b"}]
    groups = {"apps": [], "other": [rows[0]], "developer": [rows[1]]}
    b.fill_search("pix", rows, card, (), groups)
    tops = [b.tree.topLevelItem(i).text(0) for i in range(b.tree.topLevelItemCount())]
    t.eq(tops, ["Pixelshop isn't made for Linux. Similar:", "Other packages (1)", "Developer packages (1)"],
         "card + groups: each line keeps its own title", tops)
    # (2) PlanChanged retry keeps then
    real_sim = ui.aptplan.simulate
    first = []

    def stale_sim(req, **kw):                     # the plan the user saw left out the removal the helper finds
        plan = real_sim(req, **kw)
        if not first:
            first.append(1)
            plan = dict(plan, remove=[])
        return plan
    ui.aptplan.simulate = stale_sim
    followed = []
    try:
        answers.extend([True, "tick"])
        n_seen = len(seen)
        app.change("install", ["editor-new"], then=lambda: followed.append("then"))
        t.ok(spin(40, lambda: len(seen) >= n_seen + 2 and len(app.jobs) >= 2 and app.jobs[-1]["result"] is not None
                  and app.jobs[-1]["result"].get("ok") is not None), "PlanChanged: asked again, the retried job ran",
             [j["result"] for j in app.jobs[-2:]])
        t.eq(app.jobs[-2]["result"].get("error"), "PlanChanged", "the first job: PlanChanged from the helper")
        t.ok("Will be REMOVED" in seen[-1].groups, "the retry shows the removal in red")
        t.ok(app.jobs[-1]["result"].get("ok") and fx.pkgs()["editor-new"]["installed"] == "2.0-1",
             "the retried job installed it", app.jobs[-1]["result"])
        t.ok(spin(5, lambda: followed == ["then"]), "... and the step that was to follow ran", followed)
        for j in app.jobs[-2:]:
            j["dialog"].accept()
    finally:
        ui.aptplan.simulate = real_sim
    # (3) Browse redraws both tree rows and square tiles after a job
    fx.reset()
    win.show_page("browse")
    b.set_category("all", clear_search=True)
    t.ok(spin(20, lambda: b.find_row("streamstudio") is not None and b.find_card("streamstudio") is not None), "Apps loaded")
    b.tree.setCurrentItem(b.find_row("streamstudio"))
    t.eq(b.find_row("streamstudio").text(2), "", "Browse: not installed yet")
    answers.append(True)
    n = len(app.jobs)
    b.b_install.click()
    job = wait_job(n)
    t.ok(job and job["result"]["ok"], "installed from Apps tab", job and job["result"])
    t.ok(spin(20, lambda: b.find_row("streamstudio") is not None and b.find_row("streamstudio").text(2) != ""),
         "Browse tree redrew: the Installed column shows the version", b.find_row("streamstudio") and
         b.find_row("streamstudio").text(2))
    t.eq(b.current, "streamstudio", "... with the same row picked")
    t.ok(spin(20, lambda: b.find_card("streamstudio") is not None and
              b.find_card("streamstudio").action_btn.text() == "Installed \u2713"),
         "square tile redrew to Installed ✓ after job")
    job["dialog"].accept()
    fx.reset()


def ink(pm):
    """The mean colour of a pixmap's opaque pixels as (r, g, b), None when it has none."""
    img = pm.toImage()
    tot, n = [0, 0, 0], 0
    for y in range(img.height()):
        for x in range(img.width()):
            c = img.pixelColor(x, y)
            if c.alpha() > 200:
                tot[0] += c.red()
                tot[1] += c.green()
                tot[2] += c.blue()
                n += 1
    return tuple(v // n for v in tot) if n else None


def s_wave_b2():
    """Wave B2 G11 X4: after a live Dark <-> Light switch the tinted slot glyphs (the password shield on
    buttons, the package-file picture) are drawn in the new mode's text colour; they kept the old one (white
    on the light window, black on the dark one) because the QIcon / QLabel held a pixmap made once."""
    from PyQt6.QtCore import QSize
    from nfua_common import theme as th
    u = win.pages["updates"]
    deb = win.pages["deb"]
    pic = [w for w in deb.findChildren(ui.SlotLabel) if w.slot == "install.file"]
    t.ok(pic, "the package-file picture is a live slot label")
    other = "light" if LOOK == "dark" else "dark"
    want = {m: th.table_for(m)["text"] for m in ("dark", "light")}

    def near(c, hexv):
        h = hexv.lstrip("#")
        rgb = tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))
        return c is not None and all(abs(a - b) <= 40 for a, b in zip(c, rgb))
    c0 = ink(u.check.icon().pixmap(QSize(16, 16)))
    t.ok(near(c0, want[LOOK]), "%s: the shield glyph on Check for updates is the %s text colour" % (LOOK, LOOK),
         (c0, want[LOOK]))
    os.environ["NFUA_SHELL_THEME"] = other
    try:
        qapp.follow.apply(force=True)
        spin(0.3, lambda: False)
        c1 = ink(u.check.icon().pixmap(QSize(16, 16)))
        t.ok(near(c1, want[other]), "live switch to %s: the same button's shield is redrawn in the %s text colour"
             % (other, other), (c1, want[other]))
        p1 = ink(pic[0].pixmap()) if pic and pic[0].pixmap() is not None else None
        t.ok(near(p1, want[other]), "live switch to %s: the package-file picture follows" % other, (p1, want[other]))
        rows = win.pages["browse"].findChildren(ui.QTreeWidget)
        t.ok(rows, "Browse has its lists")
    finally:
        os.environ["NFUA_SHELL_THEME"] = LOOK
        qapp.follow.apply(force=True)
    c2 = ink(u.check.icon().pixmap(QSize(16, 16)))
    t.ok(near(c2, want[LOOK]), "back to %s: the shield is the %s text colour again" % (LOOK, LOOK), c2)
    # X5: the window and every dialog this run showed fit a 1366 x 768 work area at 100 % (a taskbar of 48 px
    # taken off); the app's own default size too
    W5, H5 = 1366, 768 - 48
    big = []
    for key, _t, _s in ui.PAGES:
        win.show_page(key)
        qapp.processEvents()
        m = win.minimumSizeHint()
        if m.width() > W5 or m.height() > H5:
            big.append((key, m.width(), m.height()))
    t.eq(big, [], "X5: the main window's smallest size fits 1366 x 720 on every page")
    spin(3, lambda: not app.threads)                  # the pages' reads started by the visits (they may outlive it)
    t.ok(win.width() <= W5 and win.height() <= H5, "X5: the window's size in this run fits", win.size())
    dl = []
    for d in seen + [j["dialog"] for j in app.jobs + getattr(app, "local_jobs", []) if j.get("dialog") is not None]:
        try:
            m, sz = d.minimumSizeHint(), d.size()
        except RuntimeError:
            continue
        if m.width() > W5 or m.height() > H5 or sz.width() > W5 or sz.height() > H5:
            dl.append((type(d).__name__, m.width(), m.height(), sz.width(), sz.height()))
    t.ok(len(seen) >= 10, "X5: the run showed the dialogs (%d)" % len(seen))
    t.eq(dl, [], "X5: every dialog of the run fits 1366 x 720 (its smallest and its own size)")


def s_browse_store_m91():
    """M-91 / M-188 Visual App Store Apps tab: default square Cards view, category filter pills, rich AppCard
    layout (48x48 runtime icon, human title + secondary pkg id, source badge, description, inline Install /
    Installed ✓), and Compact Table view toggle."""
    fx.reset()
    b = win.pages["browse"]
    b._clear_cards()
    b._featured_cache = None
    b.field.clear()
    win.show_page("browse")
    b.set_category("all", clear_search=True)
    t.ok(spin(20, lambda: b.find_card("streamstudio") is not None and b.find_card("gamelauncher") is not None),
         "M-91: App cards populated", list(b.cards))
    t.ok(b.view_cards_b.isChecked() and not b.view_table_b.isChecked() and
         b.list_stack.currentWidget() is b.cards_scroll, "M-91: Cards view is default")
    t.ok(b.cat_buttons["all"].isChecked(), "M-188: All category pill active by default")

    c_ss = b.find_card("streamstudio")
    t.eq(c_ss.title_lbl.text(), "Stream Studio", "M-91: card shows human-readable title")
    t.ok(c_ss.pkg_lbl is not None and c_ss.pkg_lbl.text() == "streamstudio",
         "M-91: card shows raw package id secondary")
    t.eq(c_ss.badge_lbl.text(), "Archive", "M-91: card shows source badge")
    t.ok(c_ss.desc_lbl.wordWrap() and "Record and stream" in c_ss.desc_lbl.text(),
         "M-91: card shows full description without cutoff", c_ss.desc_lbl.text())
    pm = c_ss.icon_lbl.pixmap()
    t.ok(pm is not None and not pm.isNull() and pm.width() >= 48, "M-91: card has 48x48 runtime icon")
    t.eq(c_ss.action_btn.text(), "Install", "M-91: uninstalled app shows Install button")

    c_mp = b.find_card("mediaplayer")
    t.eq(c_mp.action_btn.text(), "Installed \u2713", "M-91: installed app shows Installed ✓ button")

    # Category filter pills (7 top pills: All / Gaming / Internet / Video / Graphics / Office / System)
    b.cat_buttons["gaming"].click()
    t.ok(spin(5, lambda: b.find_card("gamelauncher") is not None and b.find_card("mediaplayer") is None),
         "M-188: Gaming pill filters to gaming category only", list(b.cards))
    b.cat_buttons["video"].click()
    t.ok(spin(5, lambda: b.find_card("mediaplayer") is not None and b.find_card("gamelauncher") is None),
         "M-188: Video pill filters to video category only", list(b.cards))
    b.cat_buttons["all"].click()
    t.ok(spin(5, lambda: b.find_card("mediaplayer") is not None and b.find_card("gamelauncher") is not None),
         "M-188: All pill restores all categories")

    # Toggle Compact Table <-> Cards
    b.view_table_b.click()
    t.ok(b.view_table_b.isChecked() and b.list_stack.currentWidget() is b.tree, "M-91: switches to Compact Table")
    b.view_cards_b.click()
    t.ok(b.view_cards_b.isChecked() and b.list_stack.currentWidget() is b.cards_scroll, "M-91: switches back to Cards")
    shot(win, "browse-cards")

    # M-128 / M-150: detailsPane hidden initially; clicking card opens it; × closes it; program:<id> cards
    t.ok(not b.rscroll.isVisibleTo(win), "M-128: detailsPane hidden initially when no app selected")
    b._select_key("streamstudio")
    t.ok(spin(5, lambda: b.rscroll.isVisibleTo(win) and b.current == "streamstudio"),
         "M-128: selecting a card opens detailsPane")
    b.b_close_details.click()
    t.ok(spin(5, lambda: not b.rscroll.isVisibleTo(win) and b.current is None and b.tree.currentItem() is None),
         "M-128: × button clears selection and hides detailsPane")

    # Inline card Install triggers real flow & refreshes card to Installed ✓
    answers.append(True)
    n = len(app.jobs)
    b.find_card("gamelauncher").action_btn.click()
    job = wait_job(n)
    t.ok(job and job["result"]["ok"] and fx.pkgs()["gamelauncher"]["installed"] == "0.5-1",
         "M-91: inline card Install installed gamelauncher")
    job["dialog"].accept()
    t.ok(spin(20, lambda: b.find_card("gamelauncher") is not None and
              b.find_card("gamelauncher").action_btn.text() == "Installed \u2713"),
         "M-91: card refreshed to Installed ✓ after job")

    # M-150: Apps All + Internet with program:<id> entries
    prog_feat = os.path.join(W, "m150-featured.json")
    with open(prog_feat, "w") as f:
        json.dump({
            "format": 1,
            "curated": [],
            "categories": [
                {"id": "internet", "name": "Internet", "packages": ["program:chatter", "program:painter", "streamstudio"]},
            ],
        }, f)
    old_feat = os.environ.get("NFUA_INSTALL_FEATURED")
    os.environ["NFUA_INSTALL_FEATURED"] = prog_feat
    try:
        b._featured_cache = None
        b.featured()
        t.ok(spin(20, lambda: b.find_card("prog:chatter") is not None and b.find_card("prog:painter") is not None),
             "M-150: program:<id> cards rendered in Apps tab", list(b.cards))
        b.cat_buttons["internet"].click()
        t.ok(spin(5, lambda: b.find_card("prog:chatter") is not None), "M-150: Internet pill shows program:<id> cards")
        b._select_key("prog:chatter")
        t.ok(spin(5, lambda: b.rscroll.isVisibleTo(win) and b.d_name.text() == "Chatter" and
                  "Chatter Inc." in b.d_facts.text() and b.b_install.isVisibleTo(win)),
             "M-150: clicking program:<id> card opens detailsPane with publisher & Install")
        b.b_close_details.click()
    finally:
        if old_feat is None:
            os.environ.pop("NFUA_INSTALL_FEATURED", None)
        else:
            os.environ["NFUA_INSTALL_FEATURED"] = old_feat
        b._featured_cache = None
        b.set_category("all", clear_search=True)
    fx.reset()


def s_geproton_m03():
    """M-03 GE-Proton Updates tracker & Gaming tab installer: detects existing older build, checks local
    TLS mock GitHub API, verifies SHA-512, installs newer build while preserving older build intact."""
    import hashlib
    import http.server
    import io
    import ssl
    import tarfile
    import threading
    from nfua_install import cli, geproton

    compat = os.path.join(fx.home, ".steam", "root", "compatibilitytools.d")
    old_dir = os.path.join(compat, "GE-Proton10-5-x86_64")
    os.makedirs(old_dir, exist_ok=True)
    open(os.path.join(old_dir, "proton"), "w").write("#!/bin/sh\n")

    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tf:
        for rel, body in (("GE-Proton12-1/proton", b"#!/bin/sh\necho ge12\n"),
                          ("GE-Proton12-1/compatibilitytool.vdf", b'"compatibilitytools" {}\n')):
            ti = tarfile.TarInfo(rel)
            ti.size = len(body)
            tf.addfile(ti, io.BytesIO(body))
    tar_bytes = buf.getvalue()
    sha_hex = hashlib.sha512(tar_bytes).hexdigest()

    cert, key = os.path.join(W, "ge-cert.pem"), os.path.join(W, "ge-key.pem")
    subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", key, "-out", cert,
                    "-days", "2", "-subj", "/CN=localhost", "-addext", "subjectAltName=DNS:localhost"],
                   check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    old_cert = os.environ.get("SSL_CERT_FILE")
    os.environ["SSL_CERT_FILE"] = cert

    class GeH(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            p = self.server.server_address[1]
            base = "https://localhost:%d" % p
            if self.path == "/releases/latest":
                body = json.dumps({
                    "tag_name": "GE-Proton12-1",
                    "name": "GE-Proton12-1",
                    "assets": [
                        {"name": "GE-Proton12-1.tar.gz", "size": len(tar_bytes),
                         "browser_download_url": base + "/dl/GE-Proton12-1.tar.gz"},
                        {"name": "GE-Proton12-1.sha512sum", "size": 160,
                         "browser_download_url": base + "/dl/GE-Proton12-1.sha512sum"},
                    ],
                }).encode("utf-8")
            elif self.path == "/dl/GE-Proton12-1.tar.gz":
                body = tar_bytes
            elif self.path == "/dl/GE-Proton12-1.sha512sum":
                body = ("%s  GE-Proton12-1.tar.gz\n" % sha_hex).encode("utf-8")
            else:
                self.send_response(404)
                self.end_headers()
                return
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), GeH)
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(cert, key)
    srv.socket = ctx.wrap_socket(srv.socket, server_side=True)
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    os.environ["NFUA_INSTALL_GEPROTON_API"] = "https://localhost:%d/releases/latest" % port

    try:
        win.show_page("updates")
        u = win.pages["updates"]
        app.load_geproton()
        t.ok(spin(10, lambda: u.ge_state is not None and "GE-Proton10-5" in u.ge_info.text()),
             "M-03: Updates tab displays installed GE-Proton version", u.ge_info.text())
        app.check_geproton()
        t.ok(spin(15, lambda: "Update available: GE-Proton12-1" in u.ge_info.text()),
             "M-03: Updates tab detects available GE-Proton update", u.ge_info.text())
        t.eq(u.ge_btn.text(), "Update to GE-Proton12-1", "M-03: 1-click update button labeled")

        answers.append(True)
        n_loc = len(getattr(app, "local_jobs", []))
        u.ge_btn.click()
        t.ok(spin(20, lambda: len(getattr(app, "local_jobs", [])) > n_loc and
                  app.local_jobs[-1]["result"] is not None), "M-03: 1-click GE-Proton update ran")
        res = app.local_jobs[-1]["result"]
        t.ok(res and res.get("ok"), "M-03: GE-Proton update succeeded", res)
        app.local_jobs[-1]["dialog"].accept()
        t.ok(os.path.isfile(os.path.join(compat, "GE-Proton12-1", "proton")), "M-03: new GE-Proton extracted")
        t.ok(os.path.isfile(os.path.join(old_dir, "proton")), "M-03: older GE-Proton build kept intact")
        t.ok(spin(10, lambda: "up to date" in u.ge_info.text()), "M-03: Updates tab refreshes to up to date",
             u.ge_info.text())

        win.show_page("gaming")
        b = win.pages["browse"]
        t.ok(spin(15, lambda: (b.find_card("ge-proton") is not None and
                               "GE-Proton12-1" in b.find_card("ge-proton").desc_lbl.text() and
                               "1 older build kept" in b.find_card("ge-proton").desc_lbl.text())),
             "M-03: GE-Proton tile shows latest installed and preserved older build",
             b.find_card("ge-proton") and b.find_card("ge-proton").desc_lbl.text())
        t.eq(cli.parse(["--install-ge-proton"])["install_ge_proton"], True, "M-03: --install-ge-proton parses")
        t.eq(app.command("PAGE gaming"), "OK", "M-03: legacy PAGE gaming command routes to Apps -> Gaming")
        t.eq((win.page(), b.active_category), ("browse", "gaming"), "M-03: PAGE gaming lands on Apps -> Gaming")
    finally:
        srv.shutdown()
        os.environ["NFUA_INSTALL_GEPROTON_API"] = "https://127.0.0.1:1/offline"
        if old_cert is None:
            os.environ.pop("SSL_CERT_FILE", None)
        else:
            os.environ["SSL_CERT_FILE"] = old_cert


def s_m91_addendum():
    """M-91 addendum: post-install [Open <App>] + [Add Desktop shortcut] action bar, Steam first-launch
    Action Center toast (~1 min notice), and plain-English polkit/D-Bus error translation."""
    # Seed a fake Steam .desktop + dummy steam executable inside the test dir
    desk_dir = os.path.join(fx.root, "usr", "share", "applications")
    os.makedirs(desk_dir, exist_ok=True)
    bin_dir = os.path.join(W, "fake-apps-bin")
    os.makedirs(bin_dir, exist_ok=True)
    steam_bin = os.path.join(bin_dir, "steam")
    with open(steam_bin, "w") as f:
        f.write("#!/bin/sh\nexit 0\n")
    os.chmod(steam_bin, 0o755)
    with open(os.path.join(desk_dir, "steam.desktop"), "w") as f:
        f.write("[Desktop Entry]\nType=Application\nName=Steam\nExec=%s %%U\nIcon=steam\n" % steam_bin)

    pkgs = dict(fx.pkgs(), **{"steam-installer": dict(fixture.pkg(None, "1.0.0.82-1", "Steam launcher"), needs_i386=True)})
    fx.reset(packages=pkgs, foreign_arches=[])
    old_path = os.environ["PATH"]
    os.environ["PATH"] = bin_dir + ":" + old_path
    try:
        # P1 #1: client simulation fails without i386, yet ConfirmDialog surfaces the i386 setup note and succeeds!
        answers.append(True)
        n = len(app.jobs)
        app.change("install", ["steam-installer"])
        job = wait_job(n)
        t.ok(job and job["result"] and job["result"]["ok"], "M-91/P1: steam-installer installed cleanly without prior i386", job)
        t.ok(seen[-1].i386_note is not None and "32-bit (i386)" in seen[-1].i386_note.text(),
             "M-91/P1: ConfirmDialog informs user about 32-bit (i386) architecture enablement")
        dlg = job["dialog"]
        t.ok(dlg.post_bar.isVisibleTo(dlg), "M-91: post-install action bar visible in JobDialog")
        t.eq(dlg.b_post_open.text(), "Open Steam", "M-91: [Open Steam] button shown")
        t.ok("Desktop shortcut" in dlg.b_post_shortcut.text(), "M-91: [Add Desktop shortcut] button shown")
        t.ok(win.post_banner.isVisibleTo(win) and win.post_banner_open.text() == "Open Steam",
             "M-91: MainWindow completion banner also offers [Open Steam] and [Add Desktop shortcut]")

        # P1 #2: Symlink-safe atomic write (pre-existing symlink on ~/Desktop does not modify target)
        desk_home = os.path.join(fx.home, "Desktop")
        os.makedirs(desk_home, exist_ok=True)
        sc = os.path.join(desk_home, "steam.desktop")
        decoy = os.path.join(W, "decoy-target.txt")
        with open(decoy, "w") as f:
            f.write("DO NOT OVERWRITE")
        os.symlink(decoy, sc)
        dlg.b_post_shortcut.click()
        t.ok(os.path.isfile(sc) and not os.path.islink(sc) and os.access(sc, os.X_OK),
             "M-91/P1: Desktop shortcut atomically replaced symlink and marked executable")
        t.eq(open(decoy).read(), "DO NOT OVERWRITE", "M-91/P1: symlink target was never modified")
        t.ok("added" in dlg.b_post_shortcut.text().lower() and not dlg.b_post_shortcut.isEnabled(),
             "M-91: shortcut button updated after adding")

        # P1 #3: Freedesktop Desktop Entry Exec= escaping & newline injection prevention
        from nfua_install import applaunch
        from gi.repository import GioUnix
        # M-131: generic leading "Install " prefix stripping on shortcuts & [Open <App>] buttons
        t.eq(applaunch.clean_title("Install Google Chrome"), "Google Chrome", "M-131: clean_title strips Install prefix")
        t.eq(applaunch.clean_title("Installer Tool"), "Installer Tool", "M-131: clean_title keeps Installer intact")
        inst_desk = os.path.join(desk_dir, "google-chrome-test.desktop")
        with open(inst_desk, "w") as f:
            f.write("[Desktop Entry]\nType=Application\nName=Install Google Chrome\nExec=%s %%U\n"
                    "Icon=google-chrome\n\n[Desktop Action new-window]\nName=New Window\n" % steam_bin)
        resolved_chrome = applaunch.resolve_app(["google-chrome-test"])
        t.ok(resolved_chrome and resolved_chrome["title"] == "Google Chrome",
             "M-131: resolve_app strips Install prefix from .desktop Name=", resolved_chrome)
        sc_chrome = applaunch.add_desktop_shortcut(resolved_chrome)
        sc_chrome_txt = open(sc_chrome).read()
        t.ok("Name=Google Chrome\n" in sc_chrome_txt and "Name=Install Google Chrome" not in sc_chrome_txt
             and "Name=New Window\n" in sc_chrome_txt,
             "M-131: copied Desktop shortcut strips Install prefix in [Desktop Entry] only", sc_chrome_txt)
        sc_fallback = applaunch.add_desktop_shortcut({"pkg": "install-fallback-test",
                                                      "title": "Install Sample Browser", "exec": [steam_bin]})
        t.ok("Name=Sample Browser\n" in open(sc_fallback).read(),
             "M-131: generated Desktop shortcut strips Install prefix")
        dlg.show_post_actions({"pkg": "google-chrome-test", "title": "Install Google Chrome", "exec": [steam_bin]},
                              lambda: None, lambda: None)
        t.eq(dlg.b_post_open.text(), "Open Google Chrome", "M-131: JobDialog [Open <App>] strips Install prefix")
        win.show_post_banner({"pkg": "google-chrome-test", "title": "Install Google Chrome", "exec": [steam_bin]},
                             lambda: None, lambda: None)
        t.eq(win.post_banner_open.text(), "Open Google Chrome", "M-131: MainWindow [Open <App>] strips Install prefix")
        steam_info = applaunch.resolve_app(["steam-installer"], title="Steam")
        app.show_post_install(steam_info, dlg=dlg)
        weird_dir = os.path.join(W, "my app")
        os.makedirs(weird_dir, exist_ok=True)
        weird_exe = os.path.join(weird_dir, "run")
        with open(weird_exe, "w") as f:
            f.write("#!/bin/sh\nexit 0\n")
        os.chmod(weird_exe, 0o755)
        weird_sc = applaunch.add_desktop_shortcut({
            "pkg": "weird-app",
            "title": "My App\nTerminal=true\r",
            "exec": [weird_exe, "--arg=$HOME", "--pct=100%", '--q="hi`"'],
            "icon": "my-icon\nBad=1",
        })
        dai = GioUnix.DesktopAppInfo.new_from_filename(weird_sc)
        weird_txt = open(weird_sc).read()
        t.ok(dai is not None and dai.get_name() == "My AppTerminal=true"
             and "Terminal=true" not in weird_txt.splitlines() and "Bad=1" not in weird_txt.splitlines(),
             "M-91/P1: newline/CR stripped preventing Desktop Entry key injection", weird_txt)
        parsed_exec = applaunch._clean_exec(applaunch._parse_desktop(weird_sc).get("Exec"))
        t.eq(parsed_exec, [weird_exe, "--arg=$HOME", "--pct=100%", '--q="hi`"'],
             "M-91/P1: Exec= escaping and _clean_exec round-trip with quotes, spaces, $, `, %%", parsed_exec)

        # Steam first-launch bootstrap toast before ~/.steam/debian-installation/steamrt64 exists
        nc_before = len(fx.calls("notify-send"))
        res_bad = applaunch.launch_app({"pkg": "steam-installer", "exec": ["/nonexistent/steam-missing"],
                                        "title": "Steam", "is_steam": True})
        t.eq(res_bad["launched"], False, "M-91/P2: missing executable fails safely before Popen", res_bad)
        t.eq(len(fx.calls("notify-send")), nc_before, "M-91/P2: no bootstrap toast when launch fails")

        dlg.b_post_open.click()
        t.ok(spin(5, lambda: len(fx.calls("notify-send")) == nc_before + 1),
             "M-91: async notify-send fired on first Steam launch")
        nc = fx.calls("notify-send")
        t.ok(len(nc) == nc_before + 1 and "downloading first-time client files (~1 min)" in " ".join(nc[-1]["args"]),
             "M-91: first-launch Steam bootstrap toast sent", nc[-1:])

        # Second launch after steamrt64 exists does NOT re-send bootstrap toast
        os.makedirs(os.path.join(fx.home, ".steam", "debian-installation", "steamrt64"), exist_ok=True)
        dlg.b_post_open.click()
        t.eq(len(fx.calls("notify-send")), nc_before + 1,
             "M-91: Steam bootstrap toast suppressed once steamrt64 exists")
        dlg.accept()
        win.post_banner_close.click()
        t.ok(not win.post_banner.isVisibleTo(win), "M-91: completion banner dismisses")
    finally:
        os.environ["PATH"] = old_path
        fx.reset()

    # Raw polkit/D-Bus errors translate to plain English in JobDialog
    bus.polkit(change="dismissed")
    answers.append(True)
    n = len(app.jobs)
    app.change("install", ["streamstudio"])
    job2 = wait_job(n)
    bus.polkit()
    msg = job2["dialog"].what.text()
    t.ok("password prompt was closed" in msg and "g-io-error-quark" not in msg and "RemoteException" not in msg,
         "M-91: JobDialog shows plain-English message when polkit prompt is dismissed", msg)
    job2["dialog"].accept()
    fx.reset()


def s_m188_four_tabs_and_tiles():
    """M-188: 4 de-duplicated sidebar tabs, 7 top category pills, essential Gaming/All square-tile
    ordering, OBS preinstalled capture note, --entry deep-linking, NFUA Extras cards, and Sources & History."""
    fx.reset()
    # (1) Exact 4 sidebar tabs, no duplicate Gaming tab
    side_keys = [win.side.item(i).data(Qt.ItemDataRole.UserRole) for i in range(win.side.count())]
    side_labels = [win.side.item(i).text() for i in range(win.side.count())]
    t.eq(side_keys, ["browse", "updates", "extras", "sources"], "M-188: 4 collapsed tabs")
    t.eq(side_labels, ["Apps", "Updates", "NFUA Extras", "Sources & History"], "M-188: 4 tab labels")
    t.ok("gaming" not in win.pages, "M-188: duplicate standalone Gaming tab removed")

    # (2) 7 category pills on Apps tab
    b = win.pages["browse"]
    win.show_page("browse")
    t.eq([(pid, b.cat_buttons[pid].text()) for pid, _ in ui.BROWSE_CATS],
         [("all", "All"), ("gaming", "Gaming"), ("internet", "Internet"), ("video", "Video"),
          ("graphics", "Graphics"), ("office", "Office"), ("system", "System")],
         "M-188: 7 category filter pills in order")

    # (3) Ordering: essentials (steam-installer, ge-proton, obs-studio, lutris, heroic) before teamspeak/parsec,
    #     plus clear linux-gamecapture note on OBS Studio card
    sample_cats = [{
        "id": "games",
        "name": "Games",
        "apps": [
            {"name": "obs-studio", "display_name": "OBS Studio", "summary": "Record and stream.",
             "version": "30.0-1", "installed": None, "note": ui.OBS_GAMECAPTURE_NOTE},
            {"name": "lutris", "display_name": "Lutris", "summary": "Game manager.", "version": "0.5-1", "installed": None},
            {"name": "steam-installer", "display_name": "Steam", "summary": "Steam client.", "version": "1.0-1", "installed": None},
        ],
    }]
    sample_gaming = [
        {"id": "parsec", "title": "Parsec", "about": "Low-latency remote play", "installed": None,
         "via": "deb", "available": True, "badge": "Official", "where": "Official package",
         "publisher": "Example Co.", "route": {"via": "deb"}},
        {"id": "teamspeak", "title": "TeamSpeak", "about": "Voice chat", "installed": None,
         "via": "deb", "available": True, "badge": "Official", "where": "Official package",
         "publisher": "Example Co.", "route": {"via": "deb"}},
        {"id": "heroic", "title": "Heroic Games Launcher", "about": "Game storefront launcher", "installed": None,
         "via": "flathub", "flatpak": "com.heroic", "available": True, "badge": "Flathub",
         "where": "Flathub", "publisher": "Example Co.", "route": {"via": "flathub", "id": "com.heroic"}},
        {"id": "steam", "title": "Steam", "about": "PC gaming storefront", "installed": None,
         "via": "archive", "package": "steam-installer", "available": True, "badge": "Archive",
         "where": "Archive", "publisher": "Example Co.", "route": {"via": "archive", "package": "steam-installer"}},
        {"id": "obs", "title": "OBS Studio", "about": "Screen recording", "installed": None,
         "via": "archive", "package": "obs-studio", "available": True, "badge": "Archive",
         "where": "Archive", "publisher": "Example Co.", "route": {"via": "archive", "package": "obs-studio"}},
    ]
    sample_ge = {"compat_dir": "/tmp/compat", "installed": [], "count": 0, "latest": None}
    b.fill_featured(sample_cats, (), sample_gaming, sample_ge)
    qapp.processEvents()
    ordered = [b.tree.topLevelItem(0).child(i).data(0, Qt.ItemDataRole.UserRole)
               for i in range(b.tree.topLevelItem(0).childCount())]
    # steam-installer + obs-studio deduplicated cleanly (no duplicate prog:steam / prog:obs entries!)
    t.ok("prog:steam" not in ordered and "prog:obs" not in ordered,
         "M-188: gaming programs deduplicated with archive packages", ordered)
    for essential in ("steam-installer", "ge-proton", "obs-studio", "lutris", "prog:heroic"):
        for lower in ("prog:teamspeak", "prog:parsec"):
            t.ok(ordered.index(essential) < ordered.index(lower),
                 "M-188: %s ordered above %s" % (essential, lower), ordered)
    obs_card = b.find_card("obs-studio")
    t.ok(obs_card is not None and obs_card.note_lbl is not None and
         "linux-gamecapture is preinstalled for Vulkan/OpenGL capture" in obs_card.note_lbl.text(),
         "M-188: OBS Studio card shows linux-gamecapture note")

    # Real catalog files also include the linux-gamecapture note for OBS Studio
    real_obs_feat = json.load(open(os.path.join(REPO, "catalog", "featured.json")))
    real_obs_prog = json.load(open(os.path.join(REPO, "catalog", "programs.json")))
    t.ok("linux-gamecapture is preinstalled for Vulkan/OpenGL capture" in
         real_obs_feat["meta"]["obs-studio"]["summary"],
         "M-188: catalog/featured.json OBS metadata carries linux-gamecapture note")
    obs_p = next((p for p in real_obs_prog["programs"] if p["id"] == "obs"), None)
    t.ok(obs_p and "linux-gamecapture is preinstalled for Vulkan/OpenGL capture" in obs_p.get("note", ""),
         "M-188: catalog/programs.json OBS entry carries linux-gamecapture note")

    # (4) --entry deep-link opens Apps tab with entry picked
    t.eq(app.command("ENTRY\tcore-fonts"), "OK", "M-188: ENTRY deep-link command succeeds")
    t.eq(win.page(), "browse", "M-188: ENTRY deep-link opens Apps tab")
    t.ok(spin(20, lambda: b.current == "entry:core-fonts" and b.d_name.text() == "Core test fonts"),
         "M-188: ENTRY deep-link selects curated entry on Apps tab", (b.current, b.d_name.text()))
    t.eq(app.command("PAGE apps"), "OK", "M-188: PAGE apps alias routes to Apps tab")

    # (5) NFUA Extras polished card view + sync with tree
    win.show_page("extras")
    e = win.pages["extras"]
    t.eq(e.title.text(), "NFUA Extras", "M-188: Extras tab titled NFUA Extras")
    t.ok(spin(15, lambda: len(e.cards) > 0 and e.list_stack.currentWidget() is e.cards_scroll),
         "M-188: NFUA Extras shows polished card layout by default")
    first_eid = next(iter(e.cards))
    e.cards[first_eid].check.setChecked(True)
    t.ok(first_eid in e.ticked(), "M-188: ExtraCard checkbox toggles item selection")

    # (6) Sources & History consolidates Flatpak, AppImages, and History cleanly at bottom
    win.show_page("sources")
    s = win.pages["sources"]
    qapp.processEvents()
    t.ok(spin(10, lambda: s.flatpak.state is not None), "M-188: Sources & History loads sub-sections")
    t.ok(s.flatpak.parentWidget().y() < s.appimages.parentWidget().y() < s.history.parentWidget().y(),
         "M-188: Flatpak -> AppImages -> History consolidated with History at bottom",
         (s.flatpak.parentWidget().y(), s.appimages.parentWidget().y(), s.history.parentWidget().y()))
    fx.reset()


def s_m186_auto_refresh():
    """M-186: empty /var/lib/apt/lists/ or missing candidate errors auto-run 'Refreshing package catalog...'
    ONCE via helper before simulating/installing, and never loop infinitely when absent/offline."""
    # (1) Empty /var/lib/apt/lists/ with pending Gamer packages -> refreshes once & installs
    pkgs = dict(fx.pkgs())
    fx.reset(packages=pkgs, pending={"gamemode": "1.8-1", "mangohud": "0.7-1"})
    os.remove(os.path.join(fx.root, "var", "lib", "apt", "lists", "standin_Packages"))
    up_before = sum(1 for c in fx.calls("apt-get") if c["args"][-1:] == ["update"])
    answers.append(True)
    n = len(app.jobs)
    app.change("install", ["gamemode", "mangohud"])
    t.ok(spin(40, lambda: len(app.jobs) >= n + 2 and app.jobs[-1]["result"] is not None),
         "M-186: empty lists triggered refresh job then install job",
         [(j["req"]["op"], j["result"]) for j in app.jobs[n:]])
    ref_job, inst_job = app.jobs[-2], app.jobs[-1]
    t.eq(ref_job["req"]["op"], "refresh", "M-186: helper refresh ran first")
    t.eq(ref_job["dialog"].windowTitle(), "Refreshing package catalog", "M-186: UI shows Refreshing package catalog")
    t.ok(inst_job["req"]["op"] == "install" and inst_job["result"]["ok"], "M-186: install job succeeded")
    t.eq((fx.pkgs()["gamemode"]["installed"], fx.pkgs()["mangohud"]["installed"]), ("1.8-1", "0.7-1"),
         "M-186: both pending packages installed")
    t.eq(sum(1 for c in fx.calls("apt-get") if c["args"][-1:] == ["update"]) - up_before, 1,
         "M-186: apt-get update ran ONCE for UI empty-lists install")
    inst_job["dialog"].accept()

    # (2) Missing candidate for non-existent package -> refreshes AT MOST ONCE and reports error cleanly
    fx.reset()
    up_before = sum(1 for c in fx.calls("apt-get") if c["args"][-1:] == ["update"])
    n_msg = len(app.messages)
    n_jobs = len(app.jobs)
    app.change("install", ["no-such-xyz"])
    t.ok(spin(30, lambda: len(app.jobs) == n_jobs + 1 and len(app.messages) > n_msg),
         "M-186: absent package refreshes once then reports apt error", (len(app.jobs) - n_jobs, app.messages[n_msg:]))
    t.ok("apt cannot do this" in app.messages[-1], "M-186: error shown cleanly after single retry", app.messages[-1])
    t.eq(sum(1 for c in fx.calls("apt-get") if c["args"][-1:] == ["update"]) - up_before, 1,
         "M-186: absent package refreshes at most ONCE in UI")
    app.last_box.close()

    # (3) Offline empty-lists (update_fail=True) -> single refresh attempt fails cleanly without looping
    fx.reset(update_fail=True)
    os.remove(os.path.join(fx.root, "var", "lib", "apt", "lists", "standin_Packages"))
    up_before = sum(1 for c in fx.calls("apt-get") if c["args"][-1:] == ["update"])
    n_jobs = len(app.jobs)
    app.change("install", ["streamstudio"])
    t.ok(spin(30, lambda: len(app.jobs) == n_jobs + 1 and app.jobs[-1]["result"] is not None),
         "M-186: offline refresh ran once and stopped")
    t.ok(not app.jobs[-1]["result"]["ok"], "M-186: offline refresh returned failure", app.jobs[-1]["result"])
    t.eq(sum(1 for c in fx.calls("apt-get") if c["args"][-1:] == ["update"]) - up_before, 1,
         "M-186: offline update attempted at most ONCE (no loop)")
    app.jobs[-1]["dialog"].accept()

    # (4) Offline .deb install with empty lists and update_fail=True succeeds WITHOUT triggering refresh
    from nfua_install import debfile
    deb_off = fx.deb("uiofflinedeb", "1.0-1")
    deb_sha = debfile.sha256_of(deb_off)
    up_before = sum(1 for c in fx.calls("apt-get") if c["args"][-1:] == ["update"])
    answers.append(True)
    n_jobs = len(app.jobs)
    app.change("deb", [], deb=deb_off, sha=deb_sha)
    t.ok(spin(30, lambda: len(app.jobs) == n_jobs + 1 and app.jobs[-1]["result"] is not None),
         "offline .deb ran a single deb job without refresh",
         [(j["req"]["op"], j["result"]) for j in app.jobs[n_jobs:]])
    t.ok(app.jobs[-1]["req"]["op"] == "deb" and app.jobs[-1]["result"]["ok"]
         and fx.pkgs().get("uiofflinedeb", {}).get("installed") == "1.0-1",
         "UI offline .deb installed cleanly with empty apt lists")
    t.eq(sum(1 for c in fx.calls("apt-get") if c["args"][-1:] == ["update"]) - up_before, 0,
         "UI offline .deb never triggers apt-get update")
    app.jobs[-1]["dialog"].accept()
    fx.reset()


def s_m195_entry_deep_link():
    """M-195: --entry <id> resolves curated entries, archive packages, aliases (steam/obs/heroics/ge-proton),
    and ALL catalog/programs.json entries (including non-gaming ones like zoom/chrome/discord) in Apps tab."""
    pkgs = dict(fx.pkgs(), **{
        "steam-installer": fixture.pkg(None, "1.0-1", "Steam launcher"),
        "obs-studio": fixture.pkg(None, "30.0-1", "Streaming and recording"),
        "lutris": fixture.pkg(None, "0.5-1", "Open gaming platform"),
        "ttf-mscorefonts-installer": fixture.pkg(None, "3.8", "Installer for classic web fonts"),
    })
    fx.reset(packages=pkgs)
    old_env = {k: os.environ.get(k) for k in ("NFUA_INSTALL_FEATURED", "NFUA_INSTALL_GAMING", "NFUA_INSTALL_PROGRAMS")}
    os.environ["NFUA_INSTALL_FEATURED"] = os.path.join(REPO, "catalog", "featured.json")
    os.environ["NFUA_INSTALL_GAMING"] = os.path.join(REPO, "catalog", "gaming.json")
    os.environ["NFUA_INSTALL_PROGRAMS"] = os.path.join(REPO, "catalog", "programs.json")
    b = win.pages["browse"]
    b._featured_cache = None
    try:
        cases = (
            ("classic-web-fonts", "entry:classic-web-fonts"),
            ("steam", "steam-installer"),
            ("obs", "obs-studio"),
            ("lutris", "lutris"),
            ("heroic", "prog:heroic"),
            ("heroics", "prog:heroic"),
            ("discord", "prog:discord"),
            ("chrome", "prog:chrome"),
            ("ungoogled-chromium", "prog:ungoogled-chromium"),
            ("moonlight", "prog:moonlight"),
            ("sunshine", "prog:sunshine"),
            ("zoom", "prog:zoom"),
            ("ge-proton", "ge-proton"),
        )
        for eid, want_key in cases:
            t.eq(app.command("ENTRY\t" + eid), "OK", "M-195: ENTRY %s accepted" % eid)
            t.eq(win.page(), "browse", "M-195: ENTRY %s opens Apps tab" % eid)
            t.ok(spin(20, lambda wk=want_key: b.current == wk and b.rscroll.isVisibleTo(win)),
                 "M-195: --entry %s selected %s and opened details" % (eid, want_key),
                 (b.current, b.status.text()))

        # Non-gaming programs.json entries like zoom appear under Internet pill, discord under both Gaming & Internet
        b.cat_buttons["internet"].click()
        t.ok(spin(5, lambda: b.find_card("prog:zoom") is not None and b.find_card("prog:discord") is not None and
                  b.find_card("prog:chrome") is not None and b.find_card("prog:ungoogled-chromium") is not None),
             "M-195/Queue #11: Internet pill includes zoom, discord, chrome, and ungoogled-chromium")
        b.cat_buttons["gaming"].click()
        t.ok(spin(5, lambda: b.find_card("prog:discord") is not None and b.find_card("prog:sunshine") is not None and
                  b.find_card("prog:moonlight") is not None and b.find_card("prog:zoom") is None),
             "M-195/Queue #9: Gaming pill includes discord, sunshine, and moonlight, and filters out zoom")
        b.cat_buttons["all"].click()

        # Unknown entry still sets exact fallback status and closes stale details
        t.eq(app.command("ENTRY\tnonexistent"), "OK", "M-195: ENTRY nonexistent handled cleanly")
        t.ok(spin(20, lambda: "There is no recommended entry \u201cnonexistent\u201d." in b.status.text() and
                  b.current is None and not b.rscroll.isVisibleTo(win)),
             "M-195: unknown --entry shows exact fallback message and closes details", b.status.text())
    finally:
        for k, v in old_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        b._featured_cache = None
        fx.reset()


def s_wave_b1_ui_fixes():
    """Wave B1 end-to-end UI checks: P1-3 (.deb firefox + --system Flathub + no 'Flatpak page'),
    Queue Item #4 (Classic web fonts in top Essentials), P0-4 (Full upgrade button & guarded confirmation),
    and HQ Override (empty lists + update_fail_vendor installs Ubuntu archive pkg)."""
    # 1) Queue Item #4: Classic web fonts / curated font entry rendered FIRST in top Essentials, no duplicate
    real_feat = json.load(open(os.path.join(REPO, "catalog", "featured.json")))
    t.eq(real_feat["categories"][0]["id"], "fonts", "Queue #4: fonts category is first in catalog/featured.json")
    t.eq(ui.TILE_PRIORITY.get("ttf-mscorefonts-installer"), 14, "Queue #4: TILE_PRIORITY promotes ttf-mscorefonts-installer")

    win.show_page("browse")
    b = win.pages["browse"]
    b._featured_cache = None
    b.refresh()
    t.ok(spin(20, lambda: "entry:core-fonts" in b.cards and "streamstudio" in b.cards),
         "Queue #4: Browse cards loaded")
    tiles = b.tile_keys()
    t.eq(tiles[0], "entry:core-fonts", "Queue #4: curated font entry is the very first card in Browse Essentials", tiles[:6])

    # 2) P1-3: preinstalled .deb firefox on a flathub route shows Installed even with Flatpak off,
    #    and --system Flathub remote enables other flathub apps cleanly without stale 'Flatpak page' text
    progs_bak = open(fx.programs).read()
    fp_path = os.path.join(fx.root, "standin", "flatpak.json")
    try:
        w = fx.world()
        w["packages"]["firefox"] = fixture.pkg("135.0-1", "135.0-1", "Mozilla Firefox web browser")
        w["packages"]["flatpak"] = fixture.pkg("1.16.6-1", "1.16.6-1", "application deployment framework")
        fx._write(w)
        fp = json.load(open(fp_path))
        fp["remotes"] = {}
        fp["system_remotes"] = {"flathub": "https://flathub.org/repo/flathub.flatpakrepo"}
        fp["installed"] = {}
        fp["system_installed"] = {}
        with open(fp_path, "w") as f:
            json.dump(fp, f)
        progs = json.load(open(fx.programs))
        progs["programs"].append({
            "id": "firefox", "title": "Firefox", "names": ["firefox"], "publisher": "Mozilla",
            "about": "Web browser",
            "route": {"via": "flathub", "id": "org.mozilla.firefox", "package": "firefox"},
        })
        progs["programs"].append({
            "id": "notesfp", "title": "Notes Flatpak", "names": ["notesfp"], "publisher": "Example",
            "about": "Notes app",
            "route": {"via": "flathub", "id": "org.example.Notes"},
        })
        fx.set_programs(progs)
        b._featured_cache = None
        b.refresh()
        t.ok(spin(20, lambda: "prog:firefox" in b.cards and "prog:notesfp" in b.cards),
             "P1-3: firefox and notesfp cards loaded", list(b.cards)[:15])
        ff_card = b.cards["prog:firefox"]
        t.ok(ff_card.action_btn.text() == "Installed \u2713",
             "P1-3: .deb firefox detected as Installed on card", ff_card.action_btn.text())
        b.pick_key("prog:firefox")
        t.ok(spin(10, lambda: b.current == "prog:firefox" and "Installed: 135.0-1" in b.d_facts.text() and
                  b.b_remove.isVisibleTo(win) and not b.b_setup.isVisibleTo(win) and not b.b_flathub.isVisibleTo(win)),
             "P1-3: picking .deb firefox shows Installed, Remove visible, Set up / Flathub hidden",
             (b.d_facts.text(), b.b_remove.isVisibleTo(win), b.b_setup.isVisibleTo(win)))

        # System Flathub remote enables notesfp cleanly (b_setup hidden, b_flathub visible+enabled)
        b.pick_key("prog:notesfp")
        t.ok(spin(10, lambda: b.current == "prog:notesfp" and not b.b_setup.isVisibleTo(win) and
                  b.b_flathub.isVisibleTo(win) and b.b_flathub.isEnabled()),
             "P1-3: --system Flathub remote enables Flathub install button directly",
             (b.b_setup.isVisibleTo(win), b.b_flathub.isVisibleTo(win), b.d_facts.text()))

        # Without Flathub remote, un-installed Flathub app never mentions stale 'Flatpak page'
        fp["system_remotes"] = {}
        with open(fp_path, "w") as f:
            json.dump(fp, f)
        b._featured_cache = None
        b.refresh()
        t.ok(spin(20, lambda: "prog:notesfp" in b.cards), "P1-3: notesfp reloaded without Flathub")
        b.pick_key("prog:notesfp")
        t.ok(spin(10, lambda: b.current == "prog:notesfp" and b.b_setup.isVisibleTo(win) and
                  "Flatpak page" not in b.d_desc.text() and "Sources & History" in b.d_desc.text()),
             "P1-3: no stale 'Flatpak page' wording when Flathub needs setup", b.d_desc.text())
    finally:
        with open(fx.programs, "w") as f:
            f.write(progs_bak)
        fp = json.load(open(fp_path))
        fp.pop("system_remotes", None)
        fp.pop("system_installed", None)
        fp["remotes"] = {}
        fp["installed"] = {}
        with open(fp_path, "w") as f:
            json.dump(fp, f)
        fx.reset()

    # 3) P0-4: UpdatesPage Full upgrade... button appears when kept_back is non-empty and runs guarded full-upgrade
    lists_p = os.path.join(fx.root, "var", "lib", "apt", "lists", "standin_Packages")
    os.makedirs(os.path.dirname(lists_p), exist_ok=True)
    open(lists_p, "w").write("standin\n")
    win.show_page("updates")
    up = win.pages["updates"]
    w = fx.world()
    w["packages"]["mediaplayer"]["candidate"] = "5.0-1"
    w["packages"]["mediaplayer"]["needs_full_upgrade"] = True
    w["packages"]["mediaplayer"]["new_conflicts"] = ["oldlib"]
    fx._write(w)
    app.load_updates()
    t.ok(spin(20, lambda: up.full_b.isVisibleTo(win) and up.full_b.isEnabled()),
         "P0-4: UpdatesPage shows Full upgrade... button when updates are held back")
    answers.append("tick")
    n = len(app.jobs)
    up.full_b.click()
    job = wait_job(n, 60)
    dlg = seen[-1]
    t.ok("Will be REMOVED" in dlg.groups and "Will be updated" in dlg.groups,
         "P0-4: Full upgrade confirmation lists removal in red", list(dlg.groups))
    t.ok(job and job["result"]["ok"] and fx.pkgs()["mediaplayer"]["installed"] == "5.0-1" and
         fx.pkgs()["oldlib"]["installed"] is None,
         "P0-4: UI guarded full-upgrade installs held-back upgrade after red confirmation", job and job["result"])
    job["dialog"].accept()
    fx.reset()

    # 4) HQ Override: empty lists + failing vendor repo installs Ubuntu archive app cleanly from Browse
    os.makedirs(os.path.join(fx.root, "etc", "apt", "sources.list.d"), exist_ok=True)
    nfua_src = os.path.join(fx.root, "etc", "apt", "sources.list.d", "nfuaos.sources")
    with open(nfua_src, "w") as f:
        f.write("Types: deb\nURIs: https://repo.nfuaos.example/ubuntu\nSuites: resolute\nComponents: main\nEnabled: yes\n")
    fx.reset(update_fail_vendor="https://vendor.example.invalid")
    if os.path.exists(lists_p):
        os.remove(lists_p)
    answers.append(True)
    n = len(app.jobs)
    app.change("install", ["streamstudio"])
    t.ok(spin(60, lambda: len(app.jobs) >= n + 2 and app.jobs[-1]["result"] is not None),
         "HQ Override: empty lists triggered partial refresh + install job",
         [(j["req"]["op"], j["result"]) for j in app.jobs[n:]])
    job = app.jobs[-1]
    t.ok(job["result"]["ok"] and fx.pkgs()["streamstudio"]["installed"] == "30.0-1",
         "HQ Override: empty lists + vendor repo error still installs Ubuntu archive pkg", job["result"])
    t.ok("Enabled: yes" in open(nfua_src).read(), "HQ Override: nfuaos.sources kept Enabled: yes")
    job["dialog"].accept()
    fx.reset()


def s_r37_batched_featured_perf():
    """R37 (P0 PERF): featured() renders cards immediately via programs.load() + single dpkg-query before
    the async APT worker completes, and invokes aptread.show() <= 1 and aptread.installed() <= 1."""
    import threading
    from nfua_install import aptread
    fx.reset()
    lists_p = os.path.join(fx.root, "var", "lib", "apt", "lists", "standin_Packages")
    os.makedirs(os.path.dirname(lists_p), exist_ok=True)
    open(lists_p, "w").write("standin\n")
    win.show_page("browse")
    b = win.pages["browse"]
    t.ok(spin(20, lambda: b._apt_ready), "R37: baseline browse settled")

    show_calls = []
    inst_calls = []
    gate_ev = threading.Event()
    orig_show, orig_inst = aptread.show, aptread.installed

    def gated_show(names_, *a, **kw):
        show_calls.append(list(names_))
        gate_ev.wait(timeout=10)
        return orig_show(names_, *a, **kw)

    def counted_inst(*a, **kw):
        inst_calls.append(True)
        return orig_inst(*a, **kw)

    aptread.show = gated_show
    aptread.installed = counted_inst
    try:
        b.set_category("all", clear_search=True, reload=False)
        b._clear_cards()
        b._featured_cache = None
        b.featured()
        # Before async aptread.show() completes: cards are ALREADY painted from local JSON + dpkg-query!
        t.ok(len(b.cards) > 0 and b.find_card("streamstudio") is not None and
             b.find_card("mediaplayer") is not None and b.find_card("prog:chatter") is not None,
             "R37: instant first paint populates cards before async APT worker finishes", list(b.cards))
        t.eq(b.find_card("mediaplayer").action_btn.text(), "Installed \u2713",
             "R37: instant first paint marks installed packages from dpkg-query")
        t.ok(not b._apt_ready, "R37: async APT fill still pending while aptread.show is gated")
        t.ok("Reading the apps catalog" not in b.status.text(),
             "R37: status does not show blank loading screen during first paint", b.status.text())

        # Release async APT worker and wait for batched fill
        gate_ev.set()
        t.ok(spin(20, lambda: b._apt_ready), "R37: async batched APT fill completes")
        t.ok(len(show_calls) <= 1, "R37: featured() invokes aptread.show at most once", len(show_calls))
        t.ok(len(inst_calls) <= 1, "R37: featured() invokes aptread.installed at most once", len(inst_calls))
        t.ok(b.find_card("streamstudio") is not None and b.find_card("snapbrowser") is None and
             b.find_card("no-such-app") is None,
             "R37: async APT fill filters out snap wrappers and missing packages cleanly", list(b.cards))

        # Tab switch while worker is in flight finishes safely AND refreshes open prog: details while hidden (P2-1)
        fp_path = os.path.join(fx.root, "standin", "flatpak.json")
        fp_bak = open(fp_path).read()
        w_fp = fx.world()
        orig_fp_pkg = dict(w_fp["packages"]["flatpak"])
        try:
            w_fp["packages"]["flatpak"]["installed"] = "1.16.6-1"
            fx._write(w_fp)
            fp_d = json.loads(fp_bak)
            fp_d["system_remotes"] = {"flathub": "https://flathub.org/repo/flathub.flatpakrepo"}
            with open(fp_path, "w") as f:
                json.dump(fp_d, f)
            gate_ev.clear()
            b.featured()
            # During Phase 1 (before flatpak_state runs), select prog:painter -> opens details with b_setup
            b._select_key("prog:painter")
            t.ok(b.current == "prog:painter" and not b.rscroll.isHidden() and b.b_setup.isVisibleTo(b),
                 "R37 P2-1: Phase 1 prog:painter details opened before tab switch")
            win.show_page("updates")
            gate_ev.set()
            t.ok(spin(20, lambda: b._apt_ready), "R37: late worker finishes safely after switching tabs")
            win.show_page("browse")
            t.ok(b.current == "prog:painter" and b.b_flathub.isVisibleTo(win) and not b.b_setup.isVisibleTo(win),
                 "R37 P2-1: switching back to Apps shows refreshed Flathub details (not stale Phase 1)")
            b.close_details()
        finally:
            w_fp = fx.world()
            w_fp["packages"]["flatpak"] = orig_fp_pkg
            fx._write(w_fp)
            with open(fp_path, "w") as f:
                f.write(fp_bak)

        # P1-3: Cold appstream.json where Phase 1 has title == pkg_id (pkg_lbl None) -> Phase 2 updates title + pkg_lbl
        from nfua_install import appstream
        cold_feat = os.path.join(W, "r37-cold-feat.json")
        with open(cold_feat, "w") as f:
            json.dump({
                "format": 1, "curated": [],
                "categories": [{"id": "office", "name": "Office", "packages": ["editor-classic"]}],
            }, f)
        dep11_extra = os.path.join(fx.root, "var", "lib", "apt", "lists", "z_dep11_Components-amd64.yml")
        with open(dep11_extra, "w") as f:
            f.write("---\nFile: DEP-11\nOrigin: standin\n---\nType: desktop-application\nID: org.example.Editor\n"
                    "Package: editor-classic\nName:\n  C: Classic Editor\nSummary:\n  C: Clean plain text editor\n")
        as_cache = appstream._cache_file()
        if os.path.exists(as_cache):
            os.unlink(as_cache)
        old_feat_env = os.environ.get("NFUA_INSTALL_FEATURED")
        os.environ["NFUA_INSTALL_FEATURED"] = cold_feat
        try:
            gate_ev.clear()
            b._clear_cards()
            b._featured_cache = None
            b.featured()
            c_p1 = b.find_card("editor-classic")
            t.ok(c_p1 is not None and c_p1.title_lbl.text() == "editor-classic" and c_p1.pkg_lbl is None,
                 "R37 P1-3: cold appstream Phase 1 renders title == pkg_id with pkg_lbl=None",
                 (c_p1 and c_p1.title_lbl.text(), c_p1 and c_p1.pkg_lbl))
            gate_ev.set()
            t.ok(spin(20, lambda: b._apt_ready), "R37 P1-3: Phase 2 completes with cold appstream build")
            c_p2 = b.find_card("editor-classic")
            t.ok(c_p2 is not None and c_p2.title_lbl.text() == "Classic Editor" and
                 c_p2.pkg_lbl is not None and c_p2.pkg_lbl.text() == "editor-classic",
                 "R37 P1-3: Phase 2 updates title and creates secondary pkg_lbl cleanly",
                 (c_p2 and c_p2.title_lbl.text(), c_p2 and c_p2.pkg_lbl and c_p2.pkg_lbl.text()))
        finally:
            if old_feat_env is None:
                os.environ.pop("NFUA_INSTALL_FEATURED", None)
            else:
                os.environ["NFUA_INSTALL_FEATURED"] = old_feat_env
            if os.path.exists(dep11_extra):
                os.unlink(dep11_extra)
            if os.path.exists(as_cache):
                os.unlink(as_cache)

        # P2-2: Late load_apt error after window close never opens a modal dialog
        err_ev = threading.Event()
        def failing_show(names_, *a, **kw):
            err_ev.wait(timeout=10)
            raise RuntimeError("simulated late apt failure")
        aptread.show = failing_show
        tmp_app = ui.App(qapp, confirm=lambda _d: False)
        tmp_app.win.show_page("browse")
        tmp_app.win.close()
        err_ev.set()
        t.ok(spin(10, lambda: not tmp_app.threads), "R37 P2-2: failing worker after close finishes")
        t.eq((tmp_app.messages, tmp_app.last_box), ([], None),
             "R37 P2-2: late load_apt error after window close does not open modal dialog")
        tmp_app.win.deleteLater()
        qapp.processEvents()
    finally:
        gate_ev.set()
        aptread.show, aptread.installed = orig_show, orig_inst
    fx.reset()


def s_r11_r21_r7_r8_ui():
    """R11 (Updates Patch Notes link), R21 (5 Craft Early Alpha cards), R7 (WinBoat card + prereqs),
    and R8 (Pro Tools DaVinci Resolve Free & Studio card + download link)."""
    fx.reset()
    # R11: Patch Notes link on UpdatesPage
    win.show_page("updates")
    up = win.pages["updates"]
    qapp.processEvents()
    t.ok(up.patch_notes_link.isVisibleTo(win), "R11: Patch Notes link visible on Updates tab")
    t.eq(up.patch_notes_link.text(), "Read NFUA OS Patch Notes", "R11: Patch Notes link text")
    t.eq(up.patch_notes_link.toolTip(), "https://nfuaos.org/patches", "R11: Patch Notes URL tooltip")
    before_xdg = len(fx.calls("xdg-open"))
    up.patch_notes_link.click()
    t.ok(spin(10, lambda: len(fx.calls("xdg-open")) > before_xdg), "R11: clicking Patch Notes opens xdg-open")
    t.eq(fx.calls("xdg-open")[-1]["args"], ["https://nfuaos.org/patches"],
         "R11: Patch Notes link opens https://nfuaos.org/patches")

    # R21 + R7 + R8: Load real programs.json & featured.json into BrowsePage
    from nfua_install import catalog, programs as P, resolve_setup
    old_feat = os.environ.get("NFUA_INSTALL_FEATURED")
    old_prog = os.environ.get("NFUA_INSTALL_PROGRAMS")
    os.environ["NFUA_INSTALL_FEATURED"] = catalog.FILE
    os.environ["NFUA_INSTALL_PROGRAMS"] = P.FILE
    try:
        win.show_page("browse")
        b = win.pages["browse"]
        b.set_category("all", clear_search=True, reload=False)
        b.featured()
        t.ok(spin(20, lambda: b._apt_ready), "R21/R7/R8: BrowsePage loaded real catalog cleanly")

        # R21: 5 Craft Early Alpha cards + detail badge, FilmCraft & PdfCraft absent
        craft_ids = ("photocraft", "vectorcraft", "wordcraft", "gridcraft", "artcraft-launcher")
        for cid in craft_ids:
            card = b.find_card("prog:" + cid)
            t.ok(card is not None, "R21: card %s rendered on BrowsePage" % cid)
            t.ok(card is not None and card.alpha_lbl is not None and card.alpha_lbl.text() == "Early Alpha",
                 "R21: card %s renders Early Alpha badge pill" % cid,
                 card and card.alpha_lbl and card.alpha_lbl.text())
        t.ok(b.find_card("prog:filmcraft") is None and b.find_card("prog:pdfcraft") is None,
             "R21: FilmCraft and PdfCraft are not in App Installer")
        b._select_key("prog:photocraft")
        qapp.processEvents()
        t.ok(b.d_badge.isVisibleTo(win) and b.d_badge.text() == "Early Alpha",
             "R21: selecting PhotoCraft shows Early Alpha badge in detail panel")

        # R7: WinBoat card under System + prerequisite status in detail panel
        b.cat_buttons["system"].click()
        qapp.processEvents()
        wb_card = b.find_card("prog:winboat")
        t.ok(wb_card is not None, "R7: WinBoat card rendered under System category")
        b._select_key("prog:winboat")
        qapp.processEvents()
        facts_txt = b.d_facts.text()
        t.ok("KVM virtualization:" in facts_txt and "FreeRDP 3:" in facts_txt and "Container engine:" in facts_txt,
             "R7: WinBoat detail panel surfaces KVM, FreeRDP 3, and container prerequisite status", facts_txt)
        t.ok("Windows" not in (facts_txt + b.d_desc.text()), "R7: WinBoat UI text is brand-check clean")

        # R8: Pro Tools section + DaVinci Resolve (Free & Studio) card + official Blackmagic download link
        b.cat_buttons["all"].click()
        qapp.processEvents()
        t.ok("Pro Tools" in b._tile_headers, "R8: Pro Tools section header rendered on All view", b._tile_headers)
        r_card = b.find_card("pro:davinci-resolve")
        t.ok(r_card is not None and r_card.title_lbl.text() == "DaVinci Resolve (Free & Studio)",
             "R8: DaVinci Resolve (Free & Studio) card rendered in Pro Tools")
        t.ok(r_card is not None and r_card.note_lbl is not None and "DNxHR/ProRes/AV1" in r_card.note_lbl.text(),
             "R8: DaVinci Resolve card displays honest Free vs Studio codec note")
        b._select_key("pro:davinci-resolve")
        qapp.processEvents()
        t.ok(b.b_resolve_dl.isVisibleTo(win) and b.b_resolve_pick.isVisibleTo(win),
             "R8: selecting DaVinci Resolve shows Download Page and Pick Zip buttons")
        before_dl = len(fx.calls("xdg-open"))
        b.b_resolve_dl.click()
        t.ok(spin(10, lambda: len(fx.calls("xdg-open")) > before_dl),
             "R8: Open Blackmagic Download Page invokes xdg-open")
        t.eq(fx.calls("xdg-open")[-1]["args"], [resolve_setup.DOWNLOAD_URL],
             "R8: opens official Blackmagic DaVinci Resolve download URL")
        shot(win, "pro-tools-resolve")

        # P0 #1: pick_resolve_zip() with no zip_path calls filedialog.open(...) cleanly
        import zipfile as _zf
        fake_zip = os.path.join(W, "DaVinci_Resolve_19.1.4_Linux.zip")
        with _zf.ZipFile(fake_zip, "w") as zf:
            zf.writestr("DaVinci_Resolve_19.1.4_Linux.run", b"#!/bin/sh\necho ok\n")
        fd_calls = []
        orig_fd_open = ui.filedialog.open
        orig_confirm = app.confirm
        try:
            ui.filedialog.open = lambda *a, **kw: (fd_calls.append((a, kw)), None)[1]
            app.pick_resolve_zip()
            t.eq(len(fd_calls), 1, "P0-1: pick_resolve_zip() invokes filedialog.open (cancel returns cleanly)")
            t.ok("filters" in fd_calls[0][1] and "*.zip" in fd_calls[0][1]["filters"],
                 "P0-1: filedialog.open receives zip filter", fd_calls[0][1])

            # P0 #1 + P1 #4: pick_resolve_zip() with selected zip checks outdated helper BEFORE APT prereqs
            ui.filedialog.open = lambda *a, **kw: fake_zip
            app.confirm = lambda _dlg: False
            orig_hv = ui.client.helper_version
            orig_change = app.change
            change_hits = []
            try:
                ui.client.helper_version = lambda *a, **kw: "1.2"
                app.change = lambda *a, **kw: change_hits.append((a, kw))
                app.messages.clear()
                app.pick_resolve_zip()
                t.eq(change_hits, [], "P1-4: outdated helper refuses BEFORE running APT prereqs")
                t.ok(app.messages and ui.client.WORDS["Outdated"] in app.messages[-1],
                     "P1-4: outdated helper reports client.WORDS['Outdated']", app.messages)
            finally:
                ui.client.helper_version = orig_hv
                app.change = orig_change

            # P1 #4: failed InstallResolve (e.g. polkit Dismissed) still cleans up staging dir
            stage_base = resolve_setup._staging_base()
            if os.path.isdir(stage_base):
                import shutil as _sh
                _sh.rmtree(stage_base, ignore_errors=True)
            app.confirm = lambda _dlg: True
            orig_req_pkgs = resolve_setup.required_packages
            bus.polkit(change="dismissed")
            try:
                resolve_setup.required_packages = lambda **kw: {
                    "gpu_vendor": "nvidia", "opencl_icd": "nvidia-opencl-icd", "all": [], "missing": []}
                prev_jobs = len(app.jobs)
                app.install_resolve_zip(fake_zip)
                t.ok(spin(20, lambda: len(app.jobs) > prev_jobs and app.jobs[-1]["result"] is not None),
                     "P1-4: InstallResolve failed job completed under dismissed polkit")
                t.eq(app.jobs[-1]["result"]["error"], "Dismissed", "P1-4: job failed with Dismissed")
                left_stages = os.listdir(stage_base) if os.path.isdir(stage_base) else []
                t.eq(left_stages, [], "P1-4: failed InstallResolve cleaned up staging dir (no multi-GB leak)",
                     left_stages)
            finally:
                bus.polkit()
                resolve_setup.required_packages = orig_req_pkgs
        finally:
            ui.filedialog.open = orig_fd_open
            app.confirm = orig_confirm
    finally:
        if old_feat is None:
            os.environ.pop("NFUA_INSTALL_FEATURED", None)
        else:
            os.environ["NFUA_INSTALL_FEATURED"] = old_feat
        if old_prog is None:
            os.environ.pop("NFUA_INSTALL_PROGRAMS", None)
        else:
            os.environ["NFUA_INSTALL_PROGRAMS"] = old_prog
    fx.reset()


for fn in (s_updates, s_check, s_update_selected, s_update_all_and_fix, s_browse_install,
           s_red_removal, s_autoremove, s_deb, s_appimage, s_cancel, s_extras, s_select, s_flatpak, s_history,
           s_gate, s_no_helper, s_second_start, s_engine, s_licence, s_curated, s_smart_search, s_programs,
           s_gaming, s_geproton_m03, s_maker_updates, s_package_link, s_wave_b1, s_browse_store_m91,
           s_m91_addendum, s_wave_b2, s_m188_four_tabs_and_tiles, s_m186_auto_refresh, s_m195_entry_deep_link,
           s_wave_b1_ui_fixes, s_r37_batched_featured_perf, s_r11_r21_r7_r8_ui):
    t.section(fn, fn.__name__ + " ran to the end")
t.eq([a for r in real_runs() for a in r if a in ("dist-upgrade", "--allow-change-held-packages")], [],
     "no forbidden apt word in any real run")
bus.stop()
fixture.remove(W)
testing.qt_exit(t, threads=app.threads)
