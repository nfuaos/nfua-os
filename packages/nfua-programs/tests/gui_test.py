"""The window on a private hidden screen (run through nfua_hidden, with xfwm4), on the stand-in
machine: list, search, sort, details bar, system components, installed updates, and the whole
uninstall path end to end against the stand-in package tools: simulation, confirmation,
refusals, the visible job, failure, lock, the read-only gate, purge, repair, the Trash, the
hand-over to Steam and to a vendor's own uninstaller. Screenshots go to shots/.

Never touches :0 and never a real package tool: NFUA_PROGRAMS_ROOT / NFUA_PROGRAMS_BIN point
at the sandbox built by tests/fixture.py."""

import json
import os
import sys
import time

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "tests"))
d = os.environ.get("DISPLAY", "")
if d in ("", ":0", ":0.0"):
    sys.exit("FAIL not on a hidden screen (DISPLAY=%r)" % d)
W = os.environ["W"]
HOME = os.environ["HOME"]
if HOME == os.environ.get("REAL_HOME") or not os.path.realpath(HOME).startswith(os.path.realpath(W)):
    sys.exit("FAIL the HOME of this test is not the sandbox's")

import fixture   # noqa: E402

ROOT = os.path.join(W, "root")
fixture.build(ROOT, HOME)
os.environ.update(NFUA_PROGRAMS_ROOT=ROOT, NFUA_PROGRAMS_BIN=ROOT + "/bin", NFUA_PROGRAMS_SHELL_DIR=HOME + "/shell",
                  NFUA_PROGRAMS_SERVER=os.path.join(W, "programs-gui.sock"), FAKE_STEP_DELAY="0.02")
os.environ.pop("NFUA_PROGRAMS_READONLY", None)

import wire   # noqa: E402,F401
from nfua_common import scale   # noqa: E402
scale.qt_scaling_off(wire.APP)

from PyQt6.QtCore import QEventLoop, QPoint, Qt, QTimer   # noqa: E402
from PyQt6.QtTest import QTest   # noqa: E402

from nfua_common.qt import widgets   # noqa: E402
from nfua_common.testing import hidden, keys, mouse, wmcheck   # noqa: E402
from nfua_common.testing.check import Checks   # noqa: E402

import app   # noqa: E402
import tools   # noqa: E402
import uninstall   # noqa: E402

t = Checks("gui")
SHOTS = os.path.join(HERE, "shots")
os.makedirs(SHOTS, exist_ok=True)


