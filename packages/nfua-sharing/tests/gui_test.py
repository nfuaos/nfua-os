"""The windows on a private hidden screen (run through nfua_hidden), on the test sandbox (private
smb.conf + the real `net usershare`, stand-in systemctl / smbpasswd / pdbedit) and the root
service's code on a private bus with a stand-in polkit: Network access (add people, levels,
Share, "Your folder is shared.", turn on file sharing, copy / e-mail), refused and warned folders,
Remove access, the Sharing page following the share list, Advanced Sharing (new share, a second
name, remove, permissions, stop), the Permissions grid, the Control Panel page (Save changes in
the right order, polkit refusing), the network password box, the write gate, the Explorer hook,
and the windows as processes (one Advanced sharing settings window, --status, --quit)."""

import json
import os
import subprocess
import sys
import tempfile
import time

if any(k.startswith(("CLAUDE", "ANTIGRAVITY_", "AGY_")) for k in os.environ):          # the service's gate reads our environ
    os.execve(sys.executable, [sys.executable] + sys.argv,
              {k: v for k, v in os.environ.items() if not k.startswith(("CLAUDE", "ANTIGRAVITY_", "AGY_"))})

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path[:0] = [HERE, os.path.join(HERE, "tests"), os.path.join(HERE, "service")]
d = os.environ.get("DISPLAY", "")
if d in ("", ":0", ":0.0"):
    sys.exit("FAIL not on a hidden screen (DISPLAY=%r)" % d)

import fixture   # noqa: E402

W = tempfile.mkdtemp(prefix="nfsh-gui-", dir=os.environ.get("W") or None)
HOME = os.environ["HOME"]


def folder(*parts):
    p = os.path.join(HOME, *parts)
    os.makedirs(p, exist_ok=True)
    return p


DOCS, PICS, MUSIC, PUBLIC = folder("Documents"), folder("Pictures"), folder("Music"), folder("Public")
PRIVATE_DIR, SSH = folder("Projects"), folder(".ssh")
fixture.apply(fixture.setup(W))
BUS = fixture.Bus(W)
BUS.start_service(stop_pid=os.getppid())
BUS.start_firewall(allowed=False)
os.environ["NFUA_SHARING_BUS_ADDRESS"] = BUS.address
os.environ.setdefault("NFUA_SHARING_SCALE", "2")

import sharenames   # noqa: E402
sharenames.use_library()

from nfua_common import scale   # noqa: E402
scale.qt_scaling_off("nfua-sharing")

from PyQt6.QtCore import QEventLoop, QTimer   # noqa: E402
from PyQt6.QtGui import QGuiApplication   # noqa: E402
from PyQt6.QtWidgets import QApplication, QLabel, QMenu, QMessageBox, QPushButton   # noqa: E402

from nfua_common.testing import qt_exit   # noqa: E402
from nfua_common.testing.check import Checks   # noqa: E402

import app as appmod   # noqa: E402
import dialogs as D   # noqa: E402
import shares as S   # noqa: E402
import sharingservice as ss   # noqa: E402

t = Checks("gui")
qapp, LOOK, CFG = appmod.build()
CTX = D.Ctx(LOOK)
ME = S.sid_of_user(S.me())
INC = os.environ["NFUA_SHARING_INCLUDE"]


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


def answer_box(button_text=None, seen=None, seconds=6.0):
    """Answer the next QMessageBox (button by text, else the default/first) from a timer."""
    end = time.monotonic() + seconds

    def look():
        for w in QApplication.topLevelWidgets():
            if isinstance(w, QMessageBox) and w.isVisible():
                if seen is not None:
                    seen.append(w.text() + "\n" + w.informativeText())
                btns = w.buttons()
                pick = [b for b in btns if button_text and b.text().replace("&", "") == button_text]
                (pick[0] if pick else (w.defaultButton() or btns[0])).click()
                return
        if time.monotonic() < end:
            QTimer.singleShot(50, look)
    QTimer.singleShot(50, look)


def answer_protection(yes, seen=None, seconds=6.0):
    """Answer the red "Turn off password protected sharing?" dialog from a timer."""
    end = time.monotonic() + seconds

    def look():
        for w in QApplication.topLevelWidgets():
            if isinstance(w, D.ProtectionOffDialog) and w.isVisible():
                if seen is not None:
                    seen.append(w)
                    seen.append(w.bar.text.text())
                    seen.append(w.no_btn.isDefault())
                (w.yes_btn if yes else w.no_btn).click()
                return
        if time.monotonic() < end:
            QTimer.singleShot(50, look)
    QTimer.singleShot(50, look)


