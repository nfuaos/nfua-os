#!/usr/bin/env python3
"""End task and friends: only ever on processes this test started itself.

Every confirmation is read and checked before it is answered."""
import json
import os
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from harness import *  # noqa: E402,F403


def children(pid):
    out = subprocess.run(["pgrep", "-P", str(pid)], capture_output=True, text=True).stdout.split()
    return [int(x) for x in out]


def only_ours(s, name):
    """Before a row is ended by its NAME: every process of that name on the machine must be one
    this test started on its hidden screen. Otherwise the step is skipped (and counted as failed)."""
    strangers = s.named(name, own=False)
    return check(f"only this test's own '{name}' processes exist (safe to end the row)", not strangers, strangers[:10])


def group_row(s, text):
    d = s.dump()
    rows = find_rows(d, lambda r: r["type"] == "group" and text in r["name"])
    return rows[0] if rows else None


def main():
    s = Session(extra_env={"NFUA_TASKMGR_TEST_CRITICAL": "tm-crit", "NFUA_TASKMGR_TEST_FOREIGN": "tm-foreign"})
    try:
        s.start()
        me = s.app_pid()
        # ---------------------------------------------------------------- the list itself
        d = wait_for(lambda: (lambda x: x if x.get("data", {}).get("rows") else None)(s.dump()), 8)
        names = [r["name"] for r in d["data"]["rows"]]
        check("three sections", [n.split(" (")[0] for n in names if n] == ["Apps", "Background processes", "System processes"], names)
        own = find_rows(d, lambda r: r["type"] == "group" and r["name"].startswith("Task Manager"))
        check("Task Manager lists itself under Apps", own and own[0]["section"] == 0, own)

        # ---------------------------------------------------------------- an app with a window
        win = s.window("TM test window one", "tmtestwin")
        s.refresh()
        row = wait_for(lambda: (s.refresh(), group_row(s, "tmtestwin.py"))[1], 8)
        check("window app appears", row is not None)
        check("window app is in Apps", row and row["section"] == 0, row)
        if row and only_ours(s, "tmtestwin.py"):
            s.tm("tabcmd", "expand", row["key"])
            s.refresh()
            row = group_row(s, "tmtestwin.py")
            kids = row.get("children", [])
            check("app row expands to its window", any(k["type"] == "window" and k["name"] == "TM test window one" for k in kids), kids)
            # End task on an app: the window is asked to close first, the rest is ended 2 s later
            s.tm("tabcmd", "end", row["key"])
            dlg = s.wait_dialog("confirmEnd")
            check("app end asks first", dlg is not None)
            check("confirmation names the app, not a PID", dlg and "tmtestwin.py" in dlg["text"] and str(win.pid) not in dlg["text"] + dlg["info"], dlg)
            check("answer: cancel", s.answer("confirmEnd", "no"))
            time.sleep(0.5)
            check("cancel ends nothing", alive(win.pid))
            s.tm("tabcmd", "end", row["key"])
            dlg = s.wait_dialog("confirmEnd")
            check("asks again", dlg and "tmtestwin.py" in dlg["text"])
            s.answer("confirmEnd", "yes")
            check("app ended", wait_for(lambda: not alive(win.pid), 6))

        # ---------------------------------------------------------------- one process (Details)
        dm = s.dummies(5)
        kids = children(dm)
        check("dummies started", len(kids) == 5, kids)
        s.tab("details")
        s.refresh()
        victim = kids[0]
        check("select in Details", (s.tm("tabcmd", "select", victim) or {}).get("ok"))
        d = s.dump()
        check("selected row is the dummy", d["data"]["current"] == victim, d["data"]["current"])
        check("footer says End task", d["footer"]["label"] == "End task" and d["footer"]["enabled"], d["footer"])
        s.tm("footer")
        dlg = s.wait_dialog("confirmEnd")
        check("Details asks before ending", dlg is not None)
        check("names the process", dlg and '"tm-dummy"' in dlg["text"], dlg)
        check("no warning for an ordinary process", dlg and "Warning" not in dlg["info"] and "itself" not in dlg["info"], dlg)
        s.answer("confirmEnd", "no")
        time.sleep(0.4)
        check("No leaves it alive", alive(victim))
        s.tm("footer")
        dlg = s.wait_dialog("confirmEnd")
        check("asks again (single)", dlg and '"tm-dummy"' in dlg["text"])
        s.answer("confirmEnd", "yes")
        check("the one process is gone", wait_for(lambda: not alive(victim), 5))
        check("its siblings are untouched", all(alive(k) for k in kids[1:]) and alive(dm))

        # ---------------------------------------------------------------- a stale row (PID reused)
        stale = kids[1]
        s.refresh()
        s.tm("tabcmd", "endwrongstart", stale)
        dlg = s.wait_dialog("confirmEnd")
        check("stale: asks", dlg and '"tm-dummy"' in dlg["text"])
        s.answer("confirmEnd", "yes")
        time.sleep(0.8)
        check("a process with another start time is never signalled", alive(stale))
        check("no error box for a process that is 'gone'", not s.dialogs(), s.dialogs())

        # process ended while the question is open
        gone = kids[2]
        s.tm("tabcmd", "end", gone)
        dlg = s.wait_dialog("confirmEnd")
        check("asks (ended meanwhile)", dlg is not None)
        os.kill(gone, 9)                  # the test's own dummy
        wait_for(lambda: not alive(gone), 3)
        s.answer("confirmEnd", "yes")
        time.sleep(0.6)
        check("ending an already ended process is quiet", not s.dialogs(), s.dialogs())
        check("others still alive", alive(kids[3]) and alive(kids[4]))

        # ---------------------------------------------------------------- suspend / resume, priority, affinity
        p = kids[3]
        s.refresh()
        check("suspend", (s.tm("tabcmd", "suspend", p) or {}).get("ok"))
        # its row through the selection: the dump's first 400 rows need not hold it on a busy machine
        def row_of(pid):
            s.tm("tabcmd", "select", pid)
            d = s.dump()["data"]
            cur = d.get("currentRow") or {}
            return cur if cur.get("pid") == pid else next((r for r in d["first"] if r["pid"] == pid), {})
        st = wait_for(lambda: (s.refresh(), row_of(p).get("status") == "Suspended")[1], 5)
        check("suspended process shows Suspended", st)
        check("really stopped", open(f"/proc/{p}/stat").read().rsplit(") ", 1)[1][0] == "T")
        s.tm("tabcmd", "resume", p)
        check("resumed", wait_for(lambda: open(f"/proc/{p}/stat").read().rsplit(") ", 1)[1][0] != "T", 3))

        s.tm("tabcmd", "priority", p, 5)
        check("Below normal = nice 5", wait_for(lambda: int(open(f"/proc/{p}/stat").read().rsplit(") ", 1)[1].split()[16]) == 5, 3))
        s.refresh()
        row = row_of(p)
        check("priority column says Below normal", row.get("priority") == "Below normal", row)
        s.tm("tabcmd", "priority", p, -10)
        time.sleep(0.6)
        nice_now = int(open(f"/proc/{p}/stat").read().rsplit(") ", 1)[1].split()[16])
        dl = s.dialogs()
        check("raising above Normal without rights reports it (or works)", nice_now == -10 or any("could not be changed" in (x.get("text") or "") for x in dl), (nice_now, dl))
        for x in dl:                       # the error box (a plain OK box)
            s.tm("answer", x["name"], "close")
        s.tm("tabcmd", "priority", p, -20)
        dlg = s.wait_dialog("confirmPriority", 3)
        check("Realtime asks first", dlg and "system instability" in dlg["info"], dlg)
        s.answer("confirmPriority", "no")
        check("declined Realtime changes nothing", int(open(f"/proc/{p}/stat").read().rsplit(") ", 1)[1].split()[16]) == nice_now)

        s.tm("tabcmd", "affinity", p)
        dlg = s.wait_dialog("affinity")
        ncpu = os.cpu_count()
        check("affinity dialog lists every processor", dlg and sum(1 for c in dlg["checks"] if c["name"].startswith("cpu")) == ncpu, dlg and len(dlg["checks"]))
        check("all allowed at first", dlg and all(c["checked"] for c in dlg["checks"] if c["name"].startswith("cpu")))
        for i in range(2, ncpu):
            s.tm("check", "affinity", f"cpu{i}", 0)
        s.answer("affinity", "yes")
        allowed = wait_for(lambda: (lambda t: t if t == "0-1" else None)(
            [ln.split(":")[1].strip() for ln in open(f"/proc/{p}/status") if ln.startswith("Cpus_allowed_list")][0]), 3)
        check("affinity applied (CPU 0-1)", allowed == "0-1", allowed)

        s.tm("tabcmd", "properties", p)
        dlg = s.wait_dialog("properties")
        check("Properties shows the process", dlg and "tm-dummy" in dlg["title"] and str(p) in dlg["text"] and "tm-dummies" in dlg["text"], dlg and dlg["text"][:300])
        s.tm("answer", "properties", "close")

        # ---------------------------------------------------------------- a group (Processes tab)
        s.tab("processes")
        s.refresh()
        row = wait_for(lambda: group_row(s, "tm-dummies"), 5)
        check("dummies are one group row", row is not None and row["count"] == 4, row)
        if not (only_ours(s, "tm-dummies") and only_ours(s, "tm-dummy")):
            raise SystemExit(summary("end task"))
        # search: the group row then stands for the shown members only
        s.tm("filter", kids[4])
        s.refresh()
        row = group_row(s, "tm-dummies")
        check("search by PID keeps the group", row is not None and row["count"] == 1, row)
        s.tm("tabcmd", "end", row["key"])
        dlg = s.wait_dialog("confirmEnd")
        check("search: says only the shown ones", dlg and "Only the processes shown by the current search" in dlg["info"], dlg)
        s.answer("confirmEnd", "yes")
        check("search: the shown member ended", wait_for(lambda: not alive(kids[4]), 5))
        check("search: the hidden members live", alive(kids[1]) and alive(kids[3]) and alive(dm))
        s.tm("filter", "")
        s.refresh()
        row = group_row(s, "tm-dummies")
        s.tm("tabcmd", "end", row["key"])
        dlg = s.wait_dialog("confirmEnd")
        check("group: names with counts", dlg and "tm-dummies" in dlg["text"] and "tm-dummy" in dlg["info"] and "3 processes" in dlg["info"], dlg)
        check("group: no PIDs in the question", dlg and str(dm) not in dlg["text"] + dlg["info"])
        s.answer("confirmEnd", "yes")
        check("group ended", wait_for(lambda: not alive(dm) and not alive(kids[1]) and not alive(kids[3]), 5))
        check("Task Manager survived", alive(me))

        # ---------------------------------------------------------------- warnings
        s.refresh()
        own = group_row(s, "Task Manager")
        s.tm("tabcmd", "end", own["key"])
        dlg = s.wait_dialog("confirmEnd")
        check("ending itself warns", dlg and "This includes Task Manager itself" in dlg["info"], dlg)
        s.answer("confirmEnd", "no")
        time.sleep(0.3)
        check("still running after No", alive(me))

        # comm follows the executable, so the dummy gets its name through a renamed copy of sleep
        cdir = os.path.join(s.tmp, "bin")
        os.makedirs(cdir, exist_ok=True)
        import shutil
        shutil.copy(DUMMIES, os.path.join(cdir, "tm-crit"))     # same helper under another name: comm = "tm-crit"
        crit = s.spawn([os.path.join(cdir, "tm-crit"), "0"])
        time.sleep(0.3)
        check("stand-in session part runs", crit.poll() is None)
        s.tab("details")
        s.refresh()
        s.tm("tabcmd", "end", crit.pid)
        dlg = s.wait_dialog("confirmEnd")
        check("session part warns", dlg and "part of the desktop session or the system itself" in dlg["info"], dlg)
        s.answer("confirmEnd", "yes")
        check("the stand-in session part ended", wait_for(lambda: crit.poll() is not None, 5))

        # another user's process: the test's own dummy named tm-foreign stands in for root's
        # (NFUA_TASKMGR_TEST_FOREIGN: shown as root's, the signal refused with EPERM, nothing sent).
        # No test needs root: the old root-owned dummy (sudo -n tm-crit) is gone.
        shutil.copy(DUMMIES, os.path.join(cdir, "tm-foreign"))
        fp = s.spawn([os.path.join(cdir, "tm-foreign"), "0"])
        check("stand-in for another user's process runs", wait_for(lambda: fp.poll() is None and open(f"/proc/{fp.pid}/comm").read().strip() == "tm-foreign", 4))
        s.refresh()
        s.tm("tabcmd", "end", fp.pid)
        dlg = s.wait_dialog("confirmEnd")
        check("another user's process warns", dlg and "another user (root)" in dlg["info"], dlg)
        s.answer("confirmEnd", "yes")
        err = wait_for(lambda: next((x for x in s.dialogs() if "could not be completed" in (x.get("text") or "")), None), 5)
        check("refused signal is reported with the name", err and "tm-foreign" in err["text"] and "not permitted" in err["text"], err)
        if err:
            s.tm("answer", err["name"], "close")
        check("the refused process is untouched", fp.poll() is None)
        check("no sudo call in the end-task tests", s.sudo_calls() == [], s.sudo_calls())

        # ---------------------------------------------------------------- process tree
        tree = s.spawn(["bash", "-c", "sleep 300 & sleep 301 & (sleep 302 & sleep 303 & wait) & wait"])
        time.sleep(0.5)
        desc = set()
        todo = [tree.pid]
        while todo:
            x = todo.pop()
            for c in children(x):
                desc.add(c)
                todo.append(c)
        check("tree has descendants", len(desc) >= 4, desc)
        s.refresh()
        s.tm("tabcmd", "endtree", tree.pid)
        dlg = s.wait_dialog("confirmEnd")
        check("tree: names what it ends", dlg and "processes it started" in dlg["text"] and "sleep" in dlg["info"], dlg)
        s.answer("confirmEnd", "yes")
        check("whole tree ended", wait_for(lambda: tree.poll() is not None and not any(alive(x) for x in desc), 5))

        # ---------------------------------------------------------------- fork bomb
        subprocess.run([DUMMIES, "bomb", "25"], env=s.env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)   # (the test's environment: its marker and hidden DISPLAY)
        wait_for(lambda: len(s.named("tm-bomb")) >= 55, 12)
        check("bomb is running", len(s.named("tm-bomb")) >= 40, len(s.named("tm-bomb")))
        s.tab("processes")
        s.refresh()
        row = wait_for(lambda: (s.refresh(), group_row(s, "tm-bomb"))[1], 6)
        check("bomb shows as one group", row is not None and row["count"] >= 20, row)
        if row and only_ours(s, "tm-bomb"):
            s.tm("tabcmd", "end", row["key"])
            dlg = s.wait_dialog("confirmEnd")
            check("bomb: asks", dlg and "tm-bomb" in dlg["text"], dlg)
            t = time.monotonic()
            s.answer("confirmEnd", "yes")
            dead = wait_for(lambda: not s.named("tm-bomb"), 6)
            took = time.monotonic() - t
            time.sleep(1.5)
            check("fork bomb fully ended (nothing outran the kill)", dead and not s.named("tm-bomb"), (len(s.named("tm-bomb")), took))
            print(f"   fork bomb of ~60 detaching processes ended in {took:.2f} s")
        s.kill_own("tm-bomb")                                   # safety net: by PID, the test's own only
        check("Task Manager alive at the end", alive(me))
        err = s.stderr()
        check("no crash / assert output", "ASSERT" not in err and "Segmentation" not in err, err[-400:])
    finally:
        s.kill_own("tm-bomb")
        s.close()
    test_protected_list()
    test_generic_group_names()
    test_paused_group_end_safety()
    return summary("end task")


