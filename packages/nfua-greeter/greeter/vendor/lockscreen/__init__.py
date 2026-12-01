"""Stand-in for the lock screen's `lockscreen` package, so the pinned lockui.py imports unchanged.

lockui.py does `from lockscreen import APP, settings as S`. The greeter uses only LockView and the
picture helpers; the per-user settings, socket and runtime folder of the lock screen do not exist
for the user `lightdm`. So this package offers just what the drawing code reads (APP, env(),
settings.cache_dir(), LAYOUT_LABELS) and settings defaults for completeness. Ours, not a copy:
tests/test_vendor.py checks LAYOUT_LABELS and the key names against the real lock screen.
"""
APP = "nfua-greeter"
import os


def env(name, default=None, environ=None):
    """The lock screen's own variable NFUA_LOCKSCREEN_<name> (the drawing code reads CANSUSPEND).
    The greeter sets none of them; tests may."""
    e = os.environ if environ is None else environ
    v = e.get("NFUA_LOCKSCREEN_" + name)
    return default if v is None else v
