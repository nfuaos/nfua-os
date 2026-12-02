"""The Welcome window on a private hidden 4K screen at scale 2 (run through nfua_hidden), in a
fenced fake world with stand-ins: the three steps, live preview of mode and accent, What Finish
will do, Finish and its result page, Skip this step / Skip setup, Esc never closes, the
Claude-session preview, missing Studio / App Installer. Screenshots in shots/<name>-<dark|light>.png.

    gui_test.py dark|light
Never touches :0, the real home, the real keyboard or the real look."""
import os
import sys
import time

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "tests"))
d = os.environ.get("DISPLAY", "")
if d in ("", ":0", ":0.0"):
    sys.exit("FAIL not on a hidden screen (DISPLAY=%r)" % d)
PASS = sys.argv[1] if len(sys.argv) > 1 else "dark"
OTHER = "light" if PASS == "dark" else "dark"
os.environ["NFUA_SHELL_THEME"] = PASS

from nfua_welcome import wire   # noqa: E402,F401
from nfua_common import automation, scale, testing   # noqa: E402

testing.require_harness()
import world   # noqa: E402

world.check_harness()
BEFORE = world.fingerprint()
for k in automation.keys():
    del os.environ[k]
W1 = world.World(xkb={"model": "pc105", "layout": "us", "variant": "", "options": "compose:menu"},
                 studio={"presets": ["NFUA default", "Night"],
                         "parts": {"mode": {"apps": PASS, "shell": PASS},
                                   "frames": {"accent_color": "#0078d7", "accent_border": False},
                                   "taskbar": {"accent": False}}, "applied": []}).apply()
world.clear_home_state()
scale.qt_scaling_off("nfua-welcome")

from PyQt6.QtCore import QEventLoop, Qt, QTimer   # noqa: E402
from PyQt6.QtTest import QTest   # noqa: E402
from PyQt6.QtWidgets import QApplication, QMessageBox   # noqa: E402

from nfua_common.testing.check import Checks   # noqa: E402
from nfua_common.testing import hidden   # noqa: E402
from nfua_welcome import marker   # noqa: E402
from nfua_welcome.ui import app as appmod, look   # noqa: E402

t = Checks("gui-" + PASS)
SHOTS = os.path.join(HERE, "shots")
os.makedirs(SHOTS, exist_ok=True)


