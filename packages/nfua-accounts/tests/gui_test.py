"""The windows on a private hidden screen (run through nfua_hidden), fed by the stand-in
AccountsService / logind on a private bus (tests/sandbox.py): User Accounts (home, Manage
Accounts, an account's page, create, name, password, type, picture, delete with its question
and confirmation), the netplwiz dialog, Local Users and Groups, the warnings and hard blocks,
polkit saying no, the read-only gate, both looks, the pictures."""

import os
import sys
import time

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path[:0] = [HERE, os.path.join(HERE, "tests")]
d = os.environ.get("DISPLAY", "")
if d in ("", ":0", ":0.0") or not os.environ.get("W"):
    sys.exit("FAIL not on a hidden screen (DISPLAY=%r)" % d)

import sandbox   # noqa: E402

W = os.environ["W"]
SB = sandbox.Sandbox(os.path.join(W, "acc"))
SB.add_user("anna", 1001, "Anna")
SB.add_user("bob", 1002, "Bob", signed_in=True)
os.environ["NFUA_ACCOUNTS_LAUNCH_LOG"] = os.path.join(W, "launched.log")

from nfua_common import scale, testing   # noqa: E402
scale.qt_scaling_off("nfua-accounts")

from PyQt6.QtCore import QEventLoop, QTimer   # noqa: E402
from PyQt6.QtWidgets import QApplication, QLabel, QLineEdit, QPushButton, QRadioButton, QCheckBox   # noqa: E402

from nfua_common.testing.check import Checks   # noqa: E402

import accountdialogs as AD   # noqa: E402
import app as appmod   # noqa: E402
import dialogs   # noqa: E402
import hashing   # noqa: E402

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
        spin(40)
    return bool(cond())


def grab(w, name):
    spin(120)
    return w.grab().save(os.path.join(SHOTS, name))


def find(parent, cls, name):
    return parent.findChild(cls, name)


def page_text(win):
    return " ".join(lab.text() for lab in win.findChildren(QLabel) if lab.isVisible())


def last_dialog(kind=None):
    ds = [x for x in APP.dialogs if kind is None or isinstance(x, kind)]
    return ds[-1] if ds else None


def wait_idle():
    return until(lambda: not APP.ctrl.working and not APP.ctrl.reading, 10)


qapp, APP = appmod.build(2)
APP.ctrl.load_now()


def set_mode(m):
    APP.set_theme(m)
    spin(150)


def test_home():
    cp = APP.open_page("home")
    until(lambda: cp.isVisible())
    cp.resize(1800, 1240)
    txt = page_text(cp)
    t.ok("Make changes to your user account" in txt, "home: heading")
    for link in ("Change your account name", "Change your password", "Change your picture", "Change your account type",
                 "Manage another account", "Change User Account Control settings"):
        t.ok(link in txt, "home: '%s'" % link)
    t.ok("Administrator" in txt and "Password protected" in txt, "home: alice's tile says Administrator, Password protected")
    t.ok("polkit" in txt, "home: UAC settings greyed with the reason")
    for m in ("dark", "light"):
        set_mode(m)
        t.ok(grab(cp, "user-accounts-%s.png" % m), "picture: User Accounts (%s)" % m)
    set_mode("dark")


def test_manage():
    cp = APP.cpl
    cp.show_page("manage")
    spin()
    tiles = [w for w in cp.findChildren(QLabel, "tileName") if w.isVisible()]
    t.eq(sorted(x.text() for x in tiles), ["Anna", "Bob", "alice"], "manage: one tile per account")
    t.ok("Signed in" in page_text(cp), "manage: Bob's tile says Signed in")
    for m in ("dark", "light"):
        set_mode(m)
        t.ok(grab(cp, "manage-accounts-%s.png" % m), "picture: Manage Accounts (%s)" % m)
    set_mode("dark")
    cp.nav_link("user:bob")
    spin()
    t.eq(cp.page, "user", "a tile opens the account's page")
    t.ok("Sign out of Bob first" in page_text(cp), "Bob's page: Delete the account greyed, 'Sign out of Bob first'")


