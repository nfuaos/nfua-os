"""Regression tests for LockWatch integration in Notification Center.

Tests run inside `nfua_hidden` (private D-Bus session bus, offscreen Qt via common.py):
  - LockScreen.Locking and sleep signals close open panel, open QMenus, and visible/queued toasts
  - Daemon.show() and Daemon.toggle() refuse while locked
  - Daemon._maybe_toast() suppresses toast popups and audio while locked, while still storing
    the notification in self.store
  - Daemon._play_sound() suppresses audio while locked
  - LockWatch closes cleanly on Daemon.quit()
"""
import common
from common import check, notif
import os
import subprocess
import sys
import time

from PyQt6.QtCore import QPoint, QTimer
from PyQt6.QtWidgets import QApplication, QMenu

os.environ["NFUA_LOCK_STATE"] = "0"
app = QApplication(sys.argv[:1])

import actioncenter  # noqa: E402
import tiles as tiles_mod  # noqa: E402

# Stub sound command so _play_sound exercises its spawn path without real audio
sound_stub = os.path.join(common.TMP, "sound-stub.sh")
sound_log = os.path.join(common.TMP, "sound.log")
with open(sound_stub, "w", encoding="utf-8") as f:
    f.write(f"#!/bin/sh\necho \"$@\" >> {sound_log!r}\n")
os.chmod(sound_stub, 0o755)
os.environ["NFUA_AC_SOUND_CMD"] = sound_stub


def wait_until(pred, timeout=3.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        app.processEvents()
        if pred():
            return True
        time.sleep(0.01)
    return bool(pred())


d = actioncenter.Daemon(app)
check(d.lockwatch is not None and d.lockwatch.wait_ready(timeout=3.0), "LockWatch started and ready")

# 1) Open panel + open a QMenu, then emit Locking on session bus
check(d.show() is True and d.panel.isVisible(), "panel opens while unlocked")
m = QMenu(d.panel)
m.addAction("Item 1")
m.popup(d.panel.mapToGlobal(QPoint(10, 10)))
app.processEvents()
check(m.isVisible(), "QMenu visible before lock")

# Also test an exec()-style menu unwinding when Locking fires
m_exec = QMenu(d.panel)
m_exec.addAction("Exec Item")
QTimer.singleShot(80, lambda: subprocess.run(
    ["gdbus", "emit", "--session", "--object-path", "/io/github/nfuaos/LockScreen",
     "--signal", "io.github.nfuaos.LockScreen.Locking"],
    check=True, capture_output=True, timeout=5,
))
m_exec.exec(d.panel.mapToGlobal(QPoint(15, 15)))
ok_closed = wait_until(lambda: not d.panel.isVisible() and not m.isVisible() and not m_exec.isVisible()
                       and QApplication.activePopupWidget() is None)
check(ok_closed, "LockScreen.Locking closes panel, popup QMenus, and exec QMenu")
check(d.lockwatch.locked is True, "LockWatch.locked becomes True on Locking signal")

# 2) While locked via lockwatch.locked: show/toggle refuse, notifications stored without toast or sound
check(d.show() is False and not d.panel.isVisible(), "Daemon.show() refused while lockwatch.locked")
check(d.toggle() is False and not d.panel.isVisible(), "Daemon.toggle() refused while lockwatch.locked")

sounds_before = d.sounds
suppressed_before = d.toasts.suppressed
d.on_notify(notif(101, summary="Locked Msg", body="Keep in history", hints={"sound-name": "message-new-instant"}))
app.processEvents()
check(d.store.count() == 1 and d.store.entries[-1]["summary"] == "Locked Msg",
      "notification still saved into store while locked", d.store.entries)
check(d.toasts.visible_uids() == [] and d.toasts.queue == [],
      "no toast popped or queued while locked", (d.toasts.visible_uids(), d.toasts.queue))
check(d.toasts.suppressed == suppressed_before + 1, "suppressed counter incremented while locked")
check(d.sounds == sounds_before and not os.path.exists(sound_log), "audio suppressed while locked")

# Direct _play_sound call is also suppressed while locked
d._play_sound({"sound-name": "bell"}, {"urgency": 1})
check(d.sounds == sounds_before, "_play_sound suppresses audio directly while locked")

# 3) Unlock -> toasts & panel work again; then show toasts + open menu and emit sleep lock
d.lockwatch._set_locked(False)
os.environ["NFUA_LOCK_STATE"] = "0"
d.on_notify(notif(102, summary="Unlocked Msg", body="Show toast", hints={"sound-name": "message-new-instant"}))
app.processEvents()
check(len(d.toasts.visible_uids()) == 1, "toast shows after unlock", d.toasts.visible_uids())
check(d.sounds == sounds_before + 1, "audio plays after unlock", d.sounds)

# Emit sleep lock -> visible toasts must be hidden immediately
d.lockwatch._emit_lock("sleep")
check(wait_until(lambda: d.toasts.visible_uids() == [] and d.toasts.queue == []),
      "sleep lock calls toasts.hide_all()", (d.toasts.visible_uids(), d.toasts.queue))

# 4) is_session_locked() override (NFUA_LOCK_STATE=1) even if lockwatch.locked is False
d.lockwatch._set_locked(False)
os.environ["NFUA_LOCK_STATE"] = "1"
check(d.show() is False and not d.panel.isVisible(), "show() refused when is_session_locked() is True")
check(d.toggle() is False and not d.panel.isVisible(), "toggle() refused when is_session_locked() is True")
s_prev = d.sounds
d.on_notify(notif(103, summary="Override Lock", body="Store only"))
app.processEvents()
check(d.store.count() == 3 and d.toasts.visible_uids() == [] and d.sounds == s_prev,
      "is_session_locked() stores notification without toast or sound")

# 5) Clean exit closes LockWatch
os.environ.pop("NFUA_LOCK_STATE", None)
d.quit()
check(d.lockwatch is None, "Daemon.quit() closes LockWatch cleanly")

sys.exit(common.done("lockwatch"))