def spin(ms=50):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def until(cond, seconds=15.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if cond():
            return True
        spin(50)
    return bool(cond())


def shot(name, wid=None):
    spin(300)
    p = os.path.join(SHOTS, "%s-%s.png" % (name, PASS))
    hidden.shot(p, int((wid or win).winId()))
    return p


class Answers:
    """Answers every message box: Yes when self.yes, else No / OK; keeps the texts."""

    def __init__(self):
        self.yes, self.seen = True, []
        self.timer = QTimer()
        self.timer.timeout.connect(self.tick)
        self.timer.start(100)

    def tick(self):
        m = QApplication.activeModalWidget()
        if isinstance(m, QMessageBox) and m.isVisible():
            self.seen.append(m.text())
            b = m.button(QMessageBox.StandardButton.Yes if self.yes else QMessageBox.StandardButton.No) \
                or m.button(QMessageBox.StandardButton.Ok)
            if b:
                b.click()


def changing(w):
    """The stand-in calls that would change something (reads left out)."""
    return [c for c in w.calls() if (c["prog"] == "xfconf-query" and "-lv" not in c["args"]) or c["prog"] in ("localectl", "locale1")
            or (c["prog"] == "setxkbmap" and "-query" not in c["args"]) or "--page" in c["args"]
            or "--set" in c["args"]
            or ("--apply-preset" in c["args"] and "--plan" not in c["args"])]


def new_window(first=True):
    global win
    a, w = appmod.build(first_sign_in=first)
    w.showFullScreen()
    win = w
    until(lambda: w.painted and all(w.ready.values()), 30)
    return a, w


app, win = new_window()
ans = Answers()
s = 2
t.ok(win.painted and all(win.ready.values()), "the window is painted and all three steps are read")
g = win.geometry()
t.eq((g.width(), g.height()), (3840, 2160), "full screen on the 4K screen")
t.ok(win.windowFlags() & Qt.WindowType.FramelessWindowHint, "no frame (a first-setup screen)")
t.eq(win.title.fontInfo().pixelSize(), 24 * s, "the heading is 24 px at scale 1, %d px at scale 2" % (24 * s))
t.eq(win.next_btn.parentWidget().height() >= 40 * s, True, "the bottom bar is sized for scale 2")
t.eq(win.pages.parentWidget().width(), 780 * s, "the content column is 780 px x 2")
t.eq(win.card.width(), 860 * s, "the centered onboarding card is 860 px x 2")
t.eq(win.status()["theme"], PASS, "the window follows the shell's %s mode" % PASS)
t.eq(marker.read()["how"], "shown", "the marker is written the moment the window shows (shows once)")
t.eq(win.status()["step"], "keyboard", "when online it auto-skips Internet and starts on Keyboard")
t.ok(win.status()["network"]["auto_skipped"] and not win.status()["network"]["offline_banner"],
     "online: Internet step auto-skipped and no offline banner")
t.ok(not win.back_btn.isEnabled(), "Back is off on the first visible step")
vis_steps = [lb for lb in win.step_labels if lb.isVisible()]
t.ok(vis_steps and "stepOn" == vis_steps[0].objectName(), "the step bar marks the first visible step")
QTest.keyClick(win, Qt.Key.Key_Escape)
spin(200)
t.ok(win.isVisible(), "Esc never closes Welcome")
shot("1-keyboard")

# ---------------------------------------------------------------- step 1
t.eq(win.kb_rows(), [("us", "")], "the session's layout is listed")
win.kb_search.setText("ukrain")
spin(100)
vis = [win.kb_all.item(i).text() for i in range(win.kb_all.count()) if not win.kb_all.item(i).isHidden()]
t.eq(vis, ["Ukrainian", "Ukrainian (phonetic)"], "searching shows the layout and its variants")
win.kb_add()
t.eq(win.kb_rows(), [("us", ""), ("ua", "")], "Add puts Ukrainian second")
win.kb_add()
t.eq(len(win.kb_rows()), 2, "the same layout is not added twice")
win.kb_switch.setCurrentIndex(win.kb_switch.findData("grp:alt_shift_toggle"))
t.ok(win.kb_switch.isEnabled() and not win.kb_note.isVisible() and not win.kb_info_btn.isVisible(),
     "no other switcher: the switch key can be chosen and info icon hidden")
win.kb_test.setText("hello")
t.eq(win.kb_test.text(), "hello", "live keyboard test box works")
win.kb_system.setChecked(True)
spin(50)
t.ok(win.kb_system_note.isVisible(), "the system default tick shows its red note")
shot("1-keyboard-filled")
win.kb_system.setChecked(False)
win.next()
t.eq(win.status()["step"], "look", "Next goes to Look")

# ---------------------------------------------------------------- step 2
t.ok(win.tiles[PASS].isChecked() and not win.tiles[OTHER].isChecked(), "the current mode's tile is ticked")
t.ok(any(sw.isChecked() and sw.colour == "#0078d7" for sw in win.swatches), "the current accent is ticked")
t.eq(sorted(win.style_cards), ["classic", "modern"], "only Classic Desktop and Modern Centered cards exist (no dock)")
t.ok("Classic 2-column Start menu" in win.style_cards["classic"].sub_
     and "Modern Grid Start menu" in win.style_cards["modern"].sub_,
     "R36: style card subtitles clearly reflect paired Start menu layouts",
     (win.style_cards["classic"].sub_, win.style_cards["modern"].sub_))
t.ok("Personalisation" in win.style_cards["classic"].toolTip()
     and "Personalisation" in win.style_cards["modern"].toolTip()
     and "Personalisation" in win.desktop_style_hint.text(),
     "R36: tooltips and hint explain mix & match in Settings -> Personalisation -> Start")
t.ok(win.style_cards["classic"].grab().toImage() != win.style_cards["modern"].grab().toImage(),
     "R36: Classic Desktop and Modern Centered cards render distinct desktop + Start menu previews")
t.ok(not hasattr(win, "preset") and not win.look_note.isVisible(), "Studio preset dropdown and helper text removed")
t.ok(win.folder_tiles["classic"].isChecked() and not win.folder_tiles["esports"].isChecked(), "Classic folder style ticked")
t.eq(win.folder_style_label.text(), "Icon & folder style", "R15: heading clarifies Icon & folder style")
t.ok("Settings icons" in win.folder_tiles["classic"].toolTip() and "Settings icons" in win.folder_tiles["esports"].toolTip(),
     "R15: folder style tiles explain both folder and Settings icons in tooltip")
t.ok(6 <= win.folder_tiles["classic"].border_radius <= 8 and win.folder_tiles["esports"].border_radius == 0,
     "R15: Classic/Rounded button is rounded (6-8 px) while Esports button is sharp square (0 px)")
classic_img = win.folder_tiles["classic"].grab().toImage()
esports_img = win.folder_tiles["esports"].grab().toImage()
t.ok(esports_img.pixelColor(0, 0).name() == look.C["tile_line"]
     and classic_img.pixelColor(0, 0).name() != look.C["accent"],
     "R15: rendered corner pixels confirm sharp 90-deg Esports corner vs rounded Classic/Rounded corner",
     (esports_img.pixelColor(0, 0).name(), classic_img.pixelColor(0, 0).name(), look.C["tile_line"], look.C["accent"]))
if win.wp_cards:
    t.eq(list(win.wp_cards)[0], "nfua-crimson-chevron-4k", "R16: Crimson Chevron is first wallpaper card")
    t.ok(win.wp_cards["nfua-crimson-chevron-4k"].isChecked(), "R16: Crimson Chevron is checked by default")
t.ok(win.corner_btns[0].isChecked() and sorted(win.corner_btns) == [0, 4, 8, 12], "Square (0 px) corners ticked")
shot("2-look")
win.pick_mode(OTHER)
spin(200)
t.eq(win.status()["theme"], OTHER, "picking %s previews it on this window at once" % OTHER)
win.pick_accent("#e81123")
spin(200)
t.eq(look.C["accent"], "#e81123", "picking an accent previews it at once")
t.ok("#e81123" in app.styleSheet(), "the accent is in the window's style now")
win.style_cards["modern"].click()
t.eq(win.chosen_style, "modern", "picking Modern Centered style card updates chosen_style")
before_corners_img = win.style_cards["modern"].grab().toImage()
win.corner_btns[12].click()
spin(100)
after_12_img = win.style_cards["modern"].grab().toImage()
t.ok(win.style_cards["classic"].corner_radius == 12 and win.style_cards["modern"].corner_radius == 12
     and before_corners_img != after_12_img,
     "picking Window corners (12 px) updates Desktop style card previews live")
win.corner_btns[8].click()
spin(50)
t.eq(win.chosen_corner_radius, 8, "picking Window corners Medium updates chosen_corner_radius to 8")
win.folder_tiles["esports"].click()
t.eq(win.chosen_folder_icons, "esports", "picking Esports folder style updates chosen_folder_icons")
if win.wp_cards:
    wp_id = list(win.wp_cards)[-1]
    win.wp_cards[wp_id].click()
    t.eq(win.chosen_wallpaper, win.wp_cards[wp_id].wp_path, "picking a 4K wallpaper thumbnail updates backdrop")
shot("2-look-preview")
lc = win.look_choice()
t.eq((lc["mode"], lc["accent"], lc["style"], lc["folder_icons"], lc["corner_radius"]),
     (OTHER, "#e81123", "modern", "esports", 8), "the look choice")
t.eq(W1.read("studio.json")["applied"], [], "nothing is applied before Finish")
t.ok(W1.read("startmenu.json") is None and W1.read("explorer.json") is None
     and W1.read("settings.json") is None and W1.read("frames.json") is None,
     "startmenu/folder_icons/icon_style/corner_radius untouched before Finish")
win.next()

# ---------------------------------------------------------------- step 3
t.eq(win.status()["step"], "extras", "Next goes to Components")
t.eq(win.next_btn.text(), "&Finish", "the last step has Finish")
t.ok("gamer" in win.ex_checks and "overlay" in win.ex_checks, "bundles and components can be ticked")
t.ok("vkcapture" not in win.ex_checks and "studio" not in win.ex_checks,
     "installed and not-available parts cannot be ticked")
t.ok(win.status()["import"]["shown"], "Photos and videos: the import button is shown (nfua-import installed)")
win.imp_btn.click()
until(lambda: W1.read("import-opened.json") is not None, 10)
t.eq((W1.read("import-opened.json") or {}).get("args"), [], "the button starts Import photos and videos")
t.ok((win.status()["import"]["last"] or {}).get("ok") and win.imp_note.text() == "Import photos and videos is open.",
     "... and says so", win.imp_note.text())
win.ex_checks["gamer"].setChecked(True)
shot("3-extras")
win.show_plan()
dlg = win.plan_dialog
until(lambda: "Layouts for every sign-in" in dlg.findChild(appmod.QTextEdit).toPlainText(), 20)
txt = dlg.findChild(appmod.QTextEdit).toPlainText()
t.ok("Layouts for every sign-in: us,ua" in txt and "Switch key: Alt+Shift" in txt, "the plan names the keyboard")
t.ok("mode" in txt and "frames" in txt, "the plan names the look's parts (Studio's dry run)")
t.ok("layout=modern" in txt and "Modern Grid" in txt
     and "folder_icons=esports" in txt and "icon_style=sharp" in txt and "corner_radius=8" in txt,
     "the plan names startmenu layout, folder_icons, icon_style, and corner_radius")
t.ok("mangohud" in txt, "the plan names App Installer's packages")
spin(200)
hidden.shot(os.path.join(SHOTS, "3-plan-%s.png" % PASS), int(dlg.winId()))
dlg.reject()
win.back()
t.eq(win.status()["step"], "look", "Back goes to Look, the choices kept")
t.eq(win.look_choice()["accent"], "#e81123", "the accent pick is kept across Back")
win.next()
win.next()                                         # Finish
until(lambda: win.status()["step"] == "done", 30)
t.eq(win.status()["step"], "done", "Finish ends on the result page")
t.ok(win.result and win.result["ok"], "everything worked (%s)" % (win.result or {}).get("parts"))
shot("4-done")
x = W1.read("xfconf-keyboard-layout.json")
t.eq((x.get("/Default/XkbLayout"), x.get("/Default/XkbOptions/Group")), ("us,ua", "grp:alt_shift_toggle"),
     "keyboard stored through xfconf")
t.eq(W1.read("xkb.json")["layout"], "us,ua", "and used in the session")
st = W1.read("studio.json")
t.eq((st["parts"]["mode"]["apps"], st["parts"]["frames"]["accent_color"], len(st["applied"])),
     (OTHER, "#e81123", 1), "look applied through Studio in one go")
t.eq((W1.read("startmenu.json") or {}).get("layout"), "modern",
     "R36: Finish applied Modern Grid Start menu (layout=modern)")
t.eq((W1.read("explorer.json") or {}).get("folder_icons"), "esports", "Finish applied Esports folder style")
t.eq((W1.read("settings.json") or {}).get("icon_style"), "sharp", "R15: Finish applied Settings icon_style=sharp")
t.eq((W1.read("frames.json") or {}).get("corner_radius"), 8, "Finish applied Medium (8 px) window corners")
t.eq((W1.read("install-opened.json") or {}).get("args"), ["--page", "extras"], "App Installer opened on its page")
texts = " ".join(lb.text() for i in range(win.done_box.count())
                 if win.done_box.itemAt(i).widget()
                 for lb in win.done_box.itemAt(i).widget().findChildren(appmod.QLabel))
t.eq(win.title.text(), "You're all set!", "summary card shows You're all set!")
t.ok("Gamer" in texts, "without --select the result page names what to tick", texts)
m = marker.read()
t.eq((m["how"], m["parts"]), ("finished", {"keyboard": "done", "look": "done", "extras": "done"}),
     "the marker says finished")
t.eq(win.next_btn.text(), "&Get started", "the last button closes Welcome")
t.ok(win.status()["restore"]["shown"] and win.status()["restore"]["offer"],
     "N-24: final card offers initial restore point when 0 points exist")
t.eq(W1.read("restore.json") or {"created": []}, {"created": []}, "N-24: never creates restore point automatically")
win.restore_btn.click()
until(lambda: win.status()["restore"]["created"] is not None, 15)
t.ok(win.status()["restore"]["created"] == "20261129-000001" and not win.restore_btn.isEnabled()
     and "created" in win.restore_note.text().lower(), "N-24: clicking button creates initial restore point", win.status()["restore"])
win.next()
spin(200)
t.ok(not win.isVisible(), "Get started closes the window")

# ---------------------------------------------------------------- R36: Modern -> Classic switch in UI
W_MOD = world.World(
    xkb={"model": "pc105", "layout": "us", "variant": "", "options": ""},
    studio={"presets": ["NFUA default"],
            "parts": {"mode": {"apps": PASS, "shell": PASS},
                      "frames": {"accent_color": "#0078d7", "accent_border": False,
                                 "button_layout": "O|HMC", "title_alignment": "left"},
                      "taskbar": {"style": "modern", "alignment": "center", "accent": False}},
            "applied": []},
    startmenu={"layout": "modern"},
).apply()
world.clear_home_state()
app, win = new_window()
win.next()
t.ok(win.style_cards["modern"].isChecked() and not win.style_cards["classic"].isChecked(),
     "R36: when system is Modern Centered, Modern Centered card starts checked")
win.style_cards["classic"].click()
t.eq(win.look_choice(), {"style": "classic"},
     "R36: clicking Classic Desktop from Modern produces look_choice style=classic")
win.next()
win.next()
until(lambda: win.status()["step"] == "done", 30)
t.ok(win.result and win.result["ok"], "R36: Modern -> Classic Finish succeeded")
t.eq((W_MOD.read("studio.json")["parts"].get("taskbar") or {}).get("alignment"), "left",
     "R36: Modern -> Classic applied classic left taskbar via Studio")
t.eq((W_MOD.read("startmenu.json") or {}).get("layout"), "classic",
     "R36: Modern -> Classic applied nfua-startmenu --set layout=classic")
win.close()

# ---------------------------------------------------------------- skipping
W2 = world.World().apply()
world.clear_home_state()
app, win = new_window()
win.skip_step()
win.skip_step()
win.skip_step()
until(lambda: win.status()["step"] == "done", 20)
t.eq(marker.read()["parts"], {"keyboard": "skipped", "look": "skipped", "extras": "skipped"},
     "Skip this step x3: nothing done, marker written")
t.eq(changing(W2), [], "and no changing call was made")
win.close()
world.clear_home_state()
app, win = new_window()
ans.yes = False
win.skip_setup()
spin(300)
t.ok(win.isVisible() and marker.read()["how"] == "shown", "Skip setup asks first; No keeps Welcome open")
ans.yes = True
win.skip_setup()
spin(300)
t.ok(not win.isVisible() and marker.read()["how"] == "skipped", "Skip setup + Yes closes and remembers")
t.ok(any("Skip the setup?" in s_ for s_ in ans.seen), "the question was asked")

# ---------------------------------------------------------------- Claude-session preview
world.clear_home_state()
W3 = world.World().apply()
os.environ["CLAUDE_CODE_ENTRYPOINT"] = "test"
app, win = new_window()
banners = [w for w in win.findChildren(appmod.QLabel) if w.objectName() == "banner"]
t.ok(banners and "Preview only" in banners[0].text(), "a Claude session gets the preview banner")
t.ok(not marker.exists(), "and no marker")
win.kb_search.setText("german")
spin(50)
win.kb_add()
win.next()
win.pick_mode(OTHER)
win.next()
t.eq(win.next_btn.text(), "&Close preview", "the last button only closes the preview")
shot("5-preview")
win.next()
spin(300)
t.ok(not win.isVisible(), "Close preview closes")
t.eq(changing(W3), [], "the preview changed nothing")
t.ok(not marker.exists(), "still no marker")
del os.environ["CLAUDE_CODE_ENTRYPOINT"]

# ---------------------------------------------------------------- missing programs
world.clear_home_state()
world.World(programs=["xfconf-query", "setxkbmap"]).apply()
app, win = new_window()
win.next()
t.ok("not installed" in win.look_note.text() and not win.tiles["light"].isEnabled(),
     "Studio missing: the Look step says so and is off")
shot("6-no-studio")
win.next()
t.ok("not installed" in win.ex_note.text() and not win.ex_checks, "App Installer missing: the step says so")
t.ok(not win.status()["import"]["shown"], "nfua-import missing: no Photos and videos button")
t.ok(not win.status()["restore"]["shown"], "nfua-restore missing: no initial restore point card")
win.close()

world.clear_home_state()
t.eq(world.fingerprint(), BEFORE, "the real keyboard settings, Studio files and Welcome marker are unchanged")
testing.qt_exit(t)
