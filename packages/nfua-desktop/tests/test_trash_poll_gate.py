"""Perf P1-16 & P2-9 tests: Recycle Bin poll gating, zero network-mount stat on timer,
and persistent X11 window-state helper reuse.
Offscreen, private HOME, fake mount table inside sandbox; nothing real is touched.
    python3 tests/test_trash_poll_gate.py
"""
import json
import os
import shutil
import sys
import tempfile
import time

SB = tempfile.mkdtemp(prefix="nfd-tpg-", dir=os.path.expanduser("~/.cache"))
H = SB + "/home"
RT = H + "/.rt"
for d in (".local/share/Trash/files", ".local/share/Trash/info", ".config", ".cache", "Desktop", ".rt"):
    os.makedirs(H + "/" + d)
for k in ("DISPLAY", "QT_SCREEN_SCALE_FACTORS", "SESSION_MANAGER"):
    os.environ.pop(k, None)
CFG = SB + "/cfg.json"
os.environ.update(
    HOME=H,
    XDG_DATA_HOME=H + "/.local/share",
    XDG_CONFIG_HOME=H + "/.config",
    XDG_CACHE_HOME=H + "/.cache",
    XDG_RUNTIME_DIR=RT,
    QT_QPA_PLATFORM="offscreen",
    NFUA_EXPLORER_CONFIG=CFG,
    NFUA_EXPLORER_SERVER=SB + "/ex.sock",
    NFUA_DESKTOP_CONFIG_DIR=SB + "/deskcfg",
    NFUA_DESKTOP_FENCE=H,
)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import wire  # noqa: E402
wire.setup()

with open(CFG, "w", encoding="utf-8") as f:
    json.dump({"view": "details"}, f)

from PyQt6.QtCore import QTimer  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402

import bridge  # noqa: E402
import config as C  # noqa: E402
import desktop  # noqa: E402
import layout as L  # noqa: E402
import slideshow as SS  # noqa: E402
import view as view_mod  # noqa: E402
from bridge import core, XT  # noqa: E402
from nfua_common import gameactive  # noqa: E402

app = QApplication([])
core.init_async()

fails, count = [], [0]


def check(name, cond, extra=""):
    count[0] += 1
    if not cond or os.environ.get("V"):
        print(("ok   " if cond else "FAIL ") + name + ("" if cond else "  " + repr(extra)), flush=True)
    if not cond:
        fails.append(name)


def pump(sec=0.05):
    end = time.monotonic() + sec
    while time.monotonic() < end:
        app.processEvents()
        time.sleep(0.005)


# ---- setup DesktopView + Host in sandbox
ex_cfg = bridge.setup(app)
settings, _err = C.load()
host = bridge.Host(ex_cfg, H + "/Desktop")
store = L.Store(SB + "/positions.json")
view = view_mod.DesktopView(host, settings, store)
view.show()
pump(0.1)

# ---- setup synthetic mounts with local ext4 + every remote fstype + GVFS + /mnt/desktop
MNT = SB + "/mnt"
LOCAL_MNT = MNT + "/local_ext4"
UID = os.getuid()
os.makedirs(f"{LOCAL_MNT}/.Trash-{UID}/files", exist_ok=True)

REMOTE_CASES = [
    ("cifs_share", "cifs", "//server/share"),
    ("smb3_share", "smb3", "//server/share3"),
    ("smb_share", "smb", "//server/smb"),
    ("smbfs_share", "smbfs", "//server/smbfs"),
    ("nfs_share", "nfs", "nas:/export"),
    ("nfs3_share", "nfs3", "nas:/export3"),
    ("nfs4_share", "nfs4", "nas:/export4"),
    ("sshfs_share", "fuse.sshfs", "user@host:/srv"),
    ("gvfs_fuse", "fuse.gvfsd-fuse", "gvfsd-fuse"),
    ("rclone_fuse", "fuse.rclone", "remote:bucket"),
    ("p9_share", "9p", "plan9"),
    ("dav_share", "davfs", "https://dav.example/"),
    ("autofs_share", "autofs", "systemd-1"),
]
REMOTE_PATHS = []
lines = [f"/dev/sda1 {LOCAL_MNT} ext4 rw,relatime 0 0\n"]
for sub, fstype, src in REMOTE_CASES:
    mp = f"{MNT}/{sub}"
    os.makedirs(f"{mp}/.Trash-{UID}/files", exist_ok=True)
    with open(f"{mp}/.Trash-{UID}/files/remote.txt", "w", encoding="utf-8") as f:
        f.write("remote")
    REMOTE_PATHS.append(mp)
    lines.append(f"{src} {mp} {fstype} rw 0 0\n")

