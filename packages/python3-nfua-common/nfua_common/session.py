"""What kind of session this is (0.2.42, contract K4; standard library only).

    from nfua_common import session
    session.is_live()        # True on the live USB session (the installer's image), False otherwise

The live image boots with `boot=casper` on the kernel command line (the same test as the live
session's own start step). No file in /etc/skel or the home folder is used as a marker: the
installer copies the live user's skeleton before the live parts are removed, so such a marker
would reach the installed system's first user.

Uses: Welcome (`--first-sign-in` does nothing), the lock screen (no lock), Power Options (no idle
sleep), the taskbar / Start menu ("Install NFUA OS").

Tests: `$NFUA_SYSROOT` (a folder) is put in front of /proc/cmdline, as in `nfua_common.hw`;
`is_live(cmdline_text=...)` takes the text itself.
"""
import os

ENV_ROOT = "NFUA_SYSROOT"
CMDLINE = "/proc/cmdline"
LIVE_WORDS = ("boot=casper",)


def _root(environ=None):
    env = os.environ if environ is None else environ
    r = env.get(ENV_ROOT, "")
    return r.rstrip("/") if r and r != "/" else ""


def cmdline(environ=None):
    """The kernel command line ("" when it cannot be read)."""
    try:
        with open(_root(environ) + CMDLINE, encoding="utf-8", errors="replace") as f:
            return f.read(65536).strip()
    except OSError:
        return ""


def is_live(environ=None, cmdline_text=None):
    """True when the kernel command line has `boot=casper` as one word (the live session)."""
    text = cmdline(environ) if cmdline_text is None else cmdline_text
    return any(w in LIVE_WORDS for w in text.split())
