"""Temporary "Keep Awake" (Caffeine) sleep/blanking inhibitor (M-123 #6).

Holds a temporary `systemd-inhibit --what=idle:sleep --mode=block` child (and best-effort
`org.freedesktop.ScreenSaver.Inhibit` D-Bus cookie) ONLY while Keep Awake is active.
Never mutates Power Options, xfconf, xset, or any persistent configuration file; auto-releases
on timer expiry, explicit turn-off, daemon quit, or crash (the stdin pipe closes on exit).
"""
import os
import shutil
import subprocess

from nfua_common import automation, paths, scale


def _stub_dir():
    import media
    return media.STUB or os.environ.get("NFUA_AC_STUB") or ""


def _in_test():
    return bool(paths.in_test() or _stub_dir())


def _stub_log(line):
    stub = _stub_dir()
    if not stub:
        return
    try:
        with open(os.path.join(stub, "actions.log"), "a", encoding="utf-8") as f:
            import time
            f.write(time.strftime("%T ") + line + "\n")
    except OSError:
        pass


class Inhibitor:
    """Manage a temporary idle/sleep inhibit handle without touching permanent settings."""

    def __init__(self):
        self.active = False
        self.until = 0.0
        self._proc = None
        self._cookie = None

    def start(self, until=0.0):
        """Enable Keep Awake until unix timestamp UNTIL (0.0 = until turned off)."""
        self.until = float(until or 0.0)
        if self.active:
            _stub_log(f"caffeine update {self.until}")
            return True
        self.active = True
        if _in_test() and not os.environ.get("NFUA_AC_CAFFEINE_CMD"):
            _stub_log(f"caffeine on {self.until}")
            return True
        if automation.in_environ():
            return True
        self._acquire_systemd()
        self._acquire_screensaver()
        return True

    def stop(self):
        """Release any active sleep/blanking inhibitor handle."""
        was = self.active
        self.active = False
        self.until = 0.0
        self._release_systemd()
        self._release_screensaver()
        if was and _in_test() and not os.environ.get("NFUA_AC_CAFFEINE_CMD"):
            _stub_log("caffeine off")

    def _acquire_systemd(self):
        cmd_override = os.environ.get("NFUA_AC_CAFFEINE_CMD")
        if cmd_override:
            argv = [cmd_override, "--what=idle:sleep", "--who=nfua-actioncenter",
                    "--why=Keep Awake", "--mode=block", "cat"]
        else:
            exe = shutil.which("systemd-inhibit")
            if not exe:
                return
            argv = [exe, "--what=idle:sleep", "--who=nfua-actioncenter",
                    "--why=Keep Awake", "--mode=block", "cat"]
        try:
            self._proc = subprocess.Popen(
                argv,
                stdin=subprocess.PIPE,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                env=scale.child_env(),
                start_new_session=True,
                close_fds=True,
            )
        except OSError:
            self._proc = None

    def _release_systemd(self):
        p, self._proc = self._proc, None
        if p is None:
            return
        try:
            if p.stdin:
                p.stdin.close()
        except OSError:
            pass
        if p.poll() is None:
            try:
                p.terminate()
                p.wait(timeout=1.0)
            except Exception:
                try:
                    p.kill()
                    p.wait(timeout=0.5)
                except Exception:
                    pass

    def _acquire_screensaver(self):
        if _in_test() or os.environ.get("NFUA_AC_NO_DBUS") == "1":
            return
        try:
            from PyQt6.QtDBus import QDBus, QDBusConnection, QDBusMessage
            bus = QDBusConnection.sessionBus()
            if not bus.isConnected():
                return
            msg = QDBusMessage.createMethodCall(
                "org.freedesktop.ScreenSaver", "/ScreenSaver",
                "org.freedesktop.ScreenSaver", "Inhibit",
            )
            msg.setArguments(["nfua-actioncenter", "Keep Awake"])
            reply = bus.call(msg, QDBus.CallMode.Block, 400)
            if reply.type() == QDBusMessage.MessageType.ReplyMessage and reply.arguments():
                self._cookie = int(reply.arguments()[0])
        except Exception:
            self._cookie = None

    def _release_screensaver(self):
        cookie, self._cookie = self._cookie, None
        if cookie is None or _in_test() or os.environ.get("NFUA_AC_NO_DBUS") == "1":
            return
        try:
            from PyQt6.QtDBus import QDBus, QDBusConnection, QDBusMessage
            bus = QDBusConnection.sessionBus()
            if not bus.isConnected():
                return
            msg = QDBusMessage.createMethodCall(
                "org.freedesktop.ScreenSaver", "/ScreenSaver",
                "org.freedesktop.ScreenSaver", "UnInhibit",
            )
            msg.setArguments([cookie])
            bus.call(msg, QDBus.CallMode.NoBlock)
        except Exception:
            pass
