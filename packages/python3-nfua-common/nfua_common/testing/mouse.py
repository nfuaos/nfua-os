"""Real mouse input for tests on the harness's hidden screen (XTest, through `testing.keys`).

Same guard as the keys: only the harness session's own Xvfb, never `:0` (`keys.Refused`).
Positions are DEVICE pixels of the hidden screen (a widget at logical (x, y) on the 200 %
screen is at 2x, 2y; `widget.mapToGlobal(p) * widget.devicePixelRatioF()`).

    from nfua_common.testing import keys, mouse
    mouse.move(400, 300)                       # the pointer really moves (hover, tooltips)
    mouse.click(400, 300)                      # left click there;  button=3 right, count=2 double
    mouse.drag((100, 100), (500, 400))         # press, move in steps, release
    keys.hold("ctrl"); mouse.drag(a, b); time.sleep(0.3); keys.release("ctrl")    # Ctrl-drag
    mouse.scroll(-3)                           # three notches down (positive = up)
    mouse.down(1); mouse.move(...); mouse.up(1)          # the bare pieces
    mouse.position()                           # (x, y) now

Bash (inside nfua_hidden):  nfua_mouse move X Y | click [X Y] [--button N] [--count N] |
                           drag X1 Y1 X2 Y2 [--button N] | scroll N | position

A click or a drag goes to whatever is under the pointer, as with a real mouse: raise the
window first (`widgets.raise_window`) and, to be sure, `keys.wait_active(window_id)`.
"""

import ctypes
import sys
import time

from nfua_common.testing import keys

STEP = 0.02


def _send_motion(x, y):
    xlib, xt = keys._libs()
    d = keys._dpy()
    xt.XTestFakeMotionEvent(d, -1, int(x), int(y), 0)
    xlib.XSync(d, 0)


def _send_button(button, press):
    xlib, xt = keys._libs()
    d = keys._dpy()
    xt.XTestFakeButtonEvent(d, int(button), 1 if press else 0, 0)
    xlib.XSync(d, 0)


def position():
    """(x, y) of the pointer on the hidden screen, device pixels."""
    xlib, _xt = keys._libs()
    d = keys._dpy()
    UL, I, UI = ctypes.c_ulong, ctypes.c_int, ctypes.c_uint
    root, child, rx, ry, wx, wy, mask = UL(), UL(), I(), I(), I(), I(), UI()
    xlib.XQueryPointer(d, xlib.XDefaultRootWindow(d), ctypes.byref(root), ctypes.byref(child), ctypes.byref(rx),
                       ctypes.byref(ry), ctypes.byref(wx), ctypes.byref(wy), ctypes.byref(mask))
    return rx.value, ry.value


def move(x, y, settle=STEP):
    """Put the pointer at (x, y)."""
    _send_motion(x, y)
    if settle:
        time.sleep(settle)


def glide(x, y, steps=8, step=STEP):
    """Move there in `steps` straight pieces (what a hand does; hover effects, drag starts)."""
    x0, y0 = position()
    for i in range(1, max(1, steps) + 1):
        _send_motion(x0 + (x - x0) * i / steps, y0 + (y - y0) * i / steps)
        time.sleep(step)


def down(button=1):
    """Button down, nothing else (1 left, 2 middle, 3 right)."""
    _send_button(button, True)


def up(button=1):
    _send_button(button, False)


def click(x=None, y=None, button=1, count=1, window=None, step=STEP):
    """Click at (x, y), or where the pointer is. count=2: a double click. `window`: first wait
    until that window is the active one (as `keys.press` does)."""
    keys.wait_active(window if window is not None else 0)
    if x is not None:
        move(x, y, settle=step)
    for i in range(count):
        _send_button(button, True)
        time.sleep(step)
        _send_button(button, False)
        time.sleep(step)


def drag(start, end, button=1, steps=10, step=STEP, hold=0.1):
    """Press at `start`, move to `end` in `steps` pieces, release. `hold`: pause after the
    press and before the release (drag thresholds, drop targets that need a moment)."""
    move(*start, settle=step)
    _send_button(button, True)
    time.sleep(hold)
    try:
        glide(end[0], end[1], steps=steps, step=step)
        time.sleep(hold)
    finally:
        _send_button(button, False)
    time.sleep(step)


def scroll(notches, x=None, y=None, step=STEP):
    """Turn the wheel: positive = up (button 4), negative = down (button 5)."""
    if x is not None:
        move(x, y, settle=step)
    button = 4 if notches > 0 else 5
    for _ in range(abs(int(notches))):
        _send_button(button, True)
        _send_button(button, False)
        time.sleep(step)


def main(argv):
    usage = ("usage: nfua_mouse move X Y | click [X Y] [--button N] [--count N] | drag X1 Y1 X2 Y2 [--button N] | "
             "scroll N | down [N] | up [N] | position")
    opts = {"--button": 1, "--count": 1}
    try:
        rest = []
        it = iter(argv)
        for a in it:
            if a in opts:
                opts[a] = int(next(it))
            else:
                rest.append(a)
        if not rest:
            raise ValueError
        op, nums = rest[0], [int(v) for v in rest[1:]]
        if op == "move" and len(nums) == 2:
            move(*nums)
        elif op == "click" and len(nums) in (0, 2):
            click(*nums, button=opts["--button"], count=opts["--count"])
        elif op == "drag" and len(nums) == 4:
            drag(nums[:2], nums[2:], button=opts["--button"])
        elif op == "scroll" and len(nums) == 1:
            scroll(nums[0])
        elif op in ("down", "up") and len(nums) <= 1:
            (down if op == "down" else up)(nums[0] if nums else opts["--button"])
        elif op == "position" and not nums:
            print("%d %d" % position())
        else:
            raise ValueError
    except (ValueError, StopIteration):
        print(usage, file=sys.stderr)
        return 2
    except keys.Refused as e:
        print(e, file=sys.stderr)
        return 3
    except RuntimeError as e:
        print(e, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
