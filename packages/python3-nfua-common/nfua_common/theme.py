"""The shell's dark colours and metrics as plain constants (no toolkit), plus the Qt style sheet
text built from them.

The apps disagree on several roles (SURVEY.md section 6, DIFFERENCES.md "theme"). The values
here are the ones most apps use (Explorer, Event Viewer, Paint, Autoruns, tray, taskbar
popups). Nothing reads them unless an app imports this module: adopting it CAN change pixels,
which is why it is last in ADOPTION.md.

    from nfua_common import theme
    app.setStyleSheet(theme.style_sheet(font=theme.FONT, menus=True, scrollbars=True))   # model A
    app.setStyleSheet(theme.style_sheet(scale=2, font=theme.FONT, font_px=12))           # model B
    c = theme.DARK["accent"]

Since 0.1.18 also the shell-wide dark / light mode (contract: <apps>/notes/theme-mode.md):

    theme.mode("apps")                    # "dark" | "light"; "shell" for taskbar, start menu, Action Center
    c = theme.colours_now("apps")         # DARK or LIGHT, whichever is in force
    stop = theme.on_change(restyle)       # live, no polling
    theme.status_fields("apps", has_light=False)     # for --status

Qt helpers (QPalette, follow) are in nfua_common.qt.mode.
"""

# FONT: the system UI font = nfua_common.fonts.family("ui") (0.2.41; until 0.2.40 the fixed name of
# one proprietary family). Read when asked (module __getattr__ below), so importing this module
# starts no font lookup and a changed choice (Settings, the desktop's font) is seen at the next read.
FONT_FALLBACK = "sans-serif"        # no family resolved at all (no fontconfig): Qt's generic name


_font_cache = {"key": None, "family": None}


def _font_key():
    import os
    from nfua_common import fonts, signin
    out = []
    for p in (fonts.roles_file(), os.path.join(signin.xfconf_dir(), "xsettings.xml")):
        try:
            st = os.stat(p)
            out.append((p, st.st_mtime_ns, st.st_size, st.st_ino))
        except OSError:
            out.append((p, None))
    return tuple(out)


def ui_font_family():
    """The family of the "ui" role (`fonts.family("ui")`), else FONT_FALLBACK. Cheap on a paint
    path: looked up again only when the roles file or the desktop's xsettings file changed."""
    try:
        key = _font_key()
        if key != _font_cache["key"] or not _font_cache["family"]:
            from nfua_common import fonts
            _font_cache["family"] = fonts.family("ui") or FONT_FALLBACK
            _font_cache["key"] = key
        return _font_cache["family"]
    except Exception:
        return FONT_FALLBACK


def __getattr__(name):
    if name == "FONT":
        return ui_font_family()
    raise AttributeError("module %r has no attribute %r" % (__name__, name))


DARK = {
    "window":        "#202020",     # content background
    "bar":           "#2b2b2b",     # title bars, cards, dialogs, menus, tooltips
    "pane":          "#191919",     # navigation / deep pane, splitter
    "text":          "#ffffff",
    "text_dim":      "#a6a6a6",
    "text_faint":    "#7a7a7a",
    "text_disabled": "#6d6d6d",
    "hover":         "#414141",     # menus, tool buttons
    "hover_list":    "#4d4d4d",     # list rows
    "selected":      "#777777",     # focused selection
    "selected_inactive": "#333333",
    "pressed":       "#666666",
    "border":        "#535353",
    "line":          "#3c3c3c",
    "accent":        "#0078d7",
    "accent_hover":  "#1a8ae6",
    "accent_pressed": "#005a9e",
    "accent_text":   "#ffffff",     # text on an accent-coloured fill (0.1.19)
    "accent_text_bg": "#0078d7",    # the fill under accent_text: the accent itself in dark (white on it is 4.499, the reference value, kept)
    "link":          "#4cc2ff",
    "critical":      "#e81123",
    "menu_border":   "#a0a0a0",
    "menu_separator": "#808080",
    "tooltip_border": "#767676",
    "scroll_track":  "#171717",
    "scroll_handle": "#4d4d4d",
    "scroll_handle_hover": "#7a7a7a",
    "button":        "#333333",
    "button_hover":  "#3d3d3d",
    "button_border": "#9b9b9b",
    "button_border_hover": "#d6d6d6",
    "button_border_disabled": "#555555",
    # dialogs (0.1.3; from the taskbar's Shut Down box, the Explorer's dialogs, the Run box)
    "dialog":        "#202020",     # dialog body
    "dialog_strip":  "#2b2b2b",     # the button strip at the bottom (and one-colour dialogs)
    "dialog_strip_line": "#3a3a3a",  # the line above the strip
    "button_default_border": "#0078d7",   # 2 px border of the default button
    "button_focus_border": "#ffffff",
    "button_hover_dialog": "#454545",     # button hover inside dialogs (lighter than in windows)
    "field":         "#191919",     # text field / combo box background
    "field_border":  "#9b9b9b",
    "field_border_hover": "#d6d6d6",
    "field_border_focus": "#0078d7",
    "field_text":    "#ffffff",
    "list":          "#2b2b2b",     # drop-down list background
    "list_border":   "#767676",
    # check boxes and radio buttons (0.1.21; the Event Viewer's values, the shell's look)
    "box_border":    "#c8c8c8",
    "box_bg":        "#1a1a1a",
    "box_hover":     "#ffffff",
    "box_disabled":  "#555555",     # outline of a disabled box, and the fill of a disabled ticked one
    "box_disabled_bg": "#2b2b2b",
}

