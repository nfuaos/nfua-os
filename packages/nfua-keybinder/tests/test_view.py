#!/usr/bin/python3
"""Keyboard view + window, offscreen at 2x (model A)."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import fixture_env  # noqa: E402

from nfua_common.testing import offscreen  # noqa: E402
TMP = offscreen.setup(app="nfua-keybinder")
from nfua_common import testing  # noqa: E402
testing.require_harness()
from nfua_common.testing.check import Checks  # noqa: E402

BASE = fixture_env.make(os.path.join(TMP, "fx"))

from PyQt6.QtCore import QEvent, QPoint, QPointF, Qt  # noqa: E402
from PyQt6.QtGui import QMouseEvent  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402

app = QApplication([])
from nfua_keybinder import readers, view  # noqa: E402
from nfua_keybinder.app import DEFAULT_SIZE, Window, fit_to_screen  # noqa: E402

t = Checks("view")
# first-run size: kept when it fits in 90 % of the screen's available area, else shrunk (aspect kept)
for area, exp in (((1920, 1032), (1500, 820)),       # 4K at 200 % (logical): as before
                  ((1366, 728), (1198, 655)),         # a laptop at 100 %
                  ((1280, 770), (1152, 629))):
    got = fit_to_screen(DEFAULT_SIZE, None, area=area)
    t.eq(got, exp, "first-run size on a %dx%d work area" % area)
r = readers.collect()
w = Window(r)
w.resize(1500, 820)
ms = w.minimumSize()
got = fit_to_screen(DEFAULT_SIZE, w, area=(300, 200))
t.eq(got, (max(270, ms.width()), max(147, ms.height())),
     "a work area below the window's minimum: the minimum wins")
w.show()
app.processEvents()
v = w.view
SHOTS = os.environ.get("NFUA_KEYBINDER_SHOTS") or os.path.join(TMP, "shots")
os.makedirs(SHOTS, exist_ok=True)


def click(widget, pt, button=Qt.MouseButton.LeftButton):
    for typ in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonRelease):
        e = QMouseEvent(typ, QPointF(pt), QPointF(widget.mapToGlobal(pt)), button, button, Qt.KeyboardModifier.NoModifier)
        QApplication.sendEvent(widget, e)
    app.processEvents()


def centre(key):
    rc = v.key_rect(key)
    return QPoint(int(rc.center().x()), int(rc.center().y()))


def test_counts():
    t.eq(v.counts("AC05"), (0, 1), "G: nothing without modifier, 1 in all layers")
    w.mod_buttons["alt"].setChecked(True)
    app.processEvents()
    t.eq(v.layer, frozenset({"alt"}), "Alt chip sets the layer")
    t.eq(v.counts("AC05"), (1, 1), "G in the Alt layer")
    t.eq(v.counts("FK02")[0], 1, "F2 in the Alt layer")
    t.ok("Layer <b>Alt</b>" in w.legend.text(), "legend names the layer", w.legend.text()[:120])
    w.mod_buttons["alt"].setChecked(False)
    app.processEvents()
    t.eq(v.counts("CAPS")[0], 2, "Caps Lock: Menu shortcut + its remap")
    t.eq(v.counts("LCTL"), (0, 1), "Ctrl key holds the layout chord in the Shift layer")
    # a planned watcher's keys show as taken (NFUA Overlay, not installed: names.command stands in)
    from nfua_keybinder import names
    real = names.command
    names.command = lambda new: (None, "not installed") if new == "nfua-overlay" else real(new)
    try:
        rp = readers.collect()
    finally:
        names.command = real
    w.set_result(rp)
    v.set_layer({"alt"})
    t.eq(v.counts("FK08")[0], 1, "Alt+F8 taken by the planned overlay key")
    t.eq(v.counts("FK10")[0], 2, "Alt+F10: window key + planned overlay key")
    t.ok(any(b.state == "planned" for b in v.bindings_on("AB01", frozenset({"alt", "shift"}))), "Alt+Shift+Z planned")
    w.set_result(r)
    v.set_layer(set())


def test_click_modifier_and_select():
    got = []
    v.selected.connect(got.append)
    click(v, centre("LWIN"))
    t.eq(v.selected_key, "LWIN", "click selects the key")
    t.eq(got[-1:], ["LWIN"], "selected signal")
    t.ok(w.mod_buttons["super"].isChecked(), "clicking a modifier key toggles its layer")
    t.eq(v.counts("AD03")[0], 1, "Super+E counted in the Super layer")
    rows = [w.panel.topLevelItem(i).text(0) for i in range(w.panel.topLevelItemCount())]
    t.ok("Super (tap)" in rows, "panel lists the bindings of the selected key", rows)
    click(v, centre("LWIN"))
    t.ok(not w.mod_buttons["super"].isChecked(), "second click turns the layer off")
    click(v, centre("AC05"))
    rows = [(w.panel.topLevelItem(i).text(0), w.panel.topLevelItem(i).text(1)) for i in range(w.panel.topLevelItemCount())]
    t.eq(rows, [("Alt+G", "Game Launcher")], "panel for G")


def test_tooltip_hover():
    tip = v.tooltip_text("AD03")
    t.ok("Super+E" in tip and "File Explorer" in tip and "Keyboard shortcuts" in tip, "tooltip lists binding + source", tip)
    t.eq(v.tooltip_text("AD06"), "", "no tooltip on a free key")
    from PyQt6.QtGui import QMouseEvent as ME
    e = ME(QEvent.Type.MouseMove, QPointF(centre("FK02")), QPointF(v.mapToGlobal(centre("FK02"))), Qt.MouseButton.NoButton,
           Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier)
    QApplication.sendEvent(v, e)
    t.eq(v.hover_key, "FK02", "hover follows the mouse")


def test_search_and_group():
    w.search.setText("game launcher")
    app.processEvents()
    t.eq(v.search_keys, {"AC05", "PGUP"}, "search lights the keys")
    rows = {w.panel.topLevelItem(i).text(0) for i in range(w.panel.topLevelItemCount())}
    t.eq(rows, {"Alt+G", "Alt+Page Up"}, "search fills the panel")
    w.search.setText("alt+f2")
    app.processEvents()
    t.eq(v.search_keys, {"FK02"}, "search by combo")
    w.search.setText("")
    app.processEvents()
    t.eq(v.search_keys, set(), "empty search clears")
    km = r.keymap
    t.eq(view.key_label("AC02", km, 0)[0], "S", "US label")
    t.eq(view.key_label("AC02", km, 1)[0], "І", "Ukrainian label")
    t.eq(view.key_label("AE01", km, 0), ("1", "!"), "digit + shifted char")
    t.eq(view.key_label("FK11", km, 0)[0], "F11", "function key")
    t.eq(view.key_label("MUTE", km, 0)[0], "Mute", "media key")
    btns = w.group_buttons.buttons()
    t.eq([b.text() for b in btns], ["US", "UA"], "layout buttons")
    btns[1].click()
    app.processEvents()
    t.eq(v.group, 1, "layout toggle")
    w.grab().save(os.path.join(SHOTS, "view-ua.png"))
    btns[0].click()


def test_paint():
    w.mod_buttons["alt"].setChecked(True)
    v.select("AC05")
    app.processEvents()
    img = w.grab().toImage()
    dpr = img.devicePixelRatio()
    t.eq(dpr, 2.0, "drawn at 2x")
    path = os.path.join(SHOTS, "view-alt.png")
    t.ok(w.grab().save(path), "picture saved", path)
    # the G key carries the program colour in its lower-right half, the free H key does not
    vi = v.grab().toImage()

    def has_colour(key, hexcol):
        from PyQt6.QtGui import QColor
        want = QColor(hexcol)
        rc = v.key_rect(key)
        hits = 0
        for i in range(12):
            for j in range(12):
                x = rc.left() + rc.width() * (0.55 + 0.035 * i)
                y = rc.top() + rc.height() * (0.55 + 0.035 * j)
                c = vi.pixelColor(int(x * dpr), int(y * dpr))
                if abs(c.hue() - want.hue()) < 12 and c.saturation() > 80:
                    hits += 1
        if os.environ.get("KB_DEBUG"):
            rc = v.key_rect(key)
            c = vi.pixelColor(int((rc.left() + rc.width() * 0.8) * dpr), int((rc.top() + rc.height() * 0.8) * dpr))
            print("DEBUG", key, c.name(), c.hue(), c.saturation(), want.hue(), vi.size(), dpr, rc)
        return hits

    t.ok(has_colour("AC05", view.COLOURS["program"]) > 10, "G shaded in the program colour")
    t.eq(has_colour("AD06", view.COLOURS["program"]), 0, "Y (free) not shaded")
    t.ok(has_colour("FK02", view.COLOURS["shell"]) > 10, "F2 shaded in the shell-action colour")
    sizes = [v.key_rect(k).width() for k in ("AC05", "SPCE")]
    t.ok(sizes[1] > sizes[0] * 5, "space bar wide", sizes)
    print("shots: %s" % SHOTS)


def set_layer(*mods):
    for m, b in w.mod_buttons.items():
        b.setChecked(m in mods)
    app.processEvents()


def row_for(combo_text):
    for i in range(w.panel.topLevelItemCount()):
        it = w.panel.topLevelItem(i)
        if it.text(0) == combo_text:
            return it
    return None


def test_details_and_restore():
    w.no_modal = True
    set_layer("alt")
    v.select("AC05")
    app.processEvents()
    txt = w.detail_text.text()
    t.ok("Alt+G" in txt and "Game Launcher" in txt, "details: combo, action", txt[:200])
    t.ok("Keyboard shortcuts" in w.tech_text.text() and not w.tech_text.isVisible(),
         "details: technical provenance collapsed under Details toggle", w.tech_text.text()[:200])
    w.tech_toggle.setChecked(True)
    app.processEvents()
    t.ok(w.tech_text.isVisible(), "details: Details toggle reveals technical provenance")
    w.tech_toggle.setChecked(False)
    app.processEvents()
    t.ok("your own addition" in txt, "details: own addition (no default)")
    t.ok(w.change_b.isEnabled() and w.restore_b.isEnabled(), "Change on; Restore on (removes an own addition)")
    v.select("FK02")
    app.processEvents()
    t.ok("Application finder" in w.detail_text.text(), "details: the default of Alt+F2")
    t.ok(w.restore_b.isEnabled(), "Restore on for a changed key with a default")
    d = w.on_restore()
    app.processEvents()
    html_ = d.text.toHtml()
    t.ok("the default" in html_ and "&lt;Alt&gt;F2" in html_, "Restore plan names the entry", html_[-300:])
    from PyQt6.QtWidgets import QDialogButtonBox as BB
    ap = d.findChild(BB).button(BB.StandardButton.Apply)
    from nfua_keybinder import gate
    t.ok(ap.isEnabled() == gate.writes_allowed()[0] and ap.toolTip(), "Restore: Apply follows the gate, with a reason")
    d.close()
    set_layer()
    v.select("LWIN")
    app.processEvents()
    it = row_for("Super (tap)")
    w.panel.setCurrentItem(it)
    app.processEvents()
    t.ok(not w.change_b.isEnabled() and "own program" in w.change_b.toolTip(), "watcher: changed in its own settings")
    set_layer()


def test_editor():
    from nfua_keybinder.editor import EditDialog
    set_layer("alt")
    v.select("AC05")
    app.processEvents()
    d = w.on_change()
    app.processEvents()
    t.ok(isinstance(d, EditDialog), "Change opens the editor")
    t.eq(d.spec(), "Alt+g=program:/usr/games/gamelauncher", "editor starts from the binding")
    d.choose("shell", "search")
    t.eq(d.plan["action"]["id"], "search", "editor: shell action chosen")
    h = d.preview.toHtml()
    t.ok("Already used" in h and "Game Launcher" in h, "editor shows what it replaces")
    t.ok("&lt;Alt&gt;g" in h, "editor shows where it would write")
    from PyQt6.QtWidgets import QDialogButtonBox as BB
    from nfua_keybinder import gate
    t.eq(d.buttons.button(BB.StandardButton.Apply).isEnabled(), gate.writes_allowed()[0], "Apply follows the gate")
    t.ok(d.buttons.button(BB.StandardButton.Apply).toolTip(), "Apply says why / what")
    t.ok(not d.kind_buttons["key"].isEnabled(), "Another key off while a modifier is ticked")
    d.mod_boxes["alt"].setChecked(False)
    d.key.setText("q")
    app.processEvents()
    t.ok(d.kind_buttons["key"].isEnabled(), "Another key on for a single key")
    t.ok("Games:" in d.preview.toHtml(), "game warning for a plain letter")
    d.choose("key", "Delete")
    t.eq((d.plan["action"]["type"], d.plan["safety"]["level"]), ("remap", "red"), "remap = red")
    t.ok("Warning:" in d.preview.toHtml(), "red warning shown")
    d.key.setText("")
    app.processEvents()
    t.ok(d.plan is None and "Not possible" in d.preview.toHtml(), "empty key: not possible")
    d.mod_boxes["super"].setChecked(True)
    d.key.setText("j")
    d.choose("wm", "maximize_window_key")
    t.ok(d.plan and "Free combination" in d.preview.toHtml(), "free combination", d.error)
    d.close()
    # a remap opens on the remap
    set_layer()
    v.select("CAPS")
    app.processEvents()
    it = row_for("Caps Lock")
    w.panel.setCurrentItem(it)
    d = w.on_change()
    app.processEvents()
    t.eq((d.kind_group.checkedId(), d.target.currentData()), (3, "Menu"), "remap row opens Another key = Menu")
    d.close()
    d = w.on_add()
    t.ok(d is not None and d.key.text() == "Menu", "Add to this key: the key's own keysym", d.key.text() if d else None)
    d.close()
    d = w.on_restore_all()
    h = d.text.toHtml()
    t.ok("Restore all" in h and "defaults come back" in h, "Restore all plan")
    t.ok("Alt+F2" in h and "Application finder" in h, "Restore all lists a changed key")
    d.grab().save(os.path.join(SHOTS, "restore-all.png"))
    d.close()
    set_layer("alt")
    v.select("AC05")
    d = w.on_change()
    d.choose("shell", "search")
    app.processEvents()
    d.grab().save(os.path.join(SHOTS, "editor.png"))
    # M-98: Press keys to record capture box, Advanced toggle, Details toggle, app search
    from PyQt6.QtGui import QKeyEvent
    t.ok(d.capture is not None and not d.advanced_box.isVisible() and not d.preview.isVisible(),
         "M-98: capture box shown, manual keysym under Advanced and technical preview under Details")
    d.capture.start_recording()
    ke = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_S, Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier)
    QApplication.sendEvent(d.capture, ke)
    app.processEvents()
    t.eq((d.mod_boxes["ctrl"].isChecked(), d.mod_boxes["alt"].isChecked(), d.key.text()),
         (True, True, "s"), "M-98: capture records Ctrl+Alt+S")
    d.advanced_btn.setChecked(True)
    d.details_btn.setChecked(True)
    app.processEvents()
    t.ok(d.advanced_box.isVisible() and d.preview.isVisible(), "M-98: Advanced and Details expand on click")
    d.kind_buttons["program"].setChecked(True)
    d.app_search.setText("notes")
    app.processEvents()
    t.ok(d.program.count() >= 2, "M-98: app search filters installed apps", d.program.count())
    d.close()
    # M-98: + New shortcut top button and double-click on keycap
    d_new = w.new_b.click()
    app.processEvents()
    t.ok(isinstance(w.last_dialog, EditDialog), "M-98: + New shortcut opens editor")
    w.last_dialog.close()
    w.last_dialog = None
    v.select("AD06")
    app.processEvents()
    from PyQt6.QtGui import QMouseEvent as ME2
    pt = QPointF(centre("AD06"))
    QApplication.sendEvent(v, ME2(QEvent.Type.MouseButtonDblClick, pt, QPointF(v.mapToGlobal(pt.toPoint())),
                                  Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier))
    app.processEvents()
    t.ok(isinstance(w.last_dialog, EditDialog) and w.last_dialog.key.text() == "y",
         "M-98: double-clicking a keycap opens editor for that key", w.last_dialog.key.text() if w.last_dialog else None)
    w.last_dialog.close()


def test_theme():
    from PyQt6.QtGui import QColor
    from nfua_keybinder import look
    L = look.LIGHT
    # contrast: everything drawn as text >= 4.5:1 on the panels and caps, outlines >= 3:1
    low = []
    for k in ("text", "text_dim", "program", "shell", "window", "remap", "disabled", "conflict", "missing",
              "remap_text", "search", "layer_mod"):
        for bg in ("board", "key_top", "alt_row", "tooltip_bg"):
            if look.contrast(L[k], L[bg]) < 4.5:
                low.append((k, bg, round(look.contrast(L[k], L[bg]), 2)))
    for k in ("select", "hover", "search", "layer_mod", "key_edge"):
        need = 3.0 if k != "key_edge" else 1.8
        for bg in ("bg", "board", "key_top"):
            if look.contrast(L[k], L[bg]) < need:
                low.append((k, bg, round(look.contrast(L[k], L[bg]), 2)))
    for k in ("text", "program", "shell", "window", "remap"):
        if look.contrast(L[k], L["sel_row"]) < 3.0:
            low.append((k, "sel_row", round(look.contrast(L[k], L["sel_row"]), 2)))
    t.eq(low, [], "light: text and outline contrast")
    t.ok(look.contrast(L["text"], L["key_top"]) > 12, "light: dark legends on light caps")
    t.eq(set(look.LIGHT), set(look.DARK), "both tables have the same roles")
    # the accents keep their hue (gamer look, not grey): within 30 degrees of the dark ones
    for k in ("select", "program", "shell", "window", "remap", "conflict", "layer_mod"):
        dh = abs(QColor(L[k]).hue() - QColor(look.DARK[k]).hue())
        t.ok(min(dh, 360 - dh) <= 30 and QColor(L[k]).saturation() > 150, "light %s keeps its hue" % k,
             (L[k], look.DARK[k]))

    # the choice: follow the shell's apps mode, or pinned
    os.environ["NFUA_SHELL_THEME"] = "light"
    t.eq((look.wanted("follow"), look.wanted("dark"), look.wanted("light")), ("light", "dark", "light"), "follow / pin (apps light)")
    os.environ["NFUA_SHELL_THEME"] = "dark"
    t.eq((look.wanted("follow"), look.wanted("light")), ("dark", "light"), "follow / pin (apps dark)")
    st = look.status_fields()
    t.ok(st["theme_has_light"] and st["theme_setting"] == look.setting() and st["theme"] in ("dark", "light"), "status fields", st)

    def sample(widget_img, dpr, rc, fx, fy):
        return widget_img.pixelColor(int((rc.left() + rc.width() * fx) * dpr), int((rc.top() + rc.height() * fy) * dpr))

    set_layer("alt")
    v.select("AC02")
    for mode in ("light", "dark"):
        m = w.set_theme(mode)
        app.processEvents()
        t.eq((m, look.mode_now()), (mode, mode), "Theme menu -> %s" % mode)
        w._tick_theme()
        t.ok(w.theme_actions[mode].isChecked(), "%s: menu entry ticked" % mode)
        img = v.grab().toImage()
        dpr = img.devicePixelRatio()
        c = look.COLOURS
        bgpix = img.pixelColor(int(3 * dpr), int(3 * dpr))
        t.eq(bgpix.name(), c["bg"], "%s: view background" % mode)
        cap = sample(img, dpr, v.key_rect("AD06"), 0.5, 0.85)       # Y: free key, lower part of the cap
        t.ok((cap.lightness() > 200) == (mode == "light"), "%s: key cap %s" % (mode, cap.name()))
        # legend pixels: the darkest (light) / brightest (dark) pixel of the H cap's label area
        rc = v.key_rect("AC06")
        ext = []
        for i in range(30):
            for j in range(20):
                ext.append(sample(img, dpr, rc, 0.05 + 0.4 * i / 30, 0.08 + 0.4 * j / 20).lightness())
        t.ok((min(ext) < 80) if mode == "light" else (max(ext) > 180), "%s: legend contrasts with the cap" % mode,
             (min(ext), max(ext)))
        # the selection glow around S in the select colour
        want = QColor(c["select"])
        rc = v.key_rect("AC02")
        hits = 0
        for i in range(40):
            p = sample(img, dpr, rc, i / 40, 0.0)
            if abs(p.hue() - want.hue()) < 15 and p.saturation() > 120:
                hits += 1
        t.ok(hits > 20, "%s: selected key outlined in the select colour" % mode, hits)
        t.ok(has_kind_colour(img, dpr, "AC05", c["program"]) > 10, "%s: G shaded in the program colour" % mode)
        it = row_for("Alt+G") or w.panel.topLevelItem(0)
        t.eq(it.foreground(2).color().name() if it else None, c[it_kind(it)] if it else None, "%s: kind column colour" % mode)
        t.ok(c["bg"] in w.styleSheet(), "%s: window sheet rebuilt" % mode)
        w.grab().save(os.path.join(SHOTS, "theme-%s.png" % mode))
        from nfua_keybinder.editor import OverlayDialog
        d = OverlayDialog(r, w)
        d.grab().save(os.path.join(SHOTS, "overlay-dialog-%s.png" % mode))
        t.ok(c["bg"] in d.styleSheet(), "%s: dialogs take the mode" % mode)
        d.close()
    w.set_theme("follow")
    t.eq(look.mode_now(), "dark", "follow again: the apps mode (dark)")
    set_layer()


def it_kind(it):
    b = w.item_binding(it)
    return b.kind if b else "program"


def has_kind_colour(img, dpr, key, hexcol):
    from PyQt6.QtGui import QColor
    want = QColor(hexcol)
    rc = v.key_rect(key)
    hits = 0
    for i in range(12):
        for j in range(12):
            c = img.pixelColor(int((rc.left() + rc.width() * (0.55 + 0.035 * i)) * dpr),
                               int((rc.top() + rc.height() * (0.55 + 0.035 * j)) * dpr))
            if abs(c.hue() - want.hue()) < 14 and c.saturation() > 60:
                hits += 1
    return hits


def test_double_click_disabled_change():
    """A double-click on a row whose Change… is off (a watcher's key) opens nothing."""
    w.no_modal = True
    set_layer()
    v.select("LWIN")
    app.processEvents()
    it = row_for("Super (tap)")
    w.panel.setCurrentItem(it)
    app.processEvents()
    t.ok(not w.change_b.isEnabled(), "watcher row: Change off")
    w.last_dialog = None
    w.panel.itemDoubleClicked.emit(it, 0)
    app.processEvents()
    t.ok(w.last_dialog is None, "double-click with Change off opens no editor",
         type(w.last_dialog).__name__ if w.last_dialog else None)
    set_layer("alt")
    v.select("AC05")
    app.processEvents()
    it = row_for("Alt+G")
    w.panel.setCurrentItem(it)
    app.processEvents()
    w.panel.itemDoubleClicked.emit(it, 0)
    app.processEvents()
    from nfua_keybinder.editor import EditDialog
    t.ok(isinstance(w.last_dialog, EditDialog), "double-click with Change on opens the editor")
    w.last_dialog.close()
    set_layer()


def test_restore_own_remap():
    """Restore default… on an own key remap (Key Binder's XKB symbols file): on, and the plan
    removes the remap of THAT key, even when another key gives the same symbol (caps:menu: Caps
    Lock and the Menu key both give Menu; by keysym alone Caps Lock was found first and the plan
    removed an Xfce shortcut instead)."""
    import json
    from nfua_keybinder import plan, store
    w.no_modal = True
    os.makedirs(store.folder(), exist_ok=True)
    old_xkb = os.environ["NFUA_KEYBINDER_XKB"]
    os.environ["NFUA_KEYBINDER_XKB"] = "rules=evdev;model=pc105;layout=us,ua;variant=;options=caps:menu"
    with open(store.remaps_file(), "w") as f:
        json.dump({"format": 1, "remaps": {"COMP": "Delete"}}, f)
    try:
        r2 = readers.collect()
        t.eq(sorted(r2.keymap.find("Menu"))[:2], ["CAPS", "COMP"], "stand-in: Caps Lock and the Menu key both give Menu")
        w.set_result(r2)
        set_layer()
        v.select("COMP")
        app.processEvents()
        it = row_for("Menu key")
        t.ok(it is not None, "own remap row on the Menu key", [w.panel.topLevelItem(i).text(0) for i in range(w.panel.topLevelItemCount())])
        w.panel.setCurrentItem(it)
        app.processEvents()
        b = w.current
        t.eq(b.source["id"] if b else None, "remaps", "the row is the own remap")
        t.ok(w.restore_b.isEnabled(), "Restore default on for an own remap")
        d = w.on_restore()
        app.processEvents()
        h = d.text.toPlainText()
        t.ok("the remap of COMP goes" in h and "/commands/custom" not in h, "Restore plan: the remap goes", h[:300])
        d.close()
        p = plan.restore_remap("COMP", r2)
        t.eq((p["keys"], p["own_remap"]), (["COMP"], True), "plan pinned to the remapped key")
        from nfua_keybinder import apply
        ops = apply.ops_for_plan(p, r2)
        t.eq([o["kind"] for o in ops], ["remaps", "file"], "ops: the remap table (no Xfce shortcut write)", ops)
        t.eq(ops[0]["after"], {}, "the remap of the Menu key goes")
        # a keyboard layout option (source xkb): not restored here, the button says why
        v.select("CAPS")
        app.processEvents()
        for i in range(w.panel.topLevelItemCount()):
            bi = w.item_binding(w.panel.topLevelItem(i))
            if bi is not None and bi.source["id"] == "xkb":
                w.panel.setCurrentItem(w.panel.topLevelItem(i))
                break
        app.processEvents()
        t.ok(w.current is not None and w.current.source["id"] == "xkb" and not w.restore_b.isEnabled()
             and "keyboard settings" in w.restore_b.toolTip(), "layout option: Restore off, with the reason",
             w.restore_b.toolTip())
    finally:
        os.environ["NFUA_KEYBINDER_XKB"] = old_xkb
        os.remove(store.remaps_file())
        w.set_result(readers.collect())
        app.processEvents()


def test_overlay_dialog_refresh():
    """The Key overlay dialog names the keys of the newest read (after Bind a key applied one)."""
    from nfua_keybinder.editor import OverlayDialog
    from nfua_keybinder import overlay
    w.no_modal = True
    d = w.on_overlay()
    app.processEvents()
    t.ok(isinstance(d, OverlayDialog) and "no key yet" in d.bound.text(), "overlay dialog: no key yet", d.bound.text())
    real = overlay.bound_keys
    overlay.bound_keys = lambda result: ["Super+K"]          # stands in for a key just bound (the write is the write suite's)
    try:
        w.reload()
        app.processEvents()
        t.eq(d.bound.text(), "Shown by: Super+K", "after a new read the dialog names the new key")
    finally:
        overlay.bound_keys = real
    w.reload()
    app.processEvents()
    t.ok("no key yet" in d.bound.text(), "and drops it again when it is gone", d.bound.text())
    d.close()


def test_dialogs_follow_theme():
    """Open dialogs repaint on a live Dark <-> Light switch (sheet and HTML), no stale colours."""
    from nfua_keybinder import look
    w.no_modal = True
    set_layer("alt")
    v.select("FK02")
    app.processEvents()
    pd = w.on_restore()
    od = w.on_overlay()
    set_layer("alt")
    v.select("AC05")
    app.processEvents()
    ed = w.on_change()
    app.processEvents()
    for mode in ("light", "dark"):
        w.set_theme(mode)
        app.processEvents()
        c = look.COLOURS
        for name, d in (("Restore", pd), ("Overlay", od), ("Change", ed)):
            t.ok(c["bg"] in d.styleSheet(), "%s: open %s dialog repainted" % (mode, name))
        t.ok(c["text_dim"] in pd.text.toHtml() or c["text_dim"].upper() in pd.text.toHtml().upper(),
             "%s: Restore text in the new colours" % mode)
    for d in (pd, od, ed):
        d.close()
    w.set_theme("follow")
    set_layer()


def test_fits_small_screen():
    """X5: the window and its dialogs fit a 1366x768 work area at 100 %."""
    # many XKB options (a real keyboard setup has a dozen): the summary line must not widen the window
    old_xkb = os.environ["NFUA_KEYBINDER_XKB"]
    os.environ["NFUA_KEYBINDER_XKB"] = ("rules=evdev;model=pc105;layout=us,ua;variant=;options=caps:menu,compose:menu,"
                                        "grp_led:scroll,terminate:ctrl_alt_bksp,numpad:mac,lv3:ralt_switch,"
                                        "eurosign:e,keypad:pointerkeys,nbsp:level3,shift:both_capslock")
    try:
        w.set_result(readers.collect())
        app.processEvents()
        for _ in range(3):                    # reloads (each Undo / write) must not pile up layout buttons
            w.reload()
            app.processEvents()
        t.eq(len([b for b in w.group_buttons.buttons()]), 2, "layout buttons: one per layout after reloads")
        t.eq(w.group_box.count(), 2, "layout row: no left-over buttons in the row")
        ms = w.minimumSizeHint().expandedTo(w.minimumSize())
        t.ok(ms.width() <= 1366 and ms.height() <= 728, "main window minimum fits 1366x728 with many XKB options",
             (ms.width(), ms.height()))
        t.ok("shift:both_capslock" in w.sub.toolTip(), "the whole summary in the tooltip", w.sub.toolTip())
    finally:
        os.environ["NFUA_KEYBINDER_XKB"] = old_xkb
        w.set_result(readers.collect())
        app.processEvents()
    w.no_modal = True
    set_layer("alt")
    v.select("AC05")
    app.processEvents()
    for d in (w.on_change(), w.on_overlay(), w.on_restore_all()):
        app.processEvents()
        sz = d.size().expandedTo(d.minimumSizeHint())
        t.ok(sz.width() <= 1366 and sz.height() <= 728, "%s fits 1366x728" % type(d).__name__, (sz.width(), sz.height()))
        d.close()
    set_layer()


for fn in (test_counts, test_click_modifier_and_select, test_tooltip_hover, test_search_and_group, test_paint,
           test_details_and_restore, test_editor, test_theme, test_double_click_disabled_change,
           test_restore_own_remap, test_overlay_dialog_refresh, test_dialogs_follow_theme, test_fits_small_screen):
    t.section(fn)
testing.qt_exit(t)
