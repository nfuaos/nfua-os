"""A desktop notification when a backup ends or fails (notify-send; the shell's notification
server shows it). $NFUA_BACKUP_NOTIFY names a stand-in; in a test harness without it nothing is
sent."""
import os
import shutil
import subprocess

from . import APP, DISPLAY_NAME, safety


def send(summary, body="", urgent=False):
    cmd = os.environ.get("NFUA_BACKUP_NOTIFY")
    if not cmd:
        if safety.in_harness():
            return False
        cmd = shutil.which("notify-send")
    if not cmd:
        return False
    argv = [cmd, "-a", DISPLAY_NAME, "-i", APP, "-u", "critical" if urgent else "normal", summary, body]
    try:
        subprocess.run(argv, capture_output=True, timeout=10)
        return True
    except (OSError, subprocess.SubprocessError):
        return False