def test_create():
    cp = APP.cpl
    cp.show_page("create")
    spin()
    disp = find(cp, QLineEdit, "newDisplay")
    login = find(cp, QLineEdit, "newLogin")
    disp.setText("Олена Петренко")
    t.eq(login.text(), "olena", "create: sign-in name made from the name (Ukrainian transliteration)")
    find(cp, QLineEdit, "newPassword").setText("pw-olena-1")
    find(cp, QLineEdit, "confirmPassword").setText("pw-olena-2")
    find(cp, QPushButton, "btn_create").click()
    spin()
    t.ok("don't match" in page_text(cp), "create: mismatch shown in Windows' words")
    t.eq(find(cp, QLineEdit, "newPassword").text(), "", "create: password boxes cleared after a mismatch")
    for m in ("dark", "light"):
        set_mode(m)
        t.ok(grab(cp, "create-account-%s.png" % m), "picture: Create account (%s)" % m)
    set_mode("dark")
    find(cp, QLineEdit, "newPassword").setText("pw-olena-1")
    find(cp, QLineEdit, "confirmPassword").setText("pw-olena-1")
    SB.clear_calls()
    find(cp, QPushButton, "btn_create").click()
    wait_idle()
    t.ok("olena" in SB.db()["users"], "create: olena exists (stand-in)", APP.ctrl.history[-2:] + APP.messages[-2:])
    t.ok(hashing.verify("pw-olena-1", SB.db()["users"]["olena"]["hash"]), "create: password hash right")
    t.ok(any("yescrypt hash" in c for c in SB.calls()), "create: SetPassword got a yescrypt hash")
    until(lambda: cp.page == "user" and cp.who == "olena")
    t.eq((cp.page, cp.who), ("user", "olena"), "create: goes to the new account's page")
    # administrator: typed confirmation
    cp.show_page("create")
    spin()
    find(cp, QLineEdit, "newDisplay").setText("Max")
    find(cp, QRadioButton, "type_administrator").setChecked(True)
    find(cp, QLineEdit, "newPassword").setText("pw-max")
    find(cp, QLineEdit, "confirmPassword").setText("pw-max")
    find(cp, QPushButton, "btn_create").click()
    until(lambda: last_dialog(dialogs.Warn) is not None)
    w = last_dialog(dialogs.Warn)
    t.ok(w is not None and w.verdict.level == "typed", "create admin: red warning with the name typed")
    go = w.strip.buttons["go"]
    t.ok(not go.isEnabled(), "create admin: the button sleeps until the name is typed")
    for m in ("dark", "light"):
        set_mode(m)
        t.ok(grab(w, "warning-make-admin-%s.png" % m), "picture: make-administrator warning (%s)" % m)
    set_mode("dark")
    w.typed.setText("max")
    t.ok(go.isEnabled(), "create admin: typed -> the button wakes")
    go.click()
    wait_idle()
    t.ok("max" in SB.db()["groups"]["sudo"]["members"], "create admin: max is in sudo")