# Notepad's light set, the only complete one.
LIGHT = dict(DARK, **{
    "window": "#f0f0f0", "bar": "#ffffff", "pane": "#ffffff", "text": "#000000",
    "text_dim": "#575757", "text_faint": "#838383", "text_disabled": "#6d6d6d",
    "hover": "#91c9f7", "hover_list": "#e5f3ff", "selected": "#cce8ff",
    "selected_inactive": "#e6e6e6", "pressed": "#cce4f7", "border": "#adadad", "line": "#d7d7d7",
    "menu_border": "#8c8c8c", "menu_separator": "#d7d7d7", "scroll_track": "#f0f0f0",
    "scroll_handle": "#cdcdcd", "scroll_handle_hover": "#a6a6a6", "button": "#e1e1e1",
    "button_hover": "#e5f1fb", "button_border": "#adadad", "button_border_hover": "#0078d7",
    "button_border_disabled": "#bfbfbf", "link": "#0066cc",
    "accent_text_bg": "#0067c0",    # white on it is 5.67 (on #0078d7 only 4.499, under the 4.5 rule)
    "dialog": "#f0f0f0", "dialog_strip": "#f0f0f0", "dialog_strip_line": "#dfdfdf",
    "button_focus_border": "#0078d7", "button_hover_dialog": "#e5f1fb",
    "field": "#ffffff", "field_border": "#7a7a7a", "field_border_hover": "#171717",
    "field_text": "#000000", "list": "#ffffff", "list_border": "#646464",
    "box_border": "#333333", "box_bg": "#ffffff", "box_hover": "#0078d7",
    "box_disabled": "#bfbfbf", "box_disabled_bg": "#f0f0f0",
})

METRICS = {                         # logical pixels
    "scrollbar": 17,
    "scroll_handle_min": 24,
    "menu_row_pad": (4, 34, 4, 32),          # top, right, bottom, left
    "menu_separator_margin": (3, 0, 3, 30),
    "tooltip_pad": (2, 4),
    "button_pad": (3, 16),
    "button_min": (52, 15),
    "dialog_margin": (22, 24, 18, 22),        # body: top, right, bottom, left
    "dialog_strip_pad": (12, 16),             # button strip: vertical, horizontal
    "dialog_button_min_height": 22,
    "default_button_border": 2,
    # 0.1.4: what the style sheet text used to hard-code (model B apps scale these too)
    "border": 1,                              # menu, tooltip and button outline
    "menu_pad": (2, 0),                       # QMenu padding: vertical, horizontal
    "menu_separator_height": 1,
    "menu_icon_pad": 8,                       # left of a menu row's icon
    "menu_indicator": 14,                     # check mark / radio dot box
    "menu_indicator_left": 9,
    "menu_arrow_margin": 8,                   # right of the sub-menu arrow
    "scroll_handle_margin": 1,                # scroll bar handle to the track's long edges
    # 0.1.20: check boxes and radio buttons (indicator_qss)
    "indicator": 13,                          # the box / circle inside its border
    "indicator_spacing": 6,                   # box to its text
}


def colours(light=False):
    return table_for("light" if light else "dark")


def rgb(colour):
    """'#rrggbb' -> (r, g, b)."""
    c = colour.lstrip("#")
    return int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16)


def _px4(t):
    return " ".join("%dpx" % v if v else "0" for v in t)


def scaled(factor, metrics=None):
    """METRICS (with `metrics` laid over them) times `factor`, in whole pixels, nothing that
    was above 0 falling to 0. For apps that switch Qt's scaling off and draw at their own
    factor ("model B", see scale.py): their style sheet is in DEVICE pixels.

        m = theme.scaled(2)                     # {"scrollbar": 34, "border": 2, ...}
    """
    def px(v):
        return max(1, int(round(v * factor))) if v > 0 else 0
    return {k: tuple(px(x) for x in v) if isinstance(v, (tuple, list)) else px(v)
            for k, v in dict(METRICS, **(metrics or {})).items()}


def _m(m):
    return m if m is METRICS else dict(METRICS, **m)        # a caller's own dict may lack newer names


def menu_qss(c=DARK, m=METRICS):
    m = _m(m)
    return (
        "QMenu { background:%(bar)s; color:%(text)s; border:%(b)dpx solid %(menu_border)s; padding:%(mp)s; }\n"
        "QMenu::item { padding:%(pad)s; background:transparent; }\n"
        "QMenu::item:selected { background:%(hover)s; }\n"
        "QMenu::item:disabled { color:%(text_disabled)s; }\n"
        "QMenu::separator { height:%(sh)dpx; background:%(menu_separator)s; margin:%(sep)s; }\n"
        "QMenu::icon { padding-left:%(ip)dpx; }\n"
        "QMenu::indicator { width:%(ind)dpx; height:%(ind)dpx; left:%(il)dpx; }\n"
        "QMenu::right-arrow { margin-right:%(am)dpx; }\n"
    ) % dict(c, pad=_px4(m["menu_row_pad"]), sep=_px4(m["menu_separator_margin"]), b=m["border"],
             mp=_px4(m["menu_pad"]), sh=m["menu_separator_height"], ip=m["menu_icon_pad"],
             ind=m["menu_indicator"], il=m["menu_indicator_left"], am=m["menu_arrow_margin"])


def tooltip_qss(c=DARK, m=METRICS):
    m = _m(m)
    return "QToolTip { background:%s; color:%s; border:%dpx solid %s; padding:%dpx %dpx; }\n" % (
        c["bar"], c["text"], m["border"], c["tooltip_border"], m["tooltip_pad"][0], m["tooltip_pad"][1])