def texts(w):
    return " | ".join(x.text() for x in w.findChildren(QLabel))


def bars(w):
    return [b for b in w.findChildren(D.Bar) if b.isVisible()]


def share_of(path):
    s = S.shares_for(path)
    return s[0] if s else None


# --------------------------------------------------------------------------- Network access
def network_access():
    na = D.NetworkAccess(CTX, DOCS)
    na.show()
    spin(100)
    t.eq(list(na.rows), [ME], "Network access starts with the owner")
    t.ok(na.share_btn.isEnabled(), "Share is enabled for an ordinary folder")
    seen = []
    answer_box(seen=seen)
    na.name_box.setEditText("nobody-here")
    na.add_typed()
    t.ok(seen and "was not found" in seen[0], "an unknown name: the not-found box", seen)
    na.name_box.setEditText("Everyone")
    na.add_typed()
    t.eq(na.rows[S.EVERYONE][1], "R", "Everyone added with Read (Windows' default)")
    cell = na.tree.itemWidget(na.rows[S.EVERYONE][0], 1)
    t.ok("Read" in cell.button.text(), "level button shows Read", cell.button.text())
    [a for a in cell.button.menu().actions() if a.text() == "Read/Write"][0].trigger()
    t.eq(na.rows[S.EVERYONE][1], "F", "Read/Write chosen from the level menu")
    na.share_btn.click()
    spin(150)
    s = share_of(DOCS)
    t.ok(s is not None and s.name == "Documents", "Share made the usershare 'Documents'")
    t.eq((s.acl, s.guest_ok), ([(ME, "F"), (S.EVERYONE, "F")], False), "owner Full + Everyone Read/Write, no guests")
    tx = texts(na)
    t.ok("Almost ready to share" in tx and "\\\\EXAMPLE-PC\\Documents" in tx,
         "honest headline while file sharing/password are pending, with the path")
    t.ok("\\\\10.0.0.11\\Documents" in tx, "the address line for when the name is not found")
    b = [x for x in bars(na) if "File sharing is turned off" in x.text.text()]
    t.ok(len(b) == 1, "bar: file sharing is off, with its button")
    pw = [x for x in bars(na) if "network password" in x.text.text()]
    t.ok(len(pw) == 1, "bar: no network password yet")
    n = len(BUS.polkit_calls())
    b[0].findChild(QPushButton).click()
    t.ok(until(lambda: fixture.units(W)["smbd.service"]["active"]), "Turn on file sharing: smbd on (through the "
         "service)")
    t.ok(until(lambda: not [x for x in bars(na) if "turned off" in x.text.text()]), "the bar goes away")
    t.ok(any(c["action"] == ss.ACTION_CHANGE and c["interactive"] for c in BUS.polkit_calls()[n:]),
         "it asked polkit (.change, interactive)")
    t.ok(until(lambda: BUS.firewall_state()["allowed"]), "then the firewall's File and Printer Sharing is allowed")
    t.eq([c["method"] for c in BUS.firewall_calls() if c["method"] == "SetFileSharing"], ["SetFileSharing"],
         "one firewall call, after smbd")
    links = {l.text(): l for l in na.findChildren(D.Link)}
    t.ok("e-mail" not in links and not os.path.exists(os.path.join(W, "xdg-email.log")), "no obsolete e-mail link")
    t.eq(na.done_head.text(), "Almost ready to share", "still Almost ready to share while password is unset")
    na.copy_path_btn.click()
    t.eq(QGuiApplication.clipboard().text(), "\\\\EXAMPLE-PC\\Documents", "Copy path puts the path on the clipboard")
    t.eq(na.copy_path_btn.text(), "Copied \u2713", "Copy path shows Copied feedback")
    t.ok(na.copy_ip_btn is not None, "Copy IP button present when IP exists")
    na.copy_ip_btn.click()
    t.eq(QGuiApplication.clipboard().text(), "\\\\10.0.0.11\\Documents", "Copy IP puts the IP path on the clipboard")
    t.eq(na.copy_ip_btn.text(), "Copied \u2713", "Copy IP shows Copied feedback")
    # when password is also satisfied, headline flips to ✓ Your folder is shared
    na.ctx.svc_state = {"has_password": True}
    na.fill_after_bars()
    t.eq(na.done_head.text(), "\u2713 Your folder is shared", "headline flips when file sharing + password are ready")
    na.ctx.svc_state = None
    na.done_btn.click()
    t.ok(not na.isVisible(), "Done closes")
    # again: the people of the existing share are shown and can be changed
    na = D.NetworkAccess(CTX, DOCS)
    na.show()
    spin(80)
    t.eq({k: v[1] for k, v in na.rows.items()}, {ME: "F", S.EVERYONE: "F"}, "an existing share's people are loaded")
    na.remove_row(S.EVERYONE)
    na.share_btn.click()
    spin(100)
    t.eq(share_of(DOCS).acl, [(ME, "F")], "Everyone removed: the share changed in place")
    na.close()
    fixture.set_units(W, {"smbd.service": {"active": False, "enabled": False},
                          "wsdd-server.service": {"active": False, "enabled": False}})