def test_password():
    cp = APP.cpl
    cp.show_page("password", "alice")
    spin()
    t.ok("keyring keeps its own password" in page_text(cp), "own password page: the keyring sentence")
    for m in ("dark", "light"):
        set_mode(m)
        t.ok(grab(cp, "change-your-password-%s.png" % m), "picture: Change your password (%s)" % m)
    set_mode("dark")
    find(cp, QLineEdit, "newPassword").setText("new-alice-pw")
    find(cp, QLineEdit, "confirmPassword").setText("new-alice-pw")
    SB.clear_calls()
    find(cp, QPushButton, "btn_change").click()
    until(lambda: last_dialog(dialogs.Warn) is not None)
    w = last_dialog(dialogs.Warn)
    t.ok(w is not None and w.verdict.level == "red", "own password: red warning first")
    t.ok(w is not None and "saved sign-ins are not affected" in find(w, QLabel, "warnText").text(), "own password warning: saved sign-ins kept")
    if w is not None:
        grab(w, "warning-own-password-dark.png")
        w.strip.buttons["go"].click()
    wait_idle()
    c = SB.calls()
    t.ok(len(c) == 1 and "action=change-own-password" in c[0] and "yescrypt hash" in c[0],
         "own password: one SetPassword through change-own-password (no passwd)", c)
    t.ok(hashing.verify("new-alice-pw", SB.db()["users"]["alice"]["hash"]), "own password: the new hash")
    # polkit says no on another account's password
    SB.set_polkit("deny")
    cp.show_page("password", "anna")
    spin()
    find(cp, QLineEdit, "newPassword").setText("x")
    find(cp, QLineEdit, "confirmPassword").setText("x")
    before = SB.db()["users"]["anna"]["hash"]
    n = len(APP.messages)
    find(cp, QPushButton, "btn_change").click()
    wait_idle()
    until(lambda: len(APP.messages) > n)
    t.ok(any("permission was not given" in m[1] for m in APP.messages[n:]), "polkit no: 'permission was not given'")
    t.eq(SB.db()["users"]["anna"]["hash"], before, "polkit no: nothing changed")
    for dlg in list(APP.dialogs):
        dlg.close()
    SB.set_polkit("allow")


def test_type_and_blocks():
    cp = APP.cpl
    SB.set_polkit("allow")
    cp.show_page("type", "anna")
    spin()
    t.ok(find(cp, QRadioButton, "type_standard").isChecked(), "type page: anna is standard")
    for m in ("dark", "light"):
        set_mode(m)
        t.ok(grab(cp, "change-account-type-%s.png" % m), "picture: Change account type (%s)" % m)
    set_mode("dark")
    cp.show_page("delete", "alice")
    spin()
    t.ok("signed in with" in page_text(cp), "delete alice: hard block in words")
    t.ok(find(cp, QPushButton, "btn_deletefiles") is None, "delete alice: no delete button")


def swap(old, new):
    """What a background refresh may bring: OLD is gone and NEW is renamed to OLD's name (another account,
    another user number, under the name the user typed)."""
    db = SB.db()
    del db["users"][old]
    db["users"][old] = db["users"].pop(new)
    db["groups"].pop(old, None)
    db["groups"][old] = db["groups"].pop(new)
    SB.put_db(db)
    SB._refresh()


def close_messages():
    for d in list(APP.dialogs):
        if isinstance(d, dialogs.Message):
            d.done(0)
    spin()


