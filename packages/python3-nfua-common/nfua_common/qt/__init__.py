"""PyQt6 parts of nfua_common. Importing this package imports nothing; each module imports the
Qt classes it needs."""


def quit_on_signals(app, callback, signals=None):
    """Quit at once on SIGTERM / SIGINT / SIGHUP even while the loop sleeps (see qt.signals)."""
    from nfua_common.qt import signals as _s
    return _s.quit_on_signals(app, callback, _s.DEFAULT_SIGNALS if signals is None else signals)


def install_crash_hook(app=None, name=None, log_dir=None):
    """Install sys + threading unhandled-exception hooks for PyQt6 apps (see qt.crash)."""
    from nfua_common.qt import crash as _c
    return _c.install(app=app, name=name, log_dir=log_dir)


def spinbox_css(palette=None, scale=1.0, font_px=None, folder=None, boxes=None, box=False):
    """Style sheet rules for the up / down buttons of number, time and date boxes (0.2.6; the
    sweep's `spinlook.spin_css(c, scale, font_px, folder)` with the same arguments and rules):
    stacked buttons in the button colours, arrows drawn in the text colour (grey when off).
    PALETTE: a colour table, a mode name ("dark" / "light") or None (the apps mode now).
    SCALE: model B the app's factor; model A 1 (the pictures have @2x twins). FONT_PX: the
    boxes' font in pixels (the arrow is never under its x-height). FOLDER: where the pictures
    go (default the library's marks cache). BOX=True also styles the box (field colours,
    border) for an app without rules of its own. Needs a QGuiApplication."""
    from nfua_common import theme
    from nfua_common.qt import marks
    if palette is None:
        palette = theme.colours_now()
    elif isinstance(palette, str):
        palette = theme.table_for(palette)
    c = dict(theme.DARK, **palette)
    z = theme.spin_sizes(scale, font_px)
    return theme.spinbox_qss(c, z, boxes=boxes or theme.SPIN_BOXES, box=box, **marks.arrows(c, z["half"], folder))


def qround(v):
    """Qt's qRound (halves away from zero: 22.5 -> 23, -1.25 -> -1; Python's round gives 22): how Qt
    turns a logical spot or size into screen px (0.2.37; the Start menu's and Search's copies).
    Plain Python: importing it loads no Qt."""
    return int(v + 0.5) if v >= 0 else -int(-v + 0.5)


def snap_logical(native, base, dpr, mode="near"):
    """The logical px L (relative to the screen's corner BASE) whose screen px qRound(L x DPR) is
    NATIVE (relative to BASE), for placing a window flush against something drawn in screen px
    (the taskbar). Qt puts a window at logical L on screen px BASE + qRound((L - BASE) x DPR). At a
    whole DPR every screen px is reachable and this is plain division; at 125 / 150 / 175 % some are
    not (150 %: 0, 2, 3, 5, 6, ... px). Then the nearest reachable one is taken:
      "le"    never past NATIVE (the side facing a bottom / right bar: a 1 px gap at worst, never over it)
      "ge"    never before NATIVE (a top / left bar)
      "near"  either way (a tie: the smaller L)
    An exact hit nearest to NATIVE / DPR wins in every mode. The Start menu's `logical_origin` and
    Search's `placement.snap` (2026-11-26), moved here in 0.2.37 with the same results. Plain Python."""
    import math
    want = native - base
    t = want / dpr
    cands = range(math.floor(t) - 1, math.ceil(t) + 2)
    px = {n: qround(n * dpr) for n in cands}
    exact = [n for n in cands if px[n] == want]
    if exact:
        return min(exact, key=lambda n: abs(n - t))
    if mode == "le":
        return max(n for n in cands if px[n] <= want)
    if mode == "ge":
        return min(n for n in cands if px[n] >= want)
    return min(cands, key=lambda n: (abs(px[n] - want), n))


def show_about(parent, title, summary="", shortcuts=(), features=(), version="", icon=None, extra="", **kwargs):
    """Show the standard About & Keyboard Shortcuts dialog (see qt.about)."""
    from nfua_common.qt import about as _a
    return _a.show_about(parent, title, summary, shortcuts=shortcuts, features=features,
                         version=version, icon=icon, extra=extra, **kwargs)
