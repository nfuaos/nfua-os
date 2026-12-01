#!/usr/bin/env python3
"""Accounts > Your info, Family & other users, Sign-in options (with nfua-accounts) on a private screen, against a
stand-in nfua-accounts (tests/fakeaccountsapp.py), a sandbox copy of its autologin.py and a throwaway LightDM
folder. Never the real nfua-accounts, AccountsService or /etc/lightdm."""
import os
import pwd
import sys

W = os.environ.get("W", "")
assert W and os.environ["HOME"].startswith(W + "/"), "sandbox HOME required (use tests/all.sh)"
assert os.environ.get("DISPLAY") not in (None, "", ":0", ":0.0"), "never on the real screen"
HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)
os.environ["NFUA_SETTINGS_ROOT"] = W + "/root"
os.environ["PATH"] = W + "/bin:" + os.environ["PATH"]
import fixtures  # noqa: E402
fixtures.seed(W)
os.environ.update(fixtures.seed_storage(W))
fixtures.seed_control(W)
os.environ.update(fixtures.seed_accounts_app(W))
fixtures.hook(W, "nfua-lockscreen", {"idle_minutes": 0}, command="nfua-lockscreen", extra={"installed": "2026-11-16"})
from PyQt6.QtTest import QTest  # noqa: E402
from PyQt6.QtWidgets import QApplication, QPushButton  # noqa: E402
import accounts  # noqa: E402
import app as appmod  # noqa: E402
import cpitems  # noqa: E402
import look  # noqa: E402
import pages  # noqa: E402
import pagelist  # noqa: E402
import store  # noqa: E402
from nfua_common.qt import leave  # noqa: E402

ME = pwd.getpwuid(os.getuid()).pw_name
SHOTS = os.path.join(ROOT, "shots")
os.makedirs(SHOTS, exist_ok=True)
fails, checks = 0, 0


def check(name, cond, extra=""):
    global fails, checks
    checks += 1
    if not cond:
        fails += 1
        print("FAIL", name, extra)


def calls():
    with open(os.environ["NFUA_SETTINGS_CALLS"]) as f:
        return [c for c in f.read().splitlines() if c.startswith("nfua-accounts") and "--list" not in c]


def pump(ms=100):
    QTest.qWait(ms)


def wait_for(sig, ms=5000):
    got = []
    sig.connect(lambda *a: got.append(1))
    t = 0
    while not got and t < ms:
        QTest.qWait(50)
        t += 50
    return bool(got)


spawned = []
real_spawn = store.spawn
store.spawn = lambda cmd: spawned.append(list(cmd)) or True
B = W + "/bin/"
check("the sandbox's nfua-accounts and autologin.py", accounts.tool() == B + "nfua-accounts" and
      accounts.autologin().__file__.startswith(W + "/"))
qapp = appmod.make_app()
win = appmod.SettingsWindow(pages.registry())
win.resize(1130, 900)
win.show()
QTest.qWaitForWindowExposed(win)
pump(200)
check("Accounts > Your info opens (also as 'accounts')", win.open_page("accounts") and win.current.id == "yourinfo")
pump(200)
yi = win.widget_for("accounts.yourinfo").control
texts = [l.text() for l in yi.findChildren(__import__("PyQt6.QtWidgets").QtWidgets.QLabel)]
check("Your info: name, Local account, Administrator", ME in texts and "Local account" in texts and "Administrator" in texts,
      str(texts))
win.grab().save(os.path.join(SHOTS, "accounts-yourinfo-dark.png"))
yi.findChild(QPushButton, "browse").click()
check("Browse for one: nfua-accounts --dialog picture, then the list is read again", wait_for(yi.refreshed) and
      calls()[-1] == "nfua-accounts --dialog picture", str(calls()))
