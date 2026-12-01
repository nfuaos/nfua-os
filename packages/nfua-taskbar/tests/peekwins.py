#!/usr/bin/env python3
"""Stand-in windows for the Peek test (hidden screen only): five normal ones, one maximized, one
fullscreen (kept behind the others so the Show desktop strip stays reachable), one minimized, and a
dialog transient for the first. WM_CLASS Peekwin. Runs until killed."""
import os
import gi
gi.require_version("Gtk", "3.0")
from gi.repository import GLib, Gtk   # noqa: E402
assert os.environ.get("DISPLAY") not in (":0", ":0.0", None, ""), "never :0"
wins = []


def make(title, x, y):
    w = Gtk.Window(title=title)
    w.set_wmclass("peekwin", "Peekwin")
    w.set_default_size(700, 500)
    w.move(x, y)
    w.add(Gtk.Label(label=title))
    w.show_all()
    wins.append(w)
    return w


full = make("pk-fullscreen", 50, 50)
full.fullscreen()
maxi = make("pk-maximized", 80, 80)
maxi.maximize()
mini = make("pk-minimized", 120, 120)
normal = [make("pk-normal-%d" % i, 200 + 260 * i, 150 + 90 * i) for i in range(5)]
dlg = Gtk.Window(title="pk-dialog", type_hint=1)    # GDK_WINDOW_TYPE_HINT_DIALOG
dlg.set_wmclass("peekwin", "Peekwin")
dlg.set_transient_for(normal[0])
dlg.set_default_size(300, 200)
dlg.add(Gtk.Label(label="dialog"))
dlg.show_all()


def settle():
    mini.iconify()
    normal[-1].present()        # a normal window in front, the fullscreen one behind
    return False


GLib.timeout_add(1500, settle)


def toast():
    """SIGUSR1: a notification pops up for a second (as the Action Center's toasts do)."""
    t = Gtk.Window(title="pk-toast", type_hint=13)    # GDK_WINDOW_TYPE_HINT_NOTIFICATION
    t.set_wmclass("peektoast", "Peektoast")
    t.set_accept_focus(False)
    t.set_default_size(300, 100)
    t.move(3400, 1800)
    t.show_all()
    GLib.timeout_add(1000, lambda: t.destroy() or False)
    return True


def steal():
    """SIGUSR2: an app raises one of its windows (a chat message, a finished download)."""
    normal[2].present()
    return True


import signal   # noqa: E402
GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGUSR1, toast)
GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGUSR2, steal)
Gtk.main()