def test_target_swap():
    """E3: the typed confirmation is checked against the CURRENT account at the click: a background refresh
    that swaps the account behind the typed name sends nothing."""
    cp = APP.cpl
    SB.set_polkit("allow")
    SB.add_user("carl", 1010, "Carl")
    SB.add_user("dina", 1011, "Dina")
    APP.ctrl.load_now()
    cp.show_page("delete", "carl")
    spin()
    find(cp, QPushButton, "btn_deletefiles").click()
    spin()
    t.eq((cp.page, cp.mode, cp.who), ("confirm", "delete", "carl"), "swap: the confirmation page for carl")
    find(cp, QLineEdit, "typedName").setText("carl")
    btn = find(cp, QPushButton, "btn_delete")
    t.ok(btn.isEnabled(), "swap: carl typed, Delete Account awake")
    dina_home = SB.db()["users"]["dina"]["home"]
    swap("carl", "dina")
    APP.ctrl.load_now()                       # the background refresh arrives while the page is open
    spin()
    t.eq(cp.page, "confirm", "swap: the form stays open across the refresh (it keeps what was typed)")
    n = len(APP.messages)
    SB.clear_calls()
    btn.click()
    wait_idle()
    spin(200)
    t.ok(SB.db()["users"].get("carl", {}).get("uid") == 1011 and os.path.isdir(dina_home),
         "swap: the account now called carl (another user number) and its files are untouched")
    t.eq([c for c in SB.calls() if c.startswith("DeleteUser")], [], "swap: no DeleteUser sent")
    t.ok(any("no longer the account you confirmed" in m[1] for m in APP.messages[n:]),
         "swap: the page says why", APP.messages[n:])
    close_messages()
    # the same through the typed warning dialog (Make administrator)
    SB.add_user("eve", 1013, "Eve")
    SB.add_user("frank", 1014, "Frank")
    APP.ctrl.load_now()
    cp.show_page("type", "eve")
    spin()
    before = set(APP.dialogs)
    find(cp, QRadioButton, "type_administrator").setChecked(True)
    find(cp, QPushButton, "btn_change").click()
    until(lambda: [d for d in APP.dialogs if isinstance(d, dialogs.Warn) and d not in before])
    w = [d for d in APP.dialogs if isinstance(d, dialogs.Warn) and d not in before][-1]
    t.eq((w.verdict.level, w.verdict.target), ("typed", [("eve", 1013)]), "swap: make eve an administrator, typed")
    w.typed.setText("eve")
    go = w.strip.buttons["go"]
    t.ok(go.isEnabled(), "swap: eve typed, the button awake")
    swap("eve", "frank")
    APP.ctrl.load_now()
    spin()
    SB.clear_calls()
    go.click()
    spin(300)
    wait_idle()
    t.ok(w.isVisible() and w.problem.isVisible() and "no longer the account you confirmed" in w.problem.text(),
         "swap: the dialog stays open and says why", w.problem.text())
    t.ok(not go.isEnabled() and w.typed.text() == "", "swap: the typed name is cleared and the button sleeps")
    t.ok("eve" not in SB.db()["groups"]["sudo"]["members"] and not [c for c in SB.calls() if "SetAccountType" in c],
         "swap: the account now called eve was not made an administrator")
    w.typed.setText("eve")
    t.ok(not go.isEnabled(), "swap: typing again does not wake it (a new confirmation is needed)")
    w.done(0)
    spin()
    db = SB.db()                                  # clean up: the stand-in as before
    for n in ("carl", "eve"):
        db["users"].pop(n, None)
        db["groups"].pop(n, None)
    SB.put_db(db)
    SB._refresh()
    APP.ctrl.load_now()
    close_messages()


def test_delete():
    cp = APP.cpl
    cp.show_page("delete", "olena")
    spin()
    txt = page_text(cp)
    t.ok("Do you want to keep" in txt, "delete: Windows' question")
    keep = find(cp, QPushButton, "btn_keepfiles")
    t.ok(keep is not None and not keep.isEnabled() and "install.py" in keep.toolTip(),
         "delete: Keep Files greyed, 'needs the accounts helper (install.py)'")
    leave = find(cp, QPushButton, "btn_leavefiles")
    t.ok(leave is not None and leave.isEnabled() and leave.isDefault(),
         "delete without the helper: Leave Files is a button and the default")
    t.ok(find(cp, QLabel, "link_leave") is None, "delete without the helper: no small link at the bottom")
    t.ok(not find(cp, QPushButton, "btn_deletefiles").isDefault(), "Delete Files is not the default")
    for m in ("dark", "light"):
        set_mode(m)
        t.ok(grab(cp, "delete-question-%s.png" % m), "picture: Delete account question (%s)" % m)
    set_mode("dark")
    find(cp, QPushButton, "btn_deletefiles").click()
    spin()
    t.eq((cp.page, cp.mode), ("confirm", "delete"), "Delete Files -> the confirmation page")
    btn = find(cp, QPushButton, "btn_delete")
    t.ok(btn is not None and not btn.isEnabled(), "confirm: Delete Account sleeps until the name is typed")
    for m in ("dark", "light"):
        set_mode(m)
        t.ok(grab(cp, "delete-confirm-%s.png" % m), "picture: Delete account confirmation (%s)" % m)
    set_mode("dark")
    find(cp, QLineEdit, "typedName").setText("olena")
    t.ok(btn.isEnabled(), "confirm: typed -> Delete Account wakes")
    home = SB.db()["users"]["olena"]["home"]
    btn.click()
    wait_idle()
    t.ok("olena" not in SB.db()["users"] and not os.path.exists(home), "deleted with files")
    until(lambda: cp.page == "manage")
    t.eq(cp.page, "manage", "after the delete: Manage Accounts")