def scrollbar_qss(c=DARK, m=METRICS):
    m = _m(m)
    return (
        "QScrollBar:vertical { background:%(scroll_track)s; width:%(w)dpx; margin:0; }\n"
        "QScrollBar:horizontal { background:%(scroll_track)s; height:%(w)dpx; margin:0; }\n"
        "QScrollBar::handle:vertical { background:%(scroll_handle)s; min-height:%(min)dpx; margin:0 %(hm)dpx; }\n"
        "QScrollBar::handle:horizontal { background:%(scroll_handle)s; min-width:%(min)dpx; margin:%(hm)dpx 0; }\n"
        "QScrollBar::handle:hover { background:%(scroll_handle_hover)s; }\n"
        "QScrollBar::add-line, QScrollBar::sub-line { width:0; height:0; }\n"
        "QScrollBar::add-page, QScrollBar::sub-page { background:%(scroll_track)s; }\n"
        "QAbstractScrollArea::corner { background:%(scroll_track)s; }\n"
    ) % dict(c, w=m["scrollbar"], min=m["scroll_handle_min"], hm=m["scroll_handle_margin"])


def button_qss(c=DARK, m=METRICS):
    m = _m(m)
    return (
        "QPushButton { background:%(button)s; color:%(text)s; border:%(b)dpx solid %(button_border)s; "
        "padding:%(py)dpx %(px)dpx; min-width:%(mw)dpx; min-height:%(mh)dpx; }\n"
        "QPushButton:hover { border-color:%(button_border_hover)s; background:%(button_hover)s; }\n"
        "QPushButton:default { border:%(db)dpx solid %(accent)s; }\n"
        "QPushButton:pressed { background:%(pressed)s; }\n"
        "QPushButton:disabled { color:%(text_disabled)s; border-color:%(button_border_disabled)s; }\n"
    ) % dict(c, py=m["button_pad"][0], px=m["button_pad"][1], mw=m["button_min"][0], mh=m["button_min"][1],
             b=m["border"], db=m["default_button_border"])


SPIN_BOXES = ("QSpinBox", "QDoubleSpinBox", "QTimeEdit", "QDateEdit", "QDateTimeEdit")


def spin_sizes(scale=1.0, font_px=None):
    """The pixel sizes of the spin box rules (0.2.6, the Clock / Backup sweep's numbers): button
    width, arrow height `half` (the arrow is 2 * half wide; never under the x-height of the
    text, ~0.52 of the font's pixel size), border, the box's min height. SCALE: the factor every
    logical size is multiplied by (model B: the app's factor; model A: 1, Qt takes the @2x
    pictures)."""
    s = float(scale or 1.0)
    font_px = font_px or 12 * s
    half = max(int(round(6 * s)), int(round(font_px * 0.52)))
    return {"button": max(int(round(18 * s)), 2 * half + int(round(6 * s))), "half": half,
            "border": max(1, int(round(s))), "min_height": 2 * half + int(round(10 * s))}


def spinbox_qss(c=DARK, z=None, up=None, down=None, up_off=None, down_off=None, boxes=SPIN_BOXES, box=False):
    """Up / down buttons of number, time and date boxes (0.2.6). A sheet that styles the box
    but not its buttons leaves Qt's fallback: two faint lines, nearly invisible at 200 % (the
    Clock's time boxes, 2026-11-19). These rules give two stacked buttons in the button colours
    (border, hover, pressed) and the arrow pictures UP / DOWN (text colour) and UP_OFF /
    DOWN_OFF (text_disabled: the box is off or the value at its end); pictures from
    `nfua_common.qt.marks.arrows(c, z["half"])` (Qt cannot draw a triangle from a sheet).
    Z: spin_sizes(...). BOX=True also gives the box itself the field colours and border (an app
    that has no rules of its own for it). Easiest: `nfua_common.qt.spinbox_css(mode)`."""
    z = z or spin_sizes()
    d = dict(c, w=z["button"], b=z["border"], aw=2 * z["half"], ah=z["half"], mh=z["min_height"])
    out = []
    for x in boxes:
        d["x"] = x
        if box:
            out.append("%(x)s { background:%(field)s; color:%(field_text)s; border:%(b)dpx solid %(field_border)s; "
                       "selection-background-color:%(selected)s; selection-color:%(text)s; }\n"
                       "%(x)s:hover { border-color:%(field_border_hover)s; }\n"
                       "%(x)s:focus { border-color:%(field_border_focus)s; }\n"
                       "%(x)s:disabled { color:%(text_disabled)s; border-color:%(button_border_disabled)s; }\n" % d)
        out.append(
            "%(x)s { padding-right:%(w)dpx; min-height:%(mh)dpx; }\n"
            "%(x)s::up-button, %(x)s::down-button { subcontrol-origin:padding; width:%(w)dpx; "
            "background:%(button)s; border:none; border-left:%(b)dpx solid %(button_border)s; }\n"
            "%(x)s::up-button { subcontrol-position:top right; border-bottom:%(b)dpx solid %(button_border)s; }\n"
            "%(x)s::down-button { subcontrol-position:bottom right; }\n"
            "%(x)s::up-button:hover, %(x)s::down-button:hover { background:%(button_hover)s; }\n"
            "%(x)s::up-button:pressed, %(x)s::down-button:pressed { background:%(pressed)s; }\n"
            "%(x)s::up-button:disabled, %(x)s::down-button:disabled { border-color:%(button_border_disabled)s; }\n" % d)
        for part, on, off in (("up", up, up_off), ("down", down, down_off)):
            if on:
                out.append("%s::%s-arrow { image:url(%s); width:%dpx; height:%dpx; }\n" % (x, part, on, d["aw"], d["ah"]))
            if off:
                out.append("%s::%s-arrow:disabled, %s::%s-arrow:off { image:url(%s); }\n" % (x, part, x, part, off))
    return "".join(out)


