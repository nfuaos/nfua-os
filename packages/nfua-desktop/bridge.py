"""The Explorer clone as the desktop's engine.

Nothing of the Explorer is copied: its modules are imported from the nfua-explorer app and one
never-shown Explorer window (`Host`) sits behind the desktop, opened on the Desktop folder.  The
desktop's own view (view.DesktopView) shows that window's file list and selection, so every file
operation, the copy window and queue, the right-click menu, Properties, undo, archives,
thumbnails and the folder watcher are the Explorer's own code, running here.

What is different from an Explorer window, and why:
  * settings: this process READS the Explorer's config and follows it when it changes, but never
    writes it (core.save_config is replaced here).  Two programs saving one file would undo
    each other's changes.  The one exception is how Properties and the right-click menus are
    arranged: such a change is handed to the Explorer to save (save_layout).  The desktop's own settings are in ~/.config/nfua/desktop.
  * windows: anything that would open an Explorer window in this process (Open in new window,
    the copy window's folder links, navigation) is handed to the real Explorer instead.
  * quitting: the Explorer quits when its last window closes; the desktop never does.
"""
import getpass
import json
import os
import re
import socket
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import wire                                       # noqa: E402  (the library path lines)
wire.setup()


def _explorer_dir():
    """The Explorer tree: `$NFUA_DESKTOP_EXPLORER` (or legacy prefix; tests), else its folder
    through nfua_common.apps (the live nfua-explorer), else the sibling folder."""
    t = wire.env("EXPLORER")
    if t:
        return t
    try:
        from nfua_common import apps
        f = apps.folder("nfua-explorer")
        if f:
            return f
    except Exception:
        pass
    return os.path.join(os.path.dirname(HERE), "nfua-explorer")


EXPLORER_DIR = _explorer_dir()
if EXPLORER_DIR not in sys.path:
    sys.path.append(EXPLORER_DIR)

from PyQt6.QtCore import Qt, QTimer, QUrl
from PyQt6.QtGui import QFont
from PyQt6.QtWidgets import QApplication, QMenu, QMessageBox

import core                      # noqa: E402  (the Explorer's modules)
import explorer as EX            # noqa: E402
import explorer_features as EF   # noqa: E402
import extras as XT              # noqa: E402
import features as F             # noqa: E402
import look                      # noqa: E402
import run as EXRUN              # noqa: E402
import widgets as W              # noqa: E402
try:
    import panels as P           # noqa: E402
except ImportError:
    P = None

import launchers                 # noqa: E402

HOME = core.HOME
SPECIAL = {
    # id: (default name, icon, type shown in the tooltip)
    "::pc": ("This PC", "this_pc", "System Folder"),
    "::home": (getpass.getuser(), "home", "System Folder"),
    "::trash": ("Recycle Bin", "trash_empty", "System Folder"),
}
SPECIAL_KEYS = {"::pc": "pc", "::home": "home", "::trash": "trash"}
# Explorer features that make no sense on a desktop (asked through Host.feat after start-up)
FEATURES_OFF = {"tabs", "split", "selection_mode", "typeahead", "session", "fast_start", "zoom",
                "expand_folders", "folder_sizes", "info_panel", "terminal"}
# entries of the Explorer's item menu that need an Explorer window around them
MENU_DROP = {"Open in new tab", "Pin to Quick access", "Unpin from Quick access", "Arrange this menu..."}


def log(msg):
    sys.stdout.write(msg.rstrip("\n") + "\n")
    sys.stdout.flush()


# ---------------------------------------------------------------- the real Explorer
def open_in_explorer(target="", select=None):
    """Show a folder / This PC / the Recycle Bin in the real Explorer (its own process).
    target: a path, ("dir", path), ("pc",), ("trash",), ("dev", root uri, folder inside) (a phone /
    camera folder) or "" (This PC)."""
    if isinstance(target, (tuple, list)):
        kind = target[0] if target else "pc"
        if kind == "dir":
            arg = target[1]
        elif kind == "trash":
            arg = "trash:"
        elif kind == "dev" and len(target) > 2:
            # a phone / camera folder (("dev", device root uri, folder inside)), e.g. a copy window
            # link: asked for by its address (the Explorer opens that device folder; was This PC)
            arg = device_uri(target)
        elif len(target) > 1 and isinstance(target[1], str) and os.path.isfile(target[1]):
            # a file the Explorer shows like a folder (("zip", archive, folder inside)): which
            # files those are is the Explorer's own decision, it navigated to one; opened by path
            arg = target[1]
        else:
            arg = ""
    else:
        arg = target or ""
    if select:
        arg = "select:" + (select[0] if isinstance(select, (list, tuple)) else select)
    # This PC is asked for by name: an empty request means "start the Explorer", and its first
    # window then comes back where the last session ended instead of at This PC
    arg = arg or "This PC"
    if EXRUN.hand_over("OPEN\t" + arg + "\n"):
        return True
    argv = ["/usr/bin/python3", os.path.join(EXPLORER_DIR, "run.py")]
    if arg.startswith("select:"):
        argv += [arg[7:], "--select"]
    elif arg:
        argv.append(arg)
    return core._spawn(argv, cwd=HOME)