def test_name_picture():
    cp = APP.cpl
    cp.show_page("name", "anna")
    spin()
    e = find(cp, QLineEdit, "newName")
    e.setText("Anna Kowalska")
    find(cp, QPushButton, "btn_change").click()
    wait_idle()
    t.eq(SB.db()["users"]["anna"]["real_name"], "Anna Kowalska", "rename display name")
    cp.show_page("picture", "alice")
    spin()
    import pictures
    gal = [b for b in cp.findChildren(QPushButton) if b.objectName().startswith("galleryAvatar_")]
    t.eq(len(gal), 7, "picture page: all 7 M-144 gallery avatars shown")
    from PyQt6.QtGui import QColor, QImage
    src = os.path.join(W, "face.jpg")
    from PyQt6.QtGui import QLinearGradient, QPainter
    im = QImage(800, 600, QImage.Format.Format_RGB32)
    p = QPainter(im)
    g = QLinearGradient(0, 0, 800, 600)
    g.setColorAt(0, QColor("#2f8fd8"))
    g.setColorAt(1, QColor("#58b04a"))
    p.fillRect(0, 0, 800, 600, g)
    p.setBrush(QColor("#f2c94c"))
    p.drawEllipse(260, 160, 280, 280)
    p.end()
    im.save(src, "JPEG")
    cp.pick_file(src)
    t.ok(cp.picture_choice and cp.picture_choice.endswith(".png"), "picture: prepared as PNG")
    pim = QImage(cp.picture_choice)
    t.eq((pim.width(), pim.height()), (448, 448), "picture: square 448 px")
    for m in ("dark", "light"):
        set_mode(m)
        t.ok(grab(cp, "change-picture-%s.png" % m), "picture: Change picture (%s)" % m)
    set_mode("dark")
    find(cp, QPushButton, "btn_change").click()
    wait_idle()
    face = os.path.join(os.environ["HOME"], ".face")
    t.ok(os.path.isfile(face), "own picture: ~/.face written in the sandbox HOME", APP.ctrl.history[-2:] + APP.messages[-2:])
    t.ok(SB.db()["users"]["alice"]["icon"].endswith("/icons/alice"), "own picture: SetIconFile")
    t.ok(len(pictures.recent()) >= 1, "picture: remembered among the recent ones")


