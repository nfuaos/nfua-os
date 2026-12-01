"""The window on a hidden 4K screen at 200 % (dark or light, argv[1]) with the stand-in
libraries: tiles, chamfers, colours, selection by mouse and keys, search, views, the panel's
controls writing the game's choices, Play / tools / copy through stand-ins, the Claude gate,
the command socket. Pictures go to shots/ (not tracked)."""
import json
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

P = fixtures.build(os.path.join(W, "lib-gui"))
fixtures.apply(P)
SHOTS = os.path.join(HERE, "shots")
os.makedirs(SHOTS, exist_ok=True)

from nfua_common import config, scale  # noqa: E402
from nfua_common.testing.check import Checks  # noqa: E402

scale.qt_scaling_off("nfua-games")
from PyQt6.QtCore import QPoint, Qt  # noqa: E402
from PyQt6.QtGui import QColor  # noqa: E402
from PyQt6.QtWidgets import QApplication, QLabel  # noqa: E402
from nfua_games import profiles, store  # noqa: E402
from nfua_games.ui import app as appmod, look  # noqa: E402

config.merge_write(store.settings_path(), {"theme": MODE})
t = Checks("gui-" + MODE)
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


def pixel(widget, x, y):
    return widget.grab().toImage().pixelColor(x, y).name()


def shot(name, w=None):
    spin(80)
    (w or win).grab().save(os.path.join(SHOTS, "%s-%s.png" % (name, MODE)))


def close(a, b, tol=6):
    ca, cb = QColor(a), QColor(b)
    return all(abs(x - y) <= tol for x, y in zip(ca.getRgb()[:3], cb.getRgb()[:3]))


spin(400)
grid, panel, nav = win.grid, win.panel, win.nav


def basics():
    t.ok(win.isVisible(), "window shown")
    t.eq(win.lk.s, 2.0, "draws at 200 %")
    t.eq(qa.font().pixelSize(), 24, "ui font 12 px x 2")
    t.eq(win.show_value, "all", "a fresh start shows all owned games")
    t.eq([txt for _v, txt in win.show_seg.items], ["Installed (9)", "Not installed (2)", "All (11)"],
         "the filter: a row of buttons with counts")
    ids = [g["id"] for g in grid.games]
    t.eq(len(ids), 11, "all eleven owned games")
    t.ok(all(g.get("installed") is not False for g in grid.games[:9]) and sorted(ids[9:]) == ["steam:700", "steam:730"],
         "installed games first, the not-installed ones after them")
    shot("window-all")
    win.set_show("installed")
    spin(150)
    t.eq(len(grid.games), 9, "nine games in All games (Installed)")
    t.eq(nav.counts.get("all"), 9, "count in the navigation")
    t.eq(nav.counts.get("steam"), 5, "Steam count")
    t.eq(grid.current, grid.games[0]["id"], "the first game is chosen")
    t.eq(grid.games[0]["id"], "steam:100", "newest played first")
    t.eq(grid.tile_size(), (368, 552), "large tiles 184 x 276 at 200 %")
    t.eq(win.search.width(), 640, "the search box is 320 px (x 2) when there is room")
    shot("window")


