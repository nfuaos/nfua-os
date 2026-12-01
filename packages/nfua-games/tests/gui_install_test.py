"""The install window and its library parts on a hidden 4K screen at 200 % (dark or light, argv[1]):
the "are you sure" page (publisher / Unknown publisher, origin, No default, Esc = No), the password
setting (on by default; stand-in polkit, never a real prompt), the form, progress, Cancel, the
program picker, the done page, run once, adding an unpacked folder, Settings, Uninstall and the
live Games-folder watch. Every setup is a synthetic file acted out by the stand-in tool.
Pictures go to shots/ (not tracked)."""
import os
import sys
import time

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "tests"))
from nfua_games import wire  # noqa: E402,F401
from nfua_common import testing  # noqa: E402

testing.require_harness()
MODE = sys.argv[1] if len(sys.argv) > 1 else "dark"
W = os.environ["W"]
import fixtures  # noqa: E402
import setupkit as K  # noqa: E402

P = fixtures.build(os.path.join(W, "lib-gi"))
fixtures.apply(P)
TOOL = K.wire(P)
HOME = os.path.expanduser("~")
GAMES = os.environ["NFUA_GAMES_DIR"]
DL = os.path.join(HOME, "Downloads")
LOCALF = os.path.join(W, "local-files")
SHOTS = os.path.join(HERE, "shots")
os.makedirs(SHOTS, exist_ok=True)
os.environ["NFUA_TEST_PK"] = "installed=0 result=0"
import hashlib as _hl  # noqa: E402
import io as _io  # noqa: E402
import zipfile as _zf  # noqa: E402
import standin_fixes  # noqa: E402
_b = _io.BytesIO()
with _zf.ZipFile(_b, "w") as _z:
    _z.writestr("dinput8.dll", b"loader")
    _z.writestr("scripts/DeltaDrift.WidescreenFix.asi", b"asi")
FIXZIP = _b.getvalue()
FIXSRV = standin_fixes.start([{"tag_name": "dd", "name": "Delta Drift Widescreen Fix", "html_url": "x",
                               "assets": [{"name": "DeltaDrift.WidescreenFix.zip", "size": len(FIXZIP),
                                           "digest": "sha256:" + _hl.sha256(FIXZIP).hexdigest(),
                                           "browser_download_url": "x"}]}],
                             {"DeltaDrift.WidescreenFix.zip": FIXZIP})
os.environ["NFUA_GAMES_FIXES_API"] = FIXSRV.url

from nfua_common import config, scale  # noqa: E402
from nfua_common.testing.check import Checks  # noqa: E402

scale.qt_scaling_off("nfua-games")
from PyQt6.QtCore import Qt  # noqa: E402
from PyQt6.QtGui import QColor  # noqa: E402
from PyQt6.QtTest import QTest  # noqa: E402
from nfua_games import store  # noqa: E402
from nfua_games.setup import write  # noqa: E402
from nfua_games.ui import app as appmod, installer, look  # noqa: E402

config.merge_write(store.settings_path(), {"theme": MODE})
t = Checks("gui-install-" + MODE)
sh = appmod.Shell(scale_factor=2)
qa = sh.app
win = sh.win
win.worker.sync = True
win.loader.sync = True
sh.show("")


def spin(ms=60):
    end = time.monotonic() + ms / 1000.0
    while time.monotonic() < end:
        qa.processEvents()
        time.sleep(0.005)


def until(cond, secs=30):
    end = time.monotonic() + secs
    while time.monotonic() < end:
        qa.processEvents()
        if cond():
            return True
        time.sleep(0.01)
    return False


def shot(name, w):
    spin(80)
    w.grab().save(os.path.join(SHOTS, "%s-%s.png" % (name, MODE)))


def calls(prog=None):
    return K.calls(P["calls"], prog)


def reset_calls():
    open(P["calls"], "w").close()


def page(dlg):
    return dlg.pages.currentWidget()


spin(300)
E = K.exe


