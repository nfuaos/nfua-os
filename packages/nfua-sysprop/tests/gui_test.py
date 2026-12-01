"""The windows on a private hidden screen (nfua_hidden, xfwm4) against the stand-ins: every tab,
the computer description and rename (warning, polkit, restart question, TidyHosts after the
'restart'), Environment Variables (user + system, the PATH list editor, typed confirmations,
a polkit refusal, the sources view, the Claude gate), Startup and Recovery (dry run, change,
update-grub failure), Performance Options (real switches through their owners' stand-ins),
Virtual Memory, User Profiles, System Protection (Create through the stand-in systemd), Remote,
both looks with pictures. The real /etc, /boot and environment.d are compared at the end."""

import json
import os
import sys
import time

import guienv
from guienv import FX, rd, tool_calls

from nfua_common import scale
scale.qt_scaling_off("nfua-sysprop")
from PyQt6.QtCore import QEventLoop, Qt, QTimer                       # noqa: E402
from PyQt6.QtWidgets import QApplication, QComboBox, QLabel, QLineEdit, QPushButton, QTreeWidget   # noqa: E402

from nfua_common.qt import widgets                                     # noqa: E402
from nfua_common.testing.check import Checks                          # noqa: E402

import app as appmod                                                   # noqa: E402
import envd                                                            # noqa: E402
import envdlg                                                          # noqa: E402
import perf                                                            # noqa: E402
import props                                                           # noqa: E402
import restore                                                         # noqa: E402
import sysinfo                                                         # noqa: E402
import ui                                                              # noqa: E402
from sysbus import sp                                                  # noqa: E402

sysinfo.du = lambda path, timeout=300: 1234567890                     # never walk a real home in a test
t = Checks("gui")
SHOTS = os.path.join(guienv.ROOT, "shots")
os.makedirs(SHOTS, exist_ok=True)
HOME = guienv.HOME
ENVD = guienv.ENVD