def refused_and_warned():
    na = D.NetworkAccess(CTX, SSH)
    na.show()
    spin(80)
    t.ok(not na.share_btn.isEnabled(), "~/.ssh: Share greyed")
    t.ok(any("secrets" in b.text.text() for b in bars(na)), "~/.ssh: the red box says why")
    na.close()
    na = D.NetworkAccess(CTX, PRIVATE_DIR)
    na.show()
    spin(80)
    t.ok(not na.share_btn.isEnabled() and na.anyway is not None, "~/Projects (warn_folders): Share greyed until 'Share it anyway'")
    na.anyway.setChecked(True)
    t.ok(na.share_btn.isEnabled(), "ticked: Share enabled")
    na.share_btn.click()
    spin(100)
    t.ok(share_of(PRIVATE_DIR) is not None, "a warned folder is shared after the tick")
    na.close()
    S.stop_sharing(PRIVATE_DIR)


def remove_access():
    st = D.StopSharing(CTX, DOCS)
    st.show()
    spin(80)
    t.ok("Do you want to stop sharing" in texts(st), "Remove access asks")
    st.stop_btn.click()
    spin(80)
    t.eq(S.shares_for(DOCS), [], "Stop sharing removed the share")
    t.ok(not st.isVisible(), "and closed")
    st = D.StopSharing(CTX, PICS)
    st.show()
    spin(60)
    t.ok("isn't shared" in texts(st) and not hasattr(st, "stop_btn"), "a folder that isn't shared: says so")
    st.close()


def sharing_page():
    pw = D.PropertiesWindow(CTX, PICS)
    pw.show()
    spin(100)
    page = pw.page
    t.eq((page.state_lb.text(), page.path_lb.text()), ("Not Shared", "Not Shared"), "Sharing tab: Not Shared")
    S.add_share("Pictures", PICS, [(ME, "F")])
    t.ok(until(lambda: page.state_lb.text() == "Shared"), "the page follows the share list (Shared)")
    t.eq(page.path_lb.text(), "\\\\EXAMPLE-PC\\Pictures", "Network Path shown")
    t.ok("account and password" in page.pw_lb.text(), "Password Protection text (on)")
    S.stop_sharing(PICS)
    t.ok(until(lambda: page.state_lb.text() == "Not Shared"), "and back to Not Shared")
    pw.close()
    pw = D.PropertiesWindow(CTX, SSH)
    pw.show()
    spin(60)
    t.ok(not pw.page.share_btn.isEnabled() and not pw.page.adv_btn.isEnabled(), "~/.ssh: both buttons greyed")
    pw.close()


def permissions_logic():
    c = D.click_letter
    t.eq(c("R", "allow", "full", True), "F", "Allow Full: F")
    t.eq(c("F", "allow", "full", False), "R", "un-Allow Full: R")
    t.eq(c("F", "allow", "read", False), None, "un-Allow Read: no access")
    t.eq(c(None, "allow", "read", True), "R", "Allow Read: R")
    t.eq(c("F", "deny", "read", True), "D", "Deny Read: D")
    t.eq(c("D", "deny", "read", False), None, "un-Deny Read: nothing")
    t.eq(c("D", "allow", "change", True), "F", "Allow Change from D: F")
    pd = D.PermissionsDialog(CTX, "Test", [(S.EVERYONE, "R"), (ME, "F")])
    pd.show()
    spin(80)
    t.ok(not pd.boxes[("deny", "full")].isEnabled() and not pd.boxes[("deny", "change")].isEnabled(),
         "Deny Full / Change greyed (Samba can't express them)")
    pd.list.setCurrentRow(0)
    pd.boxes[("allow", "full")].click()
    t.eq(pd.acl()[0], (S.EVERYONE, "F"), "click Allow Full Control: Everyone F")
    t.ok(pd.boxes[("allow", "change")].isChecked() and pd.boxes[("allow", "read")].isChecked(),
         "Full ticks Change and Read too")
    pd.boxes[("deny", "read")].click()
    t.eq(pd.acl()[0], (S.EVERYONE, "D"), "Deny Read: D")
    pd.remove()
    t.eq(pd.acl(), [(ME, "F")], "Remove takes the entry out")
    pd.apply_btn.click()
    t.eq(pd.applied_acl, [(ME, "F")], "Apply keeps the result even if Cancel follows")
    pd.close()


