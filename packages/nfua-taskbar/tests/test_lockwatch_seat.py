#!/usr/bin/env python3
"""lockwatch.release() on a display that has no default seat (GDK returns None for a display
without input devices, or one going away at a sleep / lock): no crash, the display is still flushed
and synced, and the release is recorded. Stand-ins only: a stand-in display object, a stand-in
Shut Down box module; no X server is opened (run with DISPLAY unset).
Last line: "N checks, M failed"."""
import os
import sys
import types

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
assert not os.environ.get("DISPLAY"), "run with DISPLAY unset (no X server is needed)"
results = []


def check(name, ok, detail=""):
    results.append((name, bool(ok)))
    print("%s  %s%s" % ("ok  " if ok else "FAIL", name, ("   [%s]" % (detail,)) if detail and not ok else ""), flush=True)


class Seat:
    def __init__(self):
        self.ungrabs = 0

    def ungrab(self):
        self.ungrabs += 1


class Display:
    """A stand-in GdkDisplay: get_default_seat() gives SEAT (None = no seat)."""
    def __init__(self, seat):
        self.seat, self.calls = seat, []

    def get_default_seat(self):
        return self.seat

    def flush(self):
        self.calls.append("flush")

    def sync(self):
        self.calls.append("sync")


def main():
    sys.modules["power"] = types.SimpleNamespace(_dialog=None)     # the Shut Down box: not open
    import lockwatch
    real = lockwatch.Gdk.Display.get_default
    try:
        for label, seat in (("no default seat (None)", None), ("a seat", Seat())):
            disp = Display(seat)
            lockwatch.Gdk.Display.get_default = staticmethod(lambda d=disp: d)
            try:
                closed = lockwatch.release("test %s" % label)
                err = None
            except Exception as e:                 # before the fix: AttributeError 'NoneType' ... 'ungrab'
                closed, err = None, "%s: %s" % (type(e).__name__, e)
            check("release() with %s: no exception" % label, err is None, err)
            check("... nothing was open, so nothing is reported closed", closed == [], closed)
            check("... the display is still flushed and synced", disp.calls == ["flush", "sync"], disp.calls)
            check("... the release is recorded", bool(lockwatch.released) and lockwatch.released[-1][0] == "test %s" % label,
                  lockwatch.released[-1:])
            if seat is not None:
                check("... a real seat is ungrabbed once", seat.ungrabs == 1, seat.ungrabs)
        lockwatch.Gdk.Display.get_default = staticmethod(lambda: None)
        try:
            lockwatch.release("no display")
            err = None
        except Exception as e:
            err = "%s: %s" % (type(e).__name__, e)
        check("release() with no display at all: no exception", err is None, err)
    finally:
        lockwatch.Gdk.Display.get_default = real
    failed = [n for n, ok in results if not ok]
    print("\n%d checks, %d failed" % (len(results), len(failed)))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