def device_uri(loc):
    """The address of a ("dev", root, inner) location (the Explorer's devices.folder_uri, own copy
    so an Explorer without it still works)."""
    import urllib.parse
    root, inner = loc[1], loc[2] or ""
    if not inner:
        return root
    return root.rstrip("/") + "/" + "/".join(urllib.parse.quote(p) for p in inner.split("/") if p)


def _open_window(cfg, loc=EX.PC, select=None):
    open_in_explorer(loc, select)
    return None


def explorer_cfg():
    """The Explorer's settings, read fresh from its file."""
    cfg = core.load_config()
    if not isinstance(cfg.get("features"), dict) or not cfg["features"]:
        F.set_all(cfg, True)
    _layout_seen.clear()
    _layout_seen.update(_layout_of(cfg))
    return cfg


# The few Explorer settings the desktop may change: how Properties and the right-click menus
# are arranged (the Explorer's "Edit" in Properties, "Edit this menu", dragging parts).
LAYOUT_KEYS = ("props_order", "props_hidden", "menu_order", "menu_hidden")
_real_save = core.save_config
_layout_seen = {}       # those settings as last read from / handed to the Explorer


def _layout_of(cfg):
    out = {}
    for k in LAYOUT_KEYS:
        v = json.loads(json.dumps(cfg.get(k) or None))
        if isinstance(v, dict):                 # kinds of menus without an entry say nothing
            v = {a: b for a, b in v.items() if b}
        out[k] = v or None
    return out


def save_layout(cfg):
    """Stands in for core.save_config in this process. Everything the Explorer's code wants
    saved is dropped, except the layout settings above: those are handed to the running
    Explorer, which takes them over and saves them (one writer). With no Explorer running
    (or one too old to know the request) they are put into a fresh read of its file."""
    now = _layout_of(cfg)
    changed = {k: (v if v is not None else ({} if k.startswith("menu_") else []))
               for k, v in now.items() if _layout_seen.get(k) != v}
    if not changed:
        return
    _layout_seen.update(now)
    try:
        if _hand_cfg(changed):
            return
        fresh = core.load_config()
        if os.path.exists(core.CFG_PATH):
            with open(core.CFG_PATH, encoding="utf-8") as f:
                fresh = json.load(f)
        fresh.update(changed)
        _real_save(fresh)
    except Exception as ex:
        log("saving the layout settings failed: %r" % (ex,))


def save_trash_settings(cfg):
    """Save Recycle Bin Properties (`trash_limits`, `confirm_trash`) to the Explorer's config
    and notify a running Explorer of `confirm_trash` without touching unrelated keys."""
    try:
        fresh = core.load_config()
        if os.path.exists(core.CFG_PATH):
            with open(core.CFG_PATH, encoding="utf-8") as f:
                fresh = json.load(f)
        if "trash_limits" in cfg:
            fresh["trash_limits"] = copy_json(cfg["trash_limits"])
        if "confirm_trash" in cfg:
            fresh["confirm_trash"] = bool(cfg["confirm_trash"])
        _real_save(fresh)
        if "confirm_trash" in cfg:
            EXRUN.hand_over("SET confirm_trash %s\n" % ("true" if cfg["confirm_trash"] else "false"))
    except Exception as ex:
        log("saving trash settings failed: %r" % (ex,))


def copy_json(v):
    return json.loads(json.dumps(v))