def advanced_sharing():
    adv = D.AdvancedSharing(CTX, MUSIC)
    adv.show()
    spin(80)
    t.ok(not adv.share_cb.isChecked() and not adv.group.isEnabled(), "not shared: settings greyed")
    adv.share_cb.setChecked(True)
    t.ok(adv.group.isEnabled() and adv.name_combo.isEditable(), "Share this folder: settings on, name editable")
    t.eq(adv.name_combo.currentText(), "Music", "share name proposed from the folder")
    t.ok(not adv.limit.isEnabled() and not adv.cache_btn.isEnabled(), "user limit and Caching greyed")
    adv.comment.setPlainText("tunes")
    adv.apply_btn.click()
    spin(100)
    s = share_of(MUSIC)
    t.eq((s.name, s.comment, s.acl), ("Music", "tunes", [(S.EVERYONE, "R")]), "Apply made it: Everyone Read")

    def fill_new():
        for w in QApplication.topLevelWidgets():
            if isinstance(w, D.NewShare) and w.isVisible():
                w.name_edit.setText("Music2")
                w.ok()
                return
        QTimer.singleShot(50, fill_new)
    QTimer.singleShot(50, fill_new)
    adv.add_btn.click()
    adv.apply_btn.click()
    spin(100)
    t.eq(sorted(x.name for x in S.shares_for(MUSIC)), ["Music", "Music2"], "Add: a second name for the folder")
    adv.name_combo.setCurrentText("Music2")
    adv.remove_name()
    adv.apply_btn.click()
    spin(100)
    t.eq([x.name for x in S.shares_for(MUSIC)], ["Music"], "Remove: the second name is gone")
    adv.close()
    adv = D.AdvancedSharing(CTX, MUSIC)
    adv.show()
    spin(60)
    t.ok(adv.share_cb.isChecked() and not adv.name_combo.isEditable(), "shared: a list of names")
    adv.share_cb.setChecked(False)
    adv.ok_btn.click()
    spin(100)
    t.eq(S.shares_for(MUSIC), [], "un-ticked + OK: sharing stopped")
    adv = D.AdvancedSharing(CTX, os.path.join(HOME, "Music"))
    adv.share_cb.setChecked(True)
    adv.name_combo.setEditText("bad/name")
    seen = []
    answer_box(seen=seen)
    adv.apply()
    t.ok(seen and "can't contain" in seen[0], "a bad share name is refused with the reason", seen)
    adv.close()


class NoFirewallBus(D.Ctx):
    """A context whose firewall has no connection (as when the sharing service isn't reachable)."""

    @property
    def firewall(self):
        import client
        saved = os.environ.pop("NFUA_SHARING_BUS_ADDRESS", None)
        try:
            return client.Firewall(None)               # sandbox: never the real system bus
        finally:
            if saved:
                os.environ["NFUA_SHARING_BUS_ADDRESS"] = saved