INDICATOR_FORMS = ("accent", "plain")


def indicator_qss(c=DARK, m=METRICS, check=None, dot=None, dot_disabled=None, form="accent"):
    """Check boxes and radio buttons. Qt's own indicators stay at 13 device pixels when the
    app switched Qt's scaling off (model B), so such an app needs these rules; with
    `theme.scaled(factor)` as `m` they grow with the app.

    form "accent" (default since 0.1.21; the shell's look, pixel for pixel the Event
    Viewer's rules apart from the 13 px size): a ticked box is filled with the accent colour
    and carries a white tick; a selected radio button has an accent ring and an accent dot;
    disabled: grey outline on a grey field, a disabled ticked box is filled grey, a disabled
    selected radio button has a grey ring and dot. Roles box_border, box_bg, box_hover,
    box_disabled, box_disabled_bg, accent.
    form "plain" (0.1.20's look): a text-colour tick / dot on the field colour.
    The check-box rules also style the ticks of item views (`QAbstractItemView::indicator`:
    a QListWidget, QTreeView or QTableView with checkable items), in both forms (0.1.21).
    Qt does not make an item row taller for the box: a view with ticks needs rows of at
    least indicator + 2 * border pixels (13 + 2; 30 at scale 2), e.g. `QListWidget::item {
    padding:4px 6px; }` in the app's sheet or a size hint on the items.

    check / dot / dot_disabled: the mark pictures, from `nfua_common.qt.marks.for_sheet(c,
    m["indicator"], form)` (it gives exactly these keys). Without pictures a ticked box is
    still filled with the accent colour and a selected radio button gets a thick ring."""
    if form not in INDICATOR_FORMS:
        raise ValueError("theme.indicator_qss: form must be 'accent' or 'plain', not %r" % (form,))
    return _item_views(_indicator_rules(c, m, check, dot, dot_disabled, form))


def _item_views(qss):
    """Every check-box rule also for the ticks of item views (0.1.21): QListWidget,
    QTreeView / QTreeWidget, QTableView with checkable items; QAbstractItemView covers them all."""
    import re
    return re.sub(r"QCheckBox::indicator((?::[a-z-]+)*)", r"QCheckBox::indicator\1, QAbstractItemView::indicator\1", qss)