def _hand_cfg(data):
    """True when a running Explorer took the settings (it answers "OK CFG")."""
    try:
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        s.settimeout(0.3)
        s.connect(EXRUN.server_path())
        s.settimeout(2.5)
        s.sendall(("PROPS:CFG\t" + json.dumps(data, ensure_ascii=False) + "\n").encode("utf-8"))
        answer = s.recv(16)
        s.close()
        return answer.startswith(b"OK CFG")
    except OSError:
        return False


# The desktop's own interface colours, as pairs (dark, light) in the Explorer's one table
# (look.PAIRS; contract: the shell notes' theme-mode.md, key "apps").  Only menus, dialogs and
# Personalize follow the mode: the wallpaper, the icons, their labels and the selection
# frames on the wallpaper never change with it (view.py keeps those as fixed colours).
DESK_PAIRS = {
    "desk_pick":       ("#ffffff", "#000000"),   # Personalize: frame of the chosen / pointed-at colour or picture
    "desk_pick_inner": ("#00ffffff", "#ffffff"),  # ... and a line inside it (light only: a black frame on a dark swatch)
    "desk_tile":       ("#1f1f1f", "#e6e6e6"),   # ... a picture tile before its picture is there
}
look.PAIRS.update(DESK_PAIRS)
K = look.K
# Slot ids renamed to brand-free ones (audit H-39, 2026-11-26): old -> new (assets/slots.json keeps
# the pictures; a choice saved under the old id in the shell's icons.json moves at start)
SLOT_RENAMES = {"desktop.nvidia_settings": "desktop.gpu_settings"}


def migrate_slot_choices(renames=None):
    """Move the user's icon choices (nfua_common.assets icons.json) saved under an old slot id of
    RENAMES (default SLOT_RENAMES) to the new id; a choice already under the new id wins. Writes
    only when an old id is there; {slot: entry | None} of the changes ({} also for a broken file).
    Own code, not the Explorer's: the desktop may run beside an Explorer of before 2026-11-26."""
    try:
        from nfua_common import assets
        chosen = assets.user_choices()
        changes = {}
        for old, new in (SLOT_RENAMES if renames is None else renames).items():
            if old in chosen:
                if new not in chosen:
                    changes[new] = chosen[old]
                changes[old] = None
        if changes:
            assets.write_user_choices(changes)
        return changes
    except Exception:
        return {}


def ui_family():
    """The interface font: the shell's "ui" font role (nfua_common.fonts), never a family named
    here (audit H-39); "sans-serif" when the library has no answer."""
    try:
        from nfua_common import fonts
        return fonts.family("ui") or "sans-serif"
    except Exception:
        return "sans-serif"


def ui_font(pt=9):
    f = QFont(ui_family())
    f.setPointSizeF(pt)
    return f
LOOK_STOP = [None]      # stops following the shell-wide mode (tests)


def theme_fields():
    """`--status`: the look the menus and dialogs show now."""
    from nfua_common import theme
    f = theme.status_fields("apps", has_light=True)
    f["theme"] = K.mode
    return f


def setup(app):
    """Make this process look and behave like the Explorer's (style, colours, worker pools),
    and switch off the three things a desktop must not do (see the top of this file)."""
    app.setStyle("Fusion")
    app.setFont(ui_font(9))            # the shell's "ui" font role (nfua_common.fonts), as the Explorer
    migrate_slot_choices()             # icon choices saved under a renamed slot id (H-39)
    # palette + style sheet from the Explorer's table, following the shell's theme.json (nfua_common.theme)
    # ("apps") live: look.apply restyles every open menu and dialog; no file = dark
    LOOK_STOP[0] = EX.start_look(app)
    app.setWindowIcon(core.icon("desktop"))
    core.init_async()
    core.save_config = save_layout
    EX.maybe_quit = lambda: None
    EX.make_spare = lambda: None
    EX.open_window = _open_window
    W.PropertiesDialog = PropertiesDialog
    if P is not None and RecycleBinPropertiesDialog is not None:
        P.RecycleBinPropertiesDialog = RecycleBinPropertiesDialog
    cfg = explorer_cfg()
    EX.CFG = cfg
    return cfg


PROPS = {}      # open Properties windows by what they show


