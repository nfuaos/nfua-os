#!/usr/bin/env python3
"""Dummy windows for the hidden-screen tests.
  fakewin.py N [--size WxH] [--animate K] [--skip K] [--class NAME] [--prefix TEXT] [--undecorated]
Opens N plain windows "<prefix> 1".."<prefix> N", each one flat colour with its number in the corner.
--animate K: the first K windows repaint 20 times a second (a moving white square).
--skip K: the last K windows are skip-taskbar. --undecorated: no title bar / border (as a borderless game).  Prints "xid <n> <id>" per window, then "ready".
A line "quit" on stdin (or closing stdin) ends it; windows also close normally (WM_DELETE)."""
import sys

import gi
gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, GLib, Gtk  # noqa: E402

args = sys.argv[1:]


def opt(name, default):
    if name in args:
        i = args.index(name)
        v = args[i + 1]
        del args[i:i + 2]
        return v
    return default


size = [int(v) for v in opt("--size", "900x600").split("x")]
animate = int(opt("--animate", "0"))
skip = int(opt("--skip", "0"))
klass = opt("--class", "Fakewin")
prefix = opt("--prefix", "Window")
undecorated = "--undecorated" in args
if undecorated:
    args.remove("--undecorated")
n = int(args[0]) if args else 3
COLOURS = [(0.80, 0.20, 0.20), (0.20, 0.60, 0.20), (0.20, 0.35, 0.80), (0.80, 0.60, 0.10), (0.55, 0.25, 0.70),
           (0.10, 0.60, 0.65), (0.85, 0.40, 0.10), (0.45, 0.45, 0.45)]
GLib.set_prgname(klass.lower())
wins = []
tick = [0]


css = Gtk.CssProvider()
css.load_from_data(("".join(".c%d { background: rgb(%d,%d,%d); }\n" % (i, r * 255, g * 255, b * 255)
                            for i, (r, g, b) in enumerate(COLOURS))
                    + ".num { color: white; font: 60px sans-serif; } .bar { background: white; }").encode())
Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(), css, 800)
bars = []
for i in range(n):
    w = Gtk.Window(title="%s %d" % (prefix, i + 1))
    w.set_wmclass(klass.lower(), klass)
    w.set_default_size(size[0] // 2, size[1] // 2)          # GDK_SCALE=2: logical px
    if i >= n - skip:
        w.set_skip_taskbar_hint(True)
    if undecorated:
        w.set_decorated(False)
    w.get_style_context().add_class("c%d" % (i % len(COLOURS)))
    fixed = Gtk.Fixed()
    num = Gtk.Label(label=str(i + 1))
    num.get_style_context().add_class("num")
    fixed.put(num, 20, 10)
    if i < animate:
        bar = Gtk.Box()
        bar.set_size_request(30, 30)
        bar.get_style_context().add_class("bar")
        fixed.put(bar, 0, 100)
        bars.append((fixed, bar))
    w.add(fixed)
    w.connect("destroy", lambda w: (wins.remove(w), wins or Gtk.main_quit()))
    w.show_all()
    wins.append(w)
    while Gtk.events_pending():
        Gtk.main_iteration()
    print("xid %d %d" % (i + 1, w.get_window().get_xid()), flush=True)

if animate:
    def step():
        tick[0] += 1
        for fixed, bar in bars:
            fixed.move(bar, (tick[0] * 6) % 300, 100)
        return True
    GLib.timeout_add(50, step)


def stdin_line(ch, cond):
    line = ch.readline()
    if not line or line.strip() == "quit":
        Gtk.main_quit()
        return False
    return True


GLib.io_add_watch(sys.stdin, GLib.IO_IN | GLib.IO_HUP, stdin_line)
print("ready", flush=True)
Gtk.main()