# Stacked autofs + ext4 / nested subpath under a remote mount must also never be touched
STACKED_MP = f"{MNT}/autofs_share/nested"
os.makedirs(f"{STACKED_MP}/.Trash-{UID}/files", exist_ok=True)
REMOTE_PATHS.append(STACKED_MP)
lines.append(f"/dev/sdb1 {STACKED_MP} ext4 rw 0 0\n")

# Known remote prefixes (/mnt/desktop/* and /run/user/<uid>/gvfs/*) even if labeled fuse/other
lines.append(f"//pc2/Camera /mnt/desktop/CAMERA fuse rw 0 0\n")
lines.append(f"gvfsd /run/user/{UID}/gvfs/smb-share:server=pc2,share=data fuse rw 0 0\n")
REMOTE_PATHS.extend(["/mnt/desktop", f"/run/user/{UID}/gvfs"])

MOUNTS_FILE = SB + "/mounts"
with open(MOUNTS_FILE, "w", encoding="utf-8") as f:
    f.writelines(lines)

orig_mounts, orig_roots = XT.MOUNTS, XT.DRIVE_ROOTS
XT.MOUNTS = MOUNTS_FILE
XT.DRIVE_ROOTS = (MNT + "/", "/mnt/desktop/", f"/run/user/{UID}/")

# Wrap os.stat/lstat/scandir/listdir/statvfs to record ANY touch under remote paths or local trash
TOUCHED_REMOTE = []
TOUCHED_LOCAL_TRASH = []
_REAL = {n: getattr(os, n) for n in ("stat", "lstat", "scandir", "listdir", "statvfs")}
HOME_TRASH_FILES = H + "/.local/share/Trash/files"
LOCAL_MNT_FILES = f"{LOCAL_MNT}/.Trash-{UID}/files"


def _is_remote_path(p):
    if not isinstance(p, str):
        return False
    return any(p == rp or p.startswith(rp + "/") for rp in REMOTE_PATHS)


def _wrap_fs(name):
    real = _REAL[name]

    def wrapped(path=".", *args, **kwargs):
        if isinstance(path, str):
            if _is_remote_path(path):
                TOUCHED_REMOTE.append((name, path))
            elif path == HOME_TRASH_FILES or path.startswith(HOME_TRASH_FILES + "/") \
                    or path == LOCAL_MNT_FILES or path.startswith(LOCAL_MNT_FILES + "/"):
                TOUCHED_LOCAL_TRASH.append((name, path))
        return real(path, *args, **kwargs)
    return wrapped


for _n in _REAL:
    setattr(os, _n, _wrap_fs(_n))