def confirm_known():
    f = K.setup_file(LOCALF, "Alpha Rally", "inno", {"AlphaRally.exe": E(64, "Alpha Rally", pad=300000)},
                     company="Alpha Works")
    dlg = installer.InstallWindow(win.lk, f, parent=win)
    dlg.show()
    spin(150)
    t.eq(page(dlg), dlg.p_confirm, "a setup file opens on the are-you-sure page")
    t.eq(dlg.band.text, "INSTALL THIS PROGRAM?", "warning band")
    t.eq(dlg.c_title.text(), "Do you want to install this program?", "the question")
    t.ok(dlg.c_rows["publisher"].text().startswith("Alpha Works"), "publisher from the file")
    t.ok("not verified" in dlg.c_rows["publisher"].text(), "... said to be unverified")
    t.eq(dlg.c_rows["file"].text(), os.path.basename(f), "file name")
    t.eq(dlg.c_rows["where"].text(), LOCALF, "its folder")
    t.ok(dlg.c_rows["size"].text() != "", "size")
    t.eq(dlg.c_rows["origin"].text(), "From a folder on this PC", "origin: local")
    t.ok(dlg.no_btn.isDefault() and not dlg.yes_btn.isDefault(), "No is the default button")
    t.ok(dlg.no_btn.hasFocus(), "No has the focus")
    t.ok(dlg.c_icon.pixmap() is not None and not dlg.c_icon.pixmap().isNull(), "the program's own icon")
    t.ok("needs one system file" in dlg.c_pass.text(), "password on but no policy: said plainly", dlg.c_pass.text())
    shot("installer-confirm", dlg)
    QTest.keyClick(dlg, Qt.Key.Key_Return)
    spin(100)
    t.ok(not dlg.isVisible(), "Enter = No (closes, nothing done)")
    t.ok(not os.path.exists(os.path.join(GAMES, "Alpha Rally")), "... nothing made")
    dlg = installer.InstallWindow(win.lk, f, parent=win)
    dlg.show()
    spin(100)
    QTest.keyClick(dlg, Qt.Key.Key_Escape)
    spin(100)
    t.ok(not dlg.isVisible() and dlg.result() == 0, "Esc = No")


def confirm_unknown():
    f = K.setup_file(os.path.join(W, "Torrent", "Beta"), "Beta Blast", "nsis", {"BB.exe": E(32, "Beta Blast")})
    dlg = installer.InstallWindow(win.lk, f, parent=win)
    dlg.show()
    spin(150)
    pub = dlg.c_rows["publisher"]
    t.eq(pub.text(), "Unknown publisher", "no maker in the file: Unknown publisher")
    t.ok(look.C["note"].lower() in pub.styleSheet().lower(), "... in yellow")
    t.ok(dlg.c_rows["origin"].text().startswith("From a torrent"), "origin: torrent folder")
    t.ok(look.C["danger"].lower() in dlg.c_rows["origin"].styleSheet().lower(), "... in red")
    t.eq(dlg.band.kind, "danger", "red band for an untrusted source")
    t.ok("sandbox" in dlg.c_text.text(), "says it runs in a sandbox")
    shot("installer-confirm-unknown", dlg)
    dlg.reject()


def password_flow():
    f = K.setup_file(DL, "Gamma Grid", "inno", {"Gamma.exe": E(64, "Gamma Grid")}, company="Gamma Co")
    t.eq(store.settings()["ask_password"], True, "Ask for my password: on by default")
    reset_calls()
    os.environ["NFUA_TEST_PK"] = "installed=1 result=3"
    dlg = installer.InstallWindow(win.lk, f, parent=win)
    dlg.sync = True
    dlg.show()
    spin(100)
    t.ok("password is asked next" in dlg.c_pass.text(), "policy installed: the password is asked next")
    dlg.yes_btn.click()
    spin(100)
    pk = calls("pkcheck")
    t.ok(pk and "io.github.nfuaos.games.install" in pk[-1]["args"] and "--allow-user-interaction" in pk[-1]["args"],
         "Yes asks polkit (its own window)", pk)
    t.eq(page(dlg), dlg.p_confirm, "password window closed: stays on the question")
    t.ok("closed" in dlg.c_status.text() and "Nothing was changed" in dlg.c_status.text(), "... and says so")
    os.environ["NFUA_TEST_PK"] = "installed=1 result=1"
    dlg.yes_btn.click()
    spin(100)
    t.ok("not confirmed" in dlg.c_status.text(), "wrong password: not confirmed")
    t.eq(page(dlg), dlg.p_confirm, "... stays")
    os.environ["NFUA_TEST_PK"] = "installed=1 result=0"
    dlg.yes_btn.click()
    spin(100)
    t.eq(page(dlg), dlg.p_form, "password confirmed: the install page")
    dlg.reject()
    reset_calls()
    os.environ["NFUA_TEST_PK"] = "installed=0 result=0"
    dlg = installer.InstallWindow(win.lk, f, parent=win)
    dlg.sync = True
    dlg.show()
    spin(100)
    dlg.yes_btn.click()
    spin(100)
    t.eq((page(dlg), calls("pkcheck")), (dlg.p_form, []), "no policy yet: confirmation only, polkit not asked")
    dlg.reject()
    config.merge_write(store.settings_path(), {"ask_password": False})
    os.environ["NFUA_TEST_PK"] = "installed=1 result=1"
    dlg = installer.InstallWindow(win.lk, f, parent=win)
    dlg.sync = True
    dlg.show()
    spin(100)
    t.eq(dlg.c_pass.text(), "", "setting off: no password line")
    dlg.yes_btn.click()
    spin(100)
    t.eq((page(dlg), calls("pkcheck")), (dlg.p_form, []), "setting off: confirmation only")
    dlg.reject()
    config.merge_write(store.settings_path(), {"ask_password": True})
    os.environ["NFUA_TEST_PK"] = "installed=0 result=0"


