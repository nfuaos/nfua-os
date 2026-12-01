#!/usr/bin/env python3
"""Offscreen unit tests for capture hardening and uncomposited root repaint."""
import os
import sys
import types
from unittest.mock import MagicMock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
LIB = os.environ.get("NFUA_COMMON") or os.path.join(os.path.dirname(ROOT), "nfua-common")
sys.path.insert(0, LIB)
sys.path.insert(1, ROOT)

from nfua_common.testing.check import Checks  # noqa: E402


def _make_bgrx(w, h, fn, stride=None):
    stride = stride or w * 4
    buf = bytearray(h * stride)
    for y in range(h):
        row = y * stride
        for x in range(w):
            b, g, r, a = fn(x, y)
            i = row + x * 4
            buf[i], buf[i + 1], buf[i + 2], buf[i + 3] = b, g, r, a
    return buf, stride


def test_is_valid_capture(t):
    import thumbs

    # Invalid dimensions / buffer geometry
    t.ok(not thumbs.is_valid_capture(b"", 10, 10, 40), "rejects empty buffer")
    t.ok(not thumbs.is_valid_capture(b"\x20" * 400, 0, 10, 40), "rejects zero width")
    t.ok(not thumbs.is_valid_capture(b"\x20" * 400, 10, 0, 40), "rejects zero height")
    t.ok(not thumbs.is_valid_capture(b"\x20" * 400, 10, 10, 36), "rejects stride < w * 4")
    t.ok(not thumbs.is_valid_capture(b"\x20" * 399, 10, 10, 40), "rejects truncated buffer")

    # All-zero / dead Glamor frames
    zeros, s = _make_bgrx(64, 48, lambda _x, _y: (0, 0, 0, 0))
    t.ok(not thumbs.is_valid_capture(zeros, 64, 48, s), "rejects all-zero [0,0,0,0] buffer")

    zeros_alpha, s = _make_bgrx(64, 48, lambda _x, _y: (0, 0, 0, 255))
    t.ok(not thumbs.is_valid_capture(zeros_alpha, 64, 48, s), "rejects all-zero RGB with non-zero alpha byte")

    padded = bytearray(48 * (64 * 4 + 16))
    for y in range(48):
        off = y * (64 * 4 + 16) + 64 * 4
        padded[off:off + 16] = b"\xff" * 16
    t.ok(not thumbs.is_valid_capture(padded, 64, 48, 64 * 4 + 16), "rejects all-zero RGB ignoring row padding")

    # Synthetic RGB snow noise (>95% adjacent pairs differ by >45 in all 3 channels)
    snow, s = _make_bgrx(
        64, 48,
        lambda x, y: (15, 25, 35, 255) if ((x + y) & 1) == 0 else (225, 235, 245, 255),
    )
    t.ok(not thumbs.is_valid_capture(snow, 64, 48, s), "rejects synthetic high-amplitude RGB snow")

    # Solid dim dark terminal (#1e1e1e)
    dim_term, s = _make_bgrx(64, 48, lambda _x, _y: (0x1e, 0x1e, 0x1e, 255))
    t.ok(thumbs.is_valid_capture(dim_term, 64, 48, s), "accepts uniform dim #1e1e1e terminal")

    # All-dark terminal except a small cursor block in the middle
    cursor_term, s = _make_bgrx(
        64, 48,
        lambda x, y: (220, 220, 220, 255) if (30 <= x <= 33 and 20 <= y <= 27) else (0, 0, 0, 255),
    )
    t.ok(thumbs.is_valid_capture(cursor_term, 64, 48, s), "accepts all-dark terminal with small cursor")

    # All-dark terminal except a thin titlebar at the top
    title_term, s = _make_bgrx(
        64, 48,
        lambda _x, y: (60, 60, 60, 255) if y < 6 else (0, 0, 0, 255),
    )
    t.ok(thumbs.is_valid_capture(title_term, 64, 48, s), "accepts all-dark terminal with titlebar")

    # Colorful smooth gradient
    grad, s = _make_bgrx(
        64, 48,
        lambda x, y: ((x * 255) // 63, (y * 255) // 47, ((x + y) * 255) // 110, 255),
    )
    t.ok(thumbs.is_valid_capture(grad, 64, 48, s), "accepts colorful gradient capture")


def test_thumbs_and_panel_fallback(t):
    from PyQt6.QtGui import QImage, QPainter, QPixmap
    from PyQt6.QtWidgets import QApplication
    import nfua_alttab
    import panel as panelmod
    import thumbs
    import windows as winmod

    _app = QApplication.instance() or QApplication(["unit"])

    class FakeX:
        render = True
        composite = True
        damage_event = 99

        def __init__(self):
            self.next_result = None

        def attributes(self, _frame):
            return types.SimpleNamespace(map_state=2, width=400, height=300)

        def shrink(self, _frame, _tw, _th, named=False):
            return self.next_result

        def redirect(self, _frame):
            pass

        def unredirect(self, _frame):
            pass

        def damage_create(self, _frame):
            return 1

        def damage_destroy(self, _dmg):
            pass

        def damage_reset(self, _dmg):
            pass

        def sync(self):
            pass

    fx = FakeX()
    th = thumbs.Thumbs(fx)
    win = winmod.Win()
    win.xid, win.frame, win.mapped, win.fullscreen, win.bypass = 101, 201, True, False, False
    win.w, win.h, win.title, win.cls, win.inst, win.hint = 400, 300, "Terminal", "term", "term", ""

    # snapshot: None / all-zero / snow all fail and never populate cache
    fx.next_result = None
    t.ok(th.snapshot(win, 160, 120) is False and win.xid not in th.cache,
         "snapshot returns False and leaves cache empty on None")

    tw, th_px = th.fit(win.w, win.h, 160, 120)
    fx.next_result = _make_bgrx(tw, th_px, lambda _x, _y: (0, 0, 0, 0))
    t.ok(th.snapshot(win, 160, 120) is False and win.xid not in th.cache,
         "snapshot rejects all-zero frame without caching")

    fx.next_result = _make_bgrx(
        tw, th_px,
        lambda x, y: (10, 10, 10, 255) if ((x + y) & 1) == 0 else (240, 240, 240, 255),
    )
    t.ok(th.snapshot(win, 160, 120) is False and win.xid not in th.cache,
         "snapshot rejects snow frame without caching")

    # watch + capture: None / all-zero / snow fail and never populate cache
    t.ok(th.watch(win) is True, "watch succeeds on fake X")
    fx.next_result = _make_bgrx(tw, th_px, lambda _x, _y: (0, 0, 0, 0))
    t.ok(th.capture(win, 160, 120, 0.05) is False and win.xid not in th.cache,
         "capture rejects all-zero frame without caching")

    fx.next_result = _make_bgrx(
        tw, th_px,
        lambda x, y: (5, 15, 25, 255) if ((x + y) & 1) == 0 else (235, 245, 255, 255),
    )
    t.ok(th.capture(win, 160, 120, 0.05) is False and win.xid not in th.cache,
         "capture rejects snow frame without caching")

    # Panel falls back cleanly to app icon when capture was rejected
    class FakeIcons:
        def get(self, _win, px):
            pm = QPixmap(px, px)
            pm.fill(panelmod.QColor(0x11, 0xaa, 0xee))
            return pm

    cfg = dict(nfua_alttab.DEFAULTS)
    pnl = panelmod.Panel(FakeIcons(), th, cfg, 1, lambda _i: None, lambda _i: None)
    pnl.set_tiles([win], 0, area=(0, 0, 800, 600))
    img = QImage(pnl.size_l[0], pnl.size_l[1], QImage.Format.Format_RGB32)
    p = QPainter(img)
    pnl.paint(p)
    p.end()
    tile = pnl.tiles[0]
    t.ok(pnl._image(win.xid) is None, "panel._image returns None when capture rejected")
    # Corner of the thumbnail box has EMPTY fill, center has the fallback app icon colour
    corner = img.pixelColor(tile["tx"] + 1, tile["ty"] + 1)
    center = img.pixelColor(tile["tx"] + tile["tw"] // 2, tile["ty"] + tile["th"] // 2)
    t.eq((corner.red(), corner.green(), corner.blue()), (43, 43, 43),
         "thumbnail box background falls back to EMPTY colour")
    t.eq((center.red(), center.green(), center.blue()), (0x11, 0xaa, 0xee),
         "thumbnail center renders crisp app icon fallback")

    # Valid capture succeeds and subsequent corrupt capture does not overwrite valid cache
    valid = _make_bgrx(tw, th_px, lambda x, y: ((x * 2) % 256, (y * 2) % 256, 80, 255))
    fx.next_result = valid
    t.ok(th.capture(win, 160, 120, 0.05) is True and win.xid in th.cache,
         "valid capture stores thumbnail in cache")
    fx.next_result = _make_bgrx(tw, th_px, lambda _x, _y: (0, 0, 0, 0))
    t.ok(th.capture(win, 160, 120, 0.05) is False and th.cache[win.xid][0] is valid[0],
         "subsequent corrupt capture does not overwrite valid cached picture")


def test_x_clear_and_shrink_guards(t):
    import x as xmod

    calls = []
    fake_lib = MagicMock()
    fake_lib.XClearArea.side_effect = lambda *args: calls.append(("XClearArea", args)) or 1
    fake_lib.XFlush.side_effect = lambda *args: calls.append(("XFlush", args)) or 1
    fake_x = object.__new__(xmod.X)
    fake_x.d = 0x1234
    fake_x.root = 0x5678
    with patch.object(xmod, "_x", fake_lib):
        fake_x.clear_root_area(10, 20, 300, 200)
        fake_x.clear_root_area(5, 6, 0, -4)
    t.eq(calls[0], ("XClearArea", (0x1234, 0x5678, 10, 20, 300, 200, 1)),
         "clear_root_area invokes XClearArea with exposures=1")
    t.eq(calls[1], ("XFlush", (0x1234,)), "clear_root_area flushes display")
    t.eq(calls[2], ("XClearArea", (0x1234, 0x5678, 5, 6, 1, 1, 1)),
         "clear_root_area clamps non-positive width/height to 1")

    # shrink() dimension / stride guard
    fake_x.attributes = lambda _f: types.SimpleNamespace(map_state=2, width=100, height=100, visual=1)
    fake_xr = MagicMock()
    fake_xr.XRenderFindVisualFormat.return_value = 1
    fake_xr.XRenderFindStandardFormat.return_value = 2
    fake_xr.XRenderCreatePicture.return_value = 3
    fake_im = types.SimpleNamespace(bits_per_pixel=32, width=40, height=50, bytes_per_line=200, data=1)
    fake_img_ptr = MagicMock()
    fake_img_ptr.contents = fake_im
    fake_lib2 = MagicMock()
    fake_lib2.XCreatePixmap.return_value = 7
    fake_lib2.XGetImage.return_value = fake_img_ptr
    with patch.object(xmod, "_x", fake_lib2), patch.object(xmod, "_xr", fake_xr):
        t.ok(fake_x.shrink(11, 50, 50) is None, "shrink rejects mismatched XImage width")
        fake_im.width = 50
        fake_im.bytes_per_line = 196
        t.ok(fake_x.shrink(11, 50, 50) is None, "shrink rejects bytes_per_line < tw * 4")


def test_end_and_taskview_repaint(t):
    import nfua_alttab
    import taskview

    Session, Switcher = nfua_alttab._daemon_types()

    def make_sw(shown=True, scale=2):
        order = []
        s = Session()
        s.shown = shown
        s.t_show = 1.0
        sw = types.SimpleNamespace(
            session=s,
            panel=types.SimpleNamespace(
                origin=(120, 240),
                size_l=(400, 150),
                s=scale,
                hover=1,
                hover_close=True,
                hide=lambda: order.append("hide"),
            ),
            thumbs=types.SimpleNamespace(
                captures=3,
                spent=0.012,
                release=lambda: order.append("release"),
            ),
            x=types.SimpleNamespace(
                ungrab_keyboard=lambda: order.append("ungrab"),
                select_input=lambda *_a: None,
                clear_root_area=lambda x, y, w, h: order.append(("clear", x, y, w, h)),
                sync=lambda: order.append("sync"),
                flush=lambda: order.append("flush"),
            ),
            last={},
        )
        return sw, order

    sw, order = make_sw(shown=True, scale=2)
    Switcher.end(sw)
    t.eq(order, ["ungrab", "hide", "release", ("clear", 120, 240, 800, 300), "sync", "flush"],
         "Switcher.end hides panel, releases redirects, clears root area with panel geometry, syncs")

    sw_frac, order_frac = make_sw(shown=True, scale=nfua_alttab.Scale(1.5))
    Switcher.end(sw_frac)
    t.ok(("clear", 120, 240, 600, 225) in order_frac,
         "Switcher.end computes screen px geometry correctly with fractional Scale")

    sw_quick, order_quick = make_sw(shown=False, scale=2)
    Switcher.end(sw_quick)
    t.ok(all(not isinstance(item, tuple) or item[0] != "clear" for item in order_quick),
         "Switcher.end skips clear_root_area on quick tap when panel was never shown")

    # TaskView.close()
    tv_order = []
    tv = types.SimpleNamespace(
        is_open=True,
        menu=None,
        timers=[],
        _refresh_timer=None,
        _theme_stop=None,
        grabbed=True,
        area=(0, 0, 1920, 1034),
        last={},
        queue=[],
        _images={1: "x"},
        end_rename=lambda _v: None,
        note_state=lambda w: tv_order.append(("state", w)),
        view=types.SimpleNamespace(
            hide=lambda: tv_order.append("tv_hide"),
            drag=None,
            press=None,
            hover=None,
        ),
        thumbs=types.SimpleNamespace(
            captures=2,
            spent=0.005,
            release=lambda: tv_order.append("tv_release"),
        ),
        x=types.SimpleNamespace(
            ungrab_keyboard=lambda: tv_order.append("tv_ungrab"),
            clear_root_area=lambda x, y, w, h: tv_order.append(("tv_clear", x, y, w, h)),
            sync=lambda: tv_order.append("tv_sync"),
            flush=lambda: tv_order.append("tv_flush"),
        ),
        sw=types.SimpleNamespace(drain_soon=lambda: tv_order.append("drain")),
    )
    taskview.TaskView.close(tv)
    t.eq(tv_order, ["tv_ungrab", "tv_hide", ("state", "closed"), "tv_release",
                    ("tv_clear", 0, 0, 1920, 1034), "tv_sync", "tv_flush", "drain"],
         "TaskView.close hides overlay, releases redirects, clears root area with overlay geometry, syncs")


def test_lockwatch_and_watch_candidates(t):
    import nfua_alttab
    import windows as winmod
    from nfua_common import lockwatch

    _Session, Switcher = nfua_alttab._daemon_types()

    # P0-1: is_locked uses cached LockWatch.is_locked() without calling lockwatch.is_session_locked()
    fake_lw = MagicMock()
    fake_lw.is_locked.return_value = False
    sw_lock = types.SimpleNamespace(lockwatch=fake_lw)
    with patch.object(lockwatch, "is_session_locked", side_effect=AssertionError("must not fork busctl")), \
         patch.object(lockwatch, "_lockscreen_marker_up", return_value=False):
        t.ok(Switcher.is_locked(sw_lock) is False, "Switcher.is_locked returns False from LockWatch.is_locked()")
        fake_lw.is_locked.return_value = True
        t.ok(Switcher.is_locked(sw_lock) is True, "Switcher.is_locked returns True when LockWatch.is_locked() is True")

    with patch.object(lockwatch, "is_session_locked", side_effect=AssertionError("must not fork busctl")), \
         patch.object(lockwatch, "_lockscreen_marker_up", return_value=True):
        fake_lw.is_locked.return_value = False
        t.ok(Switcher.is_locked(sw_lock) is True, "Switcher.is_locked detects live lockscreen marker without forking")

    # P1-12: _watch_candidates redirects only shown tiles and reuses cached thumbnails under fullscreen uncomposited X11
    def mkwin(xid, mapped=True, minimized=False, fullscreen=False, bypass=False):
        w = winmod.Win()
        w.xid, w.mapped, w.minimized, w.fullscreen, w.bypass = xid, mapped, minimized, fullscreen, bypass
        return w

    w_game = mkwin(1, fullscreen=True)
    w_cached = mkwin(2)
    w_uncached = mkwin(3)
    w_minimized = mkwin(4, minimized=True)
    w_unshown = mkwin(5)

    sw_cand = types.SimpleNamespace(
        x=types.SimpleNamespace(compositor_running=lambda: False),
        windows=types.SimpleNamespace(active=1),
        thumbs=types.SimpleNamespace(watched={}, cache={2: (b"x", 1, 1, 4)}),
    )
    wins = [w_game, w_cached, w_uncached, w_minimized, w_unshown]
    tiles = [{"x": 0}, {"x": 1}, {"x": 2}, {"x": 3}]  # w_unshown has no tile
    got_uncomp = [w.xid for w in Switcher._watch_candidates(sw_cand, wins, tiles)]
    t.eq(got_uncomp, [3],
         "uncomposited + active fullscreen reuses cached tile and skips fullscreen/minimized/unshown", got_uncomp)

    sw_cand.x = types.SimpleNamespace(compositor_running=lambda: True)
    got_comp = [w.xid for w in Switcher._watch_candidates(sw_cand, wins, tiles)]
    t.eq(got_comp, [2, 3],
         "composited X11 watches shown eligible tiles (still skips fullscreen/minimized/unshown)", got_comp)

    sw_cand.x = types.SimpleNamespace(compositor_running=lambda: False)
    sw_cand.windows.active = 2  # normal window active
    got_norm = [w.xid for w in Switcher._watch_candidates(sw_cand, wins, tiles)]
    t.eq(got_norm, [2, 3],
         "uncomposited without active fullscreen watches shown normal tiles", got_norm)


def main():
    t = Checks("nfua-alttab unit")
    test_is_valid_capture(t)
    test_thumbs_and_panel_fallback(t)
    test_x_clear_and_shrink_guards(t)
    test_end_and_taskview_repaint(t)
    test_lockwatch_and_watch_candidates(t)
    return t.finish()


if __name__ == "__main__":
    sys.exit(main())