def test_netplwiz():
    net = APP.open_netplwiz()
    until(lambda: net.isVisible())
    net.resize(840, 940)
    st = net.status()
    t.eq(st["users"], ["alice", "anna", "bob", "max"], "netplwiz: users listed")
    t.ok(not st["must_sign_in"], "netplwiz: box unticked (automatic sign-in as alice via 50-local.conf)")
    t.ok("local app keyring" in net.box_note.text() and "unlocked" in net.box_note.text(),
         "netplwiz: autologin note explains keyring stays unlocked", net.box_note.text())
    adlg = AD.AutologinDialog(APP.look, net, APP.ctrl, preselect="anna")
    kn = find(adlg, QLabel, "keyringNote")
    t.ok(kn is not None and "local app keyring" in kn.text() and "unlocked" in kn.text(),
         "AutologinDialog: shows keyring unlock honesty note", kn.text() if kn else None)
    adlg.close()
    for m in ("dark", "light"):
        set_mode(m)
        t.ok(grab(net, "netplwiz-%s.png" % m), "picture: netplwiz (%s)" % m)
    set_mode("dark")
    net.must.setChecked(True)
    net.box_clicked()
    n = len(APP.messages)
    net.apply()
    until(lambda: len(APP.messages) > n)
    t.ok(any("sed -i" in m[1] for m in APP.messages[n:]), "netplwiz: ticking shows the 50-local.conf migration command")
    for dlg in list(APP.dialogs):
        dlg.close()
    spin()
    # select anna: Reset Password, Properties
    for i in range(net.tree.topLevelItemCount()):
        if net.tree.topLevelItem(i).text(0) == "anna":
            net.tree.setCurrentItem(net.tree.topLevelItem(i))
    spin()
    t.eq(net.pw_btn.text(), "Reset Password…", "netplwiz: Reset Password… for another account")
    t.eq(net.pw_icon.property("glyph"), "keys", "netplwiz: the password box shows Windows' keys sign")
    for dlg in list(APP.dialogs):
        dlg.close()
    d = AD.DeleteDialog(APP.look, net, APP.ctrl, APP.ctrl.state.user("anna"))
    t.ok(find(d, QRadioButton, "choice_leave").isChecked(), "Remove without the helper: 'leave the home folder' preselected")
    d.close()
    # X3: a display name with "&" shows as typed in the choices (no mnemonic eats it)
    import copy
    amp = copy.copy(APP.ctrl.state.user("anna"))
    amp.real_name = "Ann & Bob"
    t.eq(amp.display, "Ann & Bob", "stand-in: a display name with &")
    d = AD.DeleteDialog(APP.look, net, APP.ctrl, amp)
    keep_rb = find(d, QRadioButton, "choice_keep")
    t.ok(keep_rb is not None and "Ann && Bob's files" in keep_rb.text(), "Keep Files choice: & doubled (shown as one &)",
         keep_rb.text() if keep_rb else None)
    d.close()
    net.properties()
    until(lambda: last_dialog(AD.NetProperties) is not None)
    p = last_dialog(AD.NetProperties)
    t.ok(p is not None and not p.desc.isEnabled() or (p is not None and p.desc.isReadOnly()),
         "netplwiz Properties: description read-only without the helper")
    if p is not None:
        grab(p, "netplwiz-properties-dark.png")
        p.close()
    # untick the box -> Automatically sign in dialog for anna
    net.must.setChecked(False)
    net.box_pending = None
    net.fill()