def spin(ms=50):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def until(cond, seconds=8.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if cond():
            return True
        spin(40)
    return bool(cond())


def grab(w, name):
    spin(150)
    w.grab().save(os.path.join(SHOTS, "%s-%s.png" % (name, MODE[0])))


def top(name):
    for w in QApplication.topLevelWidgets():
        if w.objectName() == name and w.isVisible():
            return w
    return None


def answer(name, fn, seconds=6.0):
    """When a window `name` shows up (a modal dialog opened by the next call), run fn(window)."""
    end = time.monotonic() + seconds

    def poll():
        w = top(name)
        if w is not None:
            spin(120)
            fn(w)
            return
        if time.monotonic() < end:
            QTimer.singleShot(60, poll)
        else:
            print("FAIL no window %s appeared" % name)
    QTimer.singleShot(60, poll)


def press(w, key):
    b = w.findChild(QPushButton, "btn_" + key)
    b.click()


def calls(action):
    return [c for c in FX.polkit_calls() if c["action"].endswith("." + action)]


def item(table, name):
    for i in range(table.topLevelItemCount()):
        if table.topLevelItem(i).text(0) == name:
            return table.topLevelItem(i)
    return None


MODE = ["dark"]
qa, A = appmod.build(scale_factor=2.0)
A.set_theme("dark")
P = A.open_props("name")
widgets.wait_painted(P, 5.0)


# --------------------------------------------------------------------------- Computer Name
def name_tab():
    t.eq(P.full_name.text(), "example-pc", "Full computer name")
    t.eq(P.workgroup.text(), "WORKGROUP", "Workgroup from smb.conf [global] (not another section)")
    t.ok(P.change.isEnabled() and not P.netid.isEnabled(), "Change... usable, Network ID greyed")
    t.ok(not P.pending_row.isVisible() and not P.tidy.isVisible(), "nothing pending")
    t.ok(not P.strip.buttons["apply"].isEnabled(), "Apply greyed at first")
    P.description.setText("Alice's PC")
    t.ok(P.strip.buttons["apply"].isEnabled(), "a new description enables Apply")
    P.strip.buttons["apply"].click()
    t.ok(until(lambda: any(c.get("method") == "SetPrettyHostname" for c in FX.stand_in_calls())), "Apply -> hostnamed")
    c = [x for x in FX.stand_in_calls() if x.get("method") == "SetPrettyHostname"][-1]
    t.ok(c["value"] == "Alice's PC" and c["interactive"], "SetPrettyHostname(value, interactive)", c)
    t.ok(until(lambda: not P.strip.buttons["apply"].isEnabled()), "Apply greyed again after the change")
    grab(P, "tab-name")


def rename():
    P.open_change()
    d = None
    until(lambda: top("nameChanges") is not None)
    d = top("nameChanges")
    t.ok(d is not None, "Computer Name/Domain Changes opens")
    grab(d, "name-changes")
    d.name.setText("bad name")
    t.ok(not d.strip.buttons["ok"].isEnabled() and d.problem.isVisible(), "a bad name: OK greyed + the rule shown")
    d.name.setText("averyveryverylongname1")
    answer("longName", lambda m: (grab(m, "long-name"), m.press("no")))
    d.ok()
    t.eq(rd("etc/hostname"), "example-pc\n", "No to the 15-character question: nothing changed")
    d.name.setText("gamer-pc")
    shot = {}

    def warn(w):
        shot["points"] = list(w.points)
        grab(w, "rename-warning")
        w.go.click()
    answer("renameWarning", warn)
    d.ok()
    t.ok(any("Other computers" in p for p in shot.get("points", [])) and any("example-pc.local" in p for p in shot["points"])
         and any("wsdd" in p for p in shot["points"]) and any("dual boot" in p for p in shot["points"]),
         "the red warning names other computers, .local users, Samba/wsdd and other systems on this PC", shot.get("points"))
    t.ok(until(lambda: any("restart your computer" in m[1] for m in A.messages), 10), "'You must restart' message")
    t.eq(rd("etc/hostname"), "gamer-pc\n", "/etc/hostname written by the helper")
    t.eq(sp.hosts_names(rd("etc/hosts")), ["gamer-pc", "example-pc"], "/etc/hosts: new name, the running one kept")
    t.ok(calls("hostname") and calls("hostname")[-1]["interactive"], "polkit asked for .hostname")
    for m in A.live_dialogs():
        if m.objectName() == "message":
            m.press("ok")
    t.ok(until(lambda: P.pending_row.isVisible()), "the tab says the change waits for the restart")
    t.ok("gamer-pc" in P.pending_text.text(), "pending name shown", P.pending_text.text())
    t.eq(P.full_name.text(), "example-pc", "the full name stays the running one until then")
    grab(P, "tab-name-pending")
    t.ok(P.restart_needed, "closing will ask to restart")

    def restart_q(m):
        grab(m, "restart-question")
        m.press("now")
    answer("restartQuestion", restart_q)
    P.reject()
    t.ok(until(lambda: tool_calls("xfce4-session-logout")), "Restart Now -> xfce4-session-logout --reboot (stand-in)")
    t.eq(tool_calls("xfce4-session-logout")[-1]["argv"], ["--reboot"], "--reboot")


def after_restart():
    global P
    with open(os.path.join(FX.root, "proc/sys/kernel/hostname"), "w") as f:
        f.write("gamer-pc\n")
    with open(os.path.join(FX.root, "proc/sys/kernel/random/boot_id"), "w") as f:
        f.write("22222222-0000-0000-0000-000000000002\n")
    spin(300)
    P = A.open_props("name")
    widgets.wait_painted(P, 5.0)
    t.ok(P.tidy.isVisible() and "example-pc" in P.tidy.text(), "after the restart: 'Remove the old name' link", P.tidy.text())
    t.ok(not P.pending_row.isVisible(), "nothing pending any more")
    grab(P, "tab-name-tidy")
    P.tidy.click()
    t.ok(until(lambda: sp.hosts_names(rd("etc/hosts")) == ["gamer-pc"]), "TidyHosts removed the old name")
    t.ok(calls("hostname-tidy"), "polkit asked for .hostname-tidy")
    t.ok(until(lambda: not P.tidy.isVisible()), "the link goes away")


def hardware():
    P.show_tab("hardware")
    grab(P, "tab-hardware")
    P.devmgr.click()
    t.ok(until(lambda: tool_calls("nfua-devmgr")), "Device Manager button starts nfua-devmgr")
    t.ok(P.findChild(QPushButton, "btn_devinst") is None, "no Device Installation Settings box (no driver page to open)")
    import icons
    g = icons.grid_logo_rects(32)
    t.ok(len(g) == 9 and g[4][3] == icons.GRID_GOLD and all(x[3] == icons.GRID_CYAN for i, x in enumerate(g) if i != 4)
         and all(isinstance(v, int) for x in g for v in x[:3]), "computer icon: the NFUA 3x3 grid, gold centre, whole pixels")
    t.eq(icons.grid_logo_rects(16), [], "16 px: a plain screen (the grid would blur)")
    from PyQt6.QtWidgets import QAbstractButton
    seen = []
    for k in ("name", "hardware", "advanced", "protection", "remote"):
        P.show_tab(k)
        spin(80)
        for wd in P.findChildren(QLabel) + P.findChildren(QAbstractButton):
            for txt in (wd.text(), wd.toolTip()):
                if "Windows" in txt or "Microsoft" in txt:
                    seen.append(txt[:80])
    P.show_tab("hardware")
    t.eq(seen, [], "no Windows / Microsoft in any visible text or tooltip of the tabs")


# --------------------------------------------------------------------------- Environment Variables
def open_env():
    P.show_tab("advanced")
    grab(P, "tab-advanced")
    P.findChild(QPushButton, "btn_env").click()
    until(lambda: top("envvars") is not None)
    return top("envvars")


def edit_var(fill):
    def go(d):
        fill(d)
        d.check()
        d.strip.buttons["ok"].click()
    return go


def env_main():
    E = open_env()
    t.ok(E is not None, "Environment Variables opens from the Advanced tab")
    dx = item(E.user_table, "DXVK_FRAME_RATE")
    xc = item(E.user_table, "XCURSOR_THEME")
    t.ok(dx is not None and not dx.isDisabled(), "the user's own fps-limit.conf variable is editable")
    t.ok(xc is not None and xc.isDisabled() and "Scale" in xc.toolTip(0), "XCURSOR_THEME greyed: Display > Scale")
    t.ok(item(E.sys_table, "PATH") is not None and not item(E.sys_table, "PATH").isDisabled(), "system PATH editable")
    t.ok(item(E.sys_table, "HOME").isDisabled() and "account" in item(E.sys_table, "HOME").toolTip(0),
         "HOME greyed with where it comes from")
    t.ok("fps-limit.conf" in E.extra_note.text() and "started from the desktop" in E.extra_note.text(),
         "the note says the user's files reach desktop programs from the next sign-in")
    grab(E, "env")
    # user: new, edit in place, PATH, delete
    answer("editVar", edit_var(lambda d: (d.name.setText("EDITOR"), d.value.setText("nano"))))
    E.new("user")
    t.eq(E.user["EDITOR"]["template"], "nano", "New user variable listed (not written yet)")
    t.ok(not os.path.exists(os.path.join(ENVD, envd.OWN_FILE)), "nothing written before OK")
    E.user_table.setCurrentItem(item(E.user_table, "DXVK_FRAME_RATE"))

    def to144(d):
        grab(d, "edit-var")
        d.value.setText("144")
    answer("editVar", edit_var(to144))
    E.edit("user")
    answer("editVar", edit_var(lambda d: (d.name.setText("PATH"), d.value.setText("%PATH%:/opt/tools/bin"))))
    E.new("user")
    t.eq(E.user["PATH"]["template"], "${PATH}:/opt/tools/bin", "%PATH% typed the Windows way becomes ${PATH}")
    E.user_table.setCurrentItem(item(E.user_table, "PATH"))
    seen = {}

    def path_list(L):
        seen["entries"] = L.entries()
        grab(L, "path-editor-user")
        L.new()
        it = L.list.currentItem()
        L.list.closePersistentEditor(it)
        it.setText("/opt/more/bin")
        L.sync()
        L.move(-1)
        L.move(-1)
        seen["after"] = L.entries()
        L.strip.buttons["ok"].click()
    answer("listEdit", path_list)
    E.edit("user")
    t.eq(seen.get("entries"), ["${PATH}", "/opt/tools/bin"], "the PATH list: the inherited Path as one greyed row")
    t.eq(seen.get("after"), ["/opt/more/bin", "${PATH}", "/opt/tools/bin"], "New + Move Up put a folder first")
    t.eq(E.user["PATH"]["template"], "/opt/more/bin:${PATH}:/opt/tools/bin", "the list becomes the value")
    E.user_table.setCurrentItem(item(E.user_table, "VKD3D_FRAME_RATE"))
    E.delete("user")
    t.ok(item(E.user_table, "VKD3D_FRAME_RATE") is None, "Delete removes the row")
    # system: new + PATH without /usr/bin and /bin
    answer("editVar", edit_var(lambda d: (d.name.setText("JAVA_HOME"), d.value.setText("/usr/lib/jvm/default"))))
    E.new("system")
    E.sys_table.setCurrentItem(item(E.sys_table, "PATH"))

    def sys_path(L):
        for gone in ("/usr/bin", "/bin"):
            for i in range(L.list.count()):
                if L.list.item(i).text() == gone:
                    L.list.setCurrentRow(i)
                    L.delete()
                    break
        seen["note"] = L.note.text()
        grab(L, "path-editor-system")
        L.strip.buttons["ok"].click()
    answer("listEdit", sys_path)
    E.edit("system")
    t.ok("Missing: /usr/bin, /bin" in seen.get("note", ""), "the system PATH editor says what is missing", seen.get("note"))
    shot = {}

    def risk(w):
        shot["go_before"] = w.go.isEnabled()
        grab(w, "risk-warning")
        w.edit.setText("PATH")
        shot["go_after"] = w.go.isEnabled()
        w.go.click()
    answer("riskWarning", risk)
    n_env = len(calls("system-env-risky"))
    E.ok()
    t.ok(shot.get("go_before") is False and shot.get("go_after") is True, "typed confirmation: Change only after 'PATH'")
    t.ok(until(lambda: not E.isVisible(), 10), "OK closes after the helper answered")
    t.eq(len(calls("system-env-risky")), n_env + 1, "a confirmed risky system change asks .system-env-risky")
    vals = sp.environment_values(rd("etc/environment"))
    t.eq(vals.get("JAVA_HOME"), "/usr/lib/jvm/default", "JAVA_HOME in /etc/environment")
    t.ok("/usr/bin" not in vals["PATH"].split(":") and "/usr/local/bin" in vals["PATH"], "system PATH as edited")
    own = envd.read(os.path.join(ENVD, envd.OWN_FILE))
    t.ok("EDITOR=nano" in own and "PATH=/opt/more/bin:${PATH}:/opt/tools/bin" in own and own.startswith("# User environment"),
         "99-nfua-sysprop.conf with the new variables and its header", own)
    pf = envd.read(os.path.join(ENVD, "fps-limit.conf"))
    t.eq(pf, "DXVK_FRAME_RATE=144\n", "fps-limit.conf changed in place, VKD3D removed")
    t.ok("__GL_SHADER_DISK_CACHE_SIZE=10737418240" in envd.read(os.path.join(ENVD, "shader-cache.conf")),
         "the untouched file stays")
    bks = os.listdir(os.path.join(HOME, ".local", "share", "nfua", "sysprop", "backups"))
    t.ok(any(b.startswith("fps-limit.conf.") for b in bks), "a backup of the user's file first", bks)
    log = open(appmod.changes_log()).read()
    t.ok("EDITOR" in log and "nano" not in log and "/usr/lib/jvm" not in log, "changes.log: names, never values")


def env_refusals():
    E = open_env()
    answer("editVar", edit_var(lambda d: (d.name.setText("LD_PRELOAD"), d.value.setText("/opt/x.so"))))
    E.new("user")
    st = {}

    def cancel(w):
        st["go"] = w.go.isEnabled()
        w.edit.setText("LD_PRELO")
        st["go2"] = w.go.isEnabled()
        w.reject()
    answer("riskWarning", cancel)
    E.ok()
    t.ok(st.get("go") is False and st.get("go2") is False, "LD_PRELOAD: a wrong word keeps Change greyed")
    t.ok(E.isVisible() and "LD_PRELOAD" not in envd.read(os.path.join(ENVD, envd.OWN_FILE)),
         "Cancel on the warning: nothing written, the dialog stays")
    E.user_table.setCurrentItem(item(E.user_table, "LD_PRELOAD"))
    E.delete("user")
    # H-32: the window's tier is the helper's own rule (sysbus imports service/spservice.py): a system PYTHONPATH
    # gets the same red warning with the typed name as LD_PRELOAD, and Cancel writes nothing
    t.ok(envdlg.sp is sp and sp.__file__.endswith(os.path.join("service", "spservice.py")) and sp.risk("PYTHONPATH", "/x") == "loader",
         "the window asks the helper's own risk() (service/spservice.py)", sp.__file__)
    answer("editVar", edit_var(lambda d: (d.name.setText("PYTHONPATH"), d.value.setText("/opt/mods"))))
    E.new("system")
    st3 = {}

    def cancel_py(w):
        st3["typed"] = w.typed
        st3["text"] = w.text.text()
        st3["go"] = w.go.isEnabled()
        w.reject()
    answer("riskWarning", cancel_py)
    E.ok()
    t.ok(st3.get("typed") == "PYTHONPATH" and st3.get("go") is False and "extra code" in st3.get("text", ""),
         "PYTHONPATH (system): red warning + typed name, Change greyed", st3)
    t.ok("PYTHONPATH" not in rd("etc/environment"), "Cancel on the PYTHONPATH warning: /etc/environment untouched")
    E.sys_table.setCurrentItem(item(E.sys_table, "PYTHONPATH"))
    E.delete("system")
    answer("editVar", edit_var(lambda d: (d.name.setText("FOO"), d.value.setText("bar"))))
    E.new("system")
    answer("editVar", edit_var(lambda d: (d.name.setText("EDITOR2"), d.value.setText("vim"))))
    E.new("user")
    answer("editVar", edit_var(lambda d: (d.name.setText("BAD"), d.value.setText("a$b"))))
    st2 = {}

    def bad_value(d):
        d.name.setText("BAD")
        d.value.setText("a$b")
        d.check()
        st2["ok"] = d.strip.buttons["ok"].isEnabled()
        st2["problem"] = d.problem.text()
        d.reject()
    answer("editVar", bad_value)
    E.new("system")
    t.ok(st2.get("ok") is False and "pam_env" in st2.get("problem", ""), "a $ in a system value is refused with why", st2)
    FX.polkit(**{"system-env": "no", "system-env-risky": "no"})
    before_env = rd("etc/environment")
    answer("systemWarning", lambda w: (grab(w, "system-warning"), w.go.click()))
    E.ok()
    t.ok(until(lambda: any("were not changed" in m[1] for m in A.messages), 8), "polkit refusal: message")
    t.ok(E.isVisible(), "the dialog stays open after a refusal")
    t.eq(rd("etc/environment"), before_env, "nothing written to /etc/environment")
    t.ok("EDITOR2" not in envd.read(os.path.join(ENVD, envd.OWN_FILE)), "and the user part waits too")
    FX.polkit()
    for m in A.live_dialogs():
        if m.objectName() == "message":
            m.press("ok")
    seen = {}

    def src(S):
        tb = S.findChild(QTreeWidget, "sourcesTable")
        seen["rows"] = tb.topLevelItemCount()
        seen["home"] = item(tb, "HOME").text(2) if item(tb, "HOME") else ""
        grab(S, "sources")
        S.accept()
    answer("sources", src)
    E.show_sources()
    t.ok(seen.get("rows", 0) > 5 and "account" in seen.get("home", ""), "sources view: every variable with its origin",
         seen)
    E.reject()


def env_gate():
    keep = os.environ.pop("NFUA_SYSPROP_BUS_ADDRESS")
    os.environ["CLAUDE_TEST_GATE"] = "1"
    try:
        E = envdlg.EnvVars(A.look, P, A)
        E.show()
        spin(300)
        t.ok(E.gate is not None and E.findChild(QLabel, "gateNote") is not None, "gate: the reason is shown")
        t.ok(not E.user_btn["new"].isEnabled() and not E.sys_btn["new"].isEnabled(), "gate: New greyed in both lists")
        grab(E, "env-gate")
        E.reject()
    finally:
        os.environ["NFUA_SYSPROP_BUS_ADDRESS"] = keep
        os.environ.pop("CLAUDE_TEST_GATE", None)


# --------------------------------------------------------------------------- Startup and Recovery
def startup_dlg():
    P.show_tab("advanced")
    P.findChild(QPushButton, "btn_startup").click()
    until(lambda: top("startup") is not None)
    S = top("startup")
    t.ok(until(lambda: S.state is not None and S.default.isEnabled()), "the boot menu is read through the helper")
    items = [S.default.itemText(i) for i in range(S.default.count())]
    t.ok(any(x.startswith("Windows Boot Manager") for x in items) and "Ubuntu 26.04 LTS (on /dev/sdb2)" in items,
         "Windows and the second Linux in the list", items)
    t.ok(not any("Memory test" in x or "UEFI" in x for x in items), "no memtest / firmware entries")
    t.eq((S.default.currentText(), S.list_time.value(), S.rec_time.value()), ("Kubuntu GNU/Linux", 2, 30), "today's values")
    grab(S, "startup")
    S.list_on.setChecked(False)
    t.ok(S.forced.isVisible() and "10 seconds" in S.forced.text(), "unticked: the os-prober 10 s note", S.forced.text())
    S.list_on.setChecked(True)
    S.default.setCurrentIndex([i for i, x in enumerate(items) if x.startswith("Windows")][0])
    S.preview()
    t.ok(until(lambda: top("bootDiff") is not None), "Show changes opens the diff")
    D = top("bootDiff")
    t.ok("+GRUB_DEFAULT='osprober-efi-0000-3846'" in D.box.toPlainText(), "the diff", D.box.toPlainText())
    grab(D, "boot-diff")
    D.accept()
    answer("bootWarning", lambda w: (grab(w, "boot-warning"), w.go.click()))
    S.ok()
    t.ok(until(lambda: any("rebuilt" in m[1] for m in A.messages), 10), "result: the boot menu was rebuilt")
    t.ok("GRUB_DEFAULT='osprober-efi-0000-3846'" in rd("etc/default/grub"), "/etc/default/grub written by the helper")
    t.ok(calls("boot") and calls("boot")[-1]["interactive"], "polkit .boot")
    for m in A.live_dialogs():
        if m.objectName() == "message":
            grab(m, "boot-result")
            m.press("ok")
    # update-grub fails: nothing changes
    with open(os.path.join(FX.root, "update-grub.mode"), "w") as f:
        f.write("fail")
    good = rd("etc/default/grub")
    P.findChild(QPushButton, "btn_startup").click()
    until(lambda: top("startup") is not None)
    S = top("startup")
    until(lambda: S.state is not None and S.default.isEnabled())
    S.default.setCurrentIndex([i for i in range(S.default.count()) if "/dev/sdb2" in S.default.itemText(i)][0])
    answer("bootWarning", lambda w: w.go.click())
    S.ok()
    t.ok(until(lambda: any(m[1] == "The boot menu was not changed." for m in A.messages), 10), "update-grub failure said")
    t.eq(rd("etc/default/grub"), good, "and /etc/default/grub is as it was")
    os.unlink(os.path.join(FX.root, "update-grub.mode"))
    for m in A.live_dialogs():
        if m.objectName() == "message":
            m.press("ok")
    S.reject()


def close_messages():
    for m in A.live_dialogs():
        if m.objectName() == "message":
            m.press("ok")


def open_startup():
    P.findChild(QPushButton, "btn_startup").click()
    until(lambda: top("startup") is not None)
    S = top("startup")
    until(lambda: S.state is not None and S.default.isEnabled() and S.clock is not None)
    return S


def dual_boot():
    """Show other operating systems at startup (os-prober) and the clock mode."""
    import startup
    S = open_startup()
    t.ok(S.osp.isEnabled() and S.osp.isChecked(), "os-prober box: on (GRUB_DISABLE_OS_PROBER=false), changeable")
    t.ok("Windows Boot Manager (on /dev/sdc3)" in S.osp_found.text(), "what os-prober put in the menu is listed",
         S.osp_found.text())
    t.ok(S.rtc_local.isChecked() and S.rtc_local.isEnabled() and "local time" in S.rtc_now.text(),
         "clock: local time now (as the stand-in timedated says)", S.rtc_now.text())
    grab(S, "startup-dualboot")
    # the probe
    n = len(calls("probe"))
    S.probe_btn.click()
    t.ok(until(lambda: any(m[1].startswith("os-prober found:") for m in A.messages), 10), "Look now: os-prober's list")
    msg = [m[1] for m in A.messages if m[1].startswith("os-prober found:")][-1]
    t.ok("Windows Boot Manager on /dev/sdc3" in msg and "Ubuntu 26.04 LTS on /dev/sdb2" in msg, "both systems named", msg)
    t.ok(len(calls("probe")) == n + 1 and calls("probe")[-1]["interactive"], "polkit .probe (the user's click)")
    for m in A.live_dialogs():
        if m.objectName() == "message":
            grab(m, "probe-result")
    close_messages()
    # os-prober off
    S.osp.setChecked(False)
    t.eq(S.changed(), {"os_prober": False}, "unticked: one change")
    S.preview()
    t.ok(until(lambda: top("bootDiff") is not None), "Show changes")
    D = top("bootDiff")
    t.ok("+GRUB_DISABLE_OS_PROBER=true" in D.box.toPlainText(), "the diff sets GRUB_DISABLE_OS_PROBER=true",
         D.box.toPlainText())
    D.accept()
    seen = []
    answer("bootWarning", lambda w: (seen.append(w.points), w.go.click()))
    S.ok()
    t.ok(until(lambda: any("No longer in the menu: Windows Boot Manager (on /dev/sdc3)" in m[1] for m in A.messages),
               10), "result: Windows left the menu", [m[1] for m in A.messages][-1:])
    t.ok(seen and any("not looked for" in p for p in seen[0]), "the warning names the os-prober change", seen)
    t.ok("GRUB_DISABLE_OS_PROBER=true" in rd("etc/default/grub"), "/etc/default/grub: true")
    close_messages()
    S = open_startup()
    t.ok(not S.osp.isChecked() and "Off" in S.osp_found.text(), "reopened: off, nothing in the menu", S.osp_found.text())
    S.osp.setChecked(True)
    answer("bootWarning", lambda w: w.go.click())
    S.ok()
    t.ok(until(lambda: any("Now in the menu: Windows Boot Manager (on /dev/sdc3)" in m[1] for m in A.messages), 10),
         "ticked again: Windows back in the menu")
    close_messages()
    # the clock: UTC
    S = open_startup()
    nboot = len(calls("boot"))
    S.rtc_utc.setChecked(True)
    t.eq((S.changed(), S.clock_change()), ({}, False), "the clock radio is not a boot change")
    answer("clockWarning", lambda w: (grab(w, "clock-warning"), w.go.click()))
    S.ok()
    t.ok(until(lambda: any("now keeps UTC" in m[1] for m in A.messages), 10), "UTC: the reminder to save the .reg file")
    c = [x for x in FX.stand_in_calls() if x["service"] == "timedated"]
    t.ok(c and c[-1]["local_rtc"] is False and c[-1]["fix_system"] is False and c[-1]["interactive"],
         "timedated SetLocalRTC(false, false, interactive)", c[-1:])
    t.eq(len(calls("boot")), nboot, "no boot change (no update-grub) for a clock change")
    close_messages()
    S = open_startup()
    t.ok(S.rtc_utc.isChecked() and "UTC" in S.rtc_now.text(), "reopened: UTC", S.rtc_now.text())
    # refused by polkit
    FX.polkit(**{"set-local-rtc": "no"})
    S.rtc_local.setChecked(True)
    answer("clockWarning", lambda w: w.go.click())
    S.ok()
    t.ok(until(lambda: any(m[1] == "The clock mode was not changed." for m in A.messages), 10), "refusal said")
    FX.polkit()
    close_messages()
    answer("clockWarning", lambda w: w.go.click())
    S.ok()
    t.ok(until(lambda: top("startup") is None, 10), "back to local time, the dialog closes")
    t.eq(json.load(open(os.path.join(FX.work, "timedate.json")))["LocalRTC"], True, "the stand-in clock: local again")
    # the .reg file
    path = os.path.join(HOME, "RealTimeIsUniversal.reg")
    S = open_startup()
    S.save_reg(path)
    data = open(path, "rb").read()
    text = data.decode("ascii")
    t.ok(text.startswith("REGEDIT4\r\n") and "\r\n" in text and "\n" not in text.replace("\r\n", ""),
         "CRLF lines with the REGEDIT4 header", text[:60])
    t.ok("[HKEY_LOCAL_MACHINE\\SYSTEM\\CurrentControlSet\\Control\\TimeZoneInformation]" in text and
         '"RealTimeIsUniversal"=dword:00000001' in text, "RealTimeIsUniversal=1 under TimeZoneInformation", text)
    t.ok(S.reg_btn.isEnabled(), "the save button works without the helper or polkit (it changes nothing here)")
    # an older helper: the os-prober box greyed with the reason
    st = dict(S.state, service="1.0")
    st.pop("os_prober", None)
    S.loaded(st, None)
    t.ok(not S.osp.isEnabled() and "install.py" in S.osp.toolTip() and not S.probe_btn.isEnabled(),
         "helper 1.0: os-prober box and probe greyed with the install hint", S.osp.toolTip())
    t.ok("os_prober" not in S.request(), "and the request never carries os_prober to an old helper")
    S.reject()
    # os-prober missing
    S = open_startup()
    os.chmod(os.path.join(FX.root, "usr/bin/os-prober"), 0o644)
    S.reject()
    S = open_startup()
    t.ok(not S.osp.isEnabled() and "not installed" in S.osp.toolTip(), "os-prober missing: greyed, says so",
         S.osp.toolTip())
    os.chmod(os.path.join(FX.root, "usr/bin/os-prober"), 0o755)
    S.reject()
    # the Claude gate: everything that changes or probes is greyed; the .reg file still saves
    keep = startup.sysbus.gate
    startup.sysbus.gate = lambda: sysbus_gate_text
    try:
        S = open_startup()
        t.ok(not any(w.isEnabled() for w in (S.osp, S.probe_btn, S.rtc_local, S.rtc_utc)) and S.reg_btn.isEnabled(),
             "gate: os-prober, probe and the clock greyed; the .reg save stays")
        t.ok(not S.strip.buttons["ok"].isEnabled(), "gate: OK greyed")
        S.reject()
    finally:
        startup.sysbus.gate = keep


sysbus_gate_text = "Started from a Claude session (test)."


# --------------------------------------------------------------------------- Performance
def performance():
    P.findChild(QPushButton, "btn_perf").click()
    until(lambda: top("performance") is not None)
    D = top("performance")
    st = D.state0
    t.eq((st["drag_contents"], st["font_smoothing"], st["thumbnails"], st["icon_shadows"]), (True, False, True, True),
         "the real switches read from xfconf / nfua-fonts / the desktop config")
    t.ok(D.findChild(type(D.radios.buttons()[0]), "preset_auto").isChecked(), "matches 'Let NFUA OS choose'")
    t.ok(not (D.items["window_shadow"].flags() & Qt.ItemFlag.ItemIsEnabled) and
         "compositor" in D.items["window_shadow"].toolTip(), "window shadows greyed: the compositor stays off")
    grab(D, "performance")
    D.items["drag_contents"].setCheckState(Qt.CheckState.Unchecked)
    D.items["font_smoothing"].setCheckState(Qt.CheckState.Checked)
    t.ok(D.findChild(type(D.radios.buttons()[0]), "preset_custom").isChecked(), "a change selects Custom")
    D.strip.buttons["apply"].click()
    xf = json.load(open(os.path.join(guienv.STATE, "xfconf.json")))
    t.eq((xf["xfwm4:/general/box_move"], xf["xfwm4:/general/box_resize"]), ("true", "true"), "xfwm4 box_move / box_resize")
    t.ok(["--smoothing", "on"] in [c["argv"] for c in tool_calls("nfua-fonts")], "nfua-fonts --smoothing on")
    t.ok(not any("use_compositing" in json.dumps(c) for c in tool_calls("xfconf-query")), "never the compositor")
    D.findChild(type(D.radios.buttons()[0]), "preset_performance").click()
    D.strip.buttons["apply"].click()
    cfg = json.load(open(os.path.join(guienv.DESK, "config.json")))
    t.eq((cfg["thumbnails"], cfg["label"]["shadow"], cfg["label"]["font"], cfg["auto_arrange"]),
         (False, False, "Arial", False), "the desktop config: two keys changed, the rest kept")
    D.tabs.setCurrentIndex(1)
    t.ok("16" in D.vm_total.text() or "MB" in D.vm_total.text() or "GB" in D.vm_total.text(), "virtual memory total",
         D.vm_total.text())
    grab(D, "performance-advanced")
    seen = {}

    def vm(V):
        seen["rows"] = V.findChild(QTreeWidget, "swapTable").topLevelItemCount()
        grab(V, "virtual-memory")
        V.accept()
    answer("virtualMemory", vm)
    D.open_vm()
    t.eq(seen.get("rows"), len(sysinfo.swaps()["areas"]), "every swap area listed")
    D.tabs.setCurrentIndex(2)
    grab(D, "performance-dep")
    # Clean GRUB default without external mitigations=off before testing managed toggle
    gp = os.path.join(FX.root, "etc/default/grub")
    old_grub_txt = rd("etc/default/grub")
    with open(gp, "w") as f:
        f.write(old_grub_txt.replace(" mitigations=off", ""))
    D._load_mitigations()
    D.update_apply()
    D.tabs.setCurrentIndex(3)
    spin(80)
    t.ok("Safe Default" in D.mit_cur.text() and "Safe Default" in D.mit_next.text(),
         "CPU Mitigations tab shows Current Boot & Next Boot", (D.mit_cur.text(), D.mit_next.text()))
    t.ok(D.mit_tree.topLevelItemCount() >= 3 and "Mitigations" in D.mit_disclosure.text() or "mitigations" in D.mit_disclosure.text(),
         "disclosure + hardware vulnerabilities listed")
    D.mit_off.click()
    t.ok(D.strip.buttons["apply"].isEnabled(), "toggling CPU mitigations enables Apply")
    answer("mitigationsWarning", lambda w: w.go.click())
    answer("restartQuestion", lambda m: m.press("later"))
    D.strip.buttons["apply"].click()
    t.ok(until(lambda: os.path.exists(os.path.join(FX.root, "etc/default/grub.d/60-nfua-mitigations.cfg")), 10),
         "Apply writes 60-nfua-mitigations.cfg via helper")
    t.ok("Max Performance" in D.mit_next.text() and "pending reboot" in D.mit_next.text(),
         "Next boot updated with pending reboot", D.mit_next.text())
    D.mit_on.click()
    answer("mitigationsWarning", lambda w: w.go.click())
    answer("restartQuestion", lambda m: m.press("later"))
    D.strip.buttons["apply"].click()
    t.ok(until(lambda: not os.path.exists(os.path.join(FX.root, "etc/default/grub.d/60-nfua-mitigations.cfg")), 10),
         "Restoring Safe Default removes 60-nfua-mitigations.cfg")
    with open(gp, "w") as f:
        f.write(old_grub_txt)
    D.reject()


FAKE_PROFILES = [
    {"name": "alice", "uid": 1000, "home": "/home/alice", "modified": 1763290000.0, "size": None, "current": True,
     "type": "Local", "status": "Local"},
    {"name": "guest", "uid": 1001, "home": "/home/guest", "modified": 1763200000.0, "size": None, "current": False,
     "type": "Local", "status": "Local"},
]


def user_profiles():
    real = sysinfo.profiles
    sysinfo.profiles = lambda: [dict(r) for r in FAKE_PROFILES]
    try:
        P.findChild(QPushButton, "btn_profiles").click()
        until(lambda: top("profiles") is not None)
        D = top("profiles")
        tb = D.table
        t.eq(tb.topLevelItemCount(), 2, "profiles listed")
        t.ok(until(lambda: tb.topLevelItem(0).text(1) not in ("Calculating...", "")), "sizes counted in a thread")
        tb.setCurrentItem(tb.topLevelItem(0))
        t.ok(not D.btn["delete"].isEnabled() and "signed in" in D.btn["delete"].toolTip(),
             "the signed-in account's Delete greyed with why")
        t.ok(D.btn["type"].isEnabled(), "its Change Type opens User Accounts")
        t.ok(not D.btn["copy"].isEnabled() and "not offered" in D.btn["copy"].toolTip(), "Copy To greyed with why")
        grab(D, "profiles")
        tb.setCurrentItem(tb.topLevelItem(1))
        t.ok(D.btn["delete"].isEnabled() and "guest" in D.btn["delete"].toolTip(), "another account's Delete usable")
        n = len(tool_calls("nfua-accounts"))
        # each call is started async: wait for one before the next, or they may land in any order
        D.btn["delete"].click()
        until(lambda: len(tool_calls("nfua-accounts")) >= n + 1)
        D.btn["type"].click()
        until(lambda: len(tool_calls("nfua-accounts")) >= n + 2)
        D.table.itemDoubleClicked.emit(tb.topLevelItem(1), 0)
        t.ok(until(lambda: len(tool_calls("nfua-accounts")) >= n + 3), "three calls to User Accounts")
        t.eq([c["argv"] for c in tool_calls("nfua-accounts")[n:n + 3]],
             [["--page", "delete", "guest"], ["--page", "type", "guest"], ["--page", "user", "guest"]],
             "Delete / Change Type / double-click -> nfua-accounts --page delete|type|user NAME")
        tb.setCurrentItem(tb.topLevelItem(0))
        n = len(tool_calls("nfua-accounts"))
        D.open_page("delete")
        spin(300)
        t.eq(len(tool_calls("nfua-accounts")), n, "never a delete page for the signed-in account")
        D.reject()
        # without ~/.local/bin/nfua-accounts: greyed
        bare = os.path.join(guienv.W, "tools-without-accounts")
        os.makedirs(bare, exist_ok=True)
        keep = os.environ["NFUA_SYSPROP_TOOLS_DIR"]
        os.environ["NFUA_SYSPROP_TOOLS_DIR"] = bare
        try:
            P.findChild(QPushButton, "btn_profiles").click()
            until(lambda: top("profiles") is not None)
            D = top("profiles")
            D.table.setCurrentItem(D.table.topLevelItem(1))
            t.ok(not D.btn["delete"].isEnabled() and not D.btn["type"].isEnabled()
                 and "not installed" in D.btn["delete"].toolTip(), "no nfua-accounts: Delete / Change Type greyed")
            t.ok(not D.findChild(QPushButton, "btn_accounts").isEnabled(), "and the User Accounts link too")
            n = len(tool_calls("nfua-accounts"))
            D.open_page("user")
            spin(200)
            t.eq(len(tool_calls("nfua-accounts")), n, "nothing started without it")
            grab(D, "profiles-no-accounts")
            D.reject()
        finally:
            os.environ["NFUA_SYSPROP_TOOLS_DIR"] = keep
    finally:
        sysinfo.profiles = real


# --------------------------------------------------------------------------- System Protection, Remote
def restore_state(**kw):
    st = {"app": "nfua-restore", "protection": False, "points": 0, "newest": None, "used_bytes": None,
          "pending": None, "running": None, "helper": {"installed": True}}
    st.update(kw)
    with open(os.path.join(guienv.STATE, "restore-status.json"), "w") as f:
        json.dump(st, f)


def protection_rows():
    return [(P.backups.topLevelItem(i).text(0), P.backups.topLevelItem(i).text(1))
            for i in range(P.backups.topLevelItemCount())]


def restore_points():
    """System Protection <-> nfua-restore (stand-in): the System disk row, the three buttons, the greyed reasons."""
    P.show_tab("protection")
    # the default stand-in answer: helper missing -> everything greyed with the reason
    t.ok(until(lambda: P.backups.topLevelItemCount() == 3), "System disk + two backups listed", protection_rows())
    t.eq(protection_rows()[0], ("System disk (system)", "Off"), "first row: the system disk, protection Off")
    P.backups.setCurrentItem(P.backups.topLevelItem(0))
    t.ok("helper is not installed" in P.backup_detail.text(), "no helper: said under the list", P.backup_detail.text())
    for b in (P.restore_btn, P.configure, P.create):
        t.ok(not b.isEnabled() and "helper is not installed" in b.toolTip(), "no helper: %s greyed with the reason"
             % b.objectName(), b.toolTip())
    t.ok("There are no restore points" not in P.restore_btn.toolTip(), "the old tooltip is gone")
    grab(P, "tab-protection-no-helper")
    # helper in, protection off: System Restore / Configure usable, Create greyed with "Turn on protection"
    restore_state()
    P.refresh_protection()
    t.ok(until(lambda: P.configure.isEnabled() and P.restore_btn.isEnabled()), "helper in: System Restore + Configure")
    t.ok(not P.create.isEnabled() and P.create.toolTip() == restore.TURN_ON, "protection off: Create greyed",
         P.create.toolTip())
    t.ok("Protection is off" in P.backup_detail.text(), "detail: protection off", P.backup_detail.text())
    n = len(tool_calls("nfua-restore"))
    P.restore_btn.click()
    t.ok(until(lambda: [c["argv"] for c in tool_calls("nfua-restore")[n:]
                        if c["argv"] != ["--status", "--json"]] == [["--wizard"]]), "System Restore... -> --wizard")
    k = len(tool_calls("nfua-restore"))
    t.ok(until(lambda: ["--status", "--json"] in [c["argv"] for c in tool_calls("nfua-restore")[k:]], 6),
         "the row is read again when the wizard closes")
    P.configure.click()
    t.ok(until(lambda: ["--configure-dialog"] in [c["argv"] for c in tool_calls("nfua-restore")]),
         "Configure... (System disk) -> --configure-dialog")
    t.ok(top("backupInfo") is None, "and no backup info box")
    # protection on: Create (shield) -> --create-dialog; the new point shows after the dialog closes
    restore_state(protection=True, pending={"id": "20261120-0100"})
    until(lambda: P.restore_poll.isActive() is False, 6)
    P.refresh_protection()
    t.ok(until(lambda: P.create.isEnabled()), "protection on: Create usable", P.create.toolTip())
    t.eq(protection_rows()[0][1], "On", "row says On")
    t.ok("No restore points yet." in P.backup_detail.text() and "20261120-0100 runs at the next start"
         in P.backup_detail.text(), "detail: no points yet + the pending restore", P.backup_detail.text())
    t.ok(not P.create.icon().isNull(), "Create carries the shield")
    P.create.click()
    t.ok(until(lambda: ["--create-dialog"] in [c["argv"] for c in tool_calls("nfua-restore")]),
         "Create... (System disk) -> --create-dialog")
    t.ok(until(lambda: "1 restore point, using 5" in P.backup_detail.text(), 8),
         "after the dialog: 1 point, used space and the newest", P.backup_detail.text())
    t.ok("Made in the test" in P.backup_detail.text(), "newest description shown")
    grab(P, "tab-protection-restore")
    mine = any(k.startswith(("CLAUDE", "ANTIGRAVITY_", "AGY_")) for k in os.environ)
    t.eq({c["claude"] for c in tool_calls("nfua-restore")}, {mine},
         "CLAUDE* reaches nfua-restore as this process has it (its own gate decides)")
    # no answer: Unknown + the reason
    restore_state(fail="broken on purpose")
    P.refresh_protection()
    t.ok(until(lambda: protection_rows() and protection_rows()[0][1] == "Unknown"), "a failing status: Unknown")
    t.ok("do not answer" in P.restore_btn.toolTip(), "System Restore greyed with the reason", P.restore_btn.toolTip())
    # without nfua-restore: no System disk row, System Restore greyed "not installed", nothing started
    bare = os.path.join(guienv.W, "tools-without-restore")
    os.makedirs(bare, exist_ok=True)
    keep = os.environ["NFUA_SYSPROP_TOOLS_DIR"]
    os.environ["NFUA_SYSPROP_TOOLS_DIR"] = bare
    try:
        P.refresh_protection()
        t.ok(until(lambda: P.backups.topLevelItemCount() == 2 and "System disk (system)" not in
                   [r[0] for r in protection_rows()]), "no nfua-restore: only the backups", protection_rows())
        t.ok(not P.restore_btn.isEnabled() and P.restore_btn.toolTip() == restore.MISSING,
             "System Restore greyed: not installed", P.restore_btn.toolTip())
    finally:
        os.environ["NFUA_SYSPROP_TOOLS_DIR"] = keep
    restore_state(protection=True)
    P.refresh_protection()
    until(lambda: P.backups.topLevelItemCount() == 3)


def protection():
    P.show_tab("protection")
    t.ok(until(lambda: P.backups.topLevelItemCount() == 3), "System disk + two backups listed")
    t.eq([P.backups.topLevelItem(i).text(1) for i in range(1, 3)], ["On", "On"], "both backups On (stand-in timers)")
    P.backups.setCurrentItem(P.backups.topLevelItem(1))
    t.ok("Next run" in P.backup_detail.text(), "last / next run shown", P.backup_detail.text())
    grab(P, "tab-protection")
    answer("backupWarning", lambda w: (grab(w, "backup-warning"), w.go.click()))
    P.create.click()
    t.ok(until(lambda: any(c.get("method") == "StartUnit" and c["service"] == "systemd-system"
                           for c in FX.stand_in_calls())), "Create: StartUnit on the system manager")
    c = [x for x in FX.stand_in_calls() if x.get("method") == "StartUnit"][-1]
    t.ok(c["unit"] == "nightly-backup.service" and c["interactive"], "the nightly unit, with interaction", c)
    until(lambda: P.backups.topLevelItemCount() == 3)
    P.backups.setCurrentItem(P.backups.topLevelItem(2))
    t.ok(until(lambda: P.create.isEnabled(), 5), "Create usable for the cloud backup")
    P.create.click()
    t.ok(until(lambda: any(c.get("method") == "StartUnit" and c["service"] == "systemd-user"
                           for c in FX.stand_in_calls())), "the cloud backup through the user manager, no warning")
    t.ok(until(lambda: [P.backups.topLevelItem(i).text(1) for i in range(1, P.backups.topLevelItemCount())] == ["On", "On"],
               8), "both runs end: the rows show On again")
    spin(300)                                   # the list refreshes once more after the runs end
    P.backups.setCurrentItem(P.backups.topLevelItem(2))
    until(lambda: P.configure.isEnabled(), 5)
    P.configure.click()
    t.ok(until(lambda: top("backupInfo") is not None), "Configure: what, where, restore")
    bi = top("backupInfo")
    grab(bi, "backup-info")
    bi.press("ok")


def remote():
    P.show_tab("remote")
    t.ok(until(lambda: P.remote_st is not None), "Remote: state loaded")
    t.ok(P.sunshine_missing_box.isVisible() and not P.sunshine_installed_box.isVisible(),
         "Remote (missing): install Sunshine prompt shown")
    t.ok("Not installed" in P.sunshine_status.text(), "Remote (missing): Sunshine not installed")
    t.ok(P.sunshine_install_btn.isEnabled() and P.moonlight_btn.isEnabled(),
         "Remote (missing): Install Sunshine / Moonlight enabled")
    t.ok(not P.remote_services_btn.isEnabled(), "Remote (missing): Services button disabled when no SSH/xrdp")
    n_inst = len(tool_calls("nfua-install"))
    P.sunshine_install_btn.click()
    t.ok(until(lambda: len(tool_calls("nfua-install")) >= n_inst + 1), "Install Sunshine launches nfua-install")
    c_sun = tool_calls("nfua-install")[-1]
    t.eq(c_sun["argv"], ["--page", "browse", "--entry", "sunshine"], "exact args for Sunshine entry")
    t.ok(not c_sun["env_has_agent"] and not c_sun["env_has_sysprop"], "nfua-install receives clean stripped env", c_sun)
    P.moonlight_btn.click()
    t.ok(until(lambda: len(tool_calls("nfua-install")) >= n_inst + 2), "Install Moonlight launches nfua-install")
    t.eq(tool_calls("nfua-install")[-1]["argv"], ["--page", "browse", "--entry", "moonlight"],
         "exact args for Moonlight entry")
    grab(P, "tab-remote")

    # Installed state: Flatpak Sunshine + Moonlight + user sunshine.service + system ssh.service
    fp_file = os.path.join(guienv.STATE, "flatpak-apps.txt")
    units_path = os.path.join(FX.work, "units.json")
    orig_units = open(units_path).read()
    try:
        with open(fp_file, "w") as f:
            f.write(sysinfo.SUNSHINE_FLATPAK + "\n" + sysinfo.MOONLIGHT_FLATPAK + "\n")
        u = json.loads(orig_units)
        u["user"]["sunshine.service"] = {
            "Description": "Sunshine game streaming host", "LoadState": "loaded",
            "ActiveState": "inactive", "SubState": "dead", "UnitFileState": "disabled",
        }
        u["system"]["ssh.service"] = {
            "Description": "OpenBSD Secure Shell server", "LoadState": "loaded",
            "ActiveState": "active", "SubState": "running", "UnitFileState": "enabled",
        }
        with open(units_path, "w") as f:
            json.dump(u, f, indent=1)
        P.refresh_remote()
        t.ok(until(lambda: P.sunshine_installed_box.isVisible() and not P.sunshine_missing_box.isVisible()),
             "Remote (installed): Sunshine controls shown")
        t.ok("Stopped" in P.sunshine_status.text() and P.sunshine_toggle.text() == "S&tart Sunshine",
             "Remote (installed): Sunshine stopped", P.sunshine_status.text())
        t.eq(P.moonlight_btn.text(), "&Open Moonlight", "Remote (installed): Open Moonlight button")
        t.ok("OpenSSH server: Running" in P.remote_classic_status.text() and P.remote_services_btn.isEnabled(),
             "Remote (installed): OpenSSH Running and Services button enabled", P.remote_classic_status.text())
        P.sunshine_toggle.click()
        t.ok(until(lambda: "Running" in P.sunshine_status.text() and P.sunshine_toggle.text() == "S&top Sunshine"),
             "Start Sunshine -> Running", P.sunshine_status.text())
        P.sunshine_autostart.click()
        t.ok(until(lambda: any(c.get("method") == "EnableUnitFiles" and c.get("files") == ["sunshine.service"]
                               for c in FX.stand_in_calls())), "Start at login -> EnableUnitFiles")
        P.sunshine_webui.click()
        t.ok(until(lambda: tool_calls("xdg-open")), "Pairing Web UI opens xdg-open")
        t.eq(tool_calls("xdg-open")[-1]["argv"], [sysinfo.SUNSHINE_WEBUI_URL], "exact Pairing Web UI URL")
        P.sunshine_fw.click()
        t.ok(until(lambda: tool_calls("nfua-firewall")), "Private Firewall launches nfua-firewall")
        t.eq(tool_calls("nfua-firewall")[-1]["argv"],
             ["--page", "apps", "--allow-port", sysinfo.SUNSHINE_FIREWALL_PORTS, "--name", "Sunshine"],
             "exact nfua-firewall args")
        P.moonlight_btn.click()
        t.ok(until(lambda: any(c["argv"][:2] == ["run", sysinfo.MOONLIGHT_FLATPAK] for c in tool_calls("flatpak"))),
             "Open Moonlight runs flatpak com.moonlight_stream.Moonlight")
        P.remote_services_btn.click()
        t.ok(until(lambda: tool_calls("nfua-services")), "Services launches nfua-services")
        t.eq(tool_calls("nfua-services")[-1]["argv"], ["--select", "ssh.service"], "selects ssh.service")
        grab(P, "tab-remote-installed")
    finally:
        if os.path.exists(fp_file):
            os.unlink(fp_file)
        with open(units_path, "w") as f:
            f.write(orig_units)
        P.refresh_remote()
        until(lambda: P.sunshine_missing_box.isVisible())


# --------------------------------------------------------------------------- the light look
def light():
    MODE[0] = "light"
    A.set_theme("light")
    spin(300)
    for k in props.TABS:
        P.show_tab(k)
        grab(P, "tab-" + k)
    E = envdlg.EnvVars(A.look, P, A)
    E.show()
    grab(E, "env")
    E.user_table.setCurrentItem(item(E.user_table, "PATH"))
    L = envdlg.ListEdit(A.look, E, "user", "PATH", E.user["PATH"]["template"], session=E.session)
    L.show()
    grab(L, "path-editor-user")
    L.reject()
    w = ui.Warning(A.look, E, "Environment Variables", "Changing PATH can break the next sign-in",
                   envdlg.RISK_WORDS["path"][0] % "PATH" + " " + envdlg.RISK_WORDS["path"][1],
                   points=["Where: /etc/environment"], typed="PATH", recovery=E.recovery("system", "PATH"),
                   go="Change it", name="riskWarning")
    w.show()
    grab(w, "risk-warning")
    w.reject()
    E.reject()
    for kind in ("startup", "performance", "profiles"):
        D = A.make(kind, P)
        D.show()
        if kind == "startup":
            until(lambda: D.state is not None)
        grab(D, kind)
        D.reject()
    d = props.NameChanges(A.look, P, A, sysinfo.computer())
    d.show()
    grab(d, "name-changes")
    d.reject()
    A.set_theme("dark")
    MODE[0] = "dark"


for fn in (name_tab, rename, after_restart, hardware, env_main, env_refusals, env_gate, startup_dlg, dual_boot, performance,
           user_profiles, restore_points, protection, remote, light):
    t.section(fn)
st = A.status()
t.ok(st["helper_installed"] and st["changes_allowed"], "status: stand-in helper found, changes allowed", st)
for w in QApplication.topLevelWidgets():
    w.close()
spin(200)
guienv.finish(t)
rc = t.finish()
sys.stdout.flush()
os._exit(rc)