def control_panel():
    import cpl
    fixture.set_units(W, {"smbd.service": {"active": False, "enabled": False},
                          "wsdd-server.service": {"active": False, "enabled": False}})
    BUS.set_firewall(allowed=False, answer="yes")
    page = cpl.AdvancedSettings(CTX)
    page.show()
    spin(150)
    t.eq(page.initial, {"discovery": False, "filesharing": False, "public": False, "protected": True},
         "page reads the real state (stand-ins)")
    t.ok(page.fw_allowed is False and "isn't allowed" in page.fw_note.text(), "firewall line: not allowed yet")
    t.ok(page.discovery.on.isEnabled() and page.protected.on.isEnabled(), "switches usable (service present)")
    t.ok(not page.g_disc.on.isEnabled(), "Guest or Public greyed")
    t.ok("not set yet" in page.pw_state.text(), "network password: not set")
    page.discovery.set(True)
    page.filesharing.set(True)
    page.publicfolder.set(True)
    page.protected.set(False)
    t.eq(page.plan(), [("root", "SetPasswordProtected", False), ("user", "guests", True), ("user", "public", True),
                       ("root", "SetFileSharing", True), ("root", "SetDiscovery", True),
                       ("firewall", "SetFileSharing", True)],
         "plan: protection off = settings file first, then the shares; the firewall last")
    # turning protection off asks first in red; Cancel saves nothing at all
    seen = []
    answer_protection(False, seen)
    page.save()
    spin(100)
    t.ok(len(seen) == 3 and "without a user name or password" in seen[1], "protection off: the red warning first",
         seen[1:2])
    t.ok(seen and seen[2] is True, "... Cancel is the default button")
    t.ok(seen and seen[0].bar.objectName() == "warn", "... drawn as the red warning bar")
    t.eq(fixture.units(W)["smbd.service"]["active"], False, "... Cancel: nothing saved (smbd still off)")
    t.eq(ss.read_include(INC)["usershare allow guests"], "no", "... the settings file still protected")
    t.ok(page.isVisible() and not page.busy and page.protected.value() is False,
         "... the page stays open with the choices made")
    seen = []
    answer_protection(True, seen)
    page.save()
    t.ok(seen, "Save again: asked again")
    t.ok(until(lambda: not page.busy, 15), "Save finished")
    u = fixture.units(W)
    t.eq((u["smbd.service"]["active"], u["wsdd-server.service"]["active"]), (True, True), "smbd and wsdd-server on")
    t.eq(ss.read_include(INC)["usershare allow guests"], "yes", "settings file: guests allowed")
    pub = share_of(PUBLIC)
    t.ok(pub is not None and pub.guest_ok and (S.EVERYONE, "F") in pub.acl, "Public shared, Everyone Read/Write, "
         "guests")
    t.ok(not page.isVisible(), "the page closes after a good save")
    t.ok(BUS.firewall_state()["allowed"], "the firewall allows File and Printer Sharing now")
    page = cpl.AdvancedSettings(CTX)
    page.show()
    spin(100)
    t.eq(page.initial, {"discovery": True, "filesharing": True, "public": True, "protected": False}, "read back")
    page.protected.set(True)
    t.eq(page.plan(), [("user", "guests", False), ("root", "SetPasswordProtected", True)],
         "plan: protection on = shares first, then the settings file")
    seen = []
    answer_protection(False, seen, seconds=2)
    page.save()
    t.eq(seen, [], "protection on: no warning")
    t.ok(until(lambda: not page.busy, 15), "Save finished (2)")
    t.ok(not share_of(PUBLIC).guest_ok and ss.read_include(INC)["map to guest"] == "never",
         "protection on: no guests anywhere")
    page = cpl.AdvancedSettings(CTX)
    page.show()
    spin(100)
    BUS.polkit(change="no")
    page.discovery.set(False)
    seen = []
    answer_box(seen=seen, seconds=15)
    page.save()
    t.ok(until(lambda: not page.busy, 15), "Save finished (refused)")
    t.ok(seen and "allowed" in seen[0], "polkit refusing: the error box says so", seen)
    t.eq(fixture.units(W)["wsdd-server.service"]["active"], True, "nothing changed")
    t.ok(page.isVisible() and page.discovery.value() is True, "the page stays open with the real state")
    BUS.polkit()
    page.close()
    page = cpl.AdvancedSettings(CTX)
    page.publicfolder.set(False)
    page.filesharing.set(False)
    page.discovery.set(False)
    page.save()
    until(lambda: not page.busy, 15)
    t.ok(share_of(PUBLIC) is None and not fixture.units(W)["smbd.service"]["active"], "everything off again")
    t.ok(not BUS.firewall_state()["allowed"], "both off: the firewall unticks File and Printer Sharing")
    # the firewall refusing: sharing stays on, the page says why and stays open
    BUS.set_firewall(answer="NotAuthorized")
    page = cpl.AdvancedSettings(CTX)
    page.show()
    spin(100)
    page.filesharing.set(True)
    page.save()
    t.ok(until(lambda: not page.busy, 15), "Save finished (firewall refusing)")
    t.ok(fixture.units(W)["smbd.service"]["active"], "smbd stays on (no roll-back)")
    t.ok(page.isVisible() and any("firewall wasn't changed" in b.text.text() for b in bars(page)),
         "the page stays open and says the firewall wasn't changed")
    page.close()
    # no firewall app: nothing to open, no error
    BUS.set_firewall(answer="yes")
    BUS.stop_firewall()
    page = cpl.AdvancedSettings(CTX)
    page.show()
    spin(100)
    t.ok(page.fw_state == "not-installed" and "isn't installed" in page.fw_note.text(), "no firewall app: said so")
    page2 = cpl.AdvancedSettings(NoFirewallBus(LOOK))
    t.ok(page2.fw_state == "unknown" and "can't tell" in page2.fw_note.text() and "isn't installed" not in
         page2.fw_note.text(), "no connection: 'can't tell', never 'isn't installed'", page2.fw_note.text())
    page2.close()
    page.filesharing.set(False)
    page.save()
    t.ok(until(lambda: not page.busy, 15), "Save finished (no firewall)")
    t.ok(not page.isVisible() and not fixture.units(W)["smbd.service"]["active"], "no firewall: saved and closed")
    BUS.start_firewall(allowed=False)