def full_install():
    reset_calls()
    f = K.setup_file(DL, "Delta Drift", "gog", {
        "DeltaDrift.exe": E(32, "Delta Drift", pad=600000), "DeltaConfig.exe": E(32, "Delta Drift Config"),
        "unins000.exe": E(32, pad=900000)})
    dlg = win.open_installer(f)              # through the library window (its signals wired)
    got = []
    dlg.game_ready.connect(got.append)
    spin(100)
    dlg.yes_btn.click()
    spin(100)
    t.eq(page(dlg), dlg.p_form, "Yes: the install page")
    t.eq(dlg.f_name.text(), "Delta Drift", "name from the file")
    t.eq(dlg.f_folder.text(), os.path.join(GAMES, "Delta Drift"), "folder ~/Games/<Name>")
    t.eq(dlg.f_tool.currentText(), "GE-Proton10-99", "newest GE-Proton chosen")
    t.ok(dlg.f_sandbox.isChecked(), "from Downloads: sandbox ticked")
    t.ok(dlg.f_quiet.isVisible() and dlg.f_quiet.isChecked(), "GOG: quiet setup offered and ticked")
    t.ok(dlg.f_desktop.isChecked() and dlg.f_menu.isChecked(), "shortcuts ticked")
    dlg.f_name.setText("Delta Drift GOTY")
    dlg._name_edited("Delta Drift GOTY")
    t.eq(dlg.f_folder.text(), os.path.join(GAMES, "Delta Drift GOTY"), "the folder follows the name")
    dlg.f_name.setText("Delta Drift")
    dlg._name_edited("Delta Drift")
    dlg.f_desktop.setChecked(False)
    shot("installer-form", dlg)
    dlg.f_ok.click()
    t.ok(until(lambda: page(dlg) is dlg.p_progress), "Install: the progress page")
    t.ok(until(lambda: "Step" in dlg.r_step.text(), 15), "step n of m shown", dlg.r_step.text())
    shot("installer-progress", dlg)
    t.ok(until(lambda: page(dlg) is dlg.p_pick, 60), "the setup ends: which program starts the game?")
    names = [dlg.k_list.item(i).text().split("\n")[0] for i in range(dlg.k_list.count())]
    t.eq(names[0], "DeltaDrift.exe", "the game first", names)
    t.ok("unins000.exe" not in names, "no uninstaller offered", names)
    t.ok(dlg.k_list.item(0).icon() is not None and not dlg.k_list.item(0).icon().isNull(), "with the program's icon")
    shot("installer-pick", dlg)
    bw = calls("bwrap")
    t.ok(len(bw) == 2, "it ran in the sandbox (prefix + setup)")
    dlg.k_ok.click()
    spin(200)
    t.eq(page(dlg), dlg.p_done, "Finish: the done page")
    t.eq(dlg.d_head.text(), "DELTA DRIFT IS READY", "... ready")
    t.ok(dlg.d_play.isVisible() and dlg.d_show.isVisible(), "... Play and Show in the library")
    t.eq(dlg.d_more.text(), "Shortcuts: Start menu (Games).", "... the shortcuts made")
    t.eq(got, ["local:delta-drift"], "the window is told: the game is ready")
    t.ok(dlg.fix_card.isVisible(), "the widescreen / 4K fix card is offered")
    t.ok(not dlg.x_list.isVisible() and not dlg.x_add.isVisible(), "... nothing looked up before a click")
    shot("installer-done", dlg)
    dlg.sync = True
    dlg.x_look.click()
    spin(150)
    t.eq(dlg.x_list.count(), 1, "Look for a fix: the match is listed")
    t.ok("sha256" in dlg.x_list.item(0).text(), "... with its published checksum", dlg.x_list.item(0).text())
    t.ok(dlg.x_add.isVisible(), "... Download and add offered")
    brand = [w for w in ("ThirteenAG", "GitHub", "PCGamingWiki", "PCGaming")
             if w in dlg.x_status.text() or w in dlg.x_wiki.text().replace("&", "")]
    t.eq(brand, [], "the fix card names no third-party project or site", (dlg.x_status.text(), dlg.x_wiki.text()))
    shot("installer-fix", dlg)
    dlg.x_add.click()
    spin(150)
    t.ok(dlg.x_status.text().startswith("Added: 2 files") and "dinput8.dll" in dlg.x_status.text(),
         "added, the loader named", dlg.x_status.text())
    t.ok(os.path.isfile(os.path.join(GAMES, "Delta Drift", "game", "dinput8.dll")), "... the file is there")
    rec = write.read_record(os.path.join(GAMES, "Delta Drift"))
    t.eq(rec["state"], "done", "record done")
    t.ok(until(lambda: "local:delta-drift" in [g["id"] for g in win.lib["games"]], 10), "the library lists it at once")
    t.eq(win.grid.current, "local:delta-drift", "... and selects it")
    dlg.d_close.click()