yi.findChild(QPushButton, "link").click()
check("Manage my accounts opens nfua-accounts", spawned[-1] == [B + "nfua-accounts"], str(spawned))
win.open_page("otherusers")
pump(200)
ou = win.widget_for("accounts.otherusers").control
check("Family & other users: the other people, no system accounts, not me", list(ou.rows) == ["alice"])
win.grab().save(os.path.join(SHOTS, "accounts-otherusers-dark.png"))
for btn, want in (("adduser", "--dialog add"), ("type-alice", "--dialog type alice"), ("remove-alice", "--dialog remove alice")):
    ou = win.widget_for("accounts.otherusers").control
    ou.findChild(QPushButton, btn).click()
    check("%s -> nfua-accounts %s" % (btn, want), wait_for(ou.refreshed) and calls()[-1] == "nfua-accounts " + want, str(calls()[-1:]))
# ---- sign-in options with nfua-accounts
win.open_page("signin")
pump(300)
check("Sign-in options: Password Change starts the password box", win.widget_for("signin.password") is not None)
win.widget_for("signin.password").control.click()
pump(100)
check("... nfua-accounts --dialog password", spawned[-1] == [B + "nfua-accounts", "--dialog", "password"], str(spawned[-1:]))
sw = win.widget_for("signin.auto").control
check("automatic sign-in off, read through nfua-accounts' autologin module", not sw.switch.isChecked() and
      "no automatic sign-in" in sw.where.text() and sw.switch.isEnabled(), sw.where.text())
check("autologin shows local app keyring unlock honesty note",
      sw.keyring_note.isVisible() and "local app keyring" in sw.keyring_note.text() and "unlocked" in sw.keyring_note.text(),
      sw.keyring_note.text())
sw.switch.click()
check("on: nfua-accounts --autologin on ME --yes, the page reads it back",
      wait_for(sw.done) and calls()[-1] == "nfua-accounts --autologin on %s --yes" % ME and sw.switch.isChecked(), str(calls()[-1:]))
win.grab().save(os.path.join(SHOTS, "accounts-signin-on-dark.png"))
open(W + "/accounts.deny", "w").close()
sw.switch.click()
check("refused: its reason is shown, nothing changed", wait_for(sw.done) and "password was not given" in sw.message.text() and
      sw.switch.isChecked(), sw.message.text())
os.remove(W + "/accounts.deny")
sw.switch.click()
check("off: nfua-accounts --autologin off --yes", wait_for(sw.done) and calls()[-1] == "nfua-accounts --autologin off --yes" and
      not sw.switch.isChecked())
# ---- Control Panel and the names Computer Management looks for
users = next(i for i in cpitems.shown_items() if i[0] == "users")
check("Control Panel > User Accounts opens nfua-accounts; tasks Change account type / Remove = --page manage",
      users[4] == [B + "nfua-accounts"] and [c for t, c in users[5][:2]] == [[B + "nfua-accounts", "--page", "manage"]] * 2,
      str(users[4:6]))
check("Control Panel category User Accounts", any(c[0] == "users" for c in cpitems.shown_categories()))
names = set()
for e in pagelist.entries(pages.registry()):
    names.add(e["name"])
    names.update(e.get("aliases") or [])
check("Computer Management finds an accounts page (accounts / yourinfo / otherusers / signinoptions)",
      {"accounts", "yourinfo", "otherusers", "signinoptions", "sign-in-options"} <= names)
look.stop(qapp)
os.environ["NFUA_SHELL_THEME"] = "light"
look.start(qapp, sheet=appmod.SHEET)
pump(300)
win.open_page("yourinfo")
pump(300)
win.grab().save(os.path.join(SHOTS, "accounts-yourinfo-light.png"))
win.open_page("otherusers")
pump(300)
win.grab().save(os.path.join(SHOTS, "accounts-otherusers-light.png"))
look.stop(qapp)
store.spawn = real_spawn
for w2 in QApplication.topLevelWidgets():
    w2.close()
    w2.deleteLater()
print("accounts: %d checks, %s" % (checks, "ALL OK" if not fails else "%d failed" % fails))
QTest.qWait(150)
leave.leave(1 if fails else 0, threads=appmod.page_workers())