def password():
    pd = D.PasswordDialog(CTX)
    pd.show()
    spin(80)
    pd.pw1.setText("one-pw")
    pd.pw2.setText("two-pw")
    pd.ok_btn.click()
    t.ok("don't match" in pd.status.text() and not pd.pw1.text(), "different passwords: said, fields cleared")
    n = len(open(os.path.join(W, "bin", "smbpasswd.log")).read().splitlines()) if \
        os.path.exists(os.path.join(W, "bin", "smbpasswd.log")) else 0
    pd.pw1.setText("Test-Only-pw9")
    pd.pw2.setText("Test-Only-pw9")
    pd.ok_btn.click()
    t.ok(pd.pw1.text() == "" and pd.pw2.text() == "", "the fields are emptied at once")
    t.ok(until(lambda: not pd.isVisible(), 10), "set: the box closes")
    recs = [json.loads(l) for l in open(os.path.join(W, "bin", "smbpasswd.log")).read().splitlines()[n:]]
    t.ok(len(recs) == 1 and recs[0]["argv"] == ["-s", "-a", S.me()] and recs[0]["two_equal_lines"],
         "smbpasswd -s -a <me>, password twice on stdin", recs)
    st = CTX.service_state(refresh=True)
    t.eq(st["has_password"], True, "has_password now")
    log = open(os.path.join(W, "root", "var/lib/nfua-sharing/changes.log")).read()
    t.ok("Test-Only-pw9" not in log, "never in the service's log")


def gate():
    real = S.REAL_SMBCONF
    S.REAL_SMBCONF = os.environ["NFUA_SHARING_SMBCONF"]      # the sandbox counts as "real" here
    try:
        t.ok(S.is_real() and "sandbox" in (S.write_gate() or ""), "real paths in a sandbox HOME: gated")
        na = D.NetworkAccess(CTX, PICS)
        na.show()
        spin(60)
        t.ok(not na.share_btn.isEnabled() and any("sandbox" in b.text.text() for b in bars(na)),
             "Network access: Share greyed with the reason")
        na.close()
        pd = D.PasswordDialog(CTX)
        t.ok(not pd.ok_btn.isEnabled() and not pd.pw1.isEnabled(), "password box: greyed")
        import cpl
        page = cpl.AdvancedSettings(CTX)
        t.ok(not page.save_btn.isEnabled() and not page.discovery.on.isEnabled(), "Control Panel page: greyed")
        page.close()
        t.raises(S.Refused, lambda: S.add_share("X", PICS, [(ME, "F")]), "back end refuses too")
    finally:
        S.REAL_SMBCONF = real