def status_of(s):
    rc, out, _ = s.client("--status")
    try:
        return json.loads(out)
    except ValueError:
        return {}


def names_in(path):
    out = set()
    try:
        for line in open(path, encoding="utf-8"):
            w = line.split("#", 1)[0].split()
            if w:
                out.add(w[0])
    except OSError:
        pass
    return out


def old_names(legacy, protected):
    """The old names legacy-names.txt gives protected new names (rows of kind name / folder)."""
    out = set()
    try:
        for line in open(legacy, encoding="utf-8"):
            w = line.split("#", 1)[0].split()
            if len(w) >= 3 and w[0] in ("name", "folder") and w[1] in protected:
                out.update(w[2:])
    except OSError:
        pass
    return out


def test_protected_list():
    """criticalNames() come from the library's nfua_common/data/protected.txt plus the old names its
    legacy-names.txt gives each protected program (2026-11-21: the old alias package is never read),
    read at start: a name added to a stand-in copy is protected without a rebuild, and so is a process
    still running under an old name; an unreadable file falls back to the built-in list."""
    import shutil
    lib = os.environ.get("NFUA_COMMON") or os.path.join(APPS_DIR, "nfua-common")
    real = os.path.join(lib, "nfua_common", "data", "protected.txt")
    legacy = os.path.join(lib, "nfua_common", "data", "legacy-names.txt")
    real_names = sorted(names_in(real))
    # 1. the real files (read only)
    s = Session()
    try:
        s.start()
        st = status_of(s).get("protected", {})
        check("protected names come from the library's protected.txt and legacy-names.txt (no old alias package)",
              st.get("fromFile") is True and st.get("file") == real and st.get("files") == [real, legacy], st)
        want = names_in(real) | old_names(legacy, names_in(real))
        check("all of the list's names are read, plus the old names of protected programs",
              st.get("names") == len(want) and len(want) > len(names_in(real)), (st, len(want)))
    finally:
        s.close()
    # 2. a stand-in copy with two names added: one program, one Python resident's project folder
    s = Session()
    try:
        stand = os.path.join(s.tmp, "protected.txt")
        with open(stand, "w") as f:
            f.write(open(real, encoding="utf-8").read() + "\ntm-protect      # added by the test\ntm-pyprot\n")
        stand_legacy = os.path.join(s.tmp, "legacy-names.txt")
        with open(stand_legacy, "w") as f:                # the real table + an old name for the test's program
            f.write(open(legacy, encoding="utf-8").read() + "\nname       tm-protect                   tm-oldprot\n")
        s.start(env={"NFUA_TASKMGR_PROTECTED_FILE": stand, "NFUA_TASKMGR_LEGACY_FILE": stand_legacy})
        st = status_of(s).get("protected", {})
        sn = names_in(stand)
        check("stand-in files are read", st.get("file") == stand and st.get("fromFile") and st.get("files") == [stand, stand_legacy]
              and st.get("names") == len(sn | old_names(stand_legacy, sn)), (st, len(sn | old_names(stand_legacy, sn))))
        bdir = os.path.join(s.tmp, "bin")
        os.makedirs(bdir, exist_ok=True)
        shutil.copy(DUMMIES, os.path.join(bdir, "tm-protect"))
        prot = s.spawn([os.path.join(bdir, "tm-protect"), "0"])
        pydir = os.path.join(s.tmp, "tm-pyprot")
        os.makedirs(pydir)
        open(os.path.join(pydir, "run.py"), "w").write("import time\ntime.sleep(300)\n")
        py = s.spawn(["python3", os.path.join(pydir, "run.py")])
        olds = []
        for name in ("tm-oldprot", "win10scroll"):     # old names: of the test's program, of the real table's scroll helper
            shutil.copy(DUMMIES, os.path.join(bdir, name))
            olds.append(s.spawn([os.path.join(bdir, name), "0"]))
        shutil.copy(DUMMIES, os.path.join(bdir, "tm-protect-not"))
        plain = s.spawn([os.path.join(bdir, "tm-protect-not"), "0"])
        time.sleep(0.5)
        s.tab("details")
        for proc, what in ((prot, "a name added to the stand-in file"), (py, "a Python resident whose folder is in the file"),
                           (olds[0], "a program still running under its old name (tm-oldprot, from legacy-names.txt)"),
                           (olds[1], "win10scroll (the real table's old name of nfua-scroll)")):
            s.refresh()
            s.tm("tabcmd", "end", proc.pid)
            dlg = s.wait_dialog("confirmEnd")
            check(f"{what} is protected without a rebuild (red warning)",
                  dlg and "part of the desktop session or the system itself" in dlg["info"], dlg)
            if dlg:
                s.answer("confirmEnd", "no")
            time.sleep(0.3)
            check(f"{what}: still running after Cancel", proc.poll() is None)
        s.refresh()
        s.tm("tabcmd", "end", plain.pid)
        dlg = s.wait_dialog("confirmEnd")
        check("a name not in the file gets no session warning", dlg is None or "part of the desktop session" not in dlg["info"], dlg)
        if dlg:
            s.answer("confirmEnd", "no")
    finally:
        s.close()
    # 3. an unreadable file: the built-in list
    s = Session()
    try:
        missing = os.path.join(s.tmp, "no-such-protected.txt")
        s.start(env={"NFUA_TASKMGR_PROTECTED_FILE": missing})
        st = status_of(s).get("protected", {})
        check("unreadable file: the built-in fallback list", st.get("fromFile") is False and st.get("names", 0) >= 14, st)
        check("the fallback list holds the session's core names, keys and scroll",
              st.get("names", 0) >= 24 and st.get("files") == [missing], st)
    finally:
        s.close()


