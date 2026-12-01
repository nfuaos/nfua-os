#!/usr/bin/env python3
"""The classic Control Panel (controlpanel.py + cpitems.py), on a private screen with a sandbox HOME
(run by tests/all.sh). Every item's program is a stand-in (fixtures.seed_control); the window's
start() is recorded, so the test proves which command each entry starts and that nothing without a
working program is shown. Nothing real is started."""
import json
import os
import pwd
import shutil
import subprocess
import sys

W = os.environ.get("W", "")
assert W and os.environ["HOME"].startswith(W + "/"), "sandbox HOME required (use tests/all.sh)"
assert os.environ.get("DISPLAY") not in (None, "", ":0", ":0.0"), "never on the real screen"
HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)
os.environ["PATH"] = W + "/bin:" + os.environ["PATH"]
os.environ["NFUA_SHELL_THEME"] = "light"          # this process: the first pictures in the light look of the reference
real_conf = os.path.join(pwd.getpwuid(os.getuid()).pw_dir, ".config", "fontconfig", "fonts.conf")
cfg = os.environ.get("XDG_CONFIG_HOME") or os.environ["HOME"] + "/.config"
if os.path.isfile(real_conf):                    # the session's hard pixels, as the real window shows them
    os.makedirs(cfg + "/fontconfig", exist_ok=True)
    shutil.copyfile(real_conf, cfg + "/fontconfig/fonts.conf")
import fixtures  # noqa: E402
fixtures.seed(W)
fixtures.seed_control(W)
from PyQt6.QtCore import QPoint, QTimer, Qt  # noqa: E402
from PyQt6.QtGui import QColor, QImage, QPainter  # noqa: E402
from PyQt6.QtTest import QTest  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402
import controlpanel  # noqa: E402
import cpitems  # noqa: E402
import look  # noqa: E402
import pagelist  # noqa: E402
import store  # noqa: E402
from nfua_common import theme  # noqa: E402
from nfua_common.qt import leave  # noqa: E402

SHOTS = os.path.join(ROOT, "shots")
os.makedirs(SHOTS, exist_ok=True)
REF = os.path.join(os.path.dirname(ROOT), "notes", "briefs", "control-panel-reference-2026-11-16.png")
fails, checks = 0, 0
started = []
controlpanel.start = lambda cmd: started.append(list(cmd)) or True      # record, start nothing
RUN = [cpitems.PY, os.path.join(ROOT, "run.py")]
EXRUN = W + "/home/apps/nfua-explorer/run.py"


def check(name, cond, extra=""):
    global fails, checks
    checks += 1
    if not cond:
        fails += 1
        print("FAIL", name, extra)


def pump(ms=60):
    QTest.qWait(ms)


def calls():
    try:
        with open(os.environ["NFUA_SETTINGS_CALLS"]) as f:
            return f.read().splitlines()
    except OSError:
        return []


def cells():
    return win.grid.cells if win.grid else []


def titles():
    return [c.entry["title"] for c in cells()]