class PropertiesDialog(W.PropertiesDialog):
    """The Explorer's Properties window, but not modal: the Explorer opens it with exec(),
    which would block the whole desktop until it is closed (keeps the desktop usable
    and allows several Properties windows). exec() here only shows it; asking for the same
    file again brings its open window forward."""

    def __init__(self, paths, drive=None, parent=None, extra=None):
        super().__init__(paths, drive, parent, extra)
        self._key = tuple(paths or ()) or ("::drive", str(drive.get("key") if isinstance(drive, dict) else drive))

    def exec(self):
        old = PROPS.get(self._key)
        if old is not None:
            self.deleteLater()
            old.show()
            old.raise_()
            old.activateWindow()
            return 0
        PROPS[self._key] = self
        self.setModal(False)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self.finished.connect(lambda _r, k=self._key: PROPS.pop(k, None))
        self.show()
        self.raise_()
        self.activateWindow()
        return 0


if P is not None and hasattr(P, "RecycleBinPropertiesDialog"):
    class RecycleBinPropertiesDialog(P.RecycleBinPropertiesDialog):
        """Non-modal Recycle Bin Properties (M-44) using Explorer's shared dialog."""

        def exec(self):
            old = PROPS.get("::trash")
            if old is not None:
                self.deleteLater()
                old.show()
                old.raise_()
                old.activateWindow()
                return 0
            PROPS["::trash"] = self
            self.setModal(False)
            self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
            self.finished.connect(lambda _r: PROPS.pop("::trash", None))
            self.show()
            self.raise_()
            self.activateWindow()
            return 0
else:
    RecycleBinPropertiesDialog = None


def show_recycle_bin_properties(view, host):
    """Open Explorer's RecycleBinPropertiesDialog non-modally for Desktop's Recycle Bin."""
    if P is None or not hasattr(P, "show_recycle_bin_properties"):
        return None
    if RecycleBinPropertiesDialog is not None:
        P.RecycleBinPropertiesDialog = RecycleBinPropertiesDialog
    parent = view.window() if hasattr(view, "window") else None
    return P.show_recycle_bin_properties(
        host.cfg,
        on_apply=lambda cfg: (save_trash_settings(cfg), host.refresh_trash_icon()),
        on_empty=getattr(host, "trash_empty", None),
        parent=parent,
    )


def all_trash_dirs():
    """Every Recycle Bin folder, network shares' included: worker threads only (a share may
    stall).  An Explorer from before audit H-10 has no `network` switch and always looked at all."""
    try:
        return XT.trash_dirs(network=True)
    except TypeError:
        return XT.trash_dirs()


# Remote / network filesystem types and mount paths that must NEVER be stat()-ed or probed
# on a background timer (Perf P1-16).
REMOTE_FS = frozenset({
    "cifs", "smb", "smb3", "smbfs", "nfs", "nfs3", "nfs4",
    "fuse.sshfs", "sshfs", "fuse.gvfsd-fuse", "gvfsd-fuse",
    "fuse.rclone", "rclone", "fuse.curlftpfs", "curlftpfs",
    "9p", "davfs", "davfs2", "fuse.davfs", "afs", "ncpfs",
    "ceph", "fuse.ceph", "glusterfs", "fuse.glusterfs",
    "lustre", "ocfs2", "gfs2", "fuse.s3fs", "s3fs", "fuse.gcsfuse",
    "autofs",
})
_REMOTE_FS_PREFIXES = ("fuse.gvfs", "nfs", "smb", "cifs")
_PSEUDO_FS = frozenset({
    "proc", "sysfs", "tmpfs", "devtmpfs", "cgroup2", "fuse.portal",
    "squashfs", "overlay", "devpts", "securityfs", "pstore", "efivarfs",
    "hugetlbfs", "mqueue", "debugfs", "tracefs", "configfs", "fusectl",
    "bpf", "binfmt_misc", "ramfs", "rpc_pipefs", "nfsd",
})


def _unescape_mount(s):
    return re.sub(r"\\([0-7]{3})", lambda m: chr(int(m.group(1), 8)), s)


def is_remote_fstype(fstype):
    """Return True if FSTYPE represents a network, remote, GVFS, or automount filesystem."""
    fs = (fstype or "").strip().lower()
    if not fs:
        return False
    net_fs = {str(x).lower() for x in getattr(core, "NET_FS", ())}
    return fs in REMOTE_FS or fs in net_fs or fs.startswith(_REMOTE_FS_PREFIXES)


def _path_under_prefix(path, prefix):
    p = os.path.normpath(path)
    r = os.path.normpath(prefix)
    if r == "/":
        return False
    return p == r or p.startswith(r + "/")