def cancel_and_fail():
    pidfile = os.path.join(W, "gi.pids")
    f = K.setup_file(LOCALF, "Epsilon Ops", "inno", {"Eps.exe": E(64, "Epsilon Ops")}, company="E",
                     sleep=30, pidfile=pidfile)
    dlg = installer.InstallWindow(win.lk, f, parent=win)
    dlg.show()
    spin(100)
    dlg.yes_btn.click()
    spin(100)
    dlg.f_ok.click()
    t.ok(until(lambda: "working" in dlg.r_last.text(), 30), "the setup's lines arrive")
    t.ok(os.path.isdir(os.path.join(GAMES, "Epsilon Ops")), "its folder exists meanwhile")
    dlg.r_cancel.click()
    t.ok(until(lambda: page(dlg) is dlg.p_done, 30), "Cancel: the end page")
    t.eq(dlg.d_head.text(), "CANCELLED", "... cancelled")
    t.ok(not os.path.exists(os.path.join(GAMES, "Epsilon Ops")), "... the folder is removed")
    shot("installer-cancelled", dlg)
    dlg.d_close.click()
    f = K.setup_file(LOCALF, "Zeta Zone", "nsis", {"Z.exe": E(64, "Zeta")}, company="Z", exit=2)
    dlg = installer.InstallWindow(win.lk, f, parent=win)
    dlg.show()
    spin(100)
    dlg.yes_btn.click()
    spin(100)
    dlg.f_ok.click()
    t.ok(until(lambda: page(dlg) is dlg.p_done, 60), "a failing setup: the end page")
    t.eq(dlg.d_head.text(), "THE SETUP DID NOT FINISH", "... did not finish")
    t.ok("code 2" in dlg.d_text.text(), "... and why", dlg.d_text.text())
    t.ok(dlg.d_log.isVisible() and "setup: done" in dlg.d_log.toPlainText(), "... with the programs' lines")
    t.ok(not os.path.exists(os.path.join(GAMES, "Zeta Zone")), "... nothing kept")
    shot("installer-failed", dlg)
    dlg.d_close.click()