def spin(ms=50):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def until(cond, seconds=8.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if cond():
            return True
        spin(30)
    return cond()


def db():
    with open(ROOT + "/fakedb.json") as f:
        return json.load(f)


def set_db(**kw):
    x = db()
    x.update(kw)
    with open(ROOT + "/fakedb.json", "w") as f:
        json.dump(x, f)


def calls(tool=None, root=None):
    out = []
    with open(ROOT + "/calls.log") as f:
        for line in f:
            c = json.loads(line)
            if (tool is None or c["tool"] == tool) and (root is None or c["root"] == root):
                out.append(c)
    return out


def shot(name):
    spin(150)
    ok = hidden.shot(os.path.join(SHOTS, name))
    t.ok(ok, "screenshot shots/%s" % name)


# A stand-in Control Panel (Settings) in the throwaway home: it only writes down how it was started.
SETTINGS_LOG = os.path.join(W, "settings-calls.log")
SETTINGS_BIN = os.path.join(HOME, ".local", "bin", "nfua-settings")
os.makedirs(os.path.dirname(SETTINGS_BIN), exist_ok=True)
with open(SETTINGS_BIN, "w") as f:
    f.write('#!/bin/sh\necho "$*" >> %s\n' % SETTINGS_LOG)
os.chmod(SETTINGS_BIN, 0o755)

qa, win = app.build()
win.show()
widgets.raise_window(win)
win.reload()
t.ok(until(lambda: win.inv is not None and not win.loading), "the window reads the stand-in machine")


def names(visible=True):
    out = []
    for i in range(win.tree.topLevelItemCount()):
        it = win.tree.topLevelItem(i)
        if not visible or not it.isHidden():
            out.append(it.text(0))
    return out


def row(name):
    for i in range(win.tree.topLevelItemCount()):
        it = win.tree.topLevelItem(i)
        if it.text(0) == name:
            return it
    return None


def select(name):
    it = row(name)
    win.tree.setCurrentItem(it)
    spin(30)
    return it


def dialog(kind, seconds=8.0):
    ok = until(lambda: win.dialog is not None and win.dialog.kind == kind, seconds)
    return win.dialog if ok else None


def close_dialog():
    if win.dialog is not None:
        win.dialog.reject()
    until(lambda: win.dialog is None, 3)


def idle():
    return until(lambda: win.planning is None and win.job is None and not win.loading, 10)


def settled():
    """The list has been read again and the background simulations are through."""
    idle()
    want = len([p for p in win.inv.programs if p.kind == "deb" and not p.system and not p.protected])
    return until(lambda: len(win.sims) >= want and win.base_orphans is not None, 20)


def section(fn):
    t.section(fn, fn.__name__)
    close_dialog()
    idle()


# ------------------------------------------------------------------ the list
def the_list():
    t.eq(win.windowTitle(), "Uninstall a program", "window title")
    t.eq(win.title.text(), "Uninstall or change a program", "title line")
    t.ok(win.hint.text().startswith("To uninstall a program, select it from the list"), "the hint line")
    t.eq([win.tree.headerItem().text(i) for i in range(5)], ["Name", "Publisher", "Installed On", "Size", "Version"], "columns")
    t.eq(win.search.placeholderText(), "Search programs", "search box text")
    t.eq(win.address.crumb_texts(), ["Control Panel", "Programs", "Uninstall a program"], "breadcrumb")
    links = [w.text() for w in win.findChildren(app.Link) if w.isVisible()]
    t.eq(links, ["Control Panel Home", "View installed updates"], "left pane links: only the ones that lead somewhere")
    t.ok(not any("features" in w.text().lower() for w in win.findChildren(app.Link)), "no dead 'Turn features on or off' link")
    t.eq(len(names()), 22, "22 applications listed; tools and system components hidden", names())
    t.eq(names()[:4], ["Big Suite", "Calculator", "Claude", "Counter-Strike 2"], "sorted by name, without regard to case")
    it = row("Notes")
    t.eq((it.text(1), it.text(3), it.text(4)), ("Ubuntu", "5.27 MB", "2:4.5.1-0ubuntu2"), "a row: publisher, size, version")
    when = os.stat(ROOT + "/var/lib/dpkg/info/notes-app.list").st_mtime
    t.eq(it.text(2), time.strftime("%m/%d/%Y", time.localtime(when)), "Installed On in the regional date format")
    t.ok(settled(), "background work done: publishers, sizes, one simulation per program")
    t.eq(row("Example Browser").text(1), "Example LLC", "publisher from the repository's Origin")
    t.eq(row("Local Deb").text(1), "Parsnip Cloud, Inc.", "publisher of a local package: its maintainer")
    t.eq(row("Media Player (mine)").text(3), "4.29 MB", "Size = the package plus what goes with it (simulation)")
    t.ok(row("Hand Tool").text(3) != "", "folder size counted in the background")
    t.ok("Protected" in row("Calculator").toolTip(0) and "Protected" in row("Claude").toolTip(0), "protected rows say so (shield)")
    t.ok("Protected" in row("Theme Pack").toolTip(0), "a program the simulation refuses gets its shield without being asked")
    t.ok("Protected" in row("Big Suite").toolTip(0), "... also the one over the package limit")
    t.ok("Protected" not in row("Notes").toolTip(0), "an ordinary program has no shield")
    t.ok(not any(c["root"] for c in calls()), "reading and simulating never used pkexec (or sudo)")
    t.ok(not win.cmd["uninstall"].isEnabled(), "Uninstall is disabled without a selection")
    t.ok(win.d_name.text().startswith("Currently installed programs   Total size: "), "details bar: total size", win.d_name.text())
    t.eq(win.d_facts.text(), "22 programs installed", "details bar: count")
    shot("list.png")


def selection_and_details():
    select("Notes")
    t.ok(win.cmd["uninstall"].isEnabled(), "Uninstall is enabled with a row selected")
    t.ok(win.cmd["repair"].isVisible(), "Repair is offered: the package file is in the local cache")
    t.eq(win.d_name.text(), "Notes   Ubuntu", "details: name and publisher")
    t.ok("Product version: 2:4.5.1-0ubuntu2" in win.d_facts.text() and "Size: 5.27 MB" in win.d_facts.text()
         and "Package: package notes-app" in win.d_facts.text(), "details: version, size, package", win.d_facts.text())
    t.ok("https://notes.example/help" in win.d_link.text() and "Help link:" in win.d_link.text(), "details: help link")
    # the package's own texts are shown as they are in the rich-text line: never as markup
    from PyQt6.QtGui import QTextDocument
    p = win.selected()
    keep = (p.homepage, p.summary)
    p.homepage = 'https://notes.example/a?x=1&y=2"><b>bold</b>'
    win.update_details()
    doc = QTextDocument()
    doc.setHtml(win.d_link.text())
    t.eq(doc.toPlainText(), 'Help link: https://notes.example/a?x=1&y=2"><b>bold</b>',
         "details: a homepage with & < > \" is shown as it is (escaped), not as markup", win.d_link.text())
    t.ok('href="https://notes.example/a?x=1&amp;y=2&quot;&gt;&lt;b&gt;bold&lt;/b&gt;"' in win.d_link.text(),
         "... and its link keeps the whole address inside the quotes", win.d_link.text())
    p.homepage, p.summary = "", "Notes <b>with</b> markup & more"
    win.update_details()
    doc.setHtml(win.d_link.text())
    t.eq(doc.toPlainText(), "Notes <b>with</b> markup & more", "details: a summary with markup is shown as plain text")
    p.homepage, p.summary = "javascript:alert(1)", ""
    win.update_details()
    t.ok("<a " not in win.d_link.text() and "javascript:alert(1)" in win.d_link.text(), "details: only http(s) homepages are links")
    p.homepage, p.summary = keep
    win.update_details()
    t.eq(win.d_name.textFormat(), Qt.TextFormat.PlainText, "details: the name line is plain text")
    select("Example Browser")
    t.ok(not win.cmd["repair"].isVisible(), "no Repair without a cached package file")
    select("Calculator")
    t.ok(win.d_warn.text().startswith("Protected: ") and "shell" in win.d_warn.text(), "details of a protected program say why")
    t.ok(not win.cmd["repair"].isVisible(), "no Repair for a protected program")
    shot("selected-protected.png")
    win.tree.setCurrentItem(None)
    win.tree.clearSelection()


def amber_corner(it):
    """Is the processor chip drawn at the lower left of the row's icon?"""
    pm = it.icon(0).pixmap(win.look.px(16))
    img = pm.toImage()
    w, h = img.width(), img.height()
    for y in range(h // 2, h):
        for x in range(0, w // 2):
            c = img.pixelColor(x, y)
            if c.alpha() > 200 and c.red() > 220 and 130 < c.green() < 175 and c.blue() < 100:
                return True
    return False


def processor_badge():
    # the stand-in processor has AVX2 but no AVX-512 (like this PC)
    t.ok("Needs AVX-512: this processor doesn't have it" in row("Old Game").toolTip(0), "a v4 program: AVX-512 badge in the tooltip")
    t.ok(amber_corner(row("Old Game")), "... and the chip on its icon")
    t.ok("Needs" not in row("Media Player (mine)").toolTip(0) and not amber_corner(row("Media Player (mine)")),
         "with AVX2: the x86-64-v3 program has no badge")
    t.eq(win.status()["cpu"]["gaps"], ["folder:%s/Downloads/Old Game" % HOME], "--status lists the badged rows")
    fixture.write(ROOT + "/proc/cpuinfo", fixture.cpuinfo(fixture.CPU_OLD, fixture.CPU_OLD))   # a processor without AVX2
    win.reload()
    t.ok(until(lambda: win.inv is not None and not win.loading) and settled(), "read again on a processor without AVX2")
    it = row("Media Player (mine)")
    t.ok("Needs AVX2: this processor doesn't have it" in it.toolTip(0), "no AVX2: the badge in the tooltip", it.toolTip(0))
    t.ok(amber_corner(it), "no AVX2: the chip on the icon")
    t.ok("Needs" not in row("Notes").toolTip(0) and not amber_corner(row("Notes")), "a baseline program: no badge")
    select("Media Player (mine)")
    t.ok(win.d_warn.text().startswith("Needs AVX2: this processor doesn't have it"), "details bar: the badge text", win.d_warn.text())
    t.ok("/usr/bin/media-player" in win.d_warn.toolTip() and "x86-64-v3" in win.d_warn.toolTip(), "details bar tooltip: which file says so")
    st = win.status()
    t.eq((st["selected"]["cpu_gap"], st["cpu"]["level"]), ("needs AVX2: this processor doesn't have it", 2), "--status: the selected badge, the level")
    shot("processor-badge.png")
    win.tree.setCurrentItem(None)
    win.tree.clearSelection()
    fixture.write(ROOT + "/proc/cpuinfo", fixture.cpuinfo(fixture.CPU_V3, fixture.CPU_V3))
    win.reload()
    t.ok(until(lambda: win.inv is not None and not win.loading) and settled(), "read again on the processor with AVX2")
    t.ok("Needs" not in row("Media Player (mine)").toolTip(0), "AVX2 back: the badge is gone")


def search_and_sort():
    win.search.setText("exam")
    spin(50)
    t.eq(names(), ["Example Browser", "Example Paint", "Example Viewer", "Hello Snap"], "search filters as you type (name or publisher)")
    t.eq(win.d_facts.text(), "4 programs installed", "the count follows the filter")
    win.search.setText("PARSNIP")
    spin(50)
    t.eq(names(), ["Local Deb"], "search matches the publisher, any case")
    win.search.setText("notes-app")
    spin(50)
    t.eq(names(), ["Notes"], "search matches the package name")
    win.search.setText("")
    spin(50)
    t.eq(len(names()), 22, "an empty search shows everything again")
    win.tree.sortByColumn(3, Qt.SortOrder.DescendingOrder)
    spin(50)
    t.eq(names()[:3], ["Counter-Strike 2", "Claude", "Example Browser"], "sort by Size uses the value, not the text", names()[:5])
    win.tree.sortByColumn(2, Qt.SortOrder.AscendingOrder)
    spin(50)
    got = [win.inv.find(n).installed or 0 for n in names()]
    t.ok(got == sorted(got), "sort by Installed On uses the date value")
    win.tree.sortByColumn(0, Qt.SortOrder.AscendingOrder)
    win.show_column("Version", False)
    t.ok(win.tree.isColumnHidden(4) and win.hidden_columns == ["Version"], "a column can be switched off from the view menu")
    win.show_column("Version", True)
    w0 = win.tree.columnWidth(1)
    win.tree.setColumnWidth(1, w0 + 40)
    t.eq(win.widths[1], w0 + 40, "column widths are remembered")
    win.tree.setColumnWidth(1, w0)


def tools_you_installed():
    t.ok("cli-tool" not in names() and "xdotool" not in names(), "the default view has no command-line tools")
    win.act_tools.trigger()
    spin(100)
    t.eq(len(names()), 23, "'Show tools you installed' adds the packages installed by name without a launcher")
    t.ok("cli-tool" in names() and "xdotool" not in names() and "libc6" not in names(), "... the tool, not the protected helper, not the libraries")
    t.ok(win.act_tools.isChecked() and config_value("show_tools") is True, "the menu item is checked and the setting saved")
    select("cli-tool")
    t.ok("Tool you installed: package cli-tool" in win.d_facts.text(), "the details bar says what it is", win.d_facts.text())
    shot("tools.png")
    win.tree.setCurrentItem(None)
    win.apply_setting("show_tools", False)
    spin(100)
    t.ok(len(names()) == 22 and not win.act_tools.isChecked(), "switched off again (the --set path)")
    t.eq(win.select_program("cli-tool"), "OK cli-tool", "--select of a hidden tool shows that one row")
    t.ok(not row("cli-tool").isHidden() and len(names()) == 23, "... without switching the tools on")
    win.forced.clear()
    win.apply_filter()
    win.tree.setCurrentItem(None)


def regional_format():
    when = os.stat(ROOT + "/var/lib/dpkg/info/notes-app.list").st_mtime
    try:
        os.environ["NFUA_SHELL_REGION"] = "en_US:uk_UA"          # the user's setting: English numbers, Ukrainian dates
        win.region_changed()
        spin(50)
        t.eq(row("Notes").text(2), time.strftime("%d.%m.%Y", time.localtime(when)), "dates follow the Region setting (uk_UA: dd.mm.yyyy)")
        t.eq(row("Notes").text(3), "5.27 MB", "... numbers stay English with numbers = en_US")
        os.environ["NFUA_SHELL_REGION"] = "uk_UA:uk_UA"
        win.region_changed()
        spin(50)
        from nfua_common import fmt
        t.ok(row("Notes").text(3) == fmt.size(5400 * 1024) and "," in row("Notes").text(3), "sizes follow the numbers setting (uk_UA: decimal comma)", row("Notes").text(3))
        select("Notes")
        t.ok(fmt.size(5400 * 1024) in win.d_facts.text(), "the details bar follows too")
        win.request_uninstall()
        dlg = dialog("confirm")
        t.ok(dlg is not None and "Space freed: " + fmt.size(5400 * 1024) in "\n".join(dlg.lines()), "... and the confirmation dialog")
        close_dialog()
        idle()
        win.link_updates.clicked.emit()
        spin(50)
        t.ok(all(len(win.updates.topLevelItem(i).text(3).split(".")) == 3 for i in range(win.updates.topLevelItemCount())), "... and the dates of the installed updates")
        win.set_view("programs")
    finally:
        os.environ["NFUA_SHELL_REGION"] = "en_US:en_US"
        win.region_changed()
        spin(50)
    t.eq(row("Notes").text(3), "5.27 MB", "back to the pinned test format")
    win.tree.setCurrentItem(None)


def access_keys():
    from PyQt6.QtWidgets import QStyle
    from nfua_common.qt import accesskeys
    hint = QStyle.StyleHint.SH_UnderlineShortcut
    marked = [a.text() for m in (win.organize_menu, win.view_menu) for a in m.actions() if a.text() and "&" in a.text()]
    t.ok(len(marked) >= 6, "the menus have access keys", marked)
    accesskeys.set_shown(False)
    widgets.raise_window(win)
    until(lambda: win.isActiveWindow(), 3)
    keys.target(int(win.winId()))
    t.ok(not accesskeys.shown() and not win.style().styleHint(hint, None, win), "window at rest: no access-key underlines")
    keys.hold("alt")
    t.ok(until(lambda: accesskeys.shown(), 2) and bool(win.style().styleHint(hint, None, win)), "Alt held: the underlines show")
    keys.release("alt")
    t.ok(until(lambda: not accesskeys.shown(), 2), "Alt released: gone again")
    win.organize_menu.popup(win.cmd["organize"].mapToGlobal(win.cmd["organize"].rect().bottomLeft()))
    t.ok(until(lambda: win.organize_menu.isVisible(), 3), "the Organize menu opens")
    t.ok(not accesskeys.shown(), "a menu opened with the mouse shows no underlines")
    win.organize_menu.close()
    spin(100)
    for name, kind, starter in (("Notes", "confirm", None), ("Theme Pack", "refuse", None)):
        select(name)
        win.request_uninstall()
        dlg = dialog(kind)
        until(lambda: dlg.isActiveWindow(), 3)
        keys.target(int(dlg.winId()))
        t.ok(not accesskeys.shown() and not dlg.style().styleHint(hint, None, dlg), "%s dialog at rest: no underlines" % kind)
        keys.hold("alt")
        t.ok(until(lambda: accesskeys.shown(), 2), "%s dialog, Alt held: underlines on" % kind)
        keys.release("alt")
        t.ok(until(lambda: not accesskeys.shown(), 2), "%s dialog, Alt released: off" % kind)
        close_dialog()
        idle()
    win.tree.setCurrentItem(None)


def system_components():
    win.apply_setting("show_system", True)
    spin(100)
    t.ok(len(names()) > 50 and {"libc6", "xfwm4", "base-cli", "Freedesktop Platform", "Proton Experimental", "xdotool", "cli-tool"} <= set(names()),
         "'Show system components' reveals libraries, base packages and runtimes", len(names()))
    t.ok(win.act_system.isChecked(), "the menu item follows the setting")
    t.eq(config_value("show_system"), True, "the setting is saved")
    t.ok("Protected" in row("xfwm4").toolTip(0) and "Protected" in row("libc6").toolTip(0), "protected system components carry the shield")
    shot("system-components.png")
    win.act_system.trigger()
    spin(100)
    t.eq(len(names()), 22, "the Organize menu item switches them off again")
    t.eq(config_value("show_system"), False, "... and saves that")


def config_value(key):
    from nfua_common import config
    return config.read(wire.settings_file()).get(key)


def installed_updates():
    win.link_updates.clicked.emit()
    spin(100)
    t.eq(win.view, "updates", "'View installed updates' opens the updates list")
    t.eq(win.title.text(), "Installed updates", "its title")
    rows = [[win.updates.topLevelItem(i).text(c) for c in range(5)] for i in range(win.updates.topLevelItemCount())]
    t.eq([r[:3] for r in rows], [["browser-stable", "157.0.8103.78-1", "157.0.8103.50-1"], ["libc6", "2.43-1", "2.42-9"],
                                 ["notes-app", "2:4.5.1-0ubuntu2", "2:4.5.0-0ubuntu1"]], "the upgrades of the apt history, newest first")
    t.eq(rows[1][4], "Automatic updates", "unattended upgrades are named")
    t.ok(not win.cmd["uninstall"].isVisible(), "read-only: no Uninstall in the updates list")
    t.eq(win.link_updates.text(), "Uninstall a program", "the link leads back")
    t.eq(win.d_facts.text(), "3 updates installed", "details bar counts the updates")
    shot("installed-updates.png")
    win.nav["back"].click()
    spin(50)
    t.eq(win.view, "programs", "Back returns to the programs")


# ------------------------------------------------------------------ navigation (address bar, history, left pane)
def settings_calls():
    until(lambda: os.path.exists(SETTINGS_LOG), 3)
    spin(100)
    try:
        with open(SETTINGS_LOG) as f:
            return [l.strip() for l in f if l.strip()]
    except OSError:
        return []


def menu_texts(m):
    return [a.text() for a in m.actions() if a.text()]


def navigation():
    import navbar
    win.go("programs")
    win.history = navbar.History("programs")
    win.paint_nav()
    nav = win.nav
    t.ok(not nav["back"].isEnabled() and not nav["forward"].isEnabled() and not nav["recent"].isEnabled(),
         "fresh window: Back, Forward and Recent locations are off")
    t.ok(nav["up"].isEnabled(), "Up is on (the Control Panel is installed)")
    t.eq(nav["up"].toolTip(), 'Up to "Programs" (Alt + Up Arrow)', "Up names where it goes")
    # the ▸ after "Uninstall a program" lists Installed Updates
    m = win.address.show_children("programs", win.address.chevron("programs"))
    t.eq(menu_texts(m), ["Installed Updates"], "the ▸ after Uninstall a program lists Installed Updates")
    m.actions()[0].trigger()
    m.close()
    spin(50)
    t.eq(win.view, "updates", "... and goes there")
    t.eq(win.address.crumb_texts(), ["Control Panel", "Programs", "Uninstall a program", "Installed Updates"], "breadcrumb of the updates")
    t.ok(nav["back"].isEnabled() and not nav["forward"].isEnabled(), "Back on, Forward off")
    t.eq(nav["up"].toolTip(), 'Up to "Uninstall a program" (Alt + Up Arrow)', "Up from the updates names Uninstall a program")
    win.address.crumb("Uninstall a program").click()
    spin(50)
    t.eq(win.view, "programs", "a click on the crumb Uninstall a program goes there")
    t.eq(win.history.items, ["programs", "updates", "programs"], "the history keeps every step")
    nav["back"].click()
    t.eq(win.view, "updates", "Back: the updates")
    t.ok(nav["forward"].isEnabled(), "Forward on after Back")
    nav["forward"].click()
    t.eq(win.view, "programs", "Forward: the programs again")
    rm = win.recent_menu()
    t.eq(menu_texts(rm), ["Uninstall a program", "Installed Updates", "Uninstall a program"], "Recent locations, newest first")
    t.eq([a.isChecked() for a in rm.actions()], [True, False, False], "... the current one is ticked")
    rm.actions()[2].trigger()
    rm.close()
    spin(50)
    t.eq((win.view, win.history.i), ("programs", 0), "a Recent locations entry jumps there")
    t.ok(nav["forward"].isEnabled() and not nav["back"].isEnabled(), "... Forward on, Back off")
    win.go("updates")
    t.eq(win.history.items, ["programs", "updates"], "a new step drops the forward entries")
    nav["up"].click()
    t.eq(win.view, "programs", "Up from the updates: Uninstall a program")
    # places of the Control Panel open its window at that page
    before = len(settings_calls())
    nav["up"].click()
    t.ok(until(lambda: len(settings_calls()) > before, 3), "Up from Uninstall a program starts the Control Panel")
    t.eq(settings_calls()[-1], "--control programs", "... at its Programs page")
    t.eq(win.view, "programs", "... this window stays where it was")
    for crumb, want in (("Control Panel", "--control home"), ("Programs", "--control programs")):
        n = len(settings_calls())
        win.address.crumb(crumb).click()
        t.ok(until(lambda: len(settings_calls()) > n, 3) and settings_calls()[-1] == want,
             "the crumb %s opens the Control Panel (%s)" % (crumb, want), settings_calls()[-1:])
    m = win.address.show_children("cp:home", win.address.chevron("cp:home"))
    texts = menu_texts(m)
    t.ok(texts[:2] == ["All Control Panel Items", "System and Security"] and "Programs" in texts, "the ▸ after Control Panel lists its pages", texts)
    t.ok(m.actions()[texts.index("Programs")].font().bold(), "... the one we are in is bold")
    m.close()
    m = win.address.show_children("cp:programs", win.address.chevron("cp:programs"))
    t.eq(menu_texts(m), ["Uninstall a program", "Default Programs"], "the ▸ after Programs lists Uninstall a program and Default Programs")
    n = len(settings_calls())
    m.actions()[1].trigger()
    m.close()
    t.ok(until(lambda: len(settings_calls()) > n, 3) and settings_calls()[-1] == "--control --item defaults", "Default Programs opens its Control Panel item")
    n = len(settings_calls())
    win.link_home.clicked.emit()
    t.ok(until(lambda: len(settings_calls()) > n, 3) and settings_calls()[-1] == "--control home", "the link Control Panel Home opens the Control Panel")
    win.link_updates.clicked.emit()
    t.eq(win.view, "updates", "the link View installed updates")
    win.link_updates.clicked.emit()
    t.eq(win.view, "programs", "... and its other face Uninstall a program")

    # typing into the address bar
    win.address.start_edit()
    t.ok(win.address.editing and win.address.edit.isVisible() and not win.address.crumb("Programs").isVisible(), "a typed address: the crumbs give way to a field")
    t.eq(win.address.edit.text(), "Control Panel\\Programs\\Uninstall a program", "... holding the path")
    for text, want in (("Control Panel > Programs > Uninstall a program > Installed Updates", "updates"),
                       ("appwiz.cpl", "programs"), ("installed updates", "updates"), ("Programs and Features", "programs")):
        win.address.start_edit()
        win.address.edit.setText(text)
        QTest.keyClick(win.address.edit, Qt.Key.Key_Return)
        spin(30)
        t.eq(win.view, want, "typed %r" % text)
        t.ok(not win.address.editing, "... the crumbs come back")
    n = len(settings_calls())
    win.address.start_edit()
    win.address.edit.setText("Control Panel")
    QTest.keyClick(win.address.edit, Qt.Key.Key_Return)
    t.ok(until(lambda: len(settings_calls()) > n, 3) and settings_calls()[-1] == "--control home", "typed 'Control Panel' opens it")
    for bad in ("nonsense place", "Installed Updates\\Control Panel"):
        win.address.start_edit()
        win.address.edit.setText(bad)
        QTest.keyClick(win.address.edit, Qt.Key.Key_Return)
        dlg = dialog("notfound", 3)
        t.ok(dlg is not None and any(bad in l.text() for l in dlg.findChildren(type(win.title))), "%r: a message, nothing opened" % bad)
        close_dialog()
    opener = ROOT + "/bin/xdg-open"
    with open(opener, "w") as f:
        f.write('#!/bin/sh\necho "$*" >> %s/opened.log\n' % W)
    os.chmod(opener, 0o755)
    try:
        win.address.start_edit()
        win.address.edit.setText(HOME)
        QTest.keyClick(win.address.edit, Qt.Key.Key_Return)
        t.eq(win.launched[-1], [opener, HOME], "a typed folder goes to the file manager")
    finally:
        os.remove(opener)
    win.address.start_edit()
    win.address.edit.setText("something")
    QTest.keyClick(win.address.edit, Qt.Key.Key_Escape)
    spin(30)
    t.ok(not win.address.editing and win.address.crumb("Programs").isVisible() and win.view == "programs", "Esc: the crumbs come back, nothing happens")
    # a click on the empty part of the bar edits; Refresh at its right end reads the list again
    QTest.mouseClick(win.address, Qt.MouseButton.LeftButton, pos=QPoint(win.address.width() - win.look.px(60), win.address.height() // 2))
    t.ok(win.address.editing, "a click on the empty part of the address bar lets you type")
    QTest.keyClick(win.address.edit, Qt.Key.Key_Escape)
    scans = win.scans
    win.address.btn_refresh.click()
    t.ok(until(lambda: win.scans > scans and not win.loading, 10), "the address bar's Refresh reads the list again")
    # the search box filters live, and every place starts unfiltered
    win.search.setText("note")
    t.eq(names(), ["Notes"], "search filters the list as you type")
    win.go("updates")
    t.eq(win.search.text(), "", "a new place starts with an empty search box")
    win.search.setText("libc")
    vis = [win.updates.topLevelItem(i).text(0) for i in range(win.updates.topLevelItemCount()) if not win.updates.topLevelItem(i).isHidden()]
    t.eq(vis, ["libc6"], "... and filters the updates too")
    win.go("programs")
    shot("navigation.png")

    # without the Control Panel: its crumbs are plain text, its links are gone, Up stops at Uninstall a program
    os.rename(SETTINGS_BIN, SETTINGS_BIN + ".off")
    try:
        qa2, w2 = app.build()
        w2.show()
        spin(100)
        t.ok(not w2.link_home.isVisible() and w2.link_updates.isVisible(), "no Control Panel: no Control Panel Home link")
        t.ok(not w2.nav["up"].isEnabled(), "... Up is off at Uninstall a program")
        t.eq(w2.address.crumb("Control Panel").property("live"), "false", "... the crumb Control Panel is plain text")
        t.ok(w2.address.chevron("cp:home") is None, "... and has no ▸ list")
        n = len(settings_calls())
        w2.address.crumb("Control Panel").click()
        spin(50)
        t.ok(w2.address.editing and len(settings_calls()) == n, "... a click on it only lets you type")
        w2.address.edit.setText("Control Panel")
        QTest.keyClick(w2.address.edit, Qt.Key.Key_Return)
        t.ok(until(lambda: w2.dialog is not None and w2.dialog.kind == "notfound", 3), "... typing Control Panel says it is not found")
        w2.dialog.reject()
        spin(50)
        w2.close()
        w2.deleteLater()
        spin(50)
    finally:
        os.rename(SETTINGS_BIN + ".off", SETTINGS_BIN)


# ------------------------------------------------------------------ keyboard (real key presses)
def keyboard_navigation():
    from PyQt6.QtWidgets import QApplication
    win.go("programs")
    widgets.raise_window(win)
    until(lambda: win.isActiveWindow(), 3)
    keys.target(int(win.winId()))
    win.search.setFocus()
    spin(50)
    order = []
    for _ in range(9):
        order.append(QApplication.focusWidget())
        keys.press("Tab")
        spin(30)
    want = [win.search, win.link_home, win.link_updates, win.cmd["organize"], win.tree, win.search]
    got = [w for w in order if w in want]
    t.ok(got[:6] == want, "Tab: search box, left-pane links, command bar, the list, round again",
         [getattr(w, "objectName", lambda: "?")() + ":" + (getattr(w, "text", lambda: "")() or "") for w in order])
    win.tree.setFocus()
    keys.press("shift+Tab")
    spin(30)
    t.ok(QApplication.focusWidget() is not win.tree and QApplication.focusWidget() in (win.cmd["view"], win.cmd["repair"], win.cmd["uninstall"], win.cmd["organize"]),
         "Shift+Tab from the list: back into the command bar")
    win.tree.setFocus()
    select("Big Suite")
    keys.type_text("not")
    spin(100)
    t.eq(win.tree.currentItem().text(0), "Notes", "type-to-find: 'not' selects Notes")
    t.ok(not win.tree.currentItem().isHidden(), "... a shown row")
    spin(1100)
    keys.type_text("c")
    spin(50)
    first = win.tree.currentItem().text(0)
    keys.type_text("c")
    spin(50)
    second = win.tree.currentItem().text(0)
    t.ok(first.lower().startswith("c") and second.lower().startswith("c") and first != second,
         "the same letter twice steps to the next name with it", (first, second))
    select("Notes")
    keys.press("Down")
    spin(30)
    t.ok(win.tree.currentItem().text(0) != "Notes", "arrows move the selection")
    keys.press("Up")
    spin(30)
    t.eq(win.tree.currentItem().text(0), "Notes", "... and back")
    keys.press("Return")
    dlg = dialog("confirm", 5)
    t.ok(dlg is not None and dlg.plan.title == "Notes", "Enter: the uninstall dialog of the selected row")
    close_dialog()
    win.tree.setFocus()
    keys.press("Delete")
    dlg = dialog("confirm", 5)
    t.ok(dlg is not None and dlg.plan.title == "Notes", "Delete: the same dialog")
    close_dialog()
    idle()
    widgets.raise_window(win)
    until(lambda: win.isActiveWindow(), 3)
    win.tree.setFocus()
    scans = win.scans
    keys.press("F5")
    t.ok(until(lambda: win.scans > scans and not win.loading, 10), "F5 reads the list again")
    win.link_updates.setFocus()
    keys.press("space")
    spin(50)
    t.eq(win.view, "updates", "Space on the focused link View installed updates follows it")
    win.updates.setFocus()
    keys.press("BackSpace")
    spin(50)
    t.eq(win.view, "programs", "Backspace in a list: Back")
    keys.press("alt+Right")
    spin(50)
    t.eq(win.view, "updates", "Alt+Right: Forward")
    keys.press("alt+Left")
    spin(50)
    t.eq(win.view, "programs", "Alt+Left: Back")
    QTest.mouseClick(win.tree.viewport(), Qt.MouseButton.ForwardButton, pos=QPoint(20, 20))
    spin(50)
    t.eq(win.view, "updates", "the mouse's Forward button: Forward")
    QTest.mouseClick(win.updates.viewport(), Qt.MouseButton.BackButton, pos=QPoint(20, 20))
    spin(50)
    t.eq(win.view, "programs", "the mouse's Back button: Back")
    win.go("updates")
    keys.press("alt+Up")
    spin(50)
    t.eq(win.view, "programs", "Alt+Up: Up")
    keys.press("alt+d")
    spin(50)
    t.ok(win.address.editing and QApplication.focusWidget() is win.address.edit, "Alt+D: type an address")
    keys.type_text("installed updates")
    keys.press("Return")
    spin(50)
    t.eq(win.view, "updates", "... typed and Enter: there")
    keys.press("ctrl+l")
    spin(30)
    keys.press("Escape")
    spin(30)
    t.ok(not win.address.editing and QApplication.focusWidget() is win.updates, "Ctrl+L then Esc: back in the list")
    win.go("programs")
    keys.press("ctrl+f")
    spin(30)
    keys.type_text("calc")
    keys.press("Return")
    spin(50)
    t.ok(QApplication.focusWidget() is win.tree and win.tree.currentItem() is not None and win.tree.currentItem().text(0) == "Calculator",
         "Ctrl+F, type, Enter: the list takes the focus at the first match")
    win.search.clear()


# ------------------------------------------------------------------ keys and mouse (real input)
def keys_and_mouse():
    widgets.raise_window(win)
    spin(200)
    keys.target(int(win.winId()))
    win.tree.setFocus()
    select("Notes")
    keys.press("Delete")
    dlg = dialog("confirm")
    t.ok(dlg is not None and dlg.plan.title == "Notes", "Delete starts the uninstall of the selected program (confirmation)")
    t.ok(dlg.buttons["cancel"].isDefault(), "Cancel is the default button: Enter twice never uninstalls")
    keys.target(int(dlg.winId()))
    until(lambda: dlg.isActiveWindow(), 3)
    keys.press("Return")
    t.ok(until(lambda: win.dialog is None, 3), "Enter in the confirmation cancels")
    t.eq(len(calls(root=True)), 0, "nothing ran as root")
    keys.target(int(win.winId()))
    until(lambda: win.isActiveWindow(), 3)
    win.tree.setFocus()
    select("Notes")
    keys.press("Return")
    dlg = dialog("confirm")
    t.ok(dlg is not None, "Enter on a row starts the uninstall (confirmation)")
    keys.target(int(dlg.winId()))
    until(lambda: dlg.isActiveWindow(), 3)
    keys.press("Escape")
    t.ok(until(lambda: win.dialog is None, 3), "Esc closes the confirmation")
    idle()
    it = select("Sketch")
    r = win.tree.visualItemRect(it)
    p = win.tree.viewport().mapToGlobal(r.center()) * win.devicePixelRatioF()
    keys.target(int(win.winId()))
    until(lambda: win.isActiveWindow(), 3)
    mouse.click(int(p.x()), int(p.y()))
    spin(60)
    mouse.click(int(p.x()), int(p.y()))
    dlg = dialog("confirm")
    t.ok(dlg is not None and dlg.plan.title == "Sketch", "a double click starts the uninstall (confirmation)")
    close_dialog()
    idle()
    until(lambda: win.isActiveWindow(), 3)
    keys.press("ctrl+f")
    t.ok(until(lambda: win.search.hasFocus(), 2), "Ctrl+F puts the cursor in the search box")
    keys.type_text("held")
    t.ok(until(lambda: names() == ["Held App"], 3), "typing filters the list", names())
    keys.press("Escape")
    t.ok(until(lambda: len(names()) == 22, 3), "Esc clears the search")
    it = select("Notes")
    QTest.mouseClick(win.tree.viewport(), Qt.MouseButton.RightButton, pos=win.tree.visualItemRect(it).center())
    win.context_menu(win.tree.visualItemRect(it).center())
    spin(100)
    acts = [a.text() for a in win.menu.actions()]
    t.eq(acts, ["&Uninstall", "&Repair"], "context menu: Uninstall, and Repair where it means something")
    win.menu.close()


# ------------------------------------------------------------------ refusals
def refusals():
    select("Theme Pack")
    win.request_uninstall()
    dlg = dialog("refuse")
    t.ok(dlg is not None, "the program whose removal takes the desktop with it: refusal dialog")
    text = "\n".join(dlg.lines())
    t.ok("Theme Pack cannot be uninstalled from here." in text, "it says so")
    t.ok("xfwm4: the Xfce core of this desktop" in text and "xfce4-session" in text, "it names every protected package and why", text)
    t.eq(list(dlg.buttons), ["close"], "there is no Uninstall button")
    shot("refusal.png")
    close_dialog()
    select("Big Suite")
    win.request_uninstall()
    dlg = dialog("refuse")
    t.ok(dlg is not None and "12 other packages" in "\n".join(dlg.lines()), "over the package limit: refused with the count")
    close_dialog()
    select("Calculator")
    win.request_uninstall()
    dlg = dialog("refuse")
    t.ok(dlg is not None and "part of the NFUA OS shell" in "\n".join(dlg.lines()), "a shell app: refused")
    close_dialog()
    select("Held App")
    win.request_uninstall()
    dlg = dialog("refuse")
    t.ok(dlg is not None and "hold" in "\n".join(dlg.lines()), "a held package: refused")
    close_dialog()
    select("Swapper")
    win.request_uninstall()
    dlg = dialog("refuse")
    t.ok(dlg is not None and "swapper-alt" in "\n".join(dlg.lines()), "a removal that would install something: refused")
    close_dialog()
    t.eq(len(calls(root=True)), 0, "no refusal ran anything as root")


# ------------------------------------------------------------------ the real run
def uninstall_cancel_then_run():
    select("Media Player (mine)")
    win.cmd["uninstall"].click()
    dlg = dialog("confirm")
    t.ok(dlg is not None, "the Uninstall button opens the confirmation")
    text = "\n".join(dlg.lines())
    t.ok("Are you sure you want to uninstall Media Player (mine)?" in text, "the question")
    t.ok("This will also remove:" in text and "media-player-plugins  0.41.0-2ubuntu4  (800 KB)" in text, "every other package of the simulation is listed", text)
    t.ok("Space freed: 4.29 MB" in text, "the space freed")
    t.ok("libmedia1" in text and "stay installed" in text, "what will no longer be needed is announced, not removed")
    t.ok(dlg.purge is not None and dlg.purge.text() == "Also delete its settings" and not dlg.purge.isChecked(), "'Also delete its settings' is there and OFF")
    shot("confirm.png")
    dlg.buttons["cancel"].click()
    t.ok(until(lambda: win.dialog is None, 3), "Cancel closes it")
    t.eq((len(calls(root=True)), db()["packages"]["media-player"].get("status", "ii")), (0, "ii"), "Cancel changed nothing")
    idle()
    hold = os.path.join(W, "hold-the-run")              # the stand-in dpkg waits for this file
    os.environ["FAKE_HOLD"] = hold
    select("Media Player (mine)")
    win.request_uninstall()
    dlg = dialog("confirm")
    dlg.buttons["ok"].click()
    job = dialog("progress")
    t.ok(job is not None, "Uninstall in the confirmation starts the visible job")
    t.ok(until(lambda: job.state == "running" and "Removing media-player " in job.output, 8), "the job runs; the tool's output arrives live")
    t.ok(not job.cancel.isEnabled(), "Cancel is disabled once the real run has started")
    job.show_details(True)
    spin(100)
    t.ok(job.out.isVisible() and "apt-get remove --yes" in job.out.toPlainText(), "the details area shows the exact command and the output")
    shot("progress.png")
    job.reject()
    win.close()
    spin(100)
    t.ok(win.isVisible() and job.isVisible() and job.state == "running", "neither the dialog nor the window can be closed during the run")
    t.eq(app_command("QUIT"), "ERR an uninstall is running", "--quit is refused during the run")
    t.ok(not win.cmd["uninstall"].isEnabled(), "no second uninstall can be started meanwhile")
    t.ok(job.state == "running" and "Removing media-player-plugins" not in job.output, "the run is still in the middle (held by the stand-in)")
    open(hold, "w").close()
    t.ok(until(lambda: job.state == "done", 15), "the job finishes", job.state + " " + job.result_text)
    del os.environ["FAKE_HOLD"]
    os.remove(hold)
    t.eq(job.result_text, "Media Player (mine) was uninstalled.", "a clear result line")
    t.eq(job.cancel.text(), "Close", "the button becomes Close")
    cmd = job.commands[0]
    t.eq(cmd[:7], [ROOT + "/bin/pkexec", "--disable-internal-agent", "/usr/bin/env", "DEBIAN_FRONTEND=noninteractive",
                   "LC_ALL=C.UTF-8", ROOT + "/bin/apt-get", "remove"], "the command: pkexec (polkit), noninteractive, apt-get remove")
    t.eq(cmd[-2:], ["media-player", "media-player-plugins"], "... naming exactly the simulated packages")
    t.eq(len(job.commands), 1, "one command (settings kept)")
    pk = db()["packages"]
    t.ok(pk["media-player"]["status"] == "rc" and "media-player-plugins" not in pk and "libmedia1" in pk,
         "the packages are removed, the settings kept, the automatic library untouched")
    log = open(job.log.path).read()
    t.ok(job.log.path.startswith(HOME + "/.local/share/nfua/programs/log/"), "a log file was written")
    t.ok("command: " + " ".join(cmd) in log and "Removing media-player (0.41.0-2ubuntu4) ..." in log
         and "result: Media Player (mine) was uninstalled." in log and "Remv media-player" in log,
         "the log has the simulation, the exact command, the full output and the result")
    t.ok(until(lambda: bool(win.pending_leftovers), 15), "leftovers found while the result is still on screen are kept for later")
    t.ok(win.dialog is job, "... the result dialog is not covered")
    job.cancel.click()
    left = dialog("leftovers", 15)
    t.ok(left is not None, "after the uninstall the leftover automatic packages are LISTED")
    text = "\n".join(left.lines())
    t.ok("1 automatically installed package is no longer needed by anything." in text and "libmedia1" in text and "NOT removed" in text, "... with the list visible", text)
    t.ok("libmedia1" in db()["packages"], "... and still installed")
    t.ok("Media Player (mine)" not in names(False), "the list was refreshed: the program is gone")
    shot("leftovers.png")
    left.buttons["review"].click()
    dlg = dialog("confirm")
    t.ok(dlg is not None and dlg.plan.main == ["libmedia1"], "'Review and remove' is a separate, simulated and confirmed uninstall")
    dlg.buttons["ok"].click()
    job = dialog("progress")
    t.ok(job is not None and until(lambda: job.state == "done", 15) and "libmedia1" not in db()["packages"], "confirmed: the leftover is removed")
    job.cancel.click()
    t.ok(not os.path.exists(ROOT + "/FORBIDDEN-CALL"), "no autoremove or other forbidden call was ever made")


def app_command(line):
    return app.command_handler(win)(line, 0)


def repair():
    select("Notes")
    win.cmd["repair"].click()
    dlg = dialog("confirm")
    text = "\n".join(dlg.lines()) if dlg else ""
    t.ok(dlg is not None and "Repair Notes?" in text and "Nothing is downloaded" in text, "Repair asks first", text)
    t.ok(dlg.purge is None and dlg.buttons["ok"].text() == "Repair", "no settings box in a repair")
    dlg.buttons["ok"].click()
    job = dialog("progress")
    t.ok(job is not None and until(lambda: job.state == "done", 15), "the repair runs")
    t.eq(job.result_text, "Notes was repaired.", "result line")
    c = job.commands[0]
    t.ok(c[6] == "install" and "--reinstall" in c and "--no-download" in c and c[-1] == "notes-app=2:4.5.1-0ubuntu2", "reinstall of the same version, no download", c)
    t.eq(db()["packages"]["notes-app"].get("repaired"), 1, "the stand-in reinstalled it once")
    job.cancel.click()


def failing_removal():
    select("Fail App")
    win.request_uninstall()
    dialog("confirm").buttons["ok"].click()
    job = dialog("progress")
    t.ok(job is not None and until(lambda: job.state == "failed", 15), "a failing removal ends as failed")
    t.ok("Fail App was not uninstalled (exit code 100)" in job.result_text and "E: Sub-process /usr/bin/dpkg returned an error code (1)" in job.result_text,
         "the tool's message is shown", job.result_text)
    t.ok(job.out.isVisible() and "dpkg: error processing package failapp" in job.out.toPlainText(), "the details open by themselves with the full output")
    t.ok("result: Fail App was not uninstalled" in open(job.log.path).read(), "the failure is in the log")
    shot("failed.png")
    job.cancel.click()
    idle()
    t.ok("Fail App" in names(), "the program is still in the list")


def locks_and_gates():
    before = len(calls("pkexec"))
    fixture.proc(ROOT, 900, "apt-get", 1, 0, "")
    fixture.hold_lock(ROOT, "/var/lib/dpkg/lock-frontend", 900)
    select("Notes")
    win.request_uninstall()
    dialog("confirm").buttons["ok"].click()
    job = dialog("progress")
    t.ok(job is not None and until(lambda: job.state == "failed", 10), "another package tool running: the job stops before it starts")
    t.ok("Another package tool is running: apt-get (pid 900)" in job.result_text and "Nothing was changed" in job.result_text, "... and says which", job.result_text)
    t.eq(len(calls("pkexec")), before, "... without calling pkexec")
    job.cancel.click()
    idle()
    import shutil
    shutil.rmtree(ROOT + "/proc/900")
    fixture.hold_lock(ROOT, None, None)
    fixture.proc(ROOT, 903, "apt-get", 1, 0, "", cmdline=("apt-get", "-s", "remove", "imwheel"))
    select("Example Browser")             # not needed by a later section: this one is really removed
    win.request_uninstall()
    conf = dialog("confirm")
    t.ok(conf is not None, "Example Browser can be uninstalled (confirmation shown)")
    if conf is not None:
        conf.buttons["ok"].click()
        job = dialog("progress")
        t.ok(job is not None and until(lambda: job.state in ("done", "failed"), 15) and job.state == "done"
             and "Another package tool" not in job.result_text,
             "a simulation running elsewhere (apt-get -s, no lock) does not refuse the uninstall", job and job.result_text)
    close_dialog()
    idle()
    shutil.rmtree(ROOT + "/proc/903")
    set_db(lock=True)
    select("Notes")
    win.request_uninstall()
    dialog("confirm").buttons["ok"].click()
    job = dialog("progress")
    t.ok(job is not None and until(lambda: job.state == "failed", 10) and job.result_text.startswith("Another package tool is running."),
         "a dpkg lock found by the tool itself: the same clear message", job.result_text)
    job.cancel.click()
    idle()
    set_db(lock=False)
    # polkit (stand-in pkexec): the password window closed, then polkit says no: a clear sentence each time
    for answer, words in (("dismissed", "The password window was closed, so nothing was changed."),
                          ("denied", "The system did not allow it")):
        set_db(pkexec_answer=answer)
        select("Notes")
        win.request_uninstall()
        dialog("confirm").buttons["ok"].click()
        job = dialog("progress")
        t.ok(job is not None and until(lambda: job.state == "failed", 10) and job.result_text.startswith("Notes was not uninstalled.")
             and words in job.result_text, "polkit %s: the job fails with a clear sentence, never silently" % answer,
             job and job.result_text)
        t.eq(db()["packages"]["notes-app"].get("status", "ii"), "ii", "... nothing changed (%s)" % answer)
        job.cancel.click()
        idle()
    set_db(pkexec_answer="yes")
    t.eq(calls("sudo"), [], "sudo was never called by any uninstall")
    before = len(calls("pkexec"))
    os.environ["NFUA_PROGRAMS_READONLY"] = "1"
    select("Notes")
    win.request_uninstall()
    dlg = dialog("confirm")
    t.ok(dlg is not None, "a read-only run still simulates and shows the confirmation")
    dlg.buttons["ok"].click()
    job = dialog("progress")
    t.ok(job is not None and until(lambda: job.state == "failed", 10) and job.result_text.startswith("Nothing was changed: this run is read-only"),
         "... but the real run is refused at the gate", job.result_text)
    t.eq(len(calls("pkexec")), before, "... without calling pkexec")
    del os.environ["NFUA_PROGRAMS_READONLY"]
    job.cancel.click()
    idle()
    t.eq(db()["packages"]["notes-app"].get("status", "ii"), "ii", "Notes is still installed after all four")
    # the system changes between the confirmation and the run
    select("Notes")
    win.request_uninstall()
    dlg = dialog("confirm")
    x = db()
    x["packages"]["notes-addon"] = {"version": "1.0", "size_kb": 10, "depends": ["notes-app"], "origin": "Ubuntu"}
    with open(ROOT + "/fakedb.json", "w") as f:
        json.dump(x, f)
    dlg.buttons["ok"].click()
    job = dialog("progress")
    t.ok(job is not None and until(lambda: job.state == "failed", 10) and "different result" in job.result_text,
         "the simulation is repeated right before the run: a changed result stops it", job.result_text)
    job.cancel.click()
    x = db()
    del x["packages"]["notes-addon"]
    with open(ROOT + "/fakedb.json", "w") as f:
        json.dump(x, f)


def purge():
    win.reload()
    idle()
    select("Notes")
    win.request_uninstall()
    dlg = dialog("confirm")
    dlg.purge.setChecked(True)
    dlg.buttons["ok"].click()
    job = dialog("progress")
    t.ok(job is not None and until(lambda: job.state == "done", 15), "uninstall with 'Also delete its settings'", job.result_text if job else "")
    t.eq([c[6] for c in job.commands], ["remove", "purge"], "two commands: remove, then purge")
    t.eq(job.commands[1][-1], "notes-app", "the purge names only the program's own package")
    t.ok("notes-app" not in db()["packages"], "the settings are gone too")
    job.cancel.click()
    idle()
    # Package with no conffiles + "Also delete its settings" checked must skip purge cleanly with no false error
    x = db()
    x["packages"]["noconf-app"] = {
        "version": "1.0-1", "size_kb": 120, "origin": "Ubuntu",
        "files": ["/usr/share/applications/noconf-app.desktop"],
    }
    with open(ROOT + "/fakedb.json", "w") as f:
        json.dump(x, f)
    fixture.write(ROOT + "/var/lib/dpkg/info/noconf-app.list", "/usr/share/applications/noconf-app.desktop\n")
    fixture.write(ROOT + "/usr/share/applications/noconf-app.desktop",
                  fixture.desktop("NoConf App", "noconf-app", "applications-utilities"))
    win.reload()
    idle()
    select("NoConf App")
    win.request_uninstall()
    dlg2 = dialog("confirm")
    dlg2.purge.setChecked(True)
    dlg2.buttons["ok"].click()
    job2 = dialog("progress")
    t.ok(job2 is not None and until(lambda: job2.state == "done", 15),
         "uninstall non-conffile deb with 'Also delete its settings' succeeds", job2.result_text if job2 else "")
    t.eq([c[6] for c in job2.commands], ["remove"], "no second pkexec purge command when no conffiles remain")
    t.ok("settings were kept" not in job2.result_text and "touch other packages" not in job2.result_text,
         "no false purge refusal message on non-conffile deb", job2.result_text)
    t.ok("noconf-app" not in db()["packages"], "non-conffile deb is completely removed")
    job2.cancel.click()


def other_kinds():
    select("Hand Tool")
    win.request_uninstall()
    dlg = dialog("confirm")
    text = "\n".join(dlg.lines())
    t.ok("These will be moved to the Trash:" in text and HOME + "/.local/opt/handtool  (the program folder)" in text
         and HOME + "/.local/share/applications/handtool.desktop  (launcher)" in text and "(icon)" in text and "(start script)" in text,
         "hand-installed: the folder, launcher, start script and icon are listed", text)
    t.ok(dlg.purge is None, "no settings box for a folder")
    shot("confirm-trash.png")
    dlg.buttons["ok"].click()
    job = dialog("progress")
    t.ok(job is not None and until(lambda: job.state == "done", 15), "the Trash job runs", job.result_text if job else "")
    t.eq(job.result_text, "Hand Tool was moved to the Trash.", "result line")
    t.ok(job.commands[0][:3] == [ROOT + "/bin/gio", "trash", "--"] and not any("rm" == os.path.basename(c) for c in job.commands[0]), "through the Trash tool, never rm")
    t.ok(not os.path.exists(HOME + "/.local/opt/handtool") and os.path.isdir(HOME + "/.local/share/Trash/files/handtool"), "the folder is in the Trash")
    job.cancel.click()
    idle()
    t.ok("Hand Tool" not in names(False), "... and gone from the list")

    select("Counter-Strike 2")
    win.request_uninstall()
    dlg = dialog("confirm")
    t.ok(dlg is not None and "steam://uninstall/730" in "\n".join(dlg.lines()) and "Steam itself" in "\n".join(dlg.lines()), "a Steam game: the confirmation says Steam does it")
    dlg.buttons["ok"].click()
    msg = dialog("handoff")
    t.ok(msg is not None and "Steam was started." in "\n".join(msg.lines()), "Steam is started with its own uninstall address")
    t.ok(until(lambda: any(c["argv"] == ["steam://uninstall/730"] for c in calls("steam")), 5), "... the stand-in Steam got it")
    close_dialog()
    select("Vendor Suite")
    win.request_uninstall()
    dlg = dialog("confirm")
    t.ok(dlg is not None and "its own uninstaller" in "\n".join(dlg.lines()), "a program that is not yours to move: its own uninstaller is offered")
    dlg.buttons["ok"].click()
    msg = dialog("handoff")
    t.ok(msg is not None and win.launched[-1] == [ROOT + "/opt/vendorsuite/uninstall"], "... and started")
    close_dialog()
    t.ok(os.path.isdir(ROOT + "/opt/vendorsuite"), "nothing of it was deleted from here")

    select("Hello Snap")
    win.request_uninstall()
    dlg = dialog("confirm")
    t.ok(dlg.purge is not None and not dlg.purge.isChecked(), "snap: the data box is off")
    dlg.buttons["ok"].click()
    job = dialog("progress")
    t.ok(job is not None and until(lambda: job.state == "done", 15) and job.commands[0] == [ROOT + "/bin/pkexec", "--disable-internal-agent", ROOT + "/bin/snap", "remove", "hello-snap"]
         and "hello-snap" not in db()["snaps"], "a snap is removed by `pkexec snap remove`")
    job.cancel.click()
    idle()
    select("Example Paint")
    win.request_uninstall()
    dialog("confirm").buttons["ok"].click()
    job = dialog("progress")
    t.ok(job is not None and until(lambda: job.state == "done", 15) and job.commands[0][0] == ROOT + "/bin/flatpak"
         and not any(f["application"] == "org.example.Paint" for f in db()["flatpaks"]), "a user flatpak is removed by flatpak itself, without pkexec")
    job.cancel.click()


def front_end_and_window_manager():
    st = win.status()
    t.ok(st["visible"] and st["view"] == "programs" and st["by_kind"]["deb"] >= 7 and st["protected"] >= 5
         and st["dialog"] is None and "protected_set" in st, "status: counts by kind, protected count", st)
    t.eq(win.select_program("big suite"), "OK Big Suite", "--select finds a program by name")
    t.eq(win.selected().name, "Big Suite", "... and selects it")
    t.eq(win.select_program("libc6"), "OK libc6", "--select of a system component shows that row")
    t.ok(not row("libc6").isHidden() and not win.show_system, "... without switching all system components on")
    t.ok(win.select_program("no such thing").startswith("ERR"), "--select of nothing: an error")
    win.forced.clear()
    win.apply_filter()
    wmcheck.maximize_restore(t, win, tracker=win.track)
    wmcheck.raise_from_behind(t, win)
    win.tree.sortByColumn(3, Qt.SortOrder.DescendingOrder)
    win.save_state()
    from nfua_common import config
    saved = config.read(wire.state_file())
    t.ok(saved.get("sort") == [3, 1] and "geometry" in saved and len(saved.get("widths") or []) == 5, "sort column, widths and place are saved", saved)
    qa2, win2 = app.build()
    t.eq((win2.tree.sortColumn(), win2.tree.columnWidth(0)), (3, win.tree.columnWidth(0)), "a new window comes back with them")
    win2.close()
    win2.deleteLater()


for fn in (the_list, selection_and_details, processor_badge, search_and_sort, tools_you_installed, regional_format, system_components,
           installed_updates, navigation, keyboard_navigation, keys_and_mouse, access_keys,
           refusals, uninstall_cancel_then_run, repair, failing_removal, locks_and_gates, purge, other_kinds,
           front_end_and_window_manager):
    section(fn)

t.ok(not os.path.exists(ROOT + "/FORBIDDEN-CALL"), "no forbidden package-tool call in the whole run")
bad = [c for c in calls("apt-get") if c["root"] and "-s" in c["argv"]]
t.eq(bad, [], "no simulation ever ran as root")
real = [c for c in calls("apt-get") if c["root"]]
t.ok(real and all("APT::Get::AutomaticRemove=false" in c["argv"] and "--yes" in c["argv"] for c in real), "every real apt-get call carried the fixed options")
win.close()
spin(100)
from nfua_common import testing as nfua_testing   # noqa: E402
nfua_testing.qt_exit(t)            # clean Qt exit (library 0.1.26): no segfault at exit