def is_remote_mount_path(path, remote_mounts=()):
    """Pure string check (no stat) for known remote/GVFS mount prefixes and mounted remote roots."""
    if not path:
        return False
    p = os.path.normpath(path)
    if p == "/mnt/desktop" or p.startswith("/mnt/desktop/"):
        return True
    if p.startswith("/run/user/") and (p.endswith("/gvfs") or "/gvfs/" in p):
        return True
    if p.endswith("/.gvfs") or "/.gvfs/" in p:
        return True
    return any(_path_under_prefix(p, rmp) for rmp in remote_mounts if rmp)


def _mount_tables(mounts_path=None, drive_roots=None):
    """Return (local_mounts, remote_mounts) without stat()-ing any mount point."""
    roots = tuple(drive_roots if drive_roots is not None
                  else getattr(XT, "DRIVE_ROOTS", ("/run/media/", "/media/", "/mnt/")))
    if mounts_path is None:
        try:
            import exwire
            fake = exwire.env("FAKE_DRIVES")
        except Exception:
            fake = ""
        if fake:
            try:
                with open(fake, encoding="utf-8") as f:
                    data = json.load(f)
            except (OSError, ValueError):
                return [], set()
            remote = {os.path.normpath(d["mount"]) for d in data.get("network", []) if d.get("mount")}
            local = []
            for d in data.get("local", []):
                mp = d.get("mount")
                if not mp or not d.get("mounted", True):
                    continue
                if is_remote_fstype(d.get("fstype", "")) or is_remote_mount_path(mp, remote):
                    remote.add(os.path.normpath(mp))
                    continue
                if mp not in local:
                    local.append(mp)
            return local, remote
    path = mounts_path if mounts_path is not None else getattr(XT, "MOUNTS", "/proc/self/mounts")
    if path == "/proc/self/mounts":
        try:
            import devices
            if devices.in_test():
                return [], set()
        except Exception:
            pass
    remote = set()
    candidates = []
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            for line in f:
                parts = line.split()
                if len(parts) < 3:
                    continue
                mp = _unescape_mount(parts[1])
                fs = parts[2]
                if is_remote_fstype(fs) or is_remote_mount_path(mp):
                    remote.add(os.path.normpath(mp))
                elif fs.lower() not in _PSEUDO_FS and any(mp.startswith(r) for r in roots):
                    candidates.append(mp)
    except OSError:
        return [], set()
    local = []
    for mp in candidates:
        if is_remote_mount_path(mp, remote) or mp in local:
            continue
        local.append(mp)
    return local, remote


def _dir_has_items(folder):
    try:
        with os.scandir(folder) as it:
            return next(it, None) is not None
    except OSError:
        return False


def local_trash_dirs(mounts_path=None, home=None, uid=None, drive_roots=None):
    """Return only local Recycle Bin directories (~/.local/share/Trash + local drives' .Trash).
    Never stats or probes network / remote / GVFS mounts."""
    base_home = core.HOME if home is None else home
    uid = os.getuid() if uid is None else uid
    local_mounts, remote_mounts = _mount_tables(mounts_path=mounts_path, drive_roots=drive_roots)
    dirs = []
    home_trash = os.path.join(base_home, ".local/share/Trash")
    if not is_remote_mount_path(home_trash, remote_mounts):
        dirs.append(home_trash)
    for mp in local_mounts:
        for cand in (os.path.join(mp, f".Trash-{uid}"), os.path.join(mp, ".Trash", str(uid))):
            if os.path.isdir(os.path.join(cand, "files")):
                dirs.append(cand)
    return dirs


def local_trash_full(mounts_path=None, home=None, uid=None, drive_roots=None):
    """True when ~/.local/share/Trash or any local mount's .Trash has items.
    Never stats or probes network / remote / GVFS mounts."""
    base_home = core.HOME if home is None else home
    uid = os.getuid() if uid is None else uid
    local_mounts, remote_mounts = _mount_tables(mounts_path=mounts_path, drive_roots=drive_roots)
    home_files = os.path.join(base_home, ".local/share/Trash", "files")
    if not is_remote_mount_path(home_files, remote_mounts) and _dir_has_items(home_files):
        return True
    for mp in local_mounts:
        for cand in (os.path.join(mp, f".Trash-{uid}"), os.path.join(mp, ".Trash", str(uid))):
            if _dir_has_items(os.path.join(cand, "files")):
                return True
    return False


