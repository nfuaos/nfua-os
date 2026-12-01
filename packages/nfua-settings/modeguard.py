#!/usr/bin/env python3
"""The safety net of a display mode change: puts the OLD metamode back unless it is told "kept".

Settings starts this as a detached process BEFORE it applies a new mode (it survives Settings
crashing, being ended or closed), waits for the line "armed" in the state folder, and only then
changes the mode. This process then waits:

    <dir>/kept      appears  ->  the user pressed "Keep changes": leave, change nothing
    <dir>/revert    appears  ->  "Revert" was pressed (or the dialog was closed): restore now
    neither within SECONDS   ->  restore (nobody answered: Settings is gone, or the screen is black)

    modeguard.py DIR SECONDS "METAMODE STRING IN FORCE BEFORE THE CHANGE"
    modeguard.py DIR SECONDS "xrandr<TAB>[JSON list of xrandr arguments]"   (no NVIDIA driver: the
                                                                 Win+P switcher's layout, project.py)

It restores through the driver, as the mode was set (display.set_metamode: nvidia-settings -a
CurrentMetaMode=…), with the very string it was given; a string without AllowGSYNCCompatible=Off
is never written (display.with_token makes sure of it, set_metamode refuses otherwise). It sets no mode
through xrandr, except the wake-up below. Afterwards it reads the metamode back and writes what happened to <dir>/result:
"kept", "reverted", or "failed: …". When the monitor shows no mode after the revert (the HDMI link did not
train: a black screen), it wakes it first (display.wake_screen: xrandr --auto, the old metamode again,
display-fix when installed) and writes the steps to <dir>/woken. <dir>/pid holds its pid (Settings never ends it by name; it
ends by itself, at the latest a few seconds after SECONDS).
"""
import os
import sys
import time

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
GRACE = 1.0                      # seconds past the dialog's countdown before it acts alone
STEP = 0.1


def _write(path, text):
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        f.write(text)
    os.replace(tmp, path)


def main(argv):
    if len(argv) != 3:
        print(__doc__, file=sys.stderr)
        return 2
    folder, seconds, old = argv[0], float(argv[1]), argv[2]
    import display                                   # the one way a mode is set (and the test fence)
    from model import SetError
    _write(os.path.join(folder, "pid"), str(os.getpid()))
    _write(os.path.join(folder, "armed"), "armed\n")
    end = time.monotonic() + seconds + GRACE
    verdict = None
    while time.monotonic() < end:
        if os.path.exists(os.path.join(folder, "kept")):
            verdict = "kept"
            break
        if os.path.exists(os.path.join(folder, "revert")):
            break
        time.sleep(STEP)
    if verdict == "kept":
        _write(os.path.join(folder, "result"), "kept\n")
        return 0
    try:
        display.restore(old)
        verdict = "reverted"
    except SetError as e:
        verdict = "failed: %s" % e
    # the HDMI link can fail to train on a mode change (a black screen that no click can fix): when the
    # monitor has no mode in force now, wake it the way the black-screen fix does
    names = display.layout_names(old)
    if display.screen_dark(names):
        steps = display.wake_screen(old)
        _write(os.path.join(folder, "woken"), "\n".join(steps) + "\n")
        if display.screen_dark(names):
            verdict = "failed: no picture after the revert (%s)" % "; ".join(steps)
        elif verdict.startswith("failed"):
            verdict = "reverted"                     # the wake-up put the old mode back
    _write(os.path.join(folder, "result"), verdict + "\n")
    return 0 if verdict == "reverted" else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