def test_generic_group_names():
    """Generic entrypoint filenames (e.g. run.py, main.py) with an X11 window resolve their
    Apps group name from a matching desktop entry (WM_CLASS / desktop id) or fall back to
    the window title instead of showing the bare entrypoint filename."""
    s = Session()
    try:
        apps_dir = os.path.join(s.env["XDG_DATA_HOME"], "applications")
        os.makedirs(apps_dir, exist_ok=True)
        with open(os.path.join(apps_dir, "tm-generic-entry.desktop"), "w", encoding="utf-8") as f:
            f.write("[Desktop Entry]\nType=Application\nName=Generic Desktop App\n"
                    "Exec=/usr/bin/true\nStartupWMClass=tm-generic-cls\n")
        with open(os.path.join(apps_dir, "tm-generic-byid.desktop"), "w", encoding="utf-8") as f:
            f.write("[Desktop Entry]\nType=Application\nName=ById Desktop App\n"
                    "Exec=/usr/bin/true\n")
        for sub in ("unmatched", "byclass", "byid"):
            os.makedirs(os.path.join(s.tmp, sub), exist_ok=True)
        s.start()

        s.window("App Installer", "tm-generic-unmatched", script_name="unmatched/run.py")
        row_title = wait_for(lambda: (s.refresh(), group_row(s, "App Installer"))[1], 8)
        check("generic run.py without desktop match uses window title",
              row_title is not None and row_title["section"] == 0 and row_title["name"] == "App Installer", row_title)
        app_run_rows = find_rows(s.dump(), lambda r: r["type"] == "group" and r["section"] == 0 and "run.py" in r["name"])
        check("bare generic run.py is not shown as Apps group", not app_run_rows, app_run_rows)

        # Spawn scripts that set WM_CLASS class part (argv[0] in QApplication) to match desktop entries.
        win_body = WINDOW_SCRIPT.replace("QApplication([sys.argv[0], \"-name\", sys.argv[2]])", "QApplication([sys.argv[2]])")
        for sub, script, title, wm_cls, want, label in (
            ("byclass", "main.py", "Raw Main Title", "tm-generic-cls", "Generic Desktop App",
             "generic main.py matching StartupWMClass uses desktop entry name"),
            ("byid", "app.py", "Raw App Title", "tm-generic-byid", "ById Desktop App",
             "generic app.py matching desktop id uses desktop entry name"),
        ):
            p = os.path.join(s.tmp, sub, script)
            with open(p, "w", encoding="utf-8") as f:
                f.write(win_body)
            s.spawn(["python3", p, title, wm_cls])
            wait_for(lambda t=title: t in subprocess.run(["xprop", "-root", "_NET_CLIENT_LIST"], env=s.env,
                                                         capture_output=True, text=True).stdout or s._has_window(t), 8)
            row = wait_for(lambda w=want: (s.refresh(), group_row(s, w))[1], 8)
            check(label, row is not None and row["section"] == 0 and row["name"] == want, row)
    finally:
        s.close()


