#!/usr/bin/env python3
"""Stand-in for lightdm-gtk-greeter in the fallback tests: a headless greeter (the real
liblightdm through greeter/ldm.py, a GLib loop) that connects, signs in $FALLBACK_USER with
$FALLBACK_PW (test password) and starts the session. Every step goes to $FALLBACK_LOG.
Proves that the launcher's fallback really gets a working LightDM connection."""
import os
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "greeter"))
import gi  # noqa: E402
gi.require_version("GLib", "2.0")
from gi.repository import GLib  # noqa: E402
import ldm  # noqa: E402

LOG = os.environ["FALLBACK_LOG"]


def log(*a):
    with open(LOG, "a") as f:
        f.write(" ".join(str(x) for x in a) + "\n")


def main():
    log("fallback started", "GDK_SCALE=%s" % os.environ.get("GDK_SCALE"))
    loop = GLib.MainLoop()
    g = ldm.Greeter()

    def prompt(text, secret):
        log("prompt", text)
        g.respond(os.environ["FALLBACK_PW"])

    def complete():
        log("complete", g.is_authenticated)
        if g.is_authenticated:
            g.start_session(None)
            log("session requested")
        loop.quit()

    g.on_prompt, g.on_complete = prompt, complete
    g.connect()
    log("fallback connected")
    g.authenticate(os.environ["FALLBACK_USER"])
    GLib.timeout_add_seconds(20, loop.quit)
    loop.run()
    log("fallback done")


if __name__ == "__main__":
    main()