def make_special(ident, names=None):
    name, icon_name, tname = SPECIAL[ident]
    name = (names or {}).get(SPECIAL_KEYS[ident]) or name
    if ident == "::trash" and EF.FeatureMixin._trash_full():
        icon_name = "trash_full"
    return core.Entry(name, ident, False, 0, 0, False, tname, icon_name)


class DesktopMenu(getattr(W, "ContextMenu", QMenu)):
    """A right-click menu that is tidied just before it shows: `hooks` run on it, then entries
    in MENU_DROP and doubled / leading / trailing separators go.  It derives from the Explorer's
    ContextMenu, so it opens top-left 1 px from the pointer, flipped
    only on a side without room, kept inside the work area (placed after the tidy, so the
    size is the final one).  An older Explorer without ContextMenu: a plain QMenu as before."""

    def __init__(self, parent, hooks=()):
        super().__init__(parent)
        self.hooks = list(hooks)

    def tidy(self):
        for h in self.hooks:
            try:
                h(self)
            except Exception as ex:                      # a broken hook must not eat the menu
                log("menu hook failed: %r" % (ex,))
        keep_arrange = bool(self.property("keep_arrange"))
        for a in list(self.actions()):
            if not a.isSeparator() and a.menu() is None and a.text() in MENU_DROP:
                if keep_arrange and a.property("keep_on_desktop"):
                    continue
                self.removeAction(a)
        prev_sep = True
        for a in list(self.actions()):
            if a.isSeparator():
                if prev_sep:
                    self.removeAction(a)
                prev_sep = True
            else:
                prev_sep = False
        acts = self.actions()
        if acts and acts[-1].isSeparator():
            self.removeAction(acts[-1])

    def exec(self, *args):
        self.tidy()
        if self.isEmpty():
            return None
        return super().exec(*args)


FENCE = wire.env("FENCE")   # tests: no file operation outside it


def fenced(paths):
    """Tests run with NFUA_DESKTOP_FENCE set: anything outside that folder is refused, so a test
    gone wrong can never reach real files.  (Not set in normal use.)"""
    if not FENCE:
        return
    root = os.path.realpath(FENCE) + os.sep
    for p in paths:
        if p and p != "::trash" and not (os.path.realpath(p) + os.sep).startswith(root):
            raise PermissionError("outside the test fence %s: %s" % (FENCE, p))