def pick_cancel():
    f = K.setup_file(LOCALF, "Eta Escape", "inno", {"Eta.exe": E(64, "Eta Escape")}, company="Eta")
    dlg = installer.InstallWindow(win.lk, f, parent=win)
    dlg.show()
    spin(100)
    dlg.yes_btn.click()
    spin(100)
    dlg.f_ok.click()
    t.ok(until(lambda: page(dlg) is dlg.p_pick, 60), "picker reached")
    t.ok(os.path.isdir(os.path.join(GAMES, "Eta Escape")), "installed files there")
    dlg.k_cancel.click()
    spin(100)
    t.ok(not dlg.isVisible() and not os.path.exists(os.path.join(GAMES, "Eta Escape")),
         "Cancel on the picker removes what was installed")


def run_once():
    reset_calls()
    tool_dir = os.path.join(W, "DDU tool")
    from standin_setup import make_files
    make_files(tool_dir, {"ddu.exe": E(32, "Display Driver Tool")})
    dlg = installer.InstallWindow(win.lk, os.path.join(tool_dir, "ddu.exe"), mode="run-once", parent=win)
    dlg.show()
    spin(100)
    t.eq(dlg.band.text, "RUN THIS PROGRAM?", "run once: its own question")
    t.eq(dlg.c_title.text(), "Do you want to run this program once?", "... wording")
    dlg.yes_btn.click()
    t.ok(until(lambda: page(dlg) is dlg.p_done, 60), "run once: straight to the run, then the end page")
    t.eq(dlg.d_head.text(), "DDU.EXE HAS CLOSED", "... closed")
    t.ok("Nothing was kept" in dlg.d_text.text(), "... nothing kept")
    t.eq([c["args"][1] for c in calls("proton")][-1], os.path.join(tool_dir, "ddu.exe"), "the program ran")
    t.eq(os.listdir(os.path.join(HOME, ".cache", "nfua", "games", "run-once")), [], "temporary prefix removed")
    shot("installer-ran", dlg)
    dlg.d_close.click()


def add_folder():
    folder = os.path.join(W, "Theta Tactics")
    from standin_setup import make_files
    make_files(folder, {"ThetaTactics.exe": E(32, "Theta Tactics", pad=200000), "Launcher.exe": E(32, "Launcher"),
                        "unins000.exe": E(32)})
    dlg = installer.InstallWindow(win.lk, folder=folder, parent=win)
    dlg.show()
    spin(150)
    t.eq(page(dlg), dlg.p_pick, "an unpacked folder: which program starts it, first")
    t.eq(dlg.k_list.item(0).text().split("\n")[0], "ThetaTactics.exe", "the game first")
    t.eq(dlg.k_ok.text(), "&Next", "... Next")
    shot("installer-folder", dlg)
    dlg.k_ok.click()
    spin(150)
    t.eq((page(dlg), dlg.mode), (dlg.p_confirm, "add"), "then the question (add)")
    t.eq(dlg.band.text, "ADD THIS PROGRAM?", "... its wording")
    dlg.yes_btn.click()
    spin(100)
    t.ok(not dlg.f_quiet.isVisible() and dlg.f_ok.text() == "&Add", "form: Add, no quiet box")
    dlg.f_ok.click()
    t.ok(until(lambda: page(dlg) is dlg.p_done, 60), "added")
    t.eq(dlg.d_head.text(), "THETA TACTICS IS READY", "... ready")
    text = open(os.path.join(GAMES, "Theta Tactics", "launch.sh")).read()
    t.ok(os.path.join(folder, "ThetaTactics.exe") in text, "launch.sh starts it where it is")
    dlg.d_close.click()


def settings():
    os.environ["NFUA_TEST_PK"] = "installed=0 result=0"
    dlg = win.open_settings()
    spin(150)
    t.ok(dlg.pw.isChecked(), "Settings: the password box is ticked")
    t.ok("needs one system file" in dlg.pw_state.text(), "... needs one system file (not installed)")
    t.ok(dlg.pw_help.isVisible(), "... with How to install it")
    dlg.pw_help.click()
    spin(50)
    t.ok("Install the Game Library password check" in dlg.help_text.text() and "/usr/share/polkit-1/actions"
         in dlg.help_text.text(), "... names the Desktop launcher and the file")
    spin(80)
    t.ok(dlg.help_text.height() >= dlg.help_text.heightForWidth(dlg.help_text.width()) - 2,
         "... shown whole (the dialog grows with it)", (dlg.help_text.height(),
                                                        dlg.help_text.heightForWidth(dlg.help_text.width())))
    shot("settings-password", dlg)
    dlg.pw.setChecked(False)
    spin(50)
    t.eq(store.settings()["ask_password"], False, "switching it off is stored")
    t.ok(dlg.pw_state.text().startswith("Off") and not dlg.pw_help.isVisible(), "... and shown")
    dlg.pw.setChecked(True)
    spin(50)
    os.environ["NFUA_TEST_PK"] = "installed=1 result=0"
    dlg.show_state()
    t.ok(dlg.pw_state.text().startswith("On: your password") and not dlg.pw_help.isVisible(),
         "with the system file: on, nothing to install")
    os.environ["NFUA_TEST_PK"] = "installed=0 result=0"
    dlg.accept()


