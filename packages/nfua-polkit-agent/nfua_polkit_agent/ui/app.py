"""Application entrypoint for daemon mode and read-only UI preview mode."""
import json
import os
import pwd
import sys

from PyQt6.QtGui import QIcon, QPixmap
from PyQt6.QtWidgets import QApplication

from nfua_common import instance, theme
from nfua_common.qt import crash, svgpaint, widgets
from nfua_common.qt import mode as qmode
from nfua_common.qt.instance import QtLineServer
from nfua_common.qt.signals import quit_on_signals

from .. import APP, DISPLAY_NAME, agent, harden_memory
from . import dialog, look

HERE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.realpath(__file__))))
SVG_ICON = os.path.join(HERE, "assets", "nfua-polkit-agent.svg")
SOCK = instance.socket_path(APP)


def svg_pixmap(size):
    if os.path.isfile(SVG_ICON):
        with open(SVG_ICON, "rb") as f:
            img = svgpaint.render(f.read(), size)
        if img is not None and not img.isNull():
            return QPixmap.fromImage(img)
        pm = QPixmap(SVG_ICON)
        if not pm.isNull():
            return pm.scaled(size, size)
    pm = QPixmap(size, size)
    pm.fill()
    return pm


def app_icon():
    ic = QIcon()
    for z in (16, 24, 32, 48, 64):
        pm = svg_pixmap(z)
        if not pm.isNull():
            ic.addPixmap(pm)
    return ic


class DaemonController:
    """Idle-zero D-Bus Polkit authentication agent daemon."""

    def __init__(self, app, lk, bus_address=None):
        self.app = app
        self.lk = lk
        self.active_dialog = None
        self._quitting = False
        self._icon = app_icon()
        self.app.setWindowIcon(self._icon)
        self.service = agent.PolkitAgentService(bus_address=bus_address, parent=app)
        self.service.request_ready.connect(self._on_request_ready)
        self.service.request_cancelled.connect(self._on_request_cancelled)
        self.server = None
        self.mode_follow = None

    def start(self, lock_fd):
        self._lock_fd = lock_fd
        self.server = QtLineServer(instance.socket_path(APP), self._handle_line, parent=self.app)
        if not self.server.listen():
            print("%s: another instance is listening on socket" % APP, file=sys.stderr)
            return False
        self.mode_follow = qmode.follow(
            self.app,
            self._restyle,
            which="apps",
            colours=look.table,
        )
        quit_on_signals(self.app, self.quit)
        ok = self.service.start()
        if self.service.conn is None:
            print("%s: failed to connect to D-Bus (%s)" % (APP, self.service.last_error), file=sys.stderr)
            self.cleanup()
            return False
        if not ok and self.service.last_error:
            print("%s: waiting for PolicyKit Authority (%s)" % (APP, self.service.last_error), file=sys.stderr)
        return True

    def _restyle(self, c, m):
        look.use(m, c)
        self.app.setStyleSheet(self.lk.qss())
        if self.active_dialog is not None:
            self.active_dialog.restyle_theme()

    def _on_request_ready(self, req):
        if self._quitting:
            self.service.finish_request(req, False, "Authentication agent shutting down")
            return
        dlg = dialog.PolkitAuthDialog(self.lk, req, demo=False, on_done=self._on_dialog_done)
        dlg.setWindowIcon(self._icon)
        self.active_dialog = dlg
        dlg.show_raised()

    def _on_dialog_done(self, req, ok, reason):
        if self.active_dialog is not None and self.active_dialog.req is req:
            self.active_dialog = None
        self.service.finish_request(req, ok, reason)

    def _on_request_cancelled(self, cookie):
        dlg = self.active_dialog
        if dlg is not None and dlg.req.cookie == cookie:
            self.active_dialog = None
            dlg.external_cancel()

    def _status_payload(self):
        act = self.service.active_request
        st = {
            "running": True,
            "pid": os.getpid(),
            "registered": bool(self.service.registered),
            "visible": bool(self.active_dialog is not None and self.active_dialog.isVisible()),
            "pending_count": int(self.service.pending_count),
            "active_action": act.action_id if act is not None else None,
            "tray_icon": False,
        }
        if self.service.last_error:
            st["registration_error"] = self.service.last_error
        st.update(theme.status_fields("apps", has_light=True))
        return st

    def _handle_line(self, line, _peer_pid):
        cmd = (line or "").strip()
        if cmd == "PING":
            return "PONG"
        if cmd == "STATUS":
            return json.dumps(self._status_payload(), ensure_ascii=False)
        if cmd == "QUIT":
            return ("OK", self.quit)
        return "ERR unknown command"

    def cleanup(self):
        if self.active_dialog is not None:
            dlg = self.active_dialog
            self.active_dialog = None
            dlg.external_cancel()
        self.service.stop()
        if self.mode_follow is not None:
            self.mode_follow.stop()
            self.mode_follow = None
        if self.server is not None:
            self.server.close()
            self.server = None

    def quit(self):
        if self._quitting:
            return
        self._quitting = True
        self.cleanup()
        self.app.quit()


