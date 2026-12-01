#!/usr/bin/env python3
"""Accounts > Sign-in options on a private screen: a PRIVATE system bus (its own dbus-daemon, socket in the
sandbox) with a stand-in AccountsService (tests/fakeaccounts.py), a throwaway LightDM folder. Never the real
AccountsService, the real /etc/lightdm or a real polkit prompt."""
import json
import os
import subprocess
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
fixtures.hook(W, "nfua-lockscreen", {"idle_minutes": 0, "signin_idle_seconds": 60}, command="nfua-lockscreen",
              extra={"installed": "2026-11-16"})
LD = W + "/lightdm"
os.makedirs(LD + "/lightdm.conf.d", exist_ok=True)
fixtures.w(LD + "/lightdm.conf", "[LightDM]\n\n[Seat:*]\n#autologin-user=\n#autologin-session=\n")
fixtures.w(LD + "/lightdm.conf.d/50-local.conf", "# Local settings\n[Seat:*]\nuser-session=xfce\n"
           "# autologin on (2026-11-13, user request)\nautologin-user=%s\nautologin-session=xfce\n" % os.environ.get("USER", "user"))
os.environ["NFUA_SETTINGS_LIGHTDM_DIR"] = LD
sock = W + "/run-sysbus.sock"
bus = subprocess.Popen(["dbus-daemon", "--session", "--nofork", "--nopidfile", "--address=unix:path=" + sock,
                        "--print-address=1"], stdout=subprocess.PIPE, text=True)
addr = bus.stdout.readline().strip()
assert W in addr, addr
os.environ["DBUS_SYSTEM_BUS_ADDRESS"] = addr
acc = subprocess.Popen([sys.executable, os.path.join(HERE, "fakeaccounts.py"), addr], stdout=subprocess.PIPE, text=True)
acc.stdout.readline()
import pwd  # noqa: E402
from PyQt6.QtTest import QTest  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402
import app as appmod  # noqa: E402
import cpitems  # noqa: E402
import look  # noqa: E402
import pages  # noqa: E402
import signin  # noqa: E402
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


def acalls():
    with open(os.environ["NFUA_SETTINGS_CALLS"]) as f:
        return [c for c in f.read().splitlines() if c.startswith("accounts SetAutomaticLogin")]


def pump(ms=100):
    QTest.qWait(ms)


def wait_done(w, ms=5000):
    got = []
    w.done.connect(lambda: got.append(1))
    t = 0
    while not got and t < ms:
        QTest.qWait(50)
        t += 50
    return bool(got)


try:
    check("everything is the sandbox's: LightDM folder and the system bus", signin.lightdm_dir() == LD and
          ("unix:path=" + sock) in os.environ["DBUS_SYSTEM_BUS_ADDRESS"])
    with open(LD + "/lightdm.conf.d/50-local.conf") as f:
        t = f.read()
    with open(LD + "/lightdm.conf.d/50-local.conf", "w") as f:
        f.write("\n".join(("autologin-user=%s" % ME) if ln.startswith("autologin-user=") else ln for ln in t.splitlines()) + "\n")
    eff = signin.effective()
    check("the effective config: on, from the conf.d file (last file wins)", eff["user"] == ME and eff["from"].endswith("50-local.conf"))
    check("AccountsService (stand-in) does not see it", signin.accounts_auto() is False)
    check("the migration command names exactly that file", signin.migration_command() ==
          "sudo sed -i 's/^autologin-/#autologin-/' " + LD + "/lightdm.conf.d/50-local.conf")
    qapp = appmod.make_app()
    win = appmod.SettingsWindow(pages.registry())
    win.resize(1130, 900)
    win.show()
    QTest.qWaitForWindowExposed(win)
    pump(300)
    check("Accounts > Sign-in options opens (--page signin)", win.open_page("signin") and win.current.id == "signin")
    pump(300)
    w = win.widget_for("signin.auto").control
    check("on, with the warning; the migration notice and its command; the switch greyed until then",
          w.switch.isChecked() and w.warn.isVisible() and w.migrate.isVisible() and
          w.command.text() == signin.migration_command() and not w.switch.isEnabled(), w.where.text())
    check("autologin shows local app keyring unlock honesty note",
          w.keyring_note.isVisible() and "local app keyring" in w.keyring_note.text() and "unlocked" in w.keyring_note.text(),
          w.keyring_note.text())
    check("the page names where it is set and what AccountsService says", "50-local.conf" in w.where.text() and
          "AccountsService says: off" in w.where.text(), w.where.text())
    win.grab().save(os.path.join(SHOTS, "signin-migration-dark.png"))
    check("nothing was asked to change", acalls() == [])
    # ---- the user runs the command once (here: the same edit, in the throwaway folder)
    with open(LD + "/lightdm.conf.d/50-local.conf") as f:
        t = f.read()
    with open(LD + "/lightdm.conf.d/50-local.conf", "w") as f:
        f.write("\n".join(("#" + ln) if ln.startswith("autologin-") else ln for ln in t.splitlines()) + "\n")
    w.fill()
    check("after it: off, no notice, the switch usable", not w.switch.isChecked() and not w.migrate.isVisible() and
          w.switch.isEnabled() and not w.warn.isVisible())
    win.grab().save(os.path.join(SHOTS, "signin-off-dark.png"))
    w.switch.click()
    check("on: SetAutomaticLogin(true) through AccountsService", wait_done(w) and acalls() == ["accounts SetAutomaticLogin (True,)"],
          str(acalls()))
    check("lightdm.conf now says so, the page reads it back", signin.effective()["from"] == LD + "/lightdm.conf" and
          w.switch.isChecked() and "takes effect the next time" in w.message.text(), w.message.text())
    win.grab().save(os.path.join(SHOTS, "signin-on-dark.png"))
    open(W + "/accounts.deny", "w").close()
    w.switch.click()
    check("a refused password: said, nothing changed", wait_done(w) and "Not changed" in w.message.text() and
          w.switch.isChecked() and signin.effective()["user"] == ME, w.message.text())
    os.remove(W + "/accounts.deny")
    w.switch.click()
    check("off: SetAutomaticLogin(false)", wait_done(w) and not w.switch.isChecked() and signin.effective()["user"] == "")
    idle = win.widget_for("signin.idle")
    idle.control.setValue(10)
    idle.control.editingFinished.emit()
    pump(100)
    with open(W + "/hooks/nfua-lockscreen.json") as f:
        check("Require sign-in: the lock screen's idle minutes through its --set", json.load(f)["settings"]["idle_minutes"] == 10)
    users = next(i for i in cpitems.shown_items() if i[0] == "users")
    check("Control Panel: User Accounts (netplwiz, userpasswords2) opens this page", users[4][-2:] == ["--page", "signin"] and
          cpitems.by_name("netplwiz")[0] == "users" and cpitems.by_name("userpasswords2")[0] == "users")
    look.stop(qapp)
    os.environ["NFUA_SHELL_THEME"] = "light"
    look.start(qapp, sheet=appmod.SHEET)
    pump(300)
    w.switch.blockSignals(True)
    w.fill()
    win.grab().save(os.path.join(SHOTS, "signin-off-light.png"))
    look.stop(qapp)
    for w2 in QApplication.topLevelWidgets():
        w2.close()
        w2.deleteLater()
finally:
    for p in (acc, bus):
        p.terminate()
        try:
            p.wait(5)
        except subprocess.TimeoutExpired:
            p.kill()
print("signin: %d checks, %s" % (checks, "ALL OK" if not fails else "%d failed" % fails))
QTest.qWait(150)
leave.leave(1 if fails else 0, threads=appmod.page_workers())