class Host(EX.ExplorerWindow):
    """The hidden Explorer window behind the desktop."""

    def __init__(self, cfg, desk_dir):
        fenced([desk_dir])
        self.desk = None                 # the DesktopView (attach)
        self.desk_dir = desk_dir
        self.filter_entries = None       # view: what to show of a fresh listing
        self.menu_hooks = []
        self._booting = True
        super().__init__(cfg, ("dir", desk_dir))
        self._booting = False
        self.drive_timer.stop()          # drives are read when a menu / Properties needs them
        base = self.feat
        self.feat = lambda key: key not in FEATURES_OFF and base(key)
        self.model.thumbs = True
        EX.windows.append(self)          # so finished jobs report here; also keeps maybe_quit away

    def attach(self, view):
        self.desk = view

    # ------------------------------------------------------------ the view is the desktop
    def view(self):
        return self.desk if self.desk is not None else super().view()

    def file_view(self):
        return self.desk if self.desk is not None else super().file_view()

    def set_view(self, mode, save=True):
        if self._booting:
            super().set_view(mode, save=False)
        self.model.thumbs = True

    def _remember(self, **values):       # per-folder view / sort: the Explorer's business
        pass

    def all_selected(self):
        """Everything selected, built-in icons included."""
        return EX.ExplorerWindow.selected_entries(self)

    def selected_entries(self):
        """What file operations see: files and folders only, never a built-in icon."""
        return [e for e in self.all_selected() if not e.path.startswith("::")]

    def _loaded(self, gen, path, result, select, scroll):
        if isinstance(result, Exception):
            log("desktop folder not readable: %s (%s)" % (path, result))
            result = []
            QTimer.singleShot(5000, lambda: self.reload_timer.start(0))
        if self.filter_entries is not None:
            result = self.filter_entries(result)
        super()._loaded(gen, path, result, select, scroll)
        self.model.thumbs = True
        trash_ent = next((e for e in result if e.path == "::trash"), None)
        if trash_ent is not None:
            for r, e in enumerate(self.model.rows):
                if e.path == "::trash" and e.icon != trash_ent.icon:
                    e.icon = trash_ent.icon
                    idx = self.model.index(r, 0)
                    self.model.dataChanged.emit(idx, idx)

    # ------------------------------------------------------------ nothing opens in here
    def navigate(self, loc, record=True, select=None):
        if self._booting or (self.loc is not None and tuple(loc) == tuple(self.loc)):
            return super().navigate(loc, record=record, select=select)
        if isinstance(loc, dict):
            loc = W.NavPane._loc_of(loc)
        open_in_explorer(loc, select)

    def new_tab(self, loc=EX.PC, select=None, switch=True, panes=None):
        if self._booting:
            return super().new_tab(loc, select=select, switch=switch, panes=panes)
        open_in_explorer(loc, select)
        return None

    def open_entry(self, e):
        if e is None:
            return
        if e.path.startswith("::"):
            self.open_special(e.path)
            return
        if e.is_dir:
            if self.feat("recent"):
                XT.record_recent(self.cfg, e.path)
            open_in_explorer(e.path)
            return
        if e.name.lower().endswith(".desktop"):
            info = launchers.parse(e.path)
            if info is not None and info.get("Type") == "Link":
                if self.allow_desktop_launch(e.path):
                    self.open_url(info.get("URL", ""))
                return
        super().open_entry(e)

    def confirm_untrusted_desktop(self, path, info):
        """Warn before running an untrusted .desktop file, parented on the visible desktop."""
        parent = self.desk.window() if self.desk is not None else self
        return EX.ExplorerWindow.confirm_untrusted_desktop(parent, path, info)

    def allow_desktop_launch(self, path):
        """Return True if a .desktop file is trusted or the user chose Run anyway."""
        if EX.core.is_trusted_desktop(path):
            return True
        choice = self.confirm_untrusted_desktop(path, EX.core.parse_desktop_entry(path))
        if choice == "notepad":
            self._open_with_notepad(path)
            return False
        return choice == "run"

    OPEN_MANY = 15          # Enter / Open on more icons than this asks first (wave B2 M-51)

    def open_selected(self):
        entries = self.all_selected()
        if len(entries) > self.OPEN_MANY and not self.confirm_open_many(len(entries)):
            return                       # before: the first 15 opened and the rest silently not
        for e in entries:
            self.open_entry(e)

    def confirm_open_many(self, n):
        ask = getattr(EX.ExplorerWindow, "confirm_open_many", None)
        if ask is not None:              # the Explorer's own question (an Explorer from wave B2 on)
            return ask(self, n)
        from PyQt6.QtWidgets import QMessageBox
        r = self.message("File Explorer", "You are about to open %d items at once.\n\nDo you want to open "
                         "them all?" % n, "question", QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        return r == QMessageBox.StandardButton.Yes

    def zip_selected(self):
        """Send to > Compressed (zipped) folder, as in the Explorer, and then the new icon is
        ready to be renamed (the Explorer starts that only in its own views)."""
        paths = self.selected_paths()
        if not paths or not hasattr(EX, "AR"):
            return super().zip_selected()
        cur = self.desk.current_id() if self.desk is not None else None
        clicked = os.path.join(self.desk_dir, cur) if cur and not cur.startswith("::") else None
        ui = self.run_job("zip", paths, EX.AR.zip_name_for(paths, clicked if clicked in paths else None))

        def rename_it():
            made = [p for p in ui.job.created if os.path.lexists(p)]
            if made and not ui.job.cancelled and self.desk is not None \
                    and os.path.dirname(made[-1]) == self.desk_dir:
                self.desk.rename_soon(os.path.basename(made[-1]))
        if ui is not None:
            ui.after = rename_it

    def open_special(self, ident):
        if ident == "::pc":
            open_in_explorer("")
        elif ident == "::trash":
            open_in_explorer(("trash",))
        elif ident == "::home":
            open_in_explorer(HOME)

    def open_url(self, url):
        if not url:
            return
        if url.rstrip("/") in ("trash:", "trash://"):
            open_in_explorer(("trash",))
        elif url.startswith("file://") or url.startswith("/"):
            path = QUrl(url).toLocalFile() if url.startswith("file://") else url
            if os.path.isdir(path):
                open_in_explorer(path)
            else:
                core.open_file(path)
        else:
            core._spawn(["xdg-open", url])

    # ------------------------------------------------------------ menus and dialogs
    def menu(self):
        parent = self.desk if self.desk is not None else self
        m = DesktopMenu(parent, self.menu_hooks)
        m.setWindowFlag(Qt.WindowType.NoDropShadowWindowHint, True)
        return m

    def arrange_menu(self, m, kind):
        """The saved order of the Explorer's menus applies; changing it is done in the Explorer."""
        EF._arrange(self.cfg, m, kind)

    def arrange_desktop_menu(self, m):
        """Apply saved order & visibility for the desktop menu (`kind="desktop"`), returning its
        natural layout so `Arrange this menu...` can customize it cleanly (M-100)."""
        if not self.feat("menu_order") or not hasattr(EF, "_arrange"):
            return []
        show_tools = bool(QApplication.keyboardModifiers() & Qt.KeyboardModifier.ShiftModifier)
        return list(EF._arrange(self.cfg, m, "desktop", show_tools=show_tools))

    def message(self, title, text, kind="warning", buttons=None):
        parent = self.desk.window() if self.desk is not None else self
        return EX.ExplorerWindow.message(parent, title, text, kind, buttons)

    def run_job(self, mode, sources, dest=None, after=None):
        fenced(list(sources or []) + ([dest] if dest else []))
        return super().run_job(mode, sources, dest, after)

    def rename_entry(self, e, new):
        target = os.path.join(os.path.dirname(e.path), new)
        free = not os.path.lexists(target)
        super().rename_entry(e, new)
        if self.desk is not None and free and os.path.lexists(target) and not os.path.lexists(e.path):
            self.desk.note_rename(e.name, new)          # the icon keeps its place under the new name

    def refresh_trash_icon(self, local_only=False):
        if local_only:
            full = local_trash_full() or bool(getattr(XT, "_net_full", {}).get("value", False))
        else:
            full = EF.FeatureMixin._trash_full()
        for r, e in enumerate(self.model.rows):
            if e.path == "::trash":
                want = "trash_full" if full else "trash_empty"
                if e.icon != want:
                    e.icon = want
                    idx = self.model.index(r, 0)
                    self.model.dataChanged.emit(idx, idx)
        return full

    def trash_empty(self):
        """Empty Recycle Bin and play `empty_trash` once on clean completion (M-31)."""
        if hasattr(core, "play_event_sound"):
            return super().trash_empty()
        r = self.message("Delete Multiple Items",
                         "Are you sure you want to permanently delete all of the items "
                         "in the Recycle Bin?", "warning",
                         QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        if r == QMessageBox.StandardButton.Yes:
            def done(errors):
                self._reload_everywhere()
                if not errors:
                    play_event_sound("empty_trash")
            core.run_async(XT.empty_trash, done)

    def follow_explorer_cfg(self):
        """The Explorer saved its settings: take them over (hidden files, extensions, delete
        confirmation, menu order, pins, drive letters...)."""
        seticons = getattr(core, "folder_icons", lambda: "")     # an older Explorer has no sets
        before = seticons()
        new = explorer_cfg()                 # core.load_config: also the folder icon set in force
        if seticons() != before and hasattr(self.model, "icons_changed"):
            self.model.icons_changed()       # folder pictures were drawn on the old set
        keep = {"drive_cache": self.cfg.get("drive_cache")}
        for k in list(self.cfg):
            if k not in new:
                del self.cfg[k]
        self.cfg.update(new)
        for k, v in keep.items():
            if v is not None and not self.cfg.get(k):
                self.cfg[k] = v


def play_event_sound(event="empty_trash"):
    """Play an event sound non-blockingly via nfua-sound --play <event>; safe no-op if unavailable."""
    fn = getattr(core, "play_event_sound", None)
    if fn is not None:
        return fn(event)
    if not event:
        return False
    argv = core._app_args("nfua-sound", "--play", event) if hasattr(core, "_app_args") else None
    if not argv:
        return False
    headless = (os.environ.get("QT_QPA_PLATFORM") == "offscreen"
                or (not os.environ.get("DISPLAY") and not os.environ.get("WAYLAND_DISPLAY")))
    if headless and argv[0].startswith(("/usr/", "/bin/")):
        return False
    return core._spawn(argv, cwd=HOME)


def yes_no(host, title, text):
    return host.message(title, text, "warning", QMessageBox.StandardButton.Yes |
                        QMessageBox.StandardButton.No) == QMessageBox.StandardButton.Yes


def app():
    return QApplication.instance()