def click(widget):
    QTest.mouseClick(widget, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(10, widget.height() // 2))
    pump(40)


def cell(title):
    return next(c for c in cells() if c.entry["title"] == title)


def link(text):
    return next(l for t, l in win.result_links if t == text)


# ================================================================ what is shown, and what each starts
B = W + "/bin/"
WANT = {   # title: the exact command its entry starts
    "Backup and Restore": RUN + ["--page", "storage"], "Date and Time": RUN + ["--page", "dateandtime"],
    "Default Programs": RUN + ["--page", "defaultapps"], "Device Manager": [B + "nfua-devmgr"],
    "Ease of Access Center": [B + "xfce4-accessibility-settings"], "File Explorer Options": [cpitems.PY, EXRUN, "--options"],
    "Fonts": [B + "nfua-fontmgr"],
    "Indexing Options": [cpitems.PY, W + "/home/apps/nfua-search/settings.py"], "Keyboard": RUN + ["--page", "typing"],
    "Mouse": RUN + ["--mouse"], "Network and Sharing Center": RUN + ["--page", "network"],
    "Notification Area Icons": [B + "nfua-tray"], "Performance Information and Tools": [B + "nfua-bench"],
    "Power Options": [B + "nfua-power"],
    "Uninstall a program": [B + "nfua-programs"], "Region": RUN + ["--page", "region"], "Sound": [B + "nfua-sound"],
    "System": RUN + ["--system"], "Taskbar and Navigation": RUN + ["--page", "taskbar"], "System Tools": ["view", "tools"],
    "User Accounts": RUN + ["--page", "signin"],
}
items = cpitems.shown_items()
check("with every program present: the 21 items with a target, alphabetical", [i[1] for i in items] == sorted(WANT, key=str.lower),
      str([i[1] for i in items]))
check("no item of the left-out list is shown", not {i[1] for i in items} & {n for n, _r in cpitems.LEFT_OUT})
check("every icon exists in all sizes", all(any(os.path.isfile(os.path.join(ROOT, d, "%s-%d.png" % (i[2], px)))
                                                for d in ("assets/cpicons",))
                                           for i in items for px in (16, 32, 48, 64, 96)))

app = controlpanel.make_app()
app.setCursorFlashTime(0)
win = controlpanel.ControlPanel("all", app._follow)
win.resize(926, 636)                             # the reference window at 100 % (it was taken at 150 %)
win.show()
QTest.qWaitForWindowExposed(win)
pump(300)
check("opens on All Control Panel Items, Large icons", win.where == "all" and win.view == "large" and win.windowTitle() == "All Control Panel Items"
      and [t for t, _p in win.address.path] == ["Control Panel", "All Control Panel Items"])
check("the grid shows exactly those items, four columns at this width", titles() == [i[1] for i in items] and win.grid.cols == 4, str(win.grid.cols))
check("cells are 226 x 45 (the reference measured, / 1.5)", (cells()[0].width(), cells()[0].height()) == controlpanel.LARGE)
for title, want in WANT.items():
    started.clear()
    click(cell(title))
    got = started[-1] if started else (["view", win.where] if win.where == "tools" else None)
    check("%s starts exactly its command" % title, got == want, "%s != %s" % (got, want))
    if win.where != "all":
        win.navigate("all")
        pump(60)
win.navigate("tools")
pump(80)
check("System Tools: the shell's admin apps with a program here", titles() == [
    "Computer Management", "Device Manager", "Disk Cleanup", "Disk Management", "Event Viewer",
    "NFUA Startup", "Performance Index", "Registry Editor", "Resource Monitor", "Services",
    "System Information", "System Restore", "Task Manager", "Task Scheduler"]
      and [t for t, _p in win.address.path] == ["Control Panel", "All Control Panel Items", "System Tools"], str(titles()))
started.clear()
click(cell("Task Scheduler"))
click(cell("Event Viewer"))
click(cell("System Information"))
click(cell("Services"))
click(cell("Disk Management"))
click(cell("Computer Management"))
click(cell("Registry Editor"))
click(cell("Resource Monitor"))
click(cell("Disk Cleanup"))
click(cell("System Restore"))
click(cell("Performance Index"))
check("... each starts its own command (System Information = nfua-msinfo)", started == [
    [B + "nfua-tasksched"], [B + "nfua-eventviewer-standin"], [B + "nfua-msinfo"], [B + "nfua-services"], [B + "nfua-diskmgmt"],
    [B + "nfua-compmgmt"], [B + "nfua-regedit"], [B + "nfua-resmon"], [B + "nfua-cleanup"], [B + "nfua-restore"],
    [B + "nfua-bench"]],
    str(started))
win.grab().save(os.path.join(SHOTS, "control-tools-light.png"))
win.navigate("all")
pump(60)

# ---- a program missing: its entry is gone (no dead icon), and its tasks too
os.rename(B + "nfua-programs", B + "nfua-programs.off")
os.rename(B + "nfua-tasksched", B + "nfua-tasksched.off")
QTest.keyClick(win, Qt.Key.Key_F5)
pump(100)
check("F5 looks again: Uninstall a program without its program is not shown", "Uninstall a program" not in titles() and len(titles()) == 20)
check("... a task without its program is left out, the item stays (System Tools without Task Scheduler)",
      [t for t, _c in next(i for i in cpitems.shown_items() if i[0] == "tools")[5]] == ["View event logs"]
      and "Task Scheduler" not in [t[1] for t in cpitems.shown_tools()])
check("... and the Programs category keeps only its working link", [l[0] for l in next(c for c in cpitems.shown_categories() if c[0] == "programs")[3]]
      == ["Default Programs"])
# ---- the new apps missing: the old way (System window, font folders, Xfce's power settings); Services / Disk Management gone
for n in ("nfua-msinfo", "nfua-fontmgr", "nfua-power", "nfua-services", "nfua-diskmgmt", "nfua-compmgmt"):
    os.rename(B + n, B + n + ".off")
tools = {t[1]: t[3] for t in cpitems.shown_tools()}
its = {i[1]: i for i in cpitems.shown_items()}
check("without nfua-msinfo: System Information opens the Settings System window as before",
      tools.get("System Information") == RUN + ["--system"] and "Services" not in tools and "Disk Management" not in tools
      and "Computer Management" not in tools, str(tools))
check("without nfua-fontmgr: Fonts and its task open the font folders in the Explorer",
      its["Fonts"][4] == [B + "nfua-explorer-standin", W + "/home/.local/share/fonts"] and
      its["Fonts"][5][0][1] == [B + "nfua-explorer-standin", W + "/home/.local/share/fonts"], str(its["Fonts"][4:6]))
check("without nfua-power: Power Options opens Xfce's power settings", its["Power Options"][4] == [B + "xfce4-power-manager-settings"])
for n in ("nfua-msinfo", "nfua-fontmgr", "nfua-power", "nfua-services", "nfua-diskmgmt", "nfua-compmgmt"):
    os.rename(B + n + ".off", B + n)
its = {i[0]: i for i in cpitems.shown_items()}
check("firewall and sharing not installed: no Firewall item, no sharing task (no dead icon)", "firewall" not in its and
      "Change advanced sharing settings" not in [t for t, _c in its["network"][5]])
fixtures.tool(W + "/bin", "nfua-firewall")
fixtures.tool(W + "/bin", "nfua-sharing")
its = {i[0]: i for i in cpitems.shown_items()}
check("installed: NFUA Firewall with Allow an app / Advanced settings, firewall.cpl",
      its.get("firewall") and its["firewall"][4] == [B + "nfua-firewall"] and
      [c for _t, c in its["firewall"][5]] == [[B + "nfua-firewall", "--page", "apps"], [B + "nfua-firewall", "--page", "advanced"]]
      and cpitems.by_name("firewall.cpl")[0] == "firewall")
check("... and NFUA Firewall also appears in System Tools when installed",
      "NFUA Firewall" in [t[1] for t in cpitems.shown_tools()])
check("... and Network and Sharing Center: Change advanced sharing settings = nfua-sharing --advanced",
      ("Change advanced sharing settings", [B + "nfua-sharing", "--advanced"]) in its["network"][5])
check("... and System and Security: Check firewall status", "Check firewall status" in
      [l[0] for l in next(c for c in cpitems.shown_categories() if c[0] == "system")[3]])
# ---- Wave B2: a category link that is one of its item's tasks starts that task with the task's own arguments
fixtures.tool(W + "/bin", "nfua-accounts")
users = next((c for c in cpitems.shown_categories() if c[0] == "users"), None)
check("User Accounts category: Change account type / Remove user accounts open nfua-accounts --page manage (the "
      "tasks' own arguments, not the bare item)", users and [(t, cmd) for t, _i, cmd in users[3]] ==
      [("Change account type", [B + "nfua-accounts", "--page", "manage"]),
       ("Remove user accounts", [B + "nfua-accounts", "--page", "manage"])], str(users))
QTest.keyClick(win, Qt.Key.Key_F5)                    # the window looks again (it has the program now)
pump(100)
win.navigate("home")
pump(80)
lk = next((l for l in win.findChildren(controlpanel.Link) if l.objectName() == "cptask" and l.text() == "Change account type"
           and l.isVisible()), None)
n_started = len(started)
if lk is not None:
    click(lk)
check("... a click on the link starts exactly that", lk is not None and started[n_started:] ==
      [[B + "nfua-accounts", "--page", "manage"]], str(started[n_started:]))
check("a link that is no task of its item keeps the item's own command (System and Security: Backup and Restore)",
      all(cmd == next(i for i in cpitems.shown_items() if i[0] == iid)[4] for c in cpitems.shown_categories()
          for t, iid, cmd in c[3] if t not in [x for x, _c in next(i for i in cpitems.shown_items() if i[0] == iid)[5]]))
os.remove(B + "nfua-accounts")
QTest.keyClick(win, Qt.Key.Key_F5)
pump(100)
win.navigate("all")
pump(60)
fixtures.tool(W + "/bin", "nfua-network")
its = {i[0]: i for i in cpitems.shown_items()}
check("with Network Settings (nfua-network): Network and Sharing Center opens its status page, View network connections its adapters",
      its["network"][4] == [B + "nfua-network", "--page", "status"]
      and ("View network connections", [B + "nfua-network", "--page", "adapters"]) in its["network"][5], str(its["network"][4:6]))
check("... and a Network Connections item (ncpa.cpl) opens its adapters page",
      its.get("netconn") and its["netconn"][4] == [B + "nfua-network", "--page", "adapters"]
      and cpitems.by_name("ncpa.cpl")[0] == "netconn", str(its.get("netconn")))
os.remove(B + "nfua-network")
for n in ("nfua-firewall", "nfua-sharing"):
    os.remove(B + n)
pw = next(i for i in cpitems.shown_items() if i[0] == "power")
check("Power Options tasks: nfua-power --page buttons / edit / plans", [(t, c) for t, c in pw[5]] == [
    ("Change what the power buttons do", [B + "nfua-power", "--page", "buttons"]),
    ("Change when the computer sleeps", [B + "nfua-power", "--page", "edit"]),
    ("Choose a power plan", [B + "nfua-power", "--page", "plans"])], str(pw[5]))
check("powercfg.cpl still opens Power Options (now nfua-power)", (cpitems.by_name("powercfg.cpl") or [None])[0] == "power" and
      cpitems.by_name("powercfg.cpl")[4] == [B + "nfua-power"])
os.rename(B + "nfua-programs.off", B + "nfua-programs")
os.rename(B + "nfua-tasksched.off", B + "nfua-tasksched")
win.refresh()
pump(80)
check("back after F5", "Uninstall a program" in titles())

# ---- File Explorer Options: the Explorer's own Folder Options dialog, on the tab of each task
ex = next(i for i in cpitems.shown_items() if i[0] == "explorer")
check("File Explorer Options tasks open the dialog's tabs", ex[5] == [
    ("Show hidden files and folders", [cpitems.PY, EXRUN, "--options", "view"]),
    ("Show or hide file extensions", [cpitems.PY, EXRUN, "--options", "view"]),
    ("Change search options for files and folders", [cpitems.PY, EXRUN, "--options", "search"])], str(ex[5]))
started.clear()
next(a for a in win.menubar.actions() if a.text() == "Tools").menu().actions()[0].trigger()
check("Tools > Folder options opens the dialog too", started == [[cpitems.PY, EXRUN, "--options"]], str(started))
n = len(calls())
r = subprocess.run(ex[4], capture_output=True, text=True, timeout=20)
check("the command itself reaches the (stand-in) Explorer as run.py --options", r.returncode == 0 and "explorer --options" in calls()[n:],
      str(calls()[n:]))
text = open(EXRUN).read()
fixtures.w(EXRUN, text.replace("--options", "--opts"))
ex_old = next(i for i in cpitems.shown_items() if i[0] == "explorer")
check("an Explorer from before --options: the Settings page is the fallback", ex_old[4] == RUN + ["--page", "explorer"]
      and all(c == RUN + ["--page", "explorer"] for _t, c in ex_old[5]), str(ex_old[4]))
fixtures.w(EXRUN, text)

# ================================================================ keyboard
win.activateWindow()
pump(150)
win.grid.setFocus()
pump(60)
check("the grid takes the focus with the first item selected", win.grid.sel == 0 and cells()[0].selected)
QTest.keyClick(win.grid, Qt.Key.Key_Right)
QTest.keyClick(win.grid, Qt.Key.Key_Down)
check("arrows: right, down (a row = 4)", win.grid.sel == 5, str(win.grid.sel))
QTest.keyClicks(win.grid, "mo")
check("type-ahead 'mo' selects Mouse", titles()[win.grid.sel] == "Mouse", titles()[win.grid.sel])
started.clear()
QTest.keyClick(win.grid, Qt.Key.Key_Return)
check("Enter opens it", started == [RUN + ["--mouse"]], str(started))
win.grid.typed_at = 0
QTest.keyClicks(win.grid, "s")
first_s = titles()[win.grid.sel]
win.grid.typed_at = 0
QTest.keyClicks(win.grid, "s")
check("the same letter again goes to the next item starting with it", (first_s, titles()[win.grid.sel]) == ("Sound", "System"),
      "%s %s" % (first_s, titles()[win.grid.sel]))
QTest.keyClick(win, Qt.Key.Key_Backspace)
pump(60)
check("Backspace = up: Control Panel home (Category)", win.where == "home" and win.windowTitle() == "Control Panel")
QTest.keyClick(win, Qt.Key.Key_Left, Qt.KeyboardModifier.AltModifier)
pump(60)
check("Alt+Left = back", win.where == "all")
QTest.keyClick(win, Qt.Key.Key_Right, Qt.KeyboardModifier.AltModifier)
pump(60)
check("Alt+Right = forward", win.where == "home")
QTest.keyClick(win, Qt.Key.Key_F, Qt.KeyboardModifier.ControlModifier)
check("Ctrl+F puts the cursor in the search box", win.search.hasFocus())
win.setFocus()
QTest.keyClick(win, Qt.Key.Key_F3)
check("F3 too", win.search.hasFocus())

# ================================================================ Category view (Control Panel home)
win.navigate("home")
pump(80)
heads = [l.text() for l in win.findChildren(controlpanel.Link) if l.objectName() == "cpcat"]
check("Category: Windows 10's categories that have a working link", heads ==
      ["System and Security", "Network and Internet", "Hardware and Sound", "Programs", "User Accounts",
       "Appearance and Personalization", "Clock and Region", "Ease of Access"], str(heads))
started.clear()
next(l for l in win.findChildren(controlpanel.Link) if l.text() == "Uninstall a program").clicked.emit()
check("a category link starts its item's command", started == [[B + "nfua-programs"]], str(started))
win.grab().save(os.path.join(SHOTS, "control-category-light.png"))
next(l for l in win.findChildren(controlpanel.Link) if l.text() == "Hardware and Sound").clicked.emit()
pump(80)
check("a category heading opens its page: its items with their tasks", win.where == "cat:hardware" and
      [t for t, _l in win.result_links if t in ("Device Manager", "Keyboard", "Mouse", "Power Options", "Sound")] ==
      ["Device Manager", "Keyboard", "Mouse", "Power Options", "Sound"]
      and [t for t, _p in win.address.path] == ["Control Panel", "Hardware and Sound"], str([t for t, _l in win.result_links]))
win.go_up()
pump(60)
check("up from a category: home", win.where == "home")

# ================================================================ View by and the View menu
win.set_view("small")
pump(80)
check("View by Small icons: All Control Panel Items in the compact form", win.where == "all" and cells()[0].small
      and (cells()[0].width(), cells()[0].height()) == controlpanel.SMALL and store.own_get("controlpanel_view") == "small")
win.grab().save(os.path.join(SHOTS, "control-small-light.png"))
win.set_view("large")
pump(80)
check("Large icons again", not cells()[0].small and win.view_actions["large"].isChecked())

# ================================================================ search
win.search.setText("pointer")
pump(80)
check("search 'pointer': Mouse with the matching task under it", [t for t, _l in win.result_links] == ["Mouse", "Change how the mouse pointer looks",
                                                                                                    "Change mouse pointer display or speed"]
      or [t for t, _l in win.result_links][:1] == ["Mouse"], str([t for t, _l in win.result_links]))
started.clear()
link("Change how the mouse pointer looks").clicked.emit()
check("a task starts its own command (the Pointers tab)", started == [RUN + ["--mouse", "--tab", "pointers"]], str(started))
win.search.setText("uninstall")
pump(80)
check("search 'uninstall' finds Uninstall a program with its task", [t for t, _l in win.result_links][:2] == ["Uninstall a program", "Uninstall a program"],
      str([t for t, _l in win.result_links]))
win.search.setText("mouse")
pump(80)
win.grab().save(os.path.join(SHOTS, "control-search-light.png"))
win.search.setText("xyzzy")
pump(60)
check("no match: one line says so", "No items match your search." in [l.text() for l in win.scroll.widget().findChildren(controlpanel.QLabel)])
win.search.clear()
pump(60)
check("search cleared: back to where it was", win.where == "all" and titles()[:1] == ["Backup and Restore"])

# ================================================================ the address bar
addr = win.address


def crumbs_shown():
    return [w for w in addr.parts[1:] if w.isVisible()]


def crumb_texts():
    return [w.text() for w in addr.parts if isinstance(w, controlpanel.Link)]


before_texts = crumb_texts()
check("the crumbs show before a click", len(crumbs_shown()) == 4 and before_texts == ["Control Panel", "All Control Panel Items"],
      str(before_texts))
QTest.mouseClick(addr, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(addr.width() - 30, addr.height() // 2))
pump(80)
check("a click on the empty part of the address shows the field, every chevron and crumb hidden",
      addr.edit.isVisible() and not crumbs_shown(), str([type(w).__name__ for w in crumbs_shown()]))
check("the small Control Panel icon stays, the field starts right of it",
      addr.parts[0].isVisible() and addr.edit.geometry().left() > addr.parts[0].geometry().right())
saved_text = addr.edit.text()
addr.edit.setText("")
for w_ in addr.parts[1:]:                         # crumbs forced under the field: none may show through
    w_.setVisible(True)
addr.edit.raise_()
pump(60)
aimg = addr.grab().toImage()
eg = addr.edit.geometry()
dpr = aimg.devicePixelRatio()
seen = {aimg.pixelColor(int(x * dpr), int(y * dpr)).name() for x in range(eg.left() + 8, eg.right() - 2)
        for y in range(eg.top() + 1, eg.bottom() - 1)}
check("the field paints an opaque background (crumbs under it do not show through)", seen == {look.K["cp_field"]}, str(seen))
for w_ in addr.parts[1:]:
    w_.setVisible(False)
addr.edit.setText(saved_text)
addr.edit.selectAll()
addr.show_path(win.address.path)                  # a refresh during the edit
pump(40)
check("a new path during an edit keeps the new crumbs hidden", addr.edit.isVisible() and not crumbs_shown())
QTest.keyClick(addr.edit, Qt.Key.Key_Escape)
pump(40)
check("Escape: the field goes, the crumbs come back unchanged", not addr.edit.isVisible() and len(crumbs_shown()) == 4
      and crumb_texts() == before_texts and win.where == "all")
addr.start_edit()
pump(40)
win.search.setFocus()
pump(80)
check("focus elsewhere: the field goes, the crumbs come back unchanged", not addr.edit.isVisible() and len(crumbs_shown()) == 4
      and crumb_texts() == before_texts and win.where == "all")
win.address.start_edit()
check("a click into the address shows the path to type over", win.address.edit.isVisible() and win.address.edit.text() == "Control Panel\\All Control Panel Items")
win.address.edit.setText("Control Panel")
QTest.keyClick(win.address.edit, Qt.Key.Key_Return)
pump(60)
check("typing a place goes there", win.where == "home")
check("Enter: the field goes, the new place's crumbs show", not addr.edit.isVisible() and crumb_texts() == ["Control Panel"]
      and len(crumbs_shown()) == 2, str(crumb_texts()))
started.clear()
win.address.start_edit()
win.address.edit.setText("mmsys.cpl")
QTest.keyClick(win.address.edit, Qt.Key.Key_Return)
check("typing a .cpl name opens that item (mmsys.cpl = the classic Sound dialog)", started == [[B + "nfua-sound"]], str(started))
win.navigate("all")
pump(60)
crumb = next(p for p in win.address.parts if isinstance(p, controlpanel.Link) and p.text() == "Control Panel")
crumb.clicked.emit()
pump(60)
check("a crumb goes to its place", win.where == "home")
win.navigate("all")
pump(60)
chev = [p for p in win.address.parts if isinstance(p, controlpanel.GlyphButton)][1]
chev.clicked.emit()
pump(80)
check("the ▸ before a crumb lists the places of its level", [a.text() for a in win.address._menu.actions()][:2] ==
      ["All Control Panel Items", "System and Security"])
win.address._menu.close()

# ================================================================ dark / light: follows the shell, or its own pin
check("light now (the harness's pin set to light for the first pictures)", look.MODE[0] == "light")
img = win.grab().toImage()
d = img.devicePixelRatio()


def px(x, y):
    return "#%06x" % (img.pixel(int(x * d), int(y * d)) & 0xffffff)


check("light: white content and menu bar, as the reference", px(700, 400) == "#ffffff" and px(600, 50) == "#ffffff")
for a, b, what in (("cp_name", "cp_bg", "names"), ("cp_heading", "cp_bg", "heading"), ("cp_link", "cp_bg", "links"),
                   ("cp_dim", "cp_bg", "View by"), ("cp_bar_text", "cp_field", "address")):
    for m in ("dark", "light"):
        t = look.table(m)
        check("%s contrast in %s (%s on %s)" % (what, m, t[a], t[b]), theme.contrast(t[a], t[b]) >= 4.5, "%.2f" % theme.contrast(t[a], t[b]))
win.grab().save(os.path.join(SHOTS, "control-large-light.png"))
win.theme_actions["dark"].trigger()
pump(150)
img = win.grab().toImage()
check("View > Theme > Dark pins dark at once (the shell says light)", look.MODE[0] == "dark" and px(700, 400) == look.table("dark")["cp_bg"]
      and store.own_get("controlpanel_theme") == "dark" and app._follow.setting == "dark")
check("--status fields name the own setting", app._follow.status_fields().get("theme_setting") == "dark", str(app._follow.status_fields()))
for view, name in (("large", "large"), ("small", "small"), ("category", "category")):
    win.set_view(view)
    pump(100)
    win.grab().save(os.path.join(SHOTS, "control-%s-dark.png" % name))
win.set_view("large")
win.search.setText("mouse")
pump(80)
win.grab().save(os.path.join(SHOTS, "control-search-dark.png"))
win.search.clear()
win.theme_actions["follow"].trigger()
pump(150)
check("Follow the shell: light again", look.MODE[0] == "light" and app._follow.setting == "follow")

# ---- side by side with the reference
ref = QImage(REF)
win.navigate("all")
pump(80)
mine = win.grab().toImage().scaled(ref.width(), int(ref.width() * win.height() / win.width()), Qt.AspectRatioMode.IgnoreAspectRatio,
                                    Qt.TransformationMode.SmoothTransformation)
mine.setDevicePixelRatio(1.0)                     # drawn pixel for pixel next to the reference
both = QImage(ref.width() * 2 + 20, max(ref.height(), mine.height()), QImage.Format.Format_RGB32)
both.fill(QColor("#ff8800"))
p = QPainter(both)
p.drawImage(0, 0, ref)
p.drawImage(ref.width() + 20, 0, mine)
p.end()
both.save(os.path.join(SHOTS, "control-compare-light.png"))
check("the reference picture was found for the comparison", not ref.isNull())

# ================================================================ no timers; the page list; the item command line
check("no timer runs in the window", [t for t in win.findChildren(QTimer) if t.isActive()] == [])
entries = pagelist.entries(__import__("pages").registry())
cpl = [e for e in entries if e["kind"] == "control-item"]
check("--list-pages --json: one entry per shown item, group Control Panel, exec = --control --item ID",
      len(cpl) == 21 and all(e["group"] == "Control Panel" and e["exec"] == ["nfua-settings", "--control", "--item", e["name"][4:]] for e in cpl))
check("... and the window itself", any(e["name"] == "control" and "control-panel" in e["aliases"] for e in entries))
check("... found by a task's words", any(e["name"] == "cpl-programs" and "uninstall" in e["keywords"].split() for e in cpl))
n = len(calls())
r = subprocess.run([sys.executable, os.path.join(ROOT, "run.py"), "--control", "--item", "programs"], capture_output=True, text=True, timeout=20)
QTest.qWait(400)
check("nfua-settings --control --item programs starts the item's own program (no window)", r.returncode == 0
      and any(c.strip() == "nfua-programs" for c in calls()[n:]), "%s %s %s" % (r.returncode, r.stderr[-200:], calls()[n:]))
r = subprocess.run([sys.executable, os.path.join(ROOT, "run.py"), "--page", "appwiz.cpl"], capture_output=True, text=True, timeout=20)
QTest.qWait(400)
check("--page appwiz.cpl does the same (the Run box's control names)", r.returncode == 0 and
      sum(1 for c in calls()[n:] if c.strip() == "nfua-programs") == 2, str(calls()[n:]))
r = subprocess.run([sys.executable, os.path.join(ROOT, "run.py"), "--control", "--item", "no-such"], capture_output=True, text=True, timeout=20)
check("an item without a program is refused, nothing started", r.returncode == 2 and "no Control Panel item" in r.stderr)
import classic  # noqa: E402
check("the System window's Control Panel Home link opens this window", classic.targets()["home"] == RUN + ["--control", "home"])

win.close()
for w2 in QApplication.topLevelWidgets():
    w2.close()
    w2.deleteLater()
look.stop(app)
print("controlpanel: %d checks, %s" % (checks, "ALL OK" if not fails else "%d failed" % fails))
QTest.qWait(100)
leave.leave(1 if fails else 0)