def colours():
    t.ok(close(pixel(grid, 4, grid.height() - 4), look.C["window"]), "grid background is the look's window colour")
    r = grid.rect_of(1)
    # the cut top-left corner of a tile shows the background; inside shows the cover
    t.ok(close(pixel(grid, r.left() + 2, r.top() + 2), look.C["window"]), "tile corner is cut (chamfer)")
    t.ok(not close(pixel(grid, r.center().x(), r.center().y()), look.C["window"]), "the cover fills the tile")
    r0 = grid.rect_of(0)
    t.ok(close(pixel(grid, r0.left() + 3, r0.center().y()), look.C["accent"], 30), "the chosen tile has the accent frame")
    t.ok(close(pixel(win.top, 4, 4), look.C["carbon_a"], 20) or close(pixel(win.top, 4, 4), look.C["carbon_b"], 20),
         "top bar in carbon")
    pb = panel.play_btn
    t.ok(close(pixel(pb, pb.width() // 2, pb.height() // 4), look.C["play_top"], 40), "Play is gold")
    o = pb.mapTo(panel, QPoint(1, 1))
    t.ok(close(pixel(panel, o.x(), o.y()), look.C["panel"], 10), "Play's corner is cut")


def mouse_and_keys():
    from nfua_common.testing import keys, mouse
    r = grid.rect_of(2)
    g = grid.mapToGlobal(r.center())
    mouse.click(g.x(), g.y())
    spin(200)
    t.eq(grid.current, grid.games[2]["id"], "a real click chooses a tile")
    t.eq(panel.game["id"], grid.games[2]["id"], "the panel shows that game")
    grid.setFocus()
    spin(100)
    keys.press("Right")
    spin(150)
    t.eq(grid.current, grid.games[3]["id"], "Right moves to the next tile")
    keys.press("Home")
    spin(150)
    t.eq(grid.current, grid.games[0]["id"], "Home goes to the first tile")
    cols = grid.columns()
    keys.press("Down")
    spin(150)
    t.eq(grid.current, grid.games[min(cols, 8)]["id"], "Down moves one row")


def search_and_views():
    win.search.setText("gamma")
    spin(100)
    t.eq([g["name"] for g in grid.games], ["Gamma Quest"], "search filters the tiles")
    win.search.setText("nothing at all")
    spin(100)
    t.eq(grid.games, [], "no match: empty grid")
    shot("search-empty")
    win.search.clear()
    nav.chosen.emit("local")
    spin(100)
    t.eq(sorted(g["id"] for g in grid.games),
         ["desktop:theta-legends", "local:epsilon", "local:eta-setup", "local:zeta-sandbox"], "Other games view")
    nav.chosen.emit("steam")
    spin(100)
    t.eq(len(grid.games), 5, "Steam view")
    nav.chosen.emit("all")
    spin(100)


def panel_controls():
    win.select_game("local:epsilon")
    spin(200)
    t.eq(panel.game["id"], "local:epsilon", "select_game")
    t.eq(panel.preset.count(), 4, "preset list: None + three stand-in presets")
    t.ok("now: pro" in panel.hud.itemText(0), "overlay's current HUD preset shown")
    t.ok("now: auto" in panel.cpu.itemText(0), "Game Mode's current CPUs shown")
    t.ok(panel.gm.isEnabled(), "Game Mode switch enabled (Game Mode found)")
    gm = panel.gm
    rr = gm._rects()[1]
    from nfua_common.testing import mouse
    g = gm.mapToGlobal(rr.center().toPoint())
    mouse.click(g.x(), g.y())
    spin(200)
    t.eq(profiles.get("local:epsilon")["game_mode"], "on", "clicking On writes the game's choice")
    panel.cap.setValue(141)
    panel.cap.editingFinished.emit()
    spin(50)
    t.eq(profiles.get("local:epsilon")["fps_cap"], 141, "frame cap stored")
    panel.preset.setCurrentIndex(panel.preset.findData("smooth"))
    spin(50)
    t.eq(profiles.get("local:epsilon")["preset"], "smooth", "preset stored")
    panel.hud.setCurrentIndex(panel.hud.findData("off"))
    spin(50)
    t.eq(profiles.get("local:epsilon")["hud"], "off", "overlay off stored")
    panel.restore.setChecked(False)
    spin(50)
    t.eq(profiles.get("local:epsilon")["restore_after"], False, "put back: off stored")
    panel.env.setText("EXTRA_X=1")
    panel.env.editingFinished.emit()
    spin(50)
    t.eq(profiles.get("local:epsilon")["env"], "EXTRA_X=1", "extra environment stored")
    win.select_game("steam:100")
    spin(100)
    win.select_game("local:epsilon")
    spin(100)
    t.eq((panel.gm.value, panel.cap.value(), panel.preset.currentData(), panel.hud.currentData(),
          panel.restore.isChecked()), ("on", 141, "smooth", "off", False), "the panel shows the stored choices again")
    shot("panel-local")
    profiles.set_fields("local:epsilon", dict(game_mode="default", fps_cap=0, preset="", hud="default",
                                              restore_after=True, env=""))
    win.select_game("steam:100")
    spin(150)
    t.ok(panel.wrap_val.isVisibleTo(panel.adv) and panel.wrap_val.text() == "PROTON_LOG=1 nfua-games --run %command%",
         "Steam game: launch option shown, built from its own options")
    t.ok(panel.lo_val.text() == "PROTON_LOG=1 %command%", "Steam's own launch options shown (read only)")
    t.ok(panel.lo_val.isReadOnly(), "... and not editable")
    panel.wrap_copy.click()
    spin(50)
    t.eq(qa.clipboard().text(), "PROTON_LOG=1 nfua-games --run %command%", "Copy puts the launch option on the clipboard")
    t.ok("GE-Proton10-1" in panel.tool_val.text(), "Proton shown")
    t.ok(panel.tool_btns["winecfg"].isEnabled(), "Wine settings enabled for a Proton game")
    shot("panel-steam")
    fixtures.clear_calls(P)
    panel.tool_btns["winecfg"].click()
    end = time.monotonic() + 5
    while time.monotonic() < end and not any(c.startswith("ge-proton run winecfg") for c in fixtures.calls(P)):
        spin(50)
    t.ok(any(c.startswith("ge-proton run winecfg") for c in fixtures.calls(P)), "Wine settings button runs it (stand-in)")
    win.select_game("steam:200")
    spin(100)
    t.ok(not panel.tool_btns["winecfg"].isEnabled(), "native game: Wine settings greyed")


def favourite_hide():
    win.select_game("steam:300")
    spin(100)
    panel.fav.setChecked(True)
    spin(100)
    t.ok(profiles.get("steam:300")["favourite"], "Favourite stored")
    t.eq(nav.counts.get("favourites"), 0, "counts follow at the next read")
    win.reload()
    spin(150)
    t.eq(nav.counts.get("favourites"), 1, "Favourites count after the read")
    nav.chosen.emit("favourites")
    spin(100)
    t.eq([g["id"] for g in grid.games], ["steam:300"], "Favourites view")
    shot("favourites")
    nav.chosen.emit("all")
    win.select_game("steam:300")
    spin(100)
    panel.hide_btn.setChecked(True)
    spin(150)
    t.ok("steam:300" not in [g["id"] for g in grid.games], "a hidden game leaves All games")
    nav.chosen.emit("hidden")
    spin(100)
    t.eq([g["id"] for g in grid.games], ["steam:300"], "... and shows under Hidden")
    profiles.set_fields("steam:300", {"favourite": False, "hidden": False})
    nav.chosen.emit("all")
    win.reload()
    spin(150)


def play():
    fixtures.clear_calls(P)
    win.select_game("desktop:theta-legends")
    spin(100)
    grid.setFocus()
    from nfua_common.testing import keys
    keys.press("Return")
    end = time.monotonic() + 10
    while time.monotonic() < end and "theta-started" not in fixtures.calls(P):
        spin(100)
    t.ok("theta-started" in fixtures.calls(P), "Enter on a tile starts the game (stand-in, in the background)")
    t.ok(win.toast.isVisible() and "Starting" in win.toast.text(), "a short note says it is starting")
    # Settings: Ask before starting a game: "Start <game>?" first; Cancel starts nothing, Play starts it
    store.save("confirm_play", "true")
    try:
        fixtures.clear_calls(P)
        dlg = win.play("desktop:theta-legends")
        spin(300)
        t.ok(dlg is not None and dlg.isVisible() and "Theta Legends" in dlg.windowTitle(),
             "confirm_play on: Play asks first", dlg and dlg.windowTitle())
        t.ok(dlg is not None and dlg.yes_btn.isDefault(), "... Play is the default button")
        t.eq(fixtures.calls(P), [], "... nothing started while it asks")
        if dlg is not None:
            shot("play-question", dlg)
            dlg.no_btn.click()
        spin(800)
        t.eq(fixtures.calls(P), [], "Cancel: nothing started")
        t.ok("not started" in win.toast.text(), "... and the note says so", win.toast.text())
        dlg = win.play("desktop:theta-legends")
        spin(100)
        if dlg is not None:
            dlg.yes_btn.click()
        end = time.monotonic() + 10
        while time.monotonic() < end and "theta-started" not in fixtures.calls(P):
            spin(100)
        t.ok("theta-started" in fixtures.calls(P), "Play in the question starts the game")
        store.save("confirm_play", "false")
        fixtures.clear_calls(P)
        t.eq(win.play("desktop:theta-legends"), None, "confirm_play off: no question")
        end = time.monotonic() + 10
        while time.monotonic() < end and "theta-started" not in fixtures.calls(P):
            spin(100)
        t.ok("theta-started" in fixtures.calls(P), "... it starts at once")
    finally:
        store.save("confirm_play", "false")
    os.environ["CLAUDE_GUI_GATE_TEST"] = "1"
    try:
        fixtures.clear_calls(P)
        win.play("desktop:theta-legends")
        spin(300)
        t.ok("automation session" in win.toast.text(), "from an automation session Play is refused with the reason")
        t.eq(fixtures.calls(P), [], "... and nothing ran")
        panel.fav.setChecked(True)
        spin(100)
        t.eq(profiles.get("desktop:theta-legends")["favourite"], False, "... choices are not changed either")
        t.ok(not panel.fav.isChecked(), "... and the panel shows the stored value again")
    finally:
        del os.environ["CLAUDE_GUI_GATE_TEST"]
    win.select_game("local:eta-setup")
    spin(100)
    t.eq(panel.play_btn.text(), "SET UP", "a game without launcher: SET UP")
    win.play("local:eta-setup")
    spin(100)
    t.ok("needs setting up" in win.toast.text(), "... Play says what is missing")


def sizes_and_socket():
    win.tiles.setCurrentIndex(win.tiles.findData("small"))
    spin(100)
    t.eq(grid.tile_size(), (248, 372), "small tiles")
    t.eq(store.settings()["tile_size"], "small", "tile size stored")
    shot("small-tiles")
    win.tiles.setCurrentIndex(win.tiles.findData("large"))
    win.sort.setCurrentIndex(win.sort.findData("name"))
    spin(100)
    t.eq(grid.games[0]["name"], "Alpha Strike", "sorted by name")
    t.eq(grid.games[1]["name"], "The Beta Run", "... 'The' is left out for sorting")
    win.sort.setCurrentIndex(win.sort.findData("recent"))
    spin(50)
    t.eq(sh.command("SHOW\tsteam:300", None), "OK", "SHOW with a game")
    spin(100)
    t.eq(grid.current, "steam:300", "... chooses it")
    st = json.loads(sh.command("STATUS", None).split(" ", 1)[1]) if sh.command("STATUS", None).startswith("OK ") else None
    t.ok(st is None or st.get("visible"), "status over the socket")
    t.eq(sh.command("PING", None), "OK", "PING")


def steam_options():
    from nfua_games import steamopts, vdf
    u1 = os.path.join(P["steam"], "userdata", "1", "config", "localconfig.vdf")
    u2 = os.path.join(P["steam"], "userdata", "2", "config", "localconfig.vdf")
    orig = (open(u1, "rb").read(), open(u2, "rb").read())

    def lo(path, aid):
        return vdf.get(vdf.load(path), "UserLocalConfigStore", "Software", "Valve", "Steam", "apps", aid, "LaunchOptions")

    def files():
        return (open(u1, "rb").read(), open(u2, "rb").read())

    def wait_for(cond, secs=10):
        end = time.monotonic() + secs
        while time.monotonic() < end and not cond():
            spin(100)
        return cond()

    win.reload()
    spin(200)
    t.ok(win.setup_card.isVisible(), "first start: the card offers to set up the Steam games")
    t.ok("%command%" not in win.setup_card.findChildren(QLabel)[1].text(), "... in plain words, no code")
    shot("setup-card")
    win.setup_no.click()
    spin(150)
    t.ok(not win.setup_card.isVisible() and store.settings()["steam_setup_asked"], "Not now: the card goes, not asked again")
    t.ok(win.steam_setup_btn.isVisible() and "not set up" in win.steam_status.text(), "... the bottom left offers it later")
    t.eq(files(), orig, "... and nothing is written")
    win.select_game("local:epsilon")
    spin(100)
    t.ok(not panel.auto_lo.isVisible(), "a game outside Steam has no Steam switch")
    win.select_game("steam:200")
    spin(150)
    t.ok(panel.auto_lo.isVisible() and not panel.auto_lo.isChecked(), "Steam game: 'Use Game Library settings', off")
    t.eq(panel.steam_state.text(), "Steam: not set up", "plain status")
    t.ok(not panel.adv.isVisible() and not panel.lo_val.isVisible(), "the raw launch-option text is hidden (Advanced closed)")
    t.ok("%command%" not in panel.play_note.text(), "the note under Play shows no code")
    panel.adv_btn.click()
    spin(100)
    t.ok(panel.adv.isVisible() and panel.wrap_val.text() == "nfua-games --run %command%", "Advanced shows the text")
    panel.adv_btn.click()
    panel.auto_lo.setChecked(True)
    spin(300)
    t.eq(lo(u2, "200"), "nfua-games --run %command%", "switching it on sets the game up in Steam")
    t.eq(lo(u1, "200"), "nfua-games --run %command%", "... in every account")
    spin(200)
    t.eq(panel.steam_state.text(), "Steam: set up \u2713", "status: set up")
    shot("panel-steam-setup")
    panel.auto_lo.setChecked(False)
    spin(300)
    t.eq(files(), orig, "switching it off puts the files back exactly")
    # Steam running: one switch waits for Steam to close (no question, no closing)
    fake = fixtures.fake_steam(P)
    win.reload()
    spin(200)
    fixtures.clear_calls(P)
    panel.auto_lo.setChecked(True)
    spin(300)
    t.ok("as soon as Steam closes" in win.toast.text(), "Steam running: done as soon as it closes")
    t.ok("steam -shutdown" not in fixtures.calls(P), "... Steam is not closed for one game")
    t.eq(lo(u2, "200"), None, "... nothing written while it runs")
    fake.terminate()
    fake.wait(timeout=5)
    t.ok(wait_for(lambda: lo(u2, "200") == "nfua-games --run %command%"), "... written right after Steam closed (watcher)")
    panel.auto_lo.setChecked(False)
    spin(300)
    t.ok(wait_for(lambda: files() == orig), "back to the originals")
    # the card's 'Set up all games' with Steam running: closed for a moment, opened again
    config.merge_write(store.settings_path(), {"steam_setup_asked": False})
    win.reload()
    spin(200)
    fake = fixtures.fake_steam(P)
    fixtures.clear_calls(P)
    win.setup_yes.click()
    spin(300)
    fake.wait(timeout=10)
    t.ok(wait_for(lambda: lo(u2, "100") == "PROTON_LOG=1 nfua-games --run %command%"), "Set up all games: every Steam game")
    spin(300)
    t.ok("steam -shutdown" in fixtures.calls(P), "... Steam closed for a moment with its own -shutdown")
    t.ok("steam -silent" in fixtures.calls(P), "... and opened again")
    t.ok("Steam is open again" in win.toast.text(), "... the note says so")
    t.ok(not win.setup_card.isVisible() and "automatically" in win.steam_status.text(), "status: set up automatically")
    shot("steam-all")
    win.steam_undo.click()
    spin(400)
    t.ok(wait_for(lambda: files() == orig), "Undo puts every game back exactly")
    t.ok("not set up" in win.steam_status.text(), "... status: not set up")
    os.environ["CLAUDE_GUI_GATE_TEST"] = "1"
    try:
        win.setup_steam()
        spin(200)
        t.ok("automation session" in win.toast.text(), "from an automation session: refused")
        t.eq(files(), orig, "... nothing written")
        t.eq(store.settings()["steam_options_all"], False, "... nothing switched on")
    finally:
        del os.environ["CLAUDE_GUI_GATE_TEST"]


def steam_pending():
    """User report 2026-11-20: a game installed while Steam ran started without the Game Library's line
    (no overlay). Now: the watcher is armed, the page says so with 'Close Steam and apply', Play says so,
    nothing is written while Steam runs, and a game installed meanwhile is written right after Steam exits."""
    from nfua_games import steamopts, vdf
    u2 = os.path.join(P["steam"], "userdata", "2", "config", "localconfig.vdf")

    def lo(aid):
        return vdf.get(vdf.load(u2), "UserLocalConfigStore", "Software", "Valve", "Steam", "apps", aid, "LaunchOptions")

    def wait_for(cond, secs=12):
        end = time.monotonic() + secs
        while time.monotonic() < end and not cond():
            spin(100)
        return cond()

    fake = fixtures.fake_steam(P)
    with open(os.path.join(os.environ["NFUA_GAMES_STEAM_PIDDIR"], "steam.pid"), "w") as f:
        f.write(str(fake.pid))
    before = open(u2, "rb").read()
    config.merge_write(store.settings_path(), {"steam_options_all": True, "steam_setup_asked": True})
    fixtures.clear_calls(P)
    win.reload()
    spin(300)
    t.ok({"100", "200"} <= win.pending_steam, "Steam running, setup on: the installed games wait (%s)"
         % sorted(win.pending_steam))
    t.eq(open(u2, "rb").read(), before, "... nothing written while Steam runs")
    t.ok(wait_for(lambda: steamopts.watcher_status()["running"]), "... the watcher is armed (waits for Steam's exit)")

    def starts():
        f = os.environ["NFUA_COMMON_RESTART_TEST"]
        return sum(1 for line in open(f) if "nfua-games-watch" in line) if os.path.exists(f) else 0
    n0 = starts()
    win.reload()
    spin(200)
    win.reload()
    spin(200)
    t.eq(starts(), n0, "... one watcher: reading again starts no other")
    win.select_game("steam:200")
    spin(150)
    t.ok(panel.pending_box.isVisible(), "the page says it applies after Steam is closed once")
    t.ok("closed once" in panel.pending_lbl.text() and panel.pending_btn.text() == "Close Steam and &apply",
         "... with Close Steam and apply")
    t.ok("switch on" not in panel.play_note.text(), "... and no note asking to switch on what is on already",
         panel.play_note.text())
    shot("panel-steam-pending")
    win.play("steam:200")
    spin(150)
    t.ok("closed once" in win.toast.text(), "Play starts it and says the same once", win.toast.text())
    t.ok(wait_for(lambda: any("200" in c for c in fixtures.calls(P))), "... and the game is started (not blocked)",
         fixtures.calls(P)[-3:])
    t.eq(open(u2, "rb").read(), before, "... still nothing written while Steam runs")
    # a game Steam installs meanwhile: one note, written right after Steam exits
    fixtures.manifest(P["steam"], "610", "Doom Two Like", "Doom2", last=0)
    win.reload()
    spin(300)
    t.ok("610" in win.pending_steam, "a game Steam has just installed waits too")
    t.ok("Doom Two Like is installed" in win.toast.text() and "closed once" in win.toast.text(),
         "... with one note", win.toast.text())
    # Close Steam and apply: Steam's own -shutdown (never killed), written, Steam open again
    from nfua_games import steam as _steam
    if _steam.running_appids():
        panel.pending_btn.click()
        spin(300)
        t.ok("Steam game is running" in win.toast.text() and lo("200") is None,
             "Close Steam and apply while a Steam game runs: Steam is not closed, nothing written", win.toast.text())
        t.ok(wait_for(lambda: not _steam.running_appids(), 30), "(the stand-in game ends)")
    fixtures.clear_calls(P)
    panel.pending_btn.click()
    t.ok(wait_for(lambda: lo("200") == "nfua-games --run %command%" and lo("610") == "nfua-games --run %command%"),
         "Close Steam and apply: written for every waiting game", win.toast.text())
    t.ok("steam -shutdown" in fixtures.calls(P), "... Steam closed with its own -shutdown")
    try:
        fake.wait(timeout=10)
    except Exception:
        fake.kill()
    t.ok(wait_for(lambda: not win.pending_steam or (win.reload() or spin(200)) and not win.pending_steam),
         "... nothing waits any more")
    win.select_game("steam:200")
    spin(150)
    t.ok(not panel.pending_box.isVisible(), "... the notice is gone")
    # clean up: everything undone, the extra game removed
    os.remove(os.path.join(P["steam"], "steamapps", "appmanifest_610.acf"))
    win.undo_steam_options()
    spin(400)
    t.ok(wait_for(lambda: lo("200") is None), "undo afterwards")
    config.merge_write(store.settings_path(), {"steam_options_all": False})
    try:
        os.remove(os.path.join(os.environ["NFUA_GAMES_STEAM_PIDDIR"], "steam.pid"))
    except OSError:
        pass
    win.reload()
    spin(200)


def wow64():
    win.select_game("local:epsilon")
    spin(200)
    t.ok(panel.wow_box.isVisible() and panel.wow_box.isChecked(), "a 32-bit game: 'Run in 64-bit mode', on by itself")
    t.eq(panel.wow_note.text(), "32-bit game: runs in 64-bit mode so the overlay works.", "... said in plain words")
    shot("panel-wow64")
    panel.wow_box.setChecked(False)
    spin(150)
    t.eq(profiles.get("local:epsilon")["wow64"], "off", "switching it off is stored for the game")
    t.ok(not panel.wow_box.isChecked() and "off for this game" in panel.wow_note.text(), "... and shown")
    panel.wow_box.setChecked(True)
    spin(150)
    t.eq(profiles.get("local:epsilon")["wow64"], "on", "... and on again")
    profiles.set_fields("local:epsilon", {"wow64": "auto"})
    win.select_game("steam:300")
    spin(150)
    t.ok(not panel.wow_box.isVisible(), "a 64-bit game: no switch")


def filter_labels():
    """User report 2026-11-20: 'Not installed (159)' was cut (equal-width parts). Every label fits
    its own part for counts up to 9999, after the layout has run."""
    from PyQt6.QtGui import QFontMetrics
    seg = win.show_seg
    fm = QFontMetrics(seg.lk.font(12, bold=True))
    for a, b, c in ((9, 2, 11), (5, 159, 164), (99, 999, 1098), (999, 9999, 9999), (9999, 9999, 9999)):
        seg.set_items([("installed", "Installed (%d)" % a), ("not_installed", "Not installed (%d)" % b),
                       ("all", "All (%d)" % c)])
        spin(80)
        rects = seg._rects()
        bad = [txt for (_v, txt), r in zip(seg.items, rects) if fm.horizontalAdvance(txt) > r.width() - seg.lk.px(8)]
        t.eq(bad, [], "counts %d / %d / %d: every label fits its part" % (a, b, c))
        t.ok(seg.width() >= seg.sizeHint().width(), "... the row got its full width (%d >= %d)"
             % (seg.width(), seg.sizeHint().width()))
        t.ok(rects[-1].right() <= seg.width(), "... the parts stay inside the row")
    win._counts()
    spin(80)


def owned():
    t.eq(win.show_seg.value, "installed", "installed games are shown first")
    t.eq([txt for _v, txt in win.show_seg.items], ["Installed (9)", "Not installed (2)", "All (11)"],
         "the filter is a row of buttons with counts")
    t.ok("steam:700" not in [g["id"] for g in grid.games], "... an owned game that is not installed is not among them")
    t.ok(not win.owned_hint.isVisible(), "no hint with the installed games")
    r = win.show_seg._rects()[1]
    from nfua_common.testing import mouse
    gp = win.show_seg.mapToGlobal(r.center().toPoint())
    mouse.click(gp.x(), gp.y())
    spin(200)
    t.eq(sorted(g["id"] for g in grid.games), ["steam:700", "steam:730"],
         "Not installed (a real click on the filter): the owned games Steam knows here")
    t.ok(win.owned_hint.isVisible() and "used on this PC" in win.owned_hint.text(),
         "labelled honestly: Steam games used on this PC, connect for the full list")
    t.eq(win.show_value, "not_installed", "the choice lasts the session")
    win.select_game("steam:730")
    spin(200)
    t.eq(panel.play_btn.text(), "INSTALL", "the big button says INSTALL")
    r = grid.rect_of(grid.index_of("steam:730"))
    c = QColor(pixel(grid, r.center().x(), r.center().y()))
    t.ok(c.lightness() < 160 if MODE == "dark" else c.lightness() > 90, "the tile is dimmed")
    shot("not-installed")
    fixtures.clear_calls(P)
    panel.play_btn.click()
    end = time.monotonic() + 5
    while time.monotonic() < end and "steam steam://install/730" not in fixtures.calls(P):
        spin(50)
    t.ok("steam steam://install/730" in fixtures.calls(P), "INSTALL opens Steam's install dialog")
    t.ok("install window opens" in win.toast.text(), "... and says so")
    t.ok(not panel.uninstall_btn.isVisible(), "no Uninstall for a game that is not installed")
    win.set_show("all")
    spin(150)
    t.eq(len(grid.games), 11, "All owned games: installed + not installed")
    win.select_game("steam:100")
    spin(150)
    t.ok(panel.uninstall_btn.isVisible(), "an installed Steam game has Uninstall")
    win.set_show("installed")
    spin(150)


def connect():
    import standin_api
    key = "FEDCBA9876543210FEDCBA9876543210"
    srv = standin_api.start(key, "76561197960265730", [{"appid": 900, "name": "Web Only Game", "playtime_forever": 1}])
    os.environ["NFUA_GAMES_STEAM_API"] = srv.url
    os.environ["NFUA_GAMES_STEAM_CDN"] = srv.cdn
    try:
        t.ok(win.connect_btn.isVisible() and "Connect" in win.connect_btn.text(), "'Connect Steam library' at the bottom left")
        dlg = win.connect_steam()
        dlg.sync = True
        spin(200)
        t.eq(dlg.key.echoMode(), dlg.key.EchoMode.Password, "the key field hides what is typed")
        t.ok("localhost" in dlg.findChildren(QLabel)[1].text(), "plain steps")
        shot("connect", dlg)
        fixtures.clear_calls(P)
        dlg.page_btn.click()
        spin(300)
        t.ok(any(c.startswith("xdg-open https://steamcommunity.com/dev/apikey") for c in fixtures.calls(P)),
             "'Open Steam's key page' opens it in the browser")
        t.eq(win.show_seg.value, "installed", "the window is on Installed before loading")
        dlg.covers.setChecked(True)
        dlg.key.setText(key)
        dlg.save_btn.click()
        spin(400)
        t.ok("Connected" in dlg.status.text(), "Save: connected (%s)" % dlg.status.text())
        t.eq(win.show_seg.value, "all", "after loading: all owned games are shown at once (no restart)")
        t.ok("steam:900" in [g["id"] for g in grid.games], "... the new game is in the grid")
        t.eq(win.toast.text(), "1 games loaded: showing all owned games", "... and a one-line note says so")
        t.ok(dict((x["id"], x) for x in win.lib["games"])["steam:900"]["covers"].get("portrait", "").endswith(
            "900-portrait.jpg"), "the cover arrives and fills its tile")
        t.eq(dlg.key.text(), "", "the field is emptied at once")
        t.ok(key not in dlg.status.text(), "the key is never shown")
        dlg.accept()
        win.reload()
        spin(300)
        t.ok("connected" in win.connect_btn.text(), "the bottom left says connected")
        win.set_show("not_installed")
        spin(200)
        t.ok("steam:900" in [g["id"] for g in grid.games], "the Web API's game is listed as not installed")
        win.set_show("installed")
        dlg = win.connect_steam()
        dlg.sync = True
        dlg.forget_btn.click()
        spin(300)
        t.ok("forgotten" in dlg.status.text(), "Forget the key")
        dlg.accept()
        win.reload()
        spin(300)
    finally:
        srv.stop()


def kept_state():
    """User 2026-11-20: the view state comes back at the next start (filter, list on the left, sort box,
    tiles / list and the list's column sort); search text does not; a kept filter that would show nothing
    falls back to All (not saved, no note)."""
    import subprocess
    from PyQt6.QtCore import Qt as _Qt
    from nfua_games.ui.window import LibraryWindow
    win.set_show("installed")
    win.set_view("steam")
    win._setting("sort", "playtime")
    win._setting("layout", "list")
    spin(200)
    win.list.header_sorted = True
    win.list.header().setSortIndicator(3, _Qt.SortOrder.DescendingOrder)      # Size, largest first
    win.search.setText("a")
    spin(200)
    st = store.settings()
    t.eq((st["show"], st["start_view"], st["sort"], st["layout"], st["list_sort"], st["list_sort_desc"]),
         ("installed", "steam", "playtime", "list", "size", True), "the view state is saved as it changes")
    win.hide()

    def fresh():
        w = LibraryWindow(win.lk, sh.follow)
        w.worker.sync = True
        w.loader.sync = True
        w.show()
        w.reload()
        spin(400)
        return w
    w2 = fresh()
    t.eq((w2.show_value, w2.show_seg.value), ("installed", "installed"), "next start: the same filter")
    t.eq((w2.view, w2.nav.current), ("steam", "steam"), "... the same list on the left")
    t.eq(w2.sort.currentData(), "playtime", "... the same sort box")
    t.eq(w2.gv, w2.list, "... the list view")
    h = w2.list.header()
    t.eq((h.sortIndicatorSection(), h.sortIndicatorOrder()), (3, _Qt.SortOrder.DescendingOrder),
         "... the same column sort (Size, largest first)")
    sizes = [g.get("size") or 0 for g in w2.list.games]
    t.ok(sizes == sorted(sizes, reverse=True) and len(sizes) > 1, "... rows in that order", sizes)
    t.eq(w2.search.text(), "", "... the search is not kept")
    w2.hide()
    # a kept filter that would show nothing at this start: All, quietly, the setting left as it was
    config.merge_write(store.settings_path(), {"start_view": "running", "show": "installed"})
    w3 = fresh()
    t.eq((w3.view, w3.show_value), ("all", "all"), "a kept filter that shows nothing: All at the start")
    t.ok(len(w3.gv.games) > 0, "... games shown")
    t.ok(not w3.toast.isVisible(), "... without a note")
    t.eq(store.settings()["start_view"], "running", "... the kept choice is not overwritten")
    w3.hide()
    # the command line is not affected by the window's filter
    r = subprocess.run([sys.executable, os.path.join(HERE, "run.py"), "--list", "--json"], capture_output=True,
                       text=True, timeout=60)
    import json as _json
    t.ok(r.returncode == 0 and any(g.get("installed") is False for g in _json.loads(r.stdout)["games"]) is False,
         "--list (installed games) does not follow the window's filter")
    r = subprocess.run([sys.executable, os.path.join(HERE, "run.py"), "--get", "show"], capture_output=True,
                       text=True, timeout=60)
    t.eq(r.stdout.strip(), '"installed"', "--get show reads the kept filter")
    # back as it was for the other tests
    config.merge_write(store.settings_path(), {"show": "all", "start_view": "all", "sort": "recent", "layout": "tiles",
                                               "list_sort": "none", "list_sort_desc": False})
    win.search.clear()
    win.set_show("all")
    win.set_view("all")
    win._setting("sort", "recent")
    win._setting("layout", "tiles")
    sh.show("")
    spin(300)


def mode_switch():
    other = "light" if MODE == "dark" else "dark"
    win._setting("theme", other)
    spin(200)
    t.eq(look.MODE["now"], other, "the theme switch restyles live")
    t.ok(close(pixel(grid, 4, grid.height() - 4), look.table(other)["window"]), "... colours follow")
    win._setting("theme", MODE)
    spin(200)


for fn in (basics, colours, filter_labels, mouse_and_keys, search_and_views, panel_controls, favourite_hide, play, sizes_and_socket,
           steam_options, steam_pending, wow64, owned, connect, kept_state, mode_switch):
    t.section(fn)
sh.quit()
testing.qt_exit(t)
