"""A big library (3000 synthetic games) on a hidden 4K screen at 200 % (dark or light, argv[1]):
the list view (rows, columns, header sort, type to find, keys, menu, filter and search, the
remembered view), its costs measured (loading the games into it, switching views, scrolling
top to bottom, sorting), and the "What to play?" card (seeded picks, Shuffle again, Not this one,
the box for games not installed, the filter respected, Play). Nothing starts: Play is recorded.
Measured times are printed (MEASURE lines) and held to generous limits."""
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

P = fixtures.build(os.path.join(W, "lib-big"))
fixtures.apply(P)
os.environ["NFUA_GAMES_PICK_SEED"] = "42"
SHOTS = os.path.join(HERE, "shots")
os.makedirs(SHOTS, exist_ok=True)

from nfua_common import config, scale  # noqa: E402
from nfua_common.testing.check import Checks  # noqa: E402

scale.qt_scaling_off("nfua-games")
from PyQt6.QtCore import QPoint, Qt  # noqa: E402
from PyQt6.QtTest import QTest  # noqa: E402
from nfua_games import picks, store  # noqa: E402
from nfua_games.ui import app as appmod  # noqa: E402

config.merge_write(store.settings_path(), {"theme": MODE})
t = Checks("gui-big-" + MODE)
sh = appmod.Shell(scale_factor=2)
qa = sh.app
win = sh.win
win.worker.sync = True
win.loader.sync = False
sh.show("")
N = 3000
NOW = time.time()


def spin(ms=60):
    end = time.monotonic() + ms / 1000.0
    while time.monotonic() < end:
        qa.processEvents()
        time.sleep(0.005)


def shot(name, w=None):
    spin(150)
    (w or win).grab().save(os.path.join(SHOTS, "%s-%s.png" % (name, MODE)))


def measure(label, secs, limit):
    print("MEASURE %s %s: %.0f ms (limit %.0f ms)" % (MODE, label, secs * 1000, limit * 1000), flush=True)
    t.ok(secs <= limit, "%s: %.0f ms" % (label, secs * 1000))


spin(300)
base = dict(next(g for g in win.lib["games"] if g["id"] == "steam:100"))
base_ni = dict(next(g for g in win.lib["games"] if g.get("installed") is False))
WORDS = ("Iron", "Night", "Star", "Shadow", "Crimson", "Frozen", "Hollow", "Neon", "Silent", "Golden")
NOUNS = ("Legion", "Harbor", "Circuit", "Throne", "Drift", "Garden", "Signal", "Empire", "Raid", "Echo")