def library_parts():
    win.reload()
    spin(200)
    win.remove_fix("local:delta-drift")
    spin(200)
    t.eq(write.read_record(os.path.join(GAMES, "Delta Drift"))["fixes"], [], "Remove the widescreen fix (menu)")
    t.ok(not os.path.exists(os.path.join(GAMES, "Delta Drift", "game", "dinput8.dll")), "... its files are gone")
    t.ok(win.add_btn.isVisible() and win.add_btn.menu() is not None, "Add a game... button with a menu")
    t.eq([a.text() for a in win.add_btn.menu().actions()], ["From a &setup file or program...",
                                                            "From an &unpacked game folder..."], "... two ways")
    win.reload()
    spin(200)
    win.select_game("local:delta-drift")
    spin(150)
    t.ok(win.panel.uninstall_btn.isVisible(), "a Games-folder game: Uninstall shown")
    t.ok("trash" in win.panel.uninstall_btn.toolTip(), "... it goes to the trash")
    win.select_game("steam:100")
    spin(100)
    t.ok("Steam" in win.panel.uninstall_btn.toolTip(), "a Steam game keeps Steam's own uninstall")
    dlg = win.uninstall_local("local:delta-drift")
    spin(150)
    t.ok(dlg is not None and dlg.no_btn.isDefault(), "Uninstall asks first, No is the default")
    t.ok(os.path.join(GAMES, "Delta Drift") in dlg.items.text(), "... lists the folder")
    shot("uninstall", dlg)
    dlg.reject()
    spin(100)
    t.ok(os.path.isdir(os.path.join(GAMES, "Delta Drift")), "No: nothing moved")
    dlg = win.uninstall_local("local:delta-drift")
    spin(100)
    dlg.yes_btn.click()
    spin(300)
    t.ok(not os.path.exists(os.path.join(GAMES, "Delta Drift")), "Yes: the folder went to the trash")
    t.ok(until(lambda: "local:delta-drift" not in [g["id"] for g in win.lib["games"]], 10), "... gone from the library")
    t.ok("trash" in win.toast.text(), "... and a note says where", win.toast.text())
    # live watch: a game folder appears without pressing anything
    g = os.path.join(GAMES, "Iota Island")
    os.makedirs(os.path.join(g, "prefix", "pfx", "drive_c"), exist_ok=True)
    with open(os.path.join(g, "launch.sh"), "w") as fh:
        fh.write("#!/bin/sh\nexec proton run Iota.exe\n")
    t.ok(until(lambda: "local:iota-island" in [x["id"] for x in win.lib["games"]], 15),
         "a game made in the Games folder shows up by itself")


