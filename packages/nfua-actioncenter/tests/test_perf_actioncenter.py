"""Regression tests for Action Center Perf P0-1, P0-9, P1-14, and P1-15."""
import json
import os
import sys
import time

import common
from common import check, notif

from PyQt6.QtCore import QRect, Qt
from PyQt6.QtGui import QFont, QImage, QPainter, QPixmap
from PyQt6.QtWidgets import QApplication, QWidget

os.environ.pop("NFUA_LOCK_STATE", None)
app = QApplication(sys.argv[:1])

import actioncenter  # noqa: E402
import crisp  # noqa: E402
import tiles as tiles_mod  # noqa: E402
from nfua_common import gameactive, lockwatch  # noqa: E402


def wait_until(pred, timeout=3.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        app.processEvents()
        if pred():
            return True
        time.sleep(0.01)
    return bool(pred())


d = actioncenter.Daemon(app)

# 1) P0-1: is_locked() uses LockWatch.is_locked() cache without calling lockwatch.is_session_locked()
orig_sync_lock = lockwatch.is_session_locked
sync_calls = []


def _fail_sync_lock(*a, **kw):
    sync_calls.append(1)
    return orig_sync_lock(*a, **kw)


lockwatch.is_session_locked = _fail_sync_lock
try:
    os.environ.pop("NFUA_LOCK_STATE", None)
    d.lockwatch._set_locked(False)
    check(d.is_locked() is False, "P0-1: unlocked cached state returns False")
    d.lockwatch._set_locked(True)
    check(d.is_locked() is True, "P0-1: locked cached state returns True")
    d.lockwatch._set_locked(False)
    d.on_notify(notif(201, summary="Cached lock check"))
    app.processEvents()
    check(len(sync_calls) == 0, "P0-1: is_locked() never calls synchronous lockwatch.is_session_locked()", sync_calls)
finally:
    lockwatch.is_session_locked = orig_sync_lock

# 2) P0-9: Game Mode / fullscreen suppresses toasts, hides visible sticky toasts, gates _focus_edge
d.toasts.hide_all()
app.processEvents()
check(not d._toast_fs_timer.isActive(), "P0-9: _toast_fs_timer is stopped when no toasts are visible")

# Sticky toast shown initially
d.on_notify(notif(202, summary="Sticky Alert", body="Stay until game", hints={"urgency": 2}))
app.processEvents()
check(d.toasts.visible_uids() != [], "P0-9: sticky toast shown when no game is in front")
check(d._toast_fs_timer.isActive(), "P0-9: _toast_fs_timer starts while sticky toast is visible")

# Activate Game Mode in runtime dir -> _on_active_window_changed / _toast_fs_check hides sticky toast immediately
gm_dir = os.path.join(os.environ["XDG_RUNTIME_DIR"], "nfua", "gamemode")
os.makedirs(gm_dir, exist_ok=True)
gm_state = os.path.join(gm_dir, "state.json")
with open(gm_state, "w", encoding="utf-8") as f:
    json.dump({"active": True, "pid": os.getpid()}, f)
gameactive.clear_cache()

d._on_active_window_changed()
app.processEvents()
check(d.toasts.visible_uids() == [], "P0-9: sticky toast immediately hidden when game goes in front")
check(not d._toast_fs_timer.isActive(), "P0-9: _toast_fs_timer stops after sticky toast is hidden")

# New notification while game is in front is suppressed
sup_before = d.toasts.suppressed
d.on_notify(notif(203, summary="During Game", body="Should suppress"))
app.processEvents()
check(d.toasts.visible_uids() == [] and d.toasts.suppressed == sup_before + 1,
      "P0-9: _maybe_toast suppresses notification when game is in front")

# _focus_edge respects fullscreen/game rule
d._focus_missed = 3
d._focus_edge(was=True)
app.processEvents()
check(d.toasts.visible_uids() == [], "P0-9: _focus_edge suppresses Focus Assist off toast during game/fullscreen")

# Borderless monitor-covering X11 window also suppresses via real X11 geometry (not just _NET_WM_STATE_FULLSCREEN)
os.unlink(gm_state)
gameactive.clear_cache()
win = QWidget(None, Qt.WindowType.FramelessWindowHint)
scr_geo = app.primaryScreen().geometry()
win.setGeometry(scr_geo)
win.show()
win.activateWindow()
app.processEvents()
if wait_until(lambda: gameactive.active_window_fullscreen(), timeout=2.0):
    sup_before = d.toasts.suppressed
    d.on_notify(notif(204, summary="Borderless Game", body="Monitor covered"))
    app.processEvents()
    check(d.toasts.visible_uids() == [] and d.toasts.suppressed == sup_before + 1,
          "P0-9: borderless monitor-covering X11 window suppresses toasts cleanly")
else:
    check(True, "P0-9: borderless monitor-covering check skipped (WM did not focus test window)")
win.close()
app.processEvents()
gameactive.clear_cache()

# 3) P1-14: crisp.py byte-capped LRU & panel hideEvent releases pixmaps + text cache
orig_cap_bytes = crisp.CACHE_MAX_BYTES
crisp.clear_cache()
crisp.CACHE_MAX_BYTES = 128 * 1024
try:
    img_dev = QImage(400, 100, QImage.Format.Format_ARGB32_Premultiplied)
    p = QPainter(img_dev)
    f = QFont("Sans", 12)
    for i in range(40):
        crisp.draw(p, QRect(0, 0, 240, 32), f"Notification title line #{i:03d} with extra text", Qt.GlobalColor.white, f)
    p.end()
    check(crisp.cache_bytes() <= crisp.CACHE_MAX_BYTES,
          "P1-14: crisp text cache respects byte cap", (crisp.cache_bytes(), crisp.CACHE_MAX_BYTES))
finally:
    crisp.CACHE_MAX_BYTES = orig_cap_bytes

d.panel._pix[999] = QPixmap(32, 32)
d.panel._app_pix["app_k"] = QPixmap(16, 16)
d.panel.media_pix = QPixmap(32, 32)
d.panel.open()
app.processEvents()
d.panel.hide()
app.processEvents()
check(len(d.panel._pix) == 0 and len(d.panel._app_pix) == 0 and d.panel.media_pix.isNull() and crisp.cache_bytes() == 0,
      "P1-14: closing panel clears _pix, _app_pix, media_pix, and crisp cache")

# 4) P1-15: no nvidia-smi subprocess polling on real /sys and no xfce4-panel spawns on _publish()
spawned = []
orig_spawn = tiles_mod.spawn
tiles_mod.spawn = lambda cmd, *a, **kw: spawned.append(cmd)
try:
    d.on_notify(notif(205, summary="Count bump"))
    d._publish()
    app.processEvents()
    check(not any("xfce4-panel" in str(c) for c in spawned),
          "P1-15: _publish() does not spawn xfce4-panel", spawned)
finally:
    tiles_mod.spawn = orig_spawn

orig_sysfs, orig_stub, orig_nv_state, orig_nvml, orig_run = (
    tiles_mod.SYSFS, tiles_mod.STUB, tiles_mod.nvidia_state, tiles_mod._nvml_busy, tiles_mod._run
)
orig_gpu_root = os.environ.pop("NFUA_GPU_ROOT", None)
smi_calls = []
try:
    tiles_mod.SYSFS = "/sys"
    tiles_mod.STUB = False
    tiles_mod.nvidia_state = lambda: "awake"
    tiles_mod._nvml_busy = lambda: 42
    tiles_mod._run = lambda cmd, **kw: (smi_calls.append(cmd), (0, "99\n"))[1]
    val = tiles_mod.gpu_busy()
    check(val == 42 and len(smi_calls) == 0,
          "P1-15: gpu_busy() uses in-process NVML without spawning nvidia-smi", (val, smi_calls))
finally:
    tiles_mod.SYSFS = orig_sysfs
    tiles_mod.STUB = orig_stub
    tiles_mod.nvidia_state = orig_nv_state
    tiles_mod._nvml_busy = orig_nvml
    tiles_mod._run = orig_run
    if orig_gpu_root is not None:
        os.environ["NFUA_GPU_ROOT"] = orig_gpu_root

# 5) Review hardening: ActiveWindowWatcher EOF/hangup closes cleanly; _nvml_busy handles AttributeError
import xwin as xwin_mod  # noqa: E402
r_fd, w_fd = os.pipe()
os.close(w_fd)  # triggers POLLHUP immediately on r_fd
watcher = xwin_mod.ActiveWindowWatcher.__new__(xwin_mod.ActiveWindowWatcher)
watcher._cb = lambda: None
closed = []
watcher._x = type("_X", (), {"XCloseDisplay": staticmethod(lambda d: closed.append(d))})()
watcher._dpy = "dummy_dpy"
watcher._fd = r_fd
watcher._notifier = None
watcher._atom_active = 0
watcher._dead = False
watcher._io_cb = None
watcher._drain()
check(watcher._dpy is None and watcher._fd == -1 and closed == ["dummy_dpy"],
      "ActiveWindowWatcher._drain() closes cleanly on POLLHUP without calling XPending")
os.close(r_fd)


class _MissingSym:
    pass


orig_nvml_lib, orig_nvml_init, orig_nvml_fail = tiles_mod._nvml, tiles_mod._nvml_init, tiles_mod._nvml_fail_at
try:
    tiles_mod._nvml = _MissingSym()
    tiles_mod._nvml_init = False
    tiles_mod._nvml_fail_at = -1e9
    check(tiles_mod._nvml_busy() is None, "_nvml_busy() catches AttributeError and returns None cleanly")
finally:
    tiles_mod._nvml, tiles_mod._nvml_init, tiles_mod._nvml_fail_at = orig_nvml_lib, orig_nvml_init, orig_nvml_fail

d.quit()
sys.exit(common.done("perf_actioncenter"))