def _indicator_rules(c, m, check, dot, dot_disabled, form):
    m = _m(m)
    n, b = m["indicator"], m["border"]
    c = dict(DARK, **c) if c is not DARK and c is not LIGHT else c       # an app's own table may lack the newer roles
    d = dict(c, n=n, b=b, r=(n + 2 * b) // 2, sp=m["indicator_spacing"], ring=max(b + 1, n // 3))
    d["n2"] = max(1, n + 2 * b - 2 * d["ring"])
    out = ["QCheckBox, QRadioButton { color:%(text)s; spacing:%(sp)dpx; }\n"
           "QCheckBox:disabled, QRadioButton:disabled { color:%(text_disabled)s; }\n" % d]
    if form == "plain":
        out.append(
            "QCheckBox::indicator, QRadioButton::indicator { width:%(n)dpx; height:%(n)dpx; "
            "border:%(b)dpx solid %(field_border_hover)s; background:%(field)s; }\n"
            "QRadioButton::indicator { border-radius:%(r)dpx; }\n"
            "QCheckBox::indicator:hover, QRadioButton::indicator:hover { border-color:%(accent)s; }\n"
            "QCheckBox::indicator:pressed, QRadioButton::indicator:pressed { background:%(pressed)s; }\n" % d)
        out.append("QCheckBox::indicator:checked { image:url(%s); }\n" % check if check else
                   "QCheckBox::indicator:checked { background:%(accent)s; border-color:%(accent)s; }\n" % d)
        out.append("QRadioButton::indicator:checked { image:url(%s); }\n" % dot if dot else
                   "QRadioButton::indicator:checked { border:%(ring)dpx solid %(accent)s; width:%(n2)dpx; height:%(n2)dpx; }\n" % d)
        out.append("QCheckBox::indicator:disabled, QRadioButton::indicator:disabled { border-color:%(text_disabled)s; }\n" % d)
        return "".join(out)
    tick = " image:url(%s);" % check if check else ""
    out.append(
        "QCheckBox::indicator, QRadioButton::indicator { width:%(n)dpx; height:%(n)dpx; "
        "border:%(b)dpx solid %(box_border)s; background:%(box_bg)s; }\n"
        "QRadioButton::indicator { border-radius:%(r)dpx; }\n"
        "QCheckBox::indicator:hover, QRadioButton::indicator:hover { border-color:%(box_hover)s; }\n" % d)
    out.append("QCheckBox::indicator:checked { background:%(accent)s; border-color:%(accent)s;" % d + tick + " }\n")
    if dot:
        out.append("QRadioButton::indicator:checked { border-color:%(accent)s; image:url(%%s); }\n" % d % dot)
    else:
        out.append("QRadioButton::indicator:checked { border:%(ring)dpx solid %(accent)s; width:%(n2)dpx; height:%(n2)dpx; }\n" % d)
    out.append(
        "QCheckBox::indicator:disabled, QRadioButton::indicator:disabled { border-color:%(box_disabled)s; background:%(box_disabled_bg)s; }\n"
        "QCheckBox::indicator:checked:disabled { background:%(box_disabled)s; border-color:%(box_disabled)s; }\n" % d)
    if dot:
        out.append("QRadioButton::indicator:checked:disabled { border-color:%(box_disabled)s;" % d
                   + (" image:url(%s);" % dot_disabled if dot_disabled else "") + " }\n")
    else:
        out.append("QRadioButton::indicator:checked:disabled { border-color:%(box_disabled)s; }\n" % d)
    return "".join(out)


def style_sheet(font=None, font_pt=9, menus=True, tooltips=True, scrollbars=True, buttons=True,
                light=False, metrics=None, scale=None, font_px=None, indicators=False,
                check=None, dot=None, dot_disabled=None, indicator_form="accent", spinboxes=False, arrows=None):
    """Qt style sheet text for the chosen parts. `font=None` leaves the font alone.

    Two ways to be used, and they must not be mixed up:
      model A (Qt scales, the default): leave `scale` alone; every length is in logical pixels
        and Qt doubles it on the 4K screen.
      model B (the app called scale.qt_scaling_off and draws 1:1): pass `scale=<the app's
        factor>`; every length, the 1 px borders included, is multiplied (theme.scaled). Give
        the font as `font_px` (logical pixels, multiplied too): a size in points would stay
        small, because Qt no longer scales it.
    `metrics` replaces single METRICS values, in logical pixels (multiplied by `scale` too).
    `indicators=True` (0.1.20, off by default: it changes pixels) adds check-box and radio
    rules (indicator_qss); a model B app needs them, or its indicators stay at 1x. `check` /
    `dot` / `dot_disabled`: the mark pictures from `nfua_common.qt.marks.for_sheet(...)`;
    `indicator_form`: "accent" (default, the shell's look) or "plain".
    `spinboxes=True` (0.2.6, off by default: it changes pixels) adds spinbox_qss (spin, time
    and date boxes with stacked buttons); `arrows`: its pictures, `qt.marks.arrows(c, half)`."""
    c = colours(light)
    m = scaled(scale, metrics) if scale else dict(METRICS, **(metrics or {}))
    out = []
    if font and font_px:
        out.append("* { font-family:'%s'; font-size:%dpx; }\n" % (font, max(1, int(round(font_px * (scale or 1))))))
    elif font:
        out.append("* { font-family:'%s'; font-size:%gpt; }\n" % (font, font_pt))
    if tooltips:
        out.append(tooltip_qss(c, m))
    if menus:
        out.append(menu_qss(c, m))
    if scrollbars:
        out.append(scrollbar_qss(c, m))
    if buttons:
        out.append(button_qss(c, m))
    if indicators:
        out.append(indicator_qss(c, m, check=check, dot=dot, dot_disabled=dot_disabled, form=indicator_form))
    if spinboxes:
        out.append(spinbox_qss(c, spin_sizes(scale), **(arrows or {})))
    return "".join(out)


# ------------------------------------------------------------------------------ the shell-wide mode
# Contract: <apps>/notes/theme-mode.md. One file, ~/.config/nfua/shell/theme.json:
#     {"apps": "dark" | "light", "shell": "dark" | "light"}
# "apps"  = the reference "Choose your default app mode": windows of programs (Explorer, Notepad,
#           Calculator, Settings…).
# "shell" = "Choose your default shell mode": taskbar, start menu, Action Center, the
#           flyouts (search, clipboard, Alt+Tab, tray), the desktop's own menus.
# A missing file, a missing key or any other value means "dark" (the look before the switch).
# Only the Settings app writes the file (set_mode). Apps read it through mode() / colours_now()
# and follow a change live through on_change(): no polling, a file watcher.
import json as _json
import os as _os
from nfua_common import legacy as _legacy

MODES = ("dark", "light")
WHICH = ("apps", "shell")
MODE_APP = "shell"                    # nfua_common.paths app folder of the shell-wide files
MODE_FILE = "theme.json"
ENV_MODE_FILE = "NFUA_SHELL_THEME_FILE"   # another file (tests of the Settings page)
ENV_MODE = "NFUA_SHELL_THEME"             # pin: "dark", "light" or "apps:shell" ("light:dark"); no file is read

# The named colours of the contract -> the key of DARK / LIGHT each one is. Nine since 0.1.18;
# 0.1.19 adds the pair for text on an accent fill (buttons, badges, a selected tile).
NAMED = {"window": "window", "pane": "pane", "text": "text", "dim_text": "text_dim", "border": "border",
         "hover": "hover_list", "selection": "selected", "accent": "accent", "disabled": "text_disabled",
         "accent_text_bg": "accent_text_bg", "accent_text": "accent_text"}

_mode_cache = {"sig": None, "pin": None, "modes": None, "settings": None}

# ---- the accent colour (0.2.5): one shell-wide choice in theme.json ("accent": "#rrggbb")
DEFAULT_ACCENT = "#0078d7"
ENV_ACCENT = "NFUA_SHELL_ACCENT"          # pin for tests: "#rrggbb"; the file is not read for it
ACCENT_KEYS = {                           # the table keys drawn in the accent colour, per mode
    "dark": ("accent", "accent_text_bg", "button_default_border", "field_border_focus"),
    "light": ("accent", "button_default_border", "field_border_focus", "button_border_hover",
              "button_focus_border", "box_hover"),
}
_accent_cache = {"sig": None, "value": None, "tables": {}}


def _hex(v):
    if isinstance(v, str) and len(v) == 7 and v[0] == "#":
        try:
            int(v[1:], 16)
            return v.lower()
        except ValueError:
            return None
    return None


def _mix(c, other, t):
    a, b = int(c[1:], 16), int(other[1:], 16)
    ch = [round(((a >> s) & 255) * (1 - t) + ((b >> s) & 255) * t) for s in (16, 8, 0)]
    return "#%02x%02x%02x" % tuple(ch)


def _luminance(c):
    def lin(x):
        x /= 255.0
        return x / 12.92 if x <= 0.03928 else ((x + 0.055) / 1.055) ** 2.4
    v = int(c[1:], 16)
    r, g, b = (lin((v >> s) & 255) for s in (16, 8, 0))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(a, b):
    """WCAG contrast ratio of two "#rrggbb" colours."""
    la, lb = sorted((_luminance(a), _luminance(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def accent():
    """The accent colour in force: `$NFUA_SHELL_ACCENT`, else theme.json's "accent", else
    DEFAULT_ACCENT. Cached by the file's signature (cheap in a paint path)."""
    pin = _hex(_legacy.getenv(ENV_ACCENT))
    if pin:
        return pin
    p = mode_file()
    sig = _mode_signature(p)
    if sig != _accent_cache["sig"]:
        try:
            with open(p, encoding="utf-8") as f:
                d = _json.load(f)
        except (OSError, ValueError):
            d = {}
        _accent_cache.update(sig=sig, value=_hex(d.get("accent")) if isinstance(d, dict) else None)
    return _accent_cache["value"] or DEFAULT_ACCENT


def accent_setting():
    """The accent as written in theme.json ("#rrggbb"), or None (the default is used)."""
    accent()
    return _accent_cache["value"]


def set_accent(value):
    """Write the shell-wide accent ("#rrggbb"; None = back to the default). Atomic, the other keys
    of theme.json are kept; `on_change` callbacks are called (the file changed). ValueError for
    anything else. Returns `accent()`."""
    from . import config as _config
    p = mode_file()
    _os.makedirs(_os.path.dirname(p), exist_ok=True)
    if value is None:
        try:
            with open(p, encoding="utf-8") as f:
                d = _json.load(f)
        except (OSError, ValueError):
            d = None
        if isinstance(d, dict) and "accent" in d:
            d.pop("accent")
            _config.atomic_write(p, d)
    else:
        v = _hex(value)
        if v is None:
            raise ValueError("theme.set_accent: a colour \"#rrggbb\" or None, not %r" % (value,))
        _config.merge_write(p, {"accent": v}, replace_broken={"accent": v})
    _accent_cache.update(sig=None)
    _mode_cache.update(sig=None)
    return accent()


def with_accent(table, mode, colour=None):
    """TABLE (DARK / LIGHT or an app's own with the same names) with the accent keys drawn in
    COLOUR (default: `accent()`). The default accent gives the table unchanged. Derived: hover
    10 % lighter, pressed 25 % darker; the fill under white accent text is the accent darkened
    until white on it reaches 4.5:1 (in dark mode the accent itself when it does)."""
    colour = _hex(colour) or accent()
    if colour == DEFAULT_ACCENT:
        return table
    out = dict(table)
    for key in ACCENT_KEYS["light" if mode == "light" else "dark"]:
        if key in out:
            out[key] = colour
    if "accent_hover" in out:
        out["accent_hover"] = _mix(colour, "#ffffff", 0.10)
    if "accent_pressed" in out:
        out["accent_pressed"] = _mix(colour, "#000000", 0.25)
    if "accent_text_bg" in out:
        bg, t = colour, 0.0
        while contrast(bg, "#ffffff") < 4.5 and t < 1.0:
            t += 0.05
            bg = _mix(colour, "#000000", t)
        out["accent_text_bg"] = bg
    return out


def table_for(mode):
    """DARK or LIGHT with the accent in force (what colours_now / named give)."""
    base = LIGHT if mode == "light" else DARK
    a = accent()
    key = (mode, a)
    t = _accent_cache["tables"].get(key)
    if t is None:
        t = _accent_cache["tables"][key] = with_accent(base, mode, a)
    return t
_mode_watch = {"callbacks": [], "impl": None, "seen": None, "path": None}


def mode_file():
    """Where the setting lives: `$NFUA_SHELL_THEME_FILE`, else
    `$XDG_CONFIG_HOME/nfua/shell/theme.json` (normally ~/.config/nfua/shell/theme.json; the old
    shell folder while the move to the new names is not finished, see nfua_common.paths)."""
    from nfua_common import paths as _paths
    return _legacy.getenv(ENV_MODE_FILE) or _paths.shell_file(MODE_FILE)


def _mode_signature(p):
    try:
        st = _os.stat(p)
        return (st.st_mtime_ns, st.st_size, st.st_ino, p)
    except OSError:
        return (None, p)


def _read_modes(p):
    try:
        with open(p, encoding="utf-8") as f:
            d = _json.load(f)
    except (OSError, ValueError):
        d = {}
    if not isinstance(d, dict):
        d = {}
    return {k: d.get(k) if isinstance(d.get(k), str) else None for k in WHICH}


def _valid(v):
    return v if v in MODES else "dark"


def _modes_now():
    pin = _legacy.getenv(ENV_MODE)
    c = _mode_cache
    if pin:
        if pin != c["pin"] or c["modes"] is None:
            a, _, s = pin.partition(":")
            c.update(pin=pin, sig=None, settings={"apps": a, "shell": s or a},
                     modes={"apps": _valid(a), "shell": _valid(s or a)})
        return c["modes"]
    sig = _mode_signature(mode_file())
    if sig != c["sig"] or c["pin"] or c["modes"] is None:
        written = _read_modes(mode_file())
        c.update(pin=None, sig=sig, settings=written, modes={k: _valid(written[k]) for k in WHICH})
    return c["modes"]


def mode(which="apps"):
    """"dark" or "light": the mode now in force for `which` ("apps": program windows; "shell":
    taskbar, start menu, Action Center, flyouts). Cached; the file is stat'ed on every call, so
    it is cheap enough for a paint path and always current."""
    if which not in WHICH:
        raise ValueError("theme.mode: which must be 'apps' or 'shell', not %r" % (which,))
    return _modes_now()[which]


SETTINGS = ("follow", "dark", "light")       # an app's own three-state switch (0.1.20)


def mode_for(setting=None, which="apps"):
    """The mode an app with its own switch SHOWS: `setting` "dark" / "light" pins it, anything
    else ("follow", None, a bad value) means the shell-wide mode of `which`. One rule for
    every app's "Follow the shell / Dark / Light"."""
    return setting if setting in MODES else mode(which)


def is_light(which="apps"):
    return mode(which) == "light"


def modes():
    """{"apps": mode in force, "shell": mode in force, "settings": {"apps": as written or None,
    "shell": …}, "file": path, "pinned": bool}: for a status display and for the Settings page."""
    m = _modes_now()
    return {"apps": m["apps"], "shell": m["shell"], "settings": dict(_mode_cache["settings"] or {}),
            "file": mode_file(), "pinned": bool(_legacy.getenv(ENV_MODE))}


def colours_now(which="apps"):
    """The full colour table (DARK or LIGHT) of the mode now in force, with the accent in force
    (0.2.5)."""
    return table_for(mode(which))


def named(mode_name=None, which="apps"):
    """The named colours of the contract as {"window": "#rrggbb", …} for a mode ("dark" /
    "light"; None = the one in force for `which`): window, pane, text, dim_text, border, hover,
    selection, accent, disabled, and accent_text_bg / accent_text (the fill to put under text
    on the accent colour, and that text). Plain values: for GTK CSS, C++ readers, anything."""
    table = table_for(mode_name or mode(which))
    return {name: table[key] for name, key in NAMED.items()}


def gtk_css(mode_name=None, which="shell", prefix="nfua_"):
    """`@define-color nfua_window #202020;` lines for a GTK 3 CSS provider (the taskbar and the
    start menu load them in front of their own CSS and use `@nfua_window`)."""
    return "".join("@define-color %s%s %s;\n" % (prefix, n, v) for n, v in named(mode_name, which).items())


def status_fields(which="apps", has_light=True, setting=None):
    """The fields every app adds to its `--status`: {"theme": mode it SHOWS, "theme_which":
    "apps" | "shell"} and, for an app without a light look while light is asked for,
    "theme_wanted": "light" and "theme_note": "no light look yet".

    setting (0.1.20): the value of the app's own switch ("follow" / "dark" / "light"); "theme"
    is then `mode_for(setting, which)` and "theme_setting" says what the switch is set to
    (anything but dark / light reads "follow")."""
    wanted = mode(which) if setting is None else mode_for(setting, which)
    out = {"theme": wanted if has_light else "dark", "theme_which": which}
    if setting is not None:
        out["theme_setting"] = setting if setting in MODES else "follow"
    if not has_light and wanted != "dark":
        out.update(theme_wanted=wanted, theme_note="no light look yet")
    return out


def set_mode(apps=None, shell=None):
    """FOR THE SETTINGS APP'S COLOURS PAGE ONLY: write the choice ("dark" / "light"); None
    leaves that key alone. Atomic, other keys of the file are kept. ValueError for any other
    value. Returns the new `modes()`. With `$NFUA_SHELL_THEME` set (tests) the file is written
    but the pin stays in force."""
    changes = {}
    for key, value in (("apps", apps), ("shell", shell)):
        if value is None:
            continue
        if value not in MODES:
            raise ValueError("theme.set_mode: %s must be 'dark' or 'light', not %r" % (key, value))
        changes[key] = value
    if changes:
        from . import config as _config
        p = mode_file()
        _os.makedirs(_os.path.dirname(p), exist_ok=True)
        _config.merge_write(p, changes, replace_broken=changes)
        _mode_cache.update(sig=None)
    return modes()


# ---- change notice (no polling: a file watcher that exists only while someone listens)
def on_change(callback):
    """Call `callback()` (no arguments, on the main loop) soon after the mode file changed, so
    a window can restyle itself at once. Needs a running Qt application (PyQt6) or, without
    one, GLib (the GTK taskbar and start menu). Call it on the main thread. Returns a function
    that removes this callback again (`theme.off_change(callback)` does the same); removing is
    safe at any time, also from inside the callback, and nothing is called after it. The
    callback is called for every change of the file; compare `theme.mode(which)` with what
    you show.

    The watcher watches the folder of `mode_file()` as it was when the first callback was
    added. `on_change` looks again on every call; a program that changes
    `$NFUA_SHELL_THEME_FILE` or `$XDG_CONFIG_HOME` while it listens (a test) calls
    `theme.rewatch()` after the change."""
    if callback not in _mode_watch["callbacks"]:
        _mode_watch["callbacks"].append(callback)
    if _mode_watch["impl"] is None:
        _mode_watch["impl"] = _start_mode_watch()
    elif _mode_watch["path"] != mode_file():
        rewatch()
    return lambda: off_change(callback)


def off_change(callback):
    if callback in _mode_watch["callbacks"]:
        _mode_watch["callbacks"].remove(callback)
    if not _mode_watch["callbacks"] and _mode_watch["impl"] is not None:
        stop, _mode_watch["impl"] = _mode_watch["impl"], None
        _mode_watch["path"] = None
        stop()


def rewatch():
    """Watch the folder of `mode_file()` as it is NOW (after `$NFUA_SHELL_THEME_FILE` or
    `$XDG_CONFIG_HOME` changed while callbacks listen) and call the callbacks if the mode
    file is another one or has changed. Does nothing while nobody listens. Returns the path
    watched, or None."""
    if _mode_watch["impl"] is None:
        return None
    if _mode_watch["path"] != mode_file():
        seen = _mode_watch["seen"]
        stop, _mode_watch["impl"] = _mode_watch["impl"], None
        stop()
        _mode_watch["impl"] = _start_mode_watch()
        _mode_watch["seen"] = seen                       # so the move itself counts as a change
    _mode_fire()
    return _mode_watch["path"]


def _mode_fire():
    now = (_mode_signature(mode_file()), _legacy.getenv(ENV_MODE))
    if now == _mode_watch["seen"]:
        return
    _mode_watch["seen"] = now
    for cb in list(_mode_watch["callbacks"]):
        try:
            cb()
        except Exception:
            import traceback
            traceback.print_exc()


class _QtModeWatch:
    """The Qt watcher of the mode file. The slots are bound methods of this object and reach
    the Qt objects only through it, and stop() disconnects before anything goes: a watcher
    that is only `deleteLater`ed still delivers (a deferred delete is not carried out by a
    bare processEvents()), and its slot then ran on objects the garbage collector had freed
    (segfault found by the Explorer's suite, fixed in 0.1.19)."""

    def __init__(self, qtcore, path, folder, fire=None):
        self.path = path
        self.fire = fire or _mode_fire                   # nfua_common.fonts passes its own (0.1.22)
        self.live = True
        app = qtcore.QCoreApplication.instance()
        # children of the application: Qt owns them, so collecting this object never frees
        # them under a pending event; stop() hands them to deleteLater
        parent = app if app is not None and app.thread() == qtcore.QThread.currentThread() else None
        self.w = qtcore.QFileSystemWatcher(parent)
        self.timer = qtcore.QTimer(parent)
        self.timer.setSingleShot(True)
        self.timer.setInterval(120)
        self.timer.timeout.connect(self._settle)
        self.w.addPath(folder)
        if _os.path.exists(path):
            self.w.addPath(path)
        self.w.directoryChanged.connect(self._changed)
        self.w.fileChanged.connect(self._changed)

    def _changed(self, _path=None):
        if self.live:
            self.timer.start()

    def _settle(self):
        if not self.live:
            return
        if _os.path.exists(self.path) and self.path not in self.w.files():
            self.w.addPath(self.path)                    # a replaced file is a new file to the watcher
        self.fire()

    def stop(self):
        if not self.live:
            return
        self.live = False
        w, timer = self.w, self.timer
        self.w = self.timer = None
        for obj, signals in ((w, ("directoryChanged", "fileChanged")), (timer, ("timeout",))):
            try:
                obj.blockSignals(True)
                for name in signals:
                    try:
                        getattr(obj, name).disconnect()
                    except TypeError:
                        pass                             # nothing connected
            except RuntimeError:
                continue                                 # the C++ object is gone already
        try:
            timer.stop()
            paths = w.files() + w.directories()
            if paths:
                w.removePaths(paths)
            w.deleteLater()                              # not delete: stop() may run inside _settle
            timer.deleteLater()
        except RuntimeError:
            pass


def _start_mode_watch():
    """Start watching the file's folder; returns the function that stops it."""
    import sys
    p = mode_file()
    folder = _os.path.dirname(p)
    _mode_watch["seen"] = (_mode_signature(p), _legacy.getenv(ENV_MODE))
    _mode_watch["path"] = p
    qtcore = sys.modules.get("PyQt6.QtCore")
    if qtcore is not None and qtcore.QCoreApplication.instance() is not None:
        _os.makedirs(folder, exist_ok=True)
        return _QtModeWatch(qtcore, p, folder).stop
    _os.makedirs(folder, exist_ok=True)
    return _glib_watch(p, folder, _mode_fire)


def _glib_watch(p, folder, fire):
    """GLib watcher of file `p` in `folder`: calls `fire()` 120 ms after a change; returns stop."""
    try:
        import gi
        gi.require_version("Gio", "2.0")
        from gi.repository import Gio, GLib
    except (ImportError, ValueError):
        raise RuntimeError("on_change needs a running Qt application or GLib") from None
    mon = Gio.File.new_for_path(folder).monitor_directory(Gio.FileMonitorFlags.NONE, None)
    state = {"id": 0, "handler": 0}

    def later():
        state["id"] = 0
        fire()
        return False

    def changed(_m, f, _other, _event):
        if f.get_basename() == _os.path.basename(p) and not state["id"]:
            state["id"] = GLib.timeout_add(120, later)

    state["handler"] = mon.connect("changed", changed)

    def stop():
        if state["handler"]:
            mon.disconnect(state["handler"])             # first: nothing is called after stop()
            state["handler"] = 0
        mon.cancel()
        if state["id"]:
            GLib.source_remove(state["id"])
            state["id"] = 0
    return stop


def contrast(a, b):
    """WCAG contrast ratio of two '#rrggbb' colours (1 = the same, 21 = black on white). A
    test of a look checks text against its background: >= 4.5 for normal text."""
    def lum(c):
        out = []
        for v in rgb(c):
            v /= 255.0
            out.append(v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4)
        return 0.2126 * out[0] + 0.7152 * out[1] + 0.0722 * out[2]
    la, lb = sorted((lum(a), lum(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def _main(argv):
    """`python3 -m nfua_common.theme [--json | --mode [apps|shell] | --css [dark|light]]`: the
    values for readers that are not Python (the Task Manager's build, a shell script)."""
    if argv[:1] == ["--mode"]:
        print(mode(argv[1] if len(argv) > 1 else "apps"))
    elif argv[:1] == ["--css"]:
        print(gtk_css(argv[1] if len(argv) > 1 else None), end="")
    else:
        print(_json.dumps({"modes": modes(), "named": {m: named(m) for m in MODES},
                           "dark": DARK, "light": LIGHT}, indent=1))
    return 0


if __name__ == "__main__":
    import sys
    sys.exit(_main(sys.argv[1:]))