def chooser():
    from nfua_games.setup import choices
    f = K.setup_file(DL, "Lambda Land", "inno", {"Lambda.exe": E(64, "Lambda Land")}, company="Lambda")
    dlg = installer.InstallWindow(win.lk, f, parent=win, choose=True)
    dlg.show()
    spin(150)
    t.eq(page(dlg), dlg.p_choose, "a double-click asks what to do first")
    t.eq((dlg.h_game.text(), dlg.h_once.text()), ("&Install as a game", "&Run once"), "Install as a game / Run once")
    t.eq(dlg.h_file.text(), os.path.basename(f), "... names the file")
    t.ok("Inno" in dlg.h_info.text(), "... and its kind", dlg.h_info.text())
    t.ok(not dlg.h_always.isChecked(), "Always is not ticked")
    shot("installer-choose", dlg)
    QTest.keyClick(dlg, Qt.Key.Key_Escape)
    spin(80)
    t.ok(not dlg.isVisible(), "Esc on the question = nothing")
    dlg = installer.InstallWindow(win.lk, f, parent=win, choose=True)
    dlg.show()
    spin(100)
    dlg.h_game.click()
    spin(100)
    t.eq((page(dlg), dlg.mode), (dlg.p_confirm, "install"), "Install as a game: the are-you-sure page")
    t.eq(choices.get(f), None, "not remembered without Always")
    dlg.reject()
    dlg = installer.InstallWindow(win.lk, f, parent=win, choose=True)
    dlg.show()
    spin(100)
    dlg.h_always.setChecked(True)
    dlg.h_once.click()
    spin(100)
    t.eq((page(dlg), dlg.mode), (dlg.p_confirm, "run-once"), "Run once: the are-you-sure page (run once)")
    t.eq(choices.get(f), "run-once", "Always: remembered for this file")
    dlg.reject()
    dlg = installer.InstallWindow(win.lk, f, parent=win, choose=True)
    dlg.show()
    spin(100)
    t.eq((page(dlg), dlg.mode), (dlg.p_confirm, "run-once"), "next time: straight to the confirmation (never skipped)")
    dlg.reject()
    with open(f, "ab") as fh:
        fh.write(b"\0")
    os.utime(f, (time.time() + 5, time.time() + 5))
    dlg = installer.InstallWindow(win.lk, f, parent=win, choose=True)
    dlg.show()
    spin(100)
    t.eq(page(dlg), dlg.p_choose, "the file changed: asked again")
    dlg.reject()
    prog = os.path.join(W, "Mu Tool")
    from standin_setup import make_files
    make_files(prog, {"mu.exe": E(64, "Mu Tool")})
    dlg = installer.InstallWindow(win.lk, os.path.join(prog, "mu.exe"), parent=win, choose=True)
    dlg.show()
    spin(100)
    t.eq(dlg.h_game.text(), "&Add as a game", "a plain program: Add as a game")
    dlg.reject()
    choices.remember(os.path.join(prog, "mu.exe"), "install")
    sd = win.open_settings()
    spin(100)
    n = choices.count()
    t.ok(n >= 1 and sd.forget_btn.isEnabled() and "(%d)" % n in sd.forget_btn.text(),
         "Settings: Forget what to do with files (n)", sd.forget_btn.text())
    sd.forget_btn.click()
    spin(50)
    t.eq(choices.count(), 0, "... forgets them")
    t.ok(not sd.forget_btn.isEnabled(), "... then nothing to forget")
    sd.accept()


def open_command():
    import signal
    import subprocess
    f = K.setup_file(LOCALF, "Nu Nights", "inno", {"Nu.exe": E(64, "Nu")}, company="Nu")
    run_py = os.path.join(HERE, "run.py")
    p = subprocess.Popen([sys.executable, run_py, f], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    time.sleep(4)
    t.eq(p.poll(), None, "nfua-games FILE (a double-click) opens the install window and waits for the user")
    p.send_signal(signal.SIGTERM)
    try:
        p.wait(15)
    except subprocess.TimeoutExpired:
        p.kill()
    t.eq(p.returncode, 0, "... SIGTERM closes it cleanly")
    t.ok(not os.path.exists(os.path.join(GAMES, "Nu Nights")), "... nothing made")


def colours_ok():
    dlg = installer.InstallWindow(win.lk, K.setup_file(LOCALF, "Kappa", "inno", {"K.exe": E(64, "Kappa")},
                                                       company="K"), parent=win)
    dlg.show()
    spin(150)
    img = dlg.band.grab().toImage()
    edge = QColor(img.pixelColor(1, img.height() // 2))
    want = QColor(look.C["note"])
    t.ok(abs(edge.red() - want.red()) < 12 and abs(edge.green() - want.green()) < 12, "band edge in the warning colour",
         (edge.name(), want.name()))
    t.ok(dlg.width() <= win.lk.px(900), "a compact window")
    dlg.reject()


for fn in (confirm_known, confirm_unknown, password_flow, full_install, cancel_and_fail, pick_cancel, run_once,
           add_folder, settings, chooser, open_command, library_parts, colours_ok):
    t.section(fn)
from nfua_common.qt import leave  # noqa: E402
leave.leave(t.finish())                # never takes Qt apart at exit (QProcess / dialogs still parented)