def explorer_hook():
    import explorer_hook as H
    m = QMenu()
    sub = H.add_menu(m, PICS)
    acts = [a.text() for a in sub.actions()]
    t.eq((sub.title(), acts), ("Give access to", ["Remove access", "Specific people..."]), "the submenu")
    t.ok(not sub.actions()[0].isEnabled(), "Remove access greyed when not shared")
    S.add_share("Pictures", PICS, [(ME, "F")])
    m2 = QMenu()
    sub2 = H.add_menu(m2, PICS)
    t.ok(sub2.actions()[0].isEnabled() and H.is_shared(PICS), "enabled when shared")
    m3 = QMenu()
    t.eq(H.add_menu(m3, "/"), None, "no menu for /")
    t.eq(H.add_menu(m3, os.path.join(PICS, "nothere")), None, "no menu for a missing folder")
    calls = []
    real = D.launch
    D.launch = lambda args: calls.append(args)
    try:
        sub2.actions()[1].trigger()
        sub2.actions()[0].trigger()
        page = H.sharing_page(PICS)
        page.share_btn.click()
        page.adv_btn.click()
    finally:
        D.launch = real
    t.eq(calls, [["--share", PICS], ["--stop", PICS], ["--share", PICS], ["--advanced-sharing", PICS]],
         "menu items and the page's buttons start the sharing app as its own process")
    t.ok(page.ctx.in_process is False and page.look.s == 1.0, "the page is built for a Qt-scaled host (model A)")
    S.stop_sharing(PICS)
    # loaded the Explorer's way, in a process that already has its own look.py (as the Explorer does)
    host = os.path.join(W, "fakehost")
    os.makedirs(host, exist_ok=True)
    open(os.path.join(host, "look.py"), "w").write("HOST = True\n")
    code = ("import sys, importlib.util\nsys.path.insert(0, %r)\nimport look\n"
            "from PyQt6.QtWidgets import QApplication, QMenu\napp = QApplication([])\n"
            "spec = importlib.util.spec_from_file_location('nfua_sharing_explorer_hook', %r)\n"
            "h = importlib.util.module_from_spec(spec); spec.loader.exec_module(h)\n"
            "m = QMenu(); sub = h.add_menu(m, %r); page = h.sharing_page(%r)\n"
            "import look as again\n"
            "print('OK', sub.title(), page.state_lb.text(), getattr(again, 'HOST', False), sys.path[0] == %r)\n"
            ) % (host, os.path.join(HERE, "explorer_hook.py"), PICS, PICS, host)
    r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=60,
                       env=dict(os.environ, QT_QPA_PLATFORM="offscreen"))
    t.eq(r.stdout.strip(), "OK Give access to Not Shared True True",
         "in a host with its own look.py: the hook works and the host's modules stay first", r.stderr[-300:])


def processes():
    run = os.path.join(HERE, "run.py")
    env = dict(os.environ)
    p = subprocess.Popen([sys.executable, run, "--advanced"], env=env)
    ok = until(lambda: '"visible": true' in subprocess.run([sys.executable, run, "--status"], capture_output=True,
                                                            text=True, env=env).stdout, 20)
    t.ok(ok, "--advanced opens the page; --status says visible")
    r = subprocess.run([sys.executable, run, "--advanced", "shares"], capture_output=True, text=True, env=env,
                       timeout=20)
    t.eq(r.returncode, 0, "a second --advanced hands over to the open window")
    st = json.loads(subprocess.run([sys.executable, run, "--status"], capture_output=True, text=True,
                                   env=env).stdout)
    t.ok(st.get("running") and st.get("pid") == p.pid, "still one window (the first process)", st)
    subprocess.run([sys.executable, run, "--quit"], env=env, timeout=10)
    try:
        rc = p.wait(15)
    except subprocess.TimeoutExpired:
        p.kill()
        rc = None
    t.eq(rc, 0, "--quit closes it, exit 0")
    q = subprocess.Popen([sys.executable, run, "--share", DOCS], env=env)
    found = until(lambda: subprocess.run(["xdotool", "search", "--name", "^Network access$"], capture_output=True,
                                         text=True).stdout.strip() != "", 20)
    t.ok(found, "--share PATH shows the Network access window")
    wid = subprocess.run(["xdotool", "search", "--name", "^Network access$"], capture_output=True,
                         text=True).stdout.split()
    if wid:
        from nfua_common.testing import keys            # real keys on this hidden screen only
        subprocess.run(["xdotool", "windowactivate", "--sync", wid[0]], capture_output=True)
        spin(300)
        keys.press("Escape")
    try:
        rc = q.wait(15)
    except subprocess.TimeoutExpired:
        q.kill()
        rc = None
    t.eq(rc, 1, "closing it without sharing: exit 1 (cancelled)")


def _windows():
    """One of every window that has labels with an access key."""
    import cpl
    return [("Network access", D.NetworkAccess(CTX, PICS)),
            ("Permissions", D.PermissionsDialog(CTX, "Test", [(S.EVERYONE, "R"), (ME, "F")])),
            ("Advanced Sharing", D.AdvancedSharing(CTX, MUSIC)),
            ("network password", D.PasswordDialog(CTX)),
            ("Select Users", D.SelectUsers(CTX)),
            ("Properties", D.PropertiesWindow(CTX, PICS)),
            ("Control Panel page", cpl.AdvancedSettings(CTX))]