def test_lusrmgr():
    lus = APP.open_lusrmgr("users")
    until(lambda: lus.isVisible())
    lus.resize(1800, 1100)
    st = lus.status()
    t.ok({"alice", "anna", "bob"} <= set(st["users"]), "lusrmgr: users")
    t.ok("lusrNote" and "accounts helper" in find(lus, QLabel, "lusrNote").text(), "lusrmgr: groups read-only note")
    seen_about = []

    def check_about():
        w = QApplication.activeModalWidget()
        if w is not None and w.objectName() == "nfuaAboutDialog" and w.isVisible():
            seen_about.append((w.windowTitle(), len(w.shortcuts_list)))
            w.accept()
            return
        QTimer.singleShot(40, check_about)

    QTimer.singleShot(40, check_about)
    lus.about()
    t.ok(seen_about and seen_about[-1][0] == "About Local Users and Groups" and seen_about[-1][1] == 1,
         "lusrmgr About dialog shows title and shortcuts", seen_about)
    for m in ("dark", "light"):
        set_mode(m)
        t.ok(grab(lus, "lusrmgr-users-%s.png" % m), "picture: lusrmgr Users (%s)" % m)
    set_mode("dark")
    lus.show_node("groups")
    spin()
    st = lus.status()
    t.ok("sudo" in st["groups"] and "alice" not in st["groups"], "lusrmgr groups: sudo shown, personal groups hidden")
    t.ok(("newGroup", False) in st["actions"], "lusrmgr: New Group… greyed without the helper")
    for m in ("dark", "light"):
        set_mode(m)
        t.ok(grab(lus, "lusrmgr-groups-%s.png" % m), "picture: lusrmgr Groups (%s)" % m)
    set_mode("dark")
    lus.show_node("users")
    for i in range(lus.users.topLevelItemCount()):
        if lus.users.topLevelItem(i).text(0) == "anna":
            lus.users.setCurrentItem(lus.users.topLevelItem(i))
    spin()
    lus.properties()
    until(lambda: last_dialog(AD.LusrUserProps) is not None)
    p = last_dialog(AD.LusrUserProps)
    t.ok(p is not None, "lusrmgr: anna's Properties")
    if p is not None:
        t.ok(not p.must.isEnabled(), "Properties: must-change greyed without the helper")
        t.ok(not p.lockedout.isEnabled(), "Properties: 'Account is locked out' greyed")
        for m in ("dark", "light"):
            set_mode(m)
            t.ok(grab(p, "lusrmgr-properties-%s.png" % m), "picture: lusrmgr user Properties (%s)" % m)
        set_mode("dark")
        p.disabled.setChecked(True)
        p.submit()
        until(lambda: getattr(p, "warn_dialog", None) is not None)
        w = getattr(p, "warn_dialog", None)
        t.ok(w is not None and w.verdict.level == "red", "disable anna: red warning", (p.err.text(), APP.ctrl.history[-2:]))
        if w is not None:
            w.strip.buttons["go"].click()
        wait_idle()
        t.ok(SB.db()["users"]["anna"]["locked"], "anna disabled through Properties")
    # alice's Properties: disabling greyed
    for i in range(lus.users.topLevelItemCount()):
        if lus.users.topLevelItem(i).text(0) == "alice":
            lus.users.setCurrentItem(lus.users.topLevelItem(i))
    spin()
    for dlg in list(APP.dialogs):
        dlg.close()
    lus.properties()
    until(lambda: last_dialog(AD.LusrUserProps) is not None)
    p = last_dialog(AD.LusrUserProps)
    t.ok(p is not None and not p.disabled.isEnabled(), "alice's Properties: 'Account is disabled' greyed (hard block)")
    if p is not None:
        p.close()


def test_gate():
    os.environ["NFUA_ACCOUNTS_READONLY"] = "1"
    APP.ctrl.refresh()
    until(lambda: APP.ctrl.gate() is not None)
    cp = APP.open_page("manage")
    spin()
    t.ok("Read-only" in page_text(cp), "gate: the reason shown on the page")
    cp.show_page("name", "anna")
    spin()
    b = find(cp, QPushButton, "btn_change")
    t.ok(b is not None and not b.isEnabled(), "gate: shield buttons greyed")
    grab(cp, "read-only-gate-dark.png")
    del os.environ["NFUA_ACCOUNTS_READONLY"]
    APP.ctrl.refresh()
    until(lambda: APP.ctrl.gate() is None)


def test_launch():
    cp = APP.open_page("home")
    cp.nav_link("pcsettings")
    spin()
    log = open(os.environ["NFUA_ACCOUNTS_LAUNCH_LOG"]).read()
    t.ok("settings --page signin" in log, "Make changes to my account in PC settings -> Settings")