try:
    # 1. local_trash_dirs & local_trash_full never stat remote mounts
    TOUCHED_REMOTE.clear()
    TOUCHED_LOCAL_TRASH.clear()
    dirs = bridge.local_trash_dirs()
    full_empty = bridge.local_trash_full()
    check("local_trash_dirs includes home + local ext4 trash, excludes all remote mounts",
          (H + "/.local/share/Trash") in dirs and f"{LOCAL_MNT}/.Trash-{UID}" in dirs
          and not any(_is_remote_path(d) for d in dirs), dirs)
    check("local_trash_full returns False when only remote shares have trash items",
          full_empty is False, full_empty)
    check("local_trash_dirs / local_trash_full NEVER stat/scandir any remote/GVFS/autofs mount",
          not TOUCHED_REMOTE, TOUCHED_REMOTE)

    # 2. Explorer's network probe XT.trash_full must NOT be called by local refresh / timer
    net_probe_calls = []
    orig_xt_trash_full = XT.trash_full
    XT.trash_full = lambda: (net_probe_calls.append(1), False)[1]
    try:
        # Put an item in local mount trash so refresh_trash_icon(local_only=True) flips icon
        with open(f"{LOCAL_MNT_FILES}/local.txt", "w", encoding="utf-8") as f:
            f.write("local")

        gameactive.clear_cache()
        gm_dir = os.path.join(RT, "nfua", "gamemode")
        os.makedirs(gm_dir, exist_ok=True)
        gm_state = os.path.join(gm_dir, "state.json")

        # 2a. Gating: icons hidden -> timer skips cleanly (0 local trash stats, 0 remote stats)
        view.set_icons_shown(False)
        pump(0.05)
        TOUCHED_REMOTE.clear()
        TOUCHED_LOCAL_TRASH.clear()
        net_probe_calls.clear()
        handler = desktop.make_trash_poll_handler(view, host)
        timer = QTimer()
        timer.setInterval(15)
        timer.timeout.connect(handler)
        timer.start()
        pump(0.08)
        timer.stop()
        check("timer skips cleanly when desktop icons are hidden (0 trash stats, 0 remote stats)",
              not TOUCHED_LOCAL_TRASH and not TOUCHED_REMOTE and not net_probe_calls,
              (TOUCHED_LOCAL_TRASH, TOUCHED_REMOTE, net_probe_calls))

        # 2b. Gating: icons visible, Game Mode active (via state.json -> is_game_in_front() == True)
        view.set_icons_shown(True)
        pump(0.05)
        with open(gm_state, "w", encoding="utf-8") as f:
            json.dump({"active": True, "since": time.time()}, f)
        gameactive.clear_cache()
        check("gameactive.is_game_in_front() is True when Game Mode state.json is active",
              gameactive.is_game_in_front(max_age=0) is True)
        TOUCHED_REMOTE.clear()
        TOUCHED_LOCAL_TRASH.clear()
        net_probe_calls.clear()
        timer.start()
        pump(0.08)
        timer.stop()
        check("timer skips cleanly when gameactive.is_game_in_front() is True",
              not TOUCHED_LOCAL_TRASH and not TOUCHED_REMOTE and not net_probe_calls,
              (TOUCHED_LOCAL_TRASH, TOUCHED_REMOTE, net_probe_calls))
        check("slideshow.fullscreen_on_top() reuses gameactive and sees Game Mode active",
              SS.fullscreen_on_top() is True)
        os.remove(gm_state)
        gameactive.clear_cache()

        # 2c. Gating: obscured / hidden desktop window skips cleanly
        view.hide()
        pump(0.02)
        TOUCHED_REMOTE.clear()
        TOUCHED_LOCAL_TRASH.clear()
        check("should_poll_trash is False when desktop window is hidden/obscured",
              desktop.should_poll_trash(view, game_active_fn=lambda: False) is False)
        check("handler skips when desktop window is hidden/obscured",
              handler() is False and not TOUCHED_LOCAL_TRASH and not TOUCHED_REMOTE,
              (TOUCHED_LOCAL_TRASH, TOUCHED_REMOTE))
        view.show()
        pump(0.02)

        # 2d. Gating: X11 active window covering desktop / maximized single-monitor skips cleanly
        from nfua_common import x11

        class _FakeXWins:
            ok = True

            def active_window(self):
                return 0x400001

            def cardinals(self, _wid, prop):
                if prop == "_NET_WM_WINDOW_TYPE":
                    return []
                if prop == "_NET_WM_STATE":
                    return [10, 11]
                return []

            def atom(self, name):
                return {"_NET_WM_STATE_MAXIMIZED_HORZ": 10, "_NET_WM_STATE_MAXIMIZED_VERT": 11}.get(name, 1)

            def wm_class(self, _wid):
                return ("app", "App")

            def window_geometry(self, _wid):
                return (0, 0, 1280, 720, True)

            def monitors(self):
                return [(0, 0, 1920, 1080)]

        orig_plat, orig_cached = x11.platform_is_x11, x11.cached_wins
        x11.platform_is_x11 = lambda: True
        x11.cached_wins = lambda *_a, **_k: _FakeXWins()
        try:
            check("desktop_obscured is True when single-monitor active window is maximized",
                  desktop.desktop_obscured(view) is True)
            check("should_poll_trash is False when desktop is obscured by maximized window",
                  desktop.should_poll_trash(view, game_active_fn=lambda: False) is False)
        finally:
            x11.platform_is_x11, x11.cached_wins = orig_plat, orig_cached

        # 2e. Gating: Recycle Bin special icon disabled -> skip
        view.change({"special": {"trash": False}})
        pump(0.05)
        check("should_poll_trash is False when Recycle Bin icon is disabled",
              desktop.should_poll_trash(view, game_active_fn=lambda: False) is False)
        view.change({"special": {"trash": True}})
        pump(0.05)

        # 2f. Active case: icons visible, desktop un-obscured, game NOT in front -> polls local only!
        TOUCHED_REMOTE.clear()
        TOUCHED_LOCAL_TRASH.clear()
        net_probe_calls.clear()
        timer.start()
        pump(0.08)
        timer.stop()
        trash_row = next((e for e in host.model.rows if e.path == "::trash"), None)
        check("timer runs when visible + not game_in_front, updates ::trash locally, never probes remote",
              bool(TOUCHED_LOCAL_TRASH) and not TOUCHED_REMOTE and not net_probe_calls
              and trash_row is not None and trash_row.icon == "trash_full",
              (TOUCHED_LOCAL_TRASH, TOUCHED_REMOTE, net_probe_calls, getattr(trash_row, "icon", None)))
    finally:
        XT.trash_full = orig_xt_trash_full

    # 3. FAKE_DRIVES with local + network: network drives never statted
    fake_drives_path = SB + "/fake_drives.json"
    fake_local = SB + "/fake_local"
    fake_net = SB + "/fake_net"
    os.makedirs(f"{fake_local}/.Trash-{UID}/files", exist_ok=True)
    os.makedirs(f"{fake_net}/.Trash-{UID}/files", exist_ok=True)
    REMOTE_PATHS.append(fake_net)
    with open(f"{fake_net}/.Trash-{UID}/files/n.txt", "w", encoding="utf-8") as f:
        f.write("n")
    with open(fake_drives_path, "w", encoding="utf-8") as f:
        json.dump({"local": [{"mount": fake_local, "mounted": True}],
                   "network": [{"mount": fake_net, "mounted": True}]}, f)
    os.environ["NFUA_EXPLORER_FAKE_DRIVES"] = fake_drives_path
    try:
        TOUCHED_REMOTE.clear()
        fd_dirs = bridge.local_trash_dirs(mounts_path=None)
        fd_full = bridge.local_trash_full(mounts_path=None)
        check("FAKE_DRIVES: local_trash_dirs/full ignores network drives and never stats them",
              f"{fake_local}/.Trash-{UID}" in fd_dirs and f"{fake_net}/.Trash-{UID}" not in fd_dirs
              and fd_full is False and not TOUCHED_REMOTE,
              (fd_dirs, fd_full, TOUCHED_REMOTE))
    finally:
        os.environ.pop("NFUA_EXPLORER_FAKE_DRIVES", None)

    # 4. P2-9: view._x11_window_state uses x11.cached_wins() instead of opening new XDisplay
    check("view._x11_window_state returns None under offscreen", view_mod._x11_window_state(12345) is None)
    from nfua_common import x11 as _x11_mod
    orig_cw = _x11_mod.cached_wins
    orig_env_plat = os.environ.get("QT_QPA_PLATFORM")
    orig_env_disp = os.environ.get("DISPLAY")

    class _MockWins:
        ok = True

        def window_geometry(self, wid):
            if wid == 0x200010:
                return (10, 20, 3840, 2160, True)
            return (0, 0, 320, 320, False)

    try:
        os.environ["QT_QPA_PLATFORM"] = "xcb"
        os.environ["DISPLAY"] = ":199"
        _x11_mod.cached_wins = lambda *_a, **_k: _MockWins()
        st1 = view_mod._x11_window_state(0x200010)
        st2 = view_mod._x11_window_state(0x200011)
        check("view._x11_window_state reuses x11.cached_wins() and maps viewable -> map_state 2/0",
              st1 == {"x": 10, "y": 20, "width": 3840, "height": 2160, "map_state": 2}
              and st2 == {"x": 0, "y": 0, "width": 320, "height": 320, "map_state": 0},
              (st1, st2))
    finally:
        _x11_mod.cached_wins = orig_cw
        if orig_env_plat is None:
            os.environ.pop("QT_QPA_PLATFORM", None)
        else:
            os.environ["QT_QPA_PLATFORM"] = orig_env_plat
        if orig_env_disp is None:
            os.environ.pop("DISPLAY", None)
        else:
            os.environ["DISPLAY"] = orig_env_disp

finally:
    for _n, _fn in _REAL.items():
        setattr(os, _n, _fn)
    XT.MOUNTS, XT.DRIVE_ROOTS = orig_mounts, orig_roots
    shutil.rmtree(SB, ignore_errors=True)

print("%d checks, %d failed -> %s" % (count[0], len(fails), "ALL OK" if not fails else "FAILED: " + "; ".join(fails)),
      flush=True)
from nfua_common import testing  # noqa: E402
testing.qt_exit(1 if fails else 0)