def mnemonics():
    """X3: every label with an access key (&x) has a buddy, so Alt+x reaches its field (the Advanced
    Sharing, Permissions and password labels had none: the underlined letter did nothing)."""
    import re
    from PyQt6.QtCore import Qt
    from PyQt6.QtTest import QTest
    key = re.compile(r"(?<!&)&(?!&)(\w)")
    for name, w in _windows():
        dead = [lb.text() for lb in w.findChildren(QLabel) if key.search(lb.text()) and lb.buddy() is None]
        t.eq(dead, [], "%s: no label with an access key but no field" % name)
        w.close()
    pd = D.PasswordDialog(CTX)
    pd.show()
    pd.activateWindow()
    spin(150)
    for letter, field in ((Qt.Key.Key_C, pd.pw2), (Qt.Key.Key_N, pd.pw1)):
        QTest.keyClick(pd, letter, Qt.KeyboardModifier.AltModifier)
        spin(60)
        t.ok(field.hasFocus(), "password box: Alt+%s goes to its field" % chr(letter.value))
    pd.close()


def _lum(h):
    h = h.lstrip("#")[:6]
    r, g, b = (int(h[i:i + 2], 16) / 255.0 for i in (0, 2, 4))
    f = lambda c: c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4   # noqa: E731
    return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b)


def contrast(a, b):
    la, lb = sorted((_lum(a), _lum(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def inks(pm):
    img = pm.toImage()
    seen = {}
    for y in range(img.height()):
        for x in range(img.width()):
            c = img.pixelColor(x, y)
            if c.alpha() > 230:
                seen[c.name()] = seen.get(c.name(), 0) + 1
    return seen


def look_switch():
    """X4: a dark <-> light switch while the windows are open (the shell-wide switch: the library's
    follow restyles) draws the glyphs again in the new look: the chevron arrow stayed white on the
    light page (1.0:1), the people stayed pale blue on the light list (1.7:1)."""
    import cpl
    import sharelook
    from PyQt6.QtCore import QSize
    f = qapp._nfua_sharing_follow
    page = cpl.AdvancedSettings(CTX)
    page.show()
    na = D.NetworkAccess(CTX, PICS)
    na.show()
    pd = D.PermissionsDialog(CTX, "Test", [(S.EVERYONE, "R"), (ME, "F")])
    pd.show()
    spin(150)
    start = sharelook.MODE["now"]
    old_env = os.environ.get("NFUA_SHELL_THEME")
    for mode in ("light" if start == "dark" else "dark", start):
        os.environ["NFUA_SHELL_THEME"] = mode
        f.apply()
        spin(150)
        C = sharelook.table(mode)
        t.eq(sharelook.MODE["now"], mode, "switched to %s" % mode)
        chev = inks(page.private.head.chev.pixmap())
        t.ok(C["cp_text"] in chev, "chevron arrow in the %s text colour" % mode, list(chev)[:4])
        best = max((contrast(c, C["cp_page"]) for c in chev), default=0)
        t.ok(best >= 4.5, "chevron readable on the %s page" % mode, round(best, 2))
        rows = [na.tree.topLevelItem(i) for i in range(na.tree.topLevelItemCount())]
        t.ok(rows, "people rows in Network access")
        for it in rows[:2]:
            got = inks(it.icon(0).pixmap(QSize(CTX.look.px(16), CTX.look.px(16))))
            t.ok(C["person"] in got or C["person_dark"] in got, "people icon %r in the %s colours" % (it.text(0), mode),
                 list(got)[:4])
            best = max((contrast(c, C["table"]) for c in got), default=0)
            t.ok(best >= 3.0, "people icon %r visible on the %s list" % (it.text(0), mode), round(best, 2))
        got = inks(pd.list.item(0).icon().pixmap(QSize(CTX.look.px(16), CTX.look.px(16))))
        t.ok(C["person_dark"] in got, "Permissions: people icon in the %s colours" % mode, list(got)[:4])
    if old_env is None:
        os.environ.pop("NFUA_SHELL_THEME", None)
    else:
        os.environ["NFUA_SHELL_THEME"] = old_env
    f.apply()
    for w in (page, na, pd):
        w.close()
    # X5: 1366x768 at 100 %: every window's smallest size / own size fits a work area with a 40 px bar
    s = CTX.look.s
    for name, w in _windows():
        mh, sz = w.minimumSizeHint(), w.size()
        t.ok(max(mh.width(), sz.width()) / s <= 1366 and max(mh.height(), sz.height()) / s <= 728,
             "%s fits 1366x768 at 100 %%" % name, (mh.width() / s, mh.height() / s, sz.width() / s, sz.height() / s))
        w.close()


try:
    for sec in (mnemonics, look_switch, network_access, refused_and_warned, remove_access, sharing_page, permissions_logic,
                advanced_sharing, control_panel, password, gate, explorer_hook, processes):
        t.section(sec)
finally:
    BUS.stop()
t.eq(fixture.trap_calls(W), [], "no trap was run")
qt_exit(t)