def run_daemon(bus_address=None):
    """Run the resident user-space Polkit agent daemon (0% idle CPU, no tray icon)."""
    harden_memory()
    lock_fd = instance.lock(APP, display=False)
    if lock_fd is None:
        return 0

    with widgets.plain_platform_theme(drop_gl=True):
        qa = QApplication([APP])
    qa.setApplicationName(APP)
    qa.setApplicationDisplayName(DISPLAY_NAME)
    qa.setQuitOnLastWindowClosed(False)
    crash.install(qa, APP)

    lk = look.Look()
    qa.setFont(lk.font())
    ctrl = DaemonController(qa, lk, bus_address=bus_address)
    if not ctrl.start(lock_fd):
        return 1
    try:
        return qa.exec()
    finally:
        ctrl.cleanup()


def run_demo(destructive=False, mode_pin=None):
    """Show a read-only preview of the authentication dialog (never registers or runs helper)."""
    with widgets.plain_platform_theme(drop_gl=True):
        qa = QApplication([APP])
    qa.setApplicationName(APP)
    qa.setApplicationDisplayName(DISPLAY_NAME)
    crash.install(qa, APP)

    lk = look.Look()
    qa.setFont(lk.font())
    dlg_ref = []

    def restyle(c, m):
        look.use(m, c)
        qa.setStyleSheet(lk.qss())
        if dlg_ref:
            dlg_ref[0].restyle_theme()

    mf = qmode.follow(qa, restyle, which="apps", colours=look.table, pin=mode_pin)

    pw = pwd.getpwuid(os.getuid())
    if destructive:
        req = agent.AuthRequest(
            action_id="io.github.nfuaos.diskmgmt.format",
            message="Format partition /dev/nvme0n1p3 as ext4 (all existing data on this volume will be erased)",
            icon_name="drive-harddisk",
            details={
                "program": "/usr/bin/nfua-diskmgmt",
                "device": "/dev/nvme0n1p3",
                "filesystem": "ext4",
            },
            cookie="demo-destructive-cookie",
            identities=[("unix-user", {"uid": pw.pw_uid})],
            invocation=None,
        )
    else:
        req = agent.AuthRequest(
            action_id="io.github.nfuaos.settings.apply",
            message="Authentication is required to apply system configuration changes",
            icon_name="preferences-system",
            details={
                "program": "/usr/bin/nfua-settings",
                "unit": "system-tuning",
            },
            cookie="demo-standard-cookie",
            identities=[("unix-user", {"uid": pw.pw_uid})],
            invocation=None,
        )

    dlg = dialog.PolkitAuthDialog(lk, req, demo=True)
    dlg_ref.append(dlg)
    dlg.setWindowIcon(app_icon())
    dlg.show_raised()
    rc = qa.exec()
    mf.stop()
    return 0 if rc in (0, 1) else rc