def test_with_helper():
    """Stage 2: the real helper on the private bus; group controls wake, Keep Files works."""
    SB.start_helper()
    APP.ctrl.refresh()
    until(lambda: APP.ctrl.helper)
    t.ok(APP.ctrl.helper, "the windows see the helper")
    lus = APP.open_lusrmgr("groups")
    spin()
    t.ok(("newGroup", True) in lus.status()["actions"], "lusrmgr: New Group… awake with the helper")
    lus.new_group()
    until(lambda: last_dialog(AD.GroupDialog) is not None)
    g = last_dialog(AD.GroupDialog)
    g.name.setText("family")
    g.desc.setText("Family members")
    g.added.append("anna")
    g.submit()
    wait_idle()
    t.ok("family" in SB.db()["groups"] and SB.db()["groups"]["family"]["members"] == ["anna"],
         "New Group with a member through the helper", APP.ctrl.history[-1:])
    until(lambda: "family" in lus.status()["groups"])
    for m in ("dark", "light"):
        set_mode(m)
        t.ok(grab(lus, "lusrmgr-groups-helper-%s.png" % m), "picture: lusrmgr Groups with the helper (%s)" % m)
    set_mode("dark")
    for dlg in list(APP.dialogs):
        dlg.close()
    cp = APP.open_page("delete", "max")
    spin()
    keep = find(cp, QPushButton, "btn_keepfiles")
    t.ok(keep is not None and keep.isEnabled(), "Delete: Keep Files awake with the helper")
    t.ok(keep is not None and keep.isDefault(), "with the helper Keep Files is the default button")
    t.ok(find(cp, QPushButton, "btn_leavefiles") is None and find(cp, QLabel, "link_leave") is not None,
         "with the helper: leaving the folder is the small link again")
    for m in ("dark", "light"):
        set_mode(m)
        t.ok(grab(cp, "delete-question-helper-%s.png" % m), "picture: Delete question with Keep Files (%s)" % m)
    set_mode("dark")
    keep.click()
    spin()
    t.eq((cp.page, cp.mode), ("confirm", "keep"), "Keep Files -> confirmation")
    find(cp, QPushButton, "btn_delete").click()
    wait_idle()
    alice_home = SB.db()["users"]["alice"]["home"]
    t.ok("max" not in SB.db()["users"] and os.path.isdir(os.path.join(alice_home, "Desktop", "Max's files")),
         "Keep Files: copied to the desktop, then deleted", APP.ctrl.history[-1:])


def test_small_screen():
    """X5: every window and the bigger dialogs fit a 1366x768 work area at 100 % (minimum size in
    logical px = device px / the desktop scale)."""
    s = APP.look.px(100) / 100.0
    wins = [("User Accounts", APP.cpl),
            ("netplwiz", APP.net), ("lusrmgr", APP.lus)]
    for name, w in wins:
        if w is None:
            continue
        ms = w.minimumSizeHint().expandedTo(w.minimumSize())
        lw, lh = ms.width() / s, ms.height() / s
        t.ok(lw <= 1366 and lh <= 728, "%s: minimum %dx%d fits 1366x728" % (name, lw, lh))
    anna = APP.ctrl.state.user("anna")
    for name, d in (("Delete", AD.DeleteDialog(APP.look, APP.net, APP.ctrl, anna)),
                    ("Picture", AD.PictureDialog(APP.look, APP.net, APP.ctrl, anna))):
        ms = d.sizeHint().expandedTo(d.minimumSizeHint())
        lw, lh = ms.width() / s, ms.height() / s
        t.ok(lw <= 1366 and lh <= 728, "%s dialog: %dx%d fits 1366x728" % (name, lw, lh))
        d.close()


try:
    for fn in (test_home, test_manage, test_create, test_password, test_type_and_blocks, test_target_swap,
               test_delete,
               test_name_picture, test_netplwiz, test_lusrmgr, test_gate, test_launch, test_small_screen, test_with_helper):
        t.section(fn)
    t.ok(APP.ctrl.reads >= 3, "the windows refreshed from AccountsService's signals and changes")
finally:
    for w in APP.windows():
        w.close()
    APP.ctrl.stop()
    SB.stop()
testing.qt_exit(t)