def test_paused_group_end_safety():
    """P1-17: Group End task with update speed Paused MUST NOT kill unseen same-named processes
    started after the snapshot (including 15-char comm collisions or separate copies)."""
    import shutil
    s = Session()
    try:
        bdir = os.path.join(s.tmp, "p117bin")
        os.makedirs(bdir, exist_ok=True)
        # Two distinct binaries sharing the exact same first 15 chars of basename: "tm-collide15ch_"
        bin_a = os.path.join(bdir, "tm-collide15ch_alpha")
        bin_b = os.path.join(bdir, "tm-collide15ch_beta")
        shutil.copy(DUMMIES, bin_a)
        shutil.copy(DUMMIES, bin_b)
        s.start()
        s.tab("processes")
        # Spawn Group A: detached parent + 22 children (even exceeds bomb threshold >= 20!)
        out = subprocess.run([bin_a, "22", "detach"], env=s.env, capture_output=True, text=True).stdout
        grp_pid = int(out.split()[1])
        s.own_pids.append(grp_pid)
        wait_for(lambda: len(children(grp_pid)) >= 22, 10)
        s.refresh()
        row = wait_for(lambda: (s.refresh(), group_row(s, "tm-collide15ch_alpha"))[1], 8)
        check("paused group test: Group A appears", row is not None and row["count"] >= 20, row)
        # Pause updates so the snapshot stays frozen
        s.tm("speed", 3)
        time.sleep(0.3)
        # Now spawn unseen processes WHILE PAUSED:
        # 1) Unseen different binary colliding on 15-char comm ("tm-collide15ch_")
        unseen_b = s.spawn([bin_b, "0"])
        # 2) Unseen separate copy of the SAME binary (started after Pause)
        unseen_a = s.spawn([bin_a, "0"])
        check("unseen same-15char processes started while Paused",
              wait_for(lambda: unseen_b.poll() is None and unseen_a.poll() is None
                       and open(f"/proc/{unseen_b.pid}/comm").read().strip() == "tm-collide15ch_"
                       and open(f"/proc/{unseen_a.pid}/comm").read().strip() == "tm-collide15ch_", 4))
        if row:
            s.tm("tabcmd", "end", row["key"])
            dlg = s.wait_dialog("confirmEnd")
            check("paused group: asks before ending", dlg is not None)
            s.answer("confirmEnd", "yes")
            check("paused group: Group A ended", wait_for(lambda: not alive(grp_pid), 6))
            time.sleep(0.5)
            check("paused group: unseen 15-char comm collision (different exe) SURVIVED",
                  unseen_b.poll() is None and alive(unseen_b.pid), unseen_b.poll())
            check("paused group: unseen same-exe process started while Paused SURVIVED",
                  unseen_a.poll() is None and alive(unseen_a.pid), unseen_a.poll())
        for p in (unseen_a, unseen_b):
            if p.poll() is None:
                p.kill()
    finally:
        s.close()


if __name__ == "__main__":
    sys.exit(main())