def synth(i):
    src = base_ni if i % 7 == 0 else base
    g = dict(src)
    g.update(id="steam:%d" % (900000 + i), appid=str(900000 + i),
             name="%s %s %04d" % (WORDS[i % 10], NOUNS[(i // 10) % 10], i),
             playtime=(i * 37) % 6000 if i % 3 else 0,
             last_played=int(NOW - ((i * 7919) % 900) * 86400) if i % 3 else 0,
             size=((i * 104729) % 80000) * 1024 * 1024, hidden=False, favourite=False, running=False,
             covers=dict(src.get("covers") or {}) if i % 5 == 0 else {})
    g["sort_name"] = g["name"].lower()
    return g


BIG = dict(win.lib)
BIG["games"] = [synth(i) for i in range(N)]
played = []
win.play = lambda gid: played.append(gid)               # nothing starts in this test
for v in (win.grid, win.list):
    v.activated.disconnect()
    v.activated.connect(lambda gid: win.play(gid))
win.picks_card.play.disconnect()
win.picks_card.play.connect(lambda gid: win.play(gid))


def big_list():
    win._setting("layout", "list")
    spin(100)
    t.eq(win.gv, win.list, "List chosen: the list is shown")
    t.eq(store.settings()["layout"], "list", "... and remembered")
    t.eq(win.tiles.currentData(), "list", "the view box says List")
    t0 = time.perf_counter()
    win._library(BIG)
    qa.processEvents()
    measure("load 3000 games into the list", time.perf_counter() - t0, 1.5)
    t.eq(len(win.list.games), N, "3000 rows")
    t.eq(win.list.model_.columnCount(), 6, "six columns")
    t.eq([win.list.model_.headerData(c, Qt.Orientation.Horizontal) for c in range(6)],
         ["Name", "Source", "Status", "Size", "Last played", "Play time"], "Name, Source, Status, Size, Last played, "
                                                                           "Play time")
    t.ok(win.list.uniformRowHeights(), "one row height (cheap for thousands)")
    t.eq(len(win.list.findChildren(type(win.add_btn))), 0, "no widget per row")
    shot("list")
    vs = win.list.verticalScrollBar()
    t0 = time.perf_counter()
    steps = 0
    v = 0
    while v < vs.maximum():
        v = min(vs.maximum(), v + win.list.viewport().height())
        vs.setValue(v)
        win.list.viewport().repaint()
        steps += 1
    dt = time.perf_counter() - t0
    print("MEASURE %s scroll: %d pages in %.0f ms (%.1f ms per page)" % (MODE, steps, dt * 1000, dt * 1000 / steps))
    t.ok(dt / steps < 0.06, "scrolling top to bottom: %.1f ms per page" % (dt * 1000 / steps))
    spin(400)                                           # icons decoded off the GUI thread meanwhile
    t0 = time.perf_counter()
    win.list.viewport().repaint()
    measure("one full repaint (icons cached)", time.perf_counter() - t0, 0.15)
    vs.setValue(0)
    # header sort, kept across a refill, reset by the sort box
    t0 = time.perf_counter()
    win.list.header().setSortIndicator(5, Qt.SortOrder.DescendingOrder)
    win.list.header_sorted = True
    measure("sort 3000 rows by play time", time.perf_counter() - t0, 0.5)
    pts = [g.get("playtime") or 0 for g in win.list.games[:50]]
    t.eq(pts, sorted(pts, reverse=True), "header sort: play time, most first")
    win.refill()
    pts = [g.get("playtime") or 0 for g in win.list.games[:50]]
    t.eq(pts, sorted(pts, reverse=True), "... kept when the list is filled again")
    win._setting("sort", "name")
    spin(50)
    names = [g["sort_name"] for g in win.list.games[:50]]
    t.ok(not win.list.header_sorted and names == sorted(names), "the sort box above takes over again")
    # selection, keys, type to find, menu
    win.list.setFocus()
    win.list.select(win.list.games[10]["id"])
    spin(50)
    t.eq(win.panel.game["id"], win.list.games[10]["id"], "a row chosen: its page on the right")
    QTest.keyClick(win.list, Qt.Key.Key_Down)
    spin(50)
    t.eq(win.list.current, win.list.games[11]["id"], "Down: the next row")
    QTest.keyClick(win.list, Qt.Key.Key_Return)
    spin(50)
    t.eq(played[-1:], [win.list.games[11]["id"]], "Enter: Play")
    target = next(g for g in win.list.games if g["name"].startswith("Silent"))
    QTest.keyClicks(win.list, "silent")
    spin(80)
    t.eq(win.list.current, target["id"], "typing a name jumps to it (type to find)")
    menu = []
    win.list.menu.connect(lambda gid, pos: menu.append(gid))
    QTest.keyClick(win.list, Qt.Key.Key_Menu)
    spin(50)
    t.eq(menu[-1:], [target["id"]], "the Menu key opens the game's menu")
    if getattr(win, "_menu", None):
        win._menu.hide()
    spin(150)
    idx = win.list.model_.index(win.list.index_of(win.list.current), 0)
    at = win.list.visualRect(idx).center()
    QTest.mouseClick(win.list.viewport(), Qt.MouseButton.LeftButton, pos=at)     # a real double click: press first
    QTest.mouseDClick(win.list.viewport(), Qt.MouseButton.LeftButton, pos=at)
    spin(50)
    t.eq(played[-1:], [target["id"]], "double click: Play")
    # filter / search on top work the same
    t0 = time.perf_counter()
    win.search.setText("Crimson Echo")
    spin(50)
    measure("search in 3000", time.perf_counter() - t0, 0.6)
    t.ok(0 < len(win.list.games) < 100 and all("Crimson Echo" in g["name"] for g in win.list.games),
         "search narrows the list (%d)" % len(win.list.games))
    win.search.clear()
    win.set_show("not_installed")
    spin(50)
    t.ok(all(g.get("installed") is False for g in win.list.games) and len(win.list.games) > 300,
         "Not installed filter (%d)" % len(win.list.games))
    states = {win.list.model_.data(win.list.model_.index(i, 2)) for i in range(min(50, len(win.list.games)))}
    t.eq(states, {"Not installed"}, "... the Status column says so")
    win.set_show("all")
    spin(50)
    # switching views keeps the chosen game
    gid = win.list.current
    t0 = time.perf_counter()
    win._view_chosen("large")
    spin(30)
    measure("switch to tiles (3000)", time.perf_counter() - t0, 1.5)
    t.eq((win.gv, win.grid.current), (win.grid, gid), "Large tiles: the grid, the same game chosen")
    t.eq(store.settings()["layout"], "tiles", "... remembered")
    t0 = time.perf_counter()
    win._view_chosen("list")
    spin(30)
    measure("switch back to the list", time.perf_counter() - t0, 1.0)
    t.eq((win.gv, win.list.current), (win.list, gid), "List again, the same game")


def what_to_play():
    t.ok(win.pick_btn.isVisible(), "What to play? button on top")
    win.pick_btn.click()
    spin(150)
    card = win.picks_card
    t.ok(card.isVisible(), "the card opens above the games")
    first = [p["id"] for p in card.picks]
    n = card.capacity()
    t.ok(3 <= n <= 5 and len(first) == n, "as many picks as fit side by side (%d)" % n)
    t.ok(all(tl.width() >= card.tile_min() for tl in card.tiles if tl.isVisible()), "... none squeezed")
    t.ok(card.again.isVisible() and card.again.width() >= card.again.sizeHint().width(), "Shuffle again shown whole")
    t.ok(card.all_box.width() >= card.all_box.sizeHint().width(), "the box's text shown whole")
    shown = {g["id"]: g for g in win.visible_games()}
    t.ok(card.all_box.isChecked() and store.settings()["pick_not_installed"],
         "Also games that are not installed: ticked by default")
    t.ok(all(pid in shown for pid in first), "picks from the games shown")
    t.ok(shown[first[0]].get("installed") is not False, "... the first one installed (playable right now)")
    t.ok("from" in card.sub.text() and "games shown" in card.sub.text(), "says where they come from", card.sub.text())
    win.picks_card.hide()
    win.pick_btn.click()
    spin(100)
    t.eq([p["id"] for p in card.picks], first, "seeded: the same picks again")
    shot("picks")
    card.again.click()
    spin(100)
    second = [p["id"] for p in card.picks]
    t.eq(set(first) & set(second), set(), "Shuffle again: all others")
    gone = second[1]
    card.tiles[1].skip.click()
    spin(100)
    now_ids = [p["id"] for p in card.picks]
    t.ok(gone not in now_ids and len(now_ids) == n, "Not this one: replaced")
    t.eq([x for x in now_ids if x in second], [x for x in second if x != gone], "... the others stay")
    t.ok(gone in picks.snoozed(), "... left out for a month")
    t.ok("for a month" in win.toast.text(), "... and a note says so")
    seen_ni = any(not p["installed"] for p in card.picks)
    for k in range(30):
        if seen_ni:
            break
        os.environ["NFUA_GAMES_PICK_SEED"] = str(100 + k)      # each shuffle its own (fixed) seed
        card.again.click()
        spin(30)
        if any(not p["installed"] for p in card.picks):
            seen_ni = True
            break
    t.ok(seen_ni, "the box: games not installed can come up")
    ni = next((tl for tl in card.tiles if tl.gid and tl.play.text() == "Install"), None)
    t.ok(ni is not None, "... their button says Install")
    os.environ["NFUA_GAMES_PICK_SEED"] = "42"
    card.all_box.setChecked(False)
    spin(60)
    t.eq(store.settings()["pick_not_installed"], False, "unticking is remembered")
    t.ok(all(p["installed"] for p in card.picks), "... and only installed games are picked")
    t.eq(store.settings()["pick_not_installed"], False, "... also for the next start (the setting)")
    card.all_box.setChecked(True)
    spin(60)
    t.eq(store.settings()["pick_not_installed"], True, "ticking again is remembered")
    win.search.setText("Golden")
    spin(60)
    win.pick_btn.click()
    spin(100)
    t.ok(all("Golden" in win.game(p["id"])["name"] for p in card.picks), "the search on top is respected")
    card.tiles[0].play.click()
    spin(30)
    t.eq(played[-1:], [card.picks[0]["id"]], "Play on a pick")
    card.tiles[2].cover.clicked.emit()
    spin(60)
    t.eq(win.gv.current, card.picks[2]["id"], "a click on a cover chooses the game below")
    shot("picks-list")
    card.close_btn.click()
    spin(60)
    t.ok(not card.isVisible(), "Close hides the card")
    win.search.clear()
    # R22: ticking 'Also games that are not installed' while on the Installed tab includes not-installed games
    n_inst = sum(1 for g in BIG["games"] if g.get("installed") is not False)
    win.set_show("installed")
    spin(80)
    t.eq(len(win.visible_games()), n_inst, "R22: Installed tab shows installed games only")
    card.all_box.setChecked(False)
    spin(60)
    win.pick_btn.click()
    spin(80)
    t.eq(card.sub.text(), "from %d games shown" % n_inst,
         "R22: Installed tab + unchecked -> counts installed shown games only", card.sub.text())
    t.ok(all(p["installed"] for p in card.picks), "R22: unchecked picks installed only")
    card.all_box.setChecked(True)
    spin(80)
    t.eq(win.show_value, "installed", "R22: still on Installed tab")
    t.eq(card.sub.text(), "from %d games" % N,
         "R22: Installed tab + checked -> subtitle updates to full pool count (%d)" % N, card.sub.text())
    seen_ni_inst = any(not p["installed"] for p in card.picks)
    for k in range(30):
        if seen_ni_inst:
            break
        os.environ["NFUA_GAMES_PICK_SEED"] = str(200 + k)
        card.again.click()
        spin(30)
        if any(not p["installed"] for p in card.picks):
            seen_ni_inst = True
            break
    t.ok(seen_ni_inst, "R22: ticking all_box on Installed tab draws not-installed games too")
    win.search.setText("Golden")
    spin(60)
    n_golden_all = sum(1 for g in BIG["games"] if "golden" in g["name"].lower())
    win.pick_btn.click()
    spin(80)
    t.eq(card.sub.text(), "from %d games" % n_golden_all,
         "R22: search filter still respected while including not-installed games on Installed tab", card.sub.text())
    t.ok(all("Golden" in win.game(p["id"])["name"] for p in card.picks), "R22: all picks match search")
    os.environ["NFUA_GAMES_PICK_SEED"] = "42"
    win.search.clear()
    win.set_show("all")
    card.close_btn.click()
    spin(60)
    picks.forget_snoozed()


def tiles_with_picks():
    win._view_chosen("medium")
    spin(100)
    win.pick_btn.click()
    spin(300)
    shot("picks-tiles")
    win.resize(win.lk.px(1900), win.lk.px(1000))
    spin(200)
    win.pick_btn.click()
    spin(300)
    t.ok(win.picks_card.capacity() > 3 and len(win.picks_card.picks) == win.picks_card.capacity(),
         "a wider window: more picks (%d)" % win.picks_card.capacity())
    shot("picks-wide")
    win.resize(win.lk.px(1480), win.lk.px(920))
    spin(100)
    win.picks_card.hide()
    win._view_chosen("large")
    spin(100)


for fn in (big_list, what_to_play, tiles_with_picks):
    t.section(fn)
from nfua_common.qt import leave  # noqa: E402
leave.leave(t.finish(), threads=[])
