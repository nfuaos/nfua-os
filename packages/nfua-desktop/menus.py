"""Right-click menus of the desktop.

  * on a file or folder: the Explorer's own menu (Host._view_context), tidied by item_hook;
  * on the empty desktop: the desktop menu (View, Sort by, Refresh, Paste, NVIDIA Graphics
    Settings (only with nvidia-settings installed), New, Display settings, Personalize), built with the Explorer's menu helpers and file operations;
  * on a built-in icon (This PC, Recycle Bin, the home folder): a short menu of its own.
"""
import math
import os
import layoutsdlg
import snapshots
import time
import shutil

from PyQt6.QtCore import QStandardPaths
from PyQt6.QtGui import QActionGroup
from PyQt6.QtWidgets import QInputDialog, QLineEdit

import bridge
import launchers
from bridge import core, XT

WALLPAPER_ACTION = "Set as desktop background"
NVIDIA_ACTION = "NVIDIA Graphics Settings"


def amp(text):
    """A name shown as a menu entry through the Explorer's act(): & doubled, else Qt takes it for
    a mnemonic marker ("Q&A" showed as "QA" with an underlined A, and Alt+A picked it).  An
    Explorer whose act() doubles it itself (wave B2, ACT_KEEPS_AMP) gets the name as it is, so a
    "&" is never doubled twice."""
    if getattr(bridge.EX.ExplorerWindow, "ACT_KEEPS_AMP", False):
        return str(text)
    return str(text).replace("&", "&&")


def _spot(view, pos):
    gx, gy = view.grid_pos(pos)
    if view.cfg.get("align_to_grid", True):
        return (math.floor(gx), math.floor(gy))
    return (gx - 0.5, gy - 0.5)


def _bold(action):
    f = action.font()
    f.setBold(True)
    action.setFont(f)
    return action


def templates_dir():
    d = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.TemplatesLocation)
    return d if d and os.path.isdir(d) and os.path.realpath(d) != os.path.realpath(core.HOME) else None


# ---------------------------------------------------------------------------------------------
def background_menu(view, pos):
    host = view.host
    act = host.act
    m = host.menu()
    # only Display settings and Personalize carry icons here: no line symbols /
    # app icons from the Explorer's menus (menuglyphs.decorate skips a menu marked so; wave B2)
    m.setProperty("plain_entries", True)
    m.setProperty("keep_arrange", True)
    gpos = view.viewport().mapToGlobal(pos)
    spot = _spot(view, pos)
    desk = view.desk_dir()

    vm = m.addMenu("View")
    grp = QActionGroup(vm)
    for size, text in ((96, "Large icons"), (48, "Medium icons"), (32, "Small icons")):
        grp.addAction(act(vm, text, lambda s=size: view.change({"icon_size": s}), checked=view.m_icon == size))
    vm.addSeparator()
    act(vm, "Auto arrange icons", lambda: view.set_auto_arrange(not view.cfg.get("auto_arrange")),
        checked=bool(view.cfg.get("auto_arrange")))
    act(vm, "Align icons to grid", lambda: view.set_align(not view.cfg.get("align_to_grid", True)),
        checked=bool(view.cfg.get("align_to_grid", True)))
    vm.addSeparator()
    act(vm, "Show desktop icons", lambda: view.set_icons_shown(not view.shown()), checked=view.shown())
    vm.addSeparator()                       # saved icon layouts (snapshots.py)
    act(vm, "Save icon layout...", lambda: save_layout(view))
    rm = vm.addMenu("Restore icon layout")
    snaps = view.snapshots()
    for snap in snaps[:10]:
        act(rm, amp(snapshots.describe(snap)), lambda s=snap: view.restore_snapshot(s))
    if snaps:
        rm.addSeparator()
    act(rm, "More...", lambda: layoutsdlg.show(view))
    if view.can_undo_arrange():
        act(vm, "Undo arrange", view.undo_arrange, shortcut="Ctrl+Z")

    sm = m.addMenu("Sort by")
    for key, text in (("name", "Name"), ("size", "Size"), ("type", "Item type"), ("date", "Date modified")):
        act(sm, text, lambda k=key: view.arrange(k))
    act(m, "Refresh", view.refresh)
    m.addSeparator()

    clip, _cut = host.clipboard_files()
    clip = [p for p in clip if os.path.lexists(p)]

    def paste():
        view.lay.hint_next(spot[0], spot[1], count=max(len(clip), 1), seconds=600)
        host.paste()

    def paste_shortcut():
        view.lay.hint_next(spot[0], spot[1], count=max(len(clip), 1))
        host.paste_shortcut()

    act(m, "Paste", paste, enabled=bool(clip), shortcut="Ctrl+V")
    act(m, "Paste shortcut", paste_shortcut, enabled=bool(clip))
    if host.feat("undo"):
        host._undo_actions(m)
    m.addSeparator()
    act(m, "Open in Terminal", lambda: core.open_terminal(desk))
    m.addSeparator()
    if nvidia_settings_cmd():
        a = act(m, NVIDIA_ACTION, lambda: nvidia_settings(view))
        ic = icon_of_slot("desktop.gpu_settings")
        if ic is not None:
            a.setIcon(ic)
        m.addSeparator()

    nm = m.addMenu("New")

    def new(fn):
        view.lay.hint_next(spot[0], spot[1])
        fn()

    act(nm, "Folder", lambda: new(host.new_folder), icon_name="folder")
    act(nm, "Shortcut", lambda: new_shortcut(view, spot), icon_name="file_exe")
    nm.addSeparator()
    act(nm, "Text Document", lambda: new(host.new_text), icon_name="notepad_app")   # Notepad's own icon
    tdir = templates_dir()
    if tdir:
        try:
            names = sorted((n for n in os.listdir(tdir) if not n.startswith(".")), key=core.natural_key)[:20]
        except OSError:
            names = []
        for n in names:
            src = os.path.join(tdir, n)
            if os.path.isfile(src):
                act(nm, amp(os.path.splitext(n)[0]), lambda src=src: new(lambda: new_from_template(view, src)),
                    icon_name=core.icon_name_for(src, False))
    m.addSeparator()
    if view.slides.cfg is not None:
        act(m, "Next desktop background", view.next_background)
    a = act(m, "Display settings", lambda: display_settings(view))
    a.setIcon(sharp_icon("page-display"))              # the user's Settings Sharp icons, in the accent
    a = act(m, "Personalize", lambda: personalize(view))
    a.setIcon(sharp_icon("settings-personalisation"))
    layout = []
    if bridge.P is not None and hasattr(bridge.P, "MenuOrderDialog") and host.feat("menu_order"):
        m.addSeparator()
        tool_name = getattr(bridge.EF, "TOOL_ARRANGE", "Arrange this menu...")
        arr = act(m, tool_name, lambda: arrange_desktop_menu(view, layout))
        arr.setProperty("menu_key", tool_name)
        arr.setProperty("keep_on_desktop", True)
        layout[:] = host.arrange_desktop_menu(m)
    m.exec(gpos)


def new_from_template(view, src):
    host = view.host
    path = core.unique_path(view.desk_dir(), os.path.basename(src))
    try:
        import shutil
        shutil.copyfile(src, path)
    except OSError as ex:
        host.message("Unable to create the file", "%s" % (ex.strerror or ex), "error")
        return
    host.record("create", [path])
    host.reload(select=[path], edit=True)


def new_shortcut(view, spot):
    """New > Shortcut: a link to a file / folder, or an internet shortcut for an address."""
    host = view.host
    text, ok = QInputDialog.getText(view.window(), "Create Shortcut",
                                    "Type the location of the item (a file, a folder or an internet "
                                    "address).\nLeave it empty to browse for a file.", QLineEdit.EchoMode.Normal, "")
    if not ok:
        return
    text = text.strip().strip('"')
    if not text:
        text = core.pick_file(view.window(), "Create Shortcut", core.HOME)
        if not text:
            return
    desk = view.desk_dir()
    try:
        if "://" in text and not text.startswith("file://"):
            name = launchers.safe_file_name(text.split("://", 1)[1].rstrip("/"))
            path = core.unique_path(desk, name + ".desktop")
            launchers.write_link(path, name, text)
        else:
            target = os.path.abspath(os.path.expanduser(text[7:] if text.startswith("file://") else text))
            if not os.path.lexists(target):
                host.message("Create Shortcut", "The file %s cannot be found." % text, "warning")
                return
            path = core.unique_path(desk, os.path.basename(target.rstrip("/")) + " - Shortcut")
            os.symlink(target, path)
    except OSError as ex:
        host.message("Create Shortcut", "Could not create the shortcut.\n\n%s" % (ex.strerror or ex), "error")
        return
    view.lay.hint(os.path.basename(path), spot[0], spot[1])
    host.record("create", [path])
    host.reload(select=[path])


def display_settings(view):
    """Settings' Display page (resolution, scale, refresh rate); a command of the user's own in
    the key "display_settings" wins; with neither: xfce4-display-settings, else Xfce's manager."""
    cmd = (view.cfg.get("display_settings") or "").strip()
    if cmd:
        if core._spawn(["/bin/sh", "-c", cmd], cwd=core.HOME):
            return
    else:
        argv = settings_page_args("display")
        if argv and core._spawn(argv, cwd=core.HOME):
            return
        if shutil.which("xfce4-display-settings") and core._spawn(["xfce4-display-settings"], cwd=core.HOME):
            return
    core.open_settings()


def settings_page_args(page):
    """[Settings' command, "--page", page], or None when Settings is not installed (the one
    way to find another app: nfua_common.apps)."""
    try:
        from nfua_common import apps
        return apps.run_args("nfua-settings", "--page", page)
    except Exception as ex:                     # an older library: no apps module yet
        bridge.log("settings lookup: %r" % (ex,))
        return None


def nvidia_settings_cmd():
    """Path of NVIDIA's own settings program, or None (then the entry is not shown)."""
    return shutil.which("nvidia-settings")


def nvidia_settings(view):
    """NVIDIA X Server Settings.  G-SYNC stays off whatever is ticked there: the X config
    blocks it from the first frame (see the display notes)."""
    cmd = nvidia_settings_cmd()
    if cmd:
        core._spawn([cmd], cwd=core.HOME)


_MANIFEST = []


def icon_of_slot(slot):
    """QIcon of one of the desktop's icon slots (assets/slots.json, nfua_common.assets), or
    None when the slot resolves to nothing."""
    try:
        from nfua_common import assets
        from nfua_common.qt import assets as qa
        if not _MANIFEST:
            _MANIFEST.append(assets.load(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                                      "assets", "slots.json")))
        ic = qa.icon(_MANIFEST[0], slot)
        return None if ic.isNull() else ic
    except Exception as ex:
        bridge.log("icon slot %s: %r" % (slot, ex))
        return None


MENU_ICONS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets", "menu")
_SHARP = {}


def sharp_icon(name, colour=None):
    """One of the user's Settings Sharp icons (assets/menu/<name>.svg, slots desktop.menu.*) in the
    accent colour (read now: the menu is built on every right-click, so an accent change shows at
    once), drawn at each device size on its own; below 24 device px its straight lines are snapped
    onto whole pixels (nfua_common.assets.snap_svg, as the library's UI Line slots)."""
    from PyQt6.QtCore import QByteArray, QBuffer, QSize
    from PyQt6.QtGui import QIcon, QImageReader, QPixmap
    if colour is None:
        try:
            from nfua_common import theme
            colour = theme.accent()
        except Exception:
            colour = "#0078d7"
    key = (name, colour)
    if key in _SHARP:
        return _SHARP[key]
    ic = QIcon()
    try:
        raw = open(os.path.join(MENU_ICONS, name + ".svg"), "rb").read().replace(b"currentColor", colour.encode())
    except OSError:
        return ic
    try:
        from nfua_common import assets
        snap = assets.snap_svg
    except Exception:
        snap = None
    for px in (16, 20, 24, 32, 40, 48):
        data = snap(raw, px) if snap else raw
        ba = QByteArray(data)
        buf = QBuffer(ba)
        buf.open(QBuffer.OpenModeFlag.ReadOnly)
        r = QImageReader(buf, b"svg")
        r.setScaledSize(QSize(px, px))
        img = r.read()
        if not img.isNull():
            ic.addPixmap(QPixmap.fromImage(img))
    _SHARP[key] = ic
    return ic


def save_layout(view):
    """Save icon layout...: a named snapshot (never removed by itself)."""
    from PyQt6.QtWidgets import QInputDialog
    name, ok = QInputDialog.getText(view.window(), "Save icon layout", "Name of this layout:",
                                    text="My layout " + time.strftime("%Y-%m-%d"))
    if ok and name.strip():
        if view.snapshot("Saved", name.strip()):
            view.notify('Saved the icon layout "%s".' % name.strip())


def personalize(view):
    import personalize as P
    P.show(view)


_DEFAULT_DESKTOP_LAYOUT = [
    "View", "Sort by", "Refresh", "---",
    "Paste", "Paste shortcut", "Undo", "Redo", "---",
    "Open in Terminal", "---",
    "New", "---",
    "Display settings", "Personalize", "---",
    "Arrange this menu...",
]
_arrange_dlg = []


def apply_arrange_dialog(view, dlg, start):
    """Apply MenuOrderDialog edits into host.cfg, persist via bridge.save_layout, and live-reload."""
    EF = bridge.EF
    cfg = view.host.cfg
    sep = getattr(EF, "MENU_SEP", "---")
    if hasattr(dlg, "target_changes"):
        for tk, ch in dlg.target_changes().items():
            if ch["order"]:
                cfg.setdefault("menu_order", {})[tk] = ch["order"]
            else:
                cfg.setdefault("menu_order", {}).pop(tk, None)
            now = set(ch["hidden"])
            keys = [k for k in (ch["order"] or dlg._targets.get(tk, {}).get("order") or start) if k != sep]
            for k in keys:
                EF.set_hidden(cfg, tk, k, k in now)
    else:
        order = dlg.order()
        if order:
            cfg.setdefault("menu_order", {})["desktop"] = order
        else:
            cfg.setdefault("menu_order", {}).pop("desktop", None)
        now = set(dlg.hidden())
        for k in [k for k in start if k != sep]:
            EF.set_hidden(cfg, "desktop", k, k in now)
    bridge.save_layout(cfg)
    if hasattr(view, "statusChanged"):
        view.statusChanged.emit()


def build_arrange_dialog(view, layout=None):
    """Create Explorer's redesigned MenuOrderDialog targeting `"desktop"`."""
    if bridge.P is None or not hasattr(bridge.P, "MenuOrderDialog"):
        return None
    EF = bridge.EF
    cfg = view.host.cfg
    sep = getattr(EF, "MENU_SEP", "---")
    base = list(layout) if layout else list(_DEFAULT_DESKTOP_LAYOUT)
    saved = EF.fix_order(cfg.get("menu_order", {}).get("desktop"))
    start = list(saved) if saved else list(base)
    start = EF.merge_order(start, base)
    start = EF.merge_order(start, cfg.get("menu_seen", {}).get("desktop", []))
    hidden = [k for k in start if k != sep and EF.is_hidden(cfg, "desktop", k)]
    parent = view.host
    d = bridge.P.MenuOrderDialog("Desktop menu", start, base, parent, hidden=hidden)
    d.accepted.connect(lambda d=d, s=list(start): apply_arrange_dialog(view, d, s))
    return d


def arrange_desktop_menu(view, layout=None):
    """Launch Explorer's redesigned MenuOrderDialog targeting `"desktop"` cleanly (M-100)."""
    from PyQt6 import sip
    from PyQt6.QtCore import Qt
    _arrange_dlg[:] = [d for d in _arrange_dlg if not sip.isdeleted(d)]
    if _arrange_dlg:
        d = _arrange_dlg[0]
        d.show()
        d.raise_()
        d.activateWindow()
        return d
    d = build_arrange_dialog(view, layout)
    if d is None:
        return None
    d.setModal(False)
    d.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
    d.finished.connect(lambda _r, dlg=d: _arrange_dlg.remove(dlg) if dlg in _arrange_dlg else None)
    _arrange_dlg.append(d)
    d.show()
    d.raise_()
    d.activateWindow()
    return d


# ---------------------------------------------------------------------------------------------
def item_hook(view, m):
    """Runs on every menu just before it shows; changes only the Explorer's item menu:
    "Set as desktop background" for one picture, right under Open / Open with (and never twice)."""
    if not view._item_menu:
        return
    entries = view.host.selected_entries()
    if len(entries) != 1 or entries[0].is_dir or core.ext_of(entries[0].name) not in core.IMAGE_EXT:
        return
    path = entries[0].path
    for a in list(m.actions()):                       # remove any copy in Actions or top-level
        sub = a.menu()
        if sub is not None and a.text() == "Actions":
            for b in list(sub.actions()):
                if b.text() == WALLPAPER_ACTION:
                    sub.removeAction(b)
            if sub.isEmpty():
                m.removeAction(a)
        elif not a.isSeparator() and a.menu() is None and a.text().replace("&&", "&") == WALLPAPER_ACTION:
            m.removeAction(a)
    acts = m.actions()
    before = next((a for a in acts if a.isSeparator()), None)
    new = view.host.act(m, WALLPAPER_ACTION, lambda: view.change({"wallpaper": {"image": path}}))
    m.removeAction(new)
    if before is not None:
        m.insertAction(before, new)
    else:
        m.addAction(new)


# ---------------------------------------------------------------------------------------------
def special_menu(view, it, pos):
    host = view.host
    act = host.act
    m = host.menu()
    gpos = view.viewport().mapToGlobal(pos)
    ident = it.id
    _bold(act(m, "Open", lambda: host.open_special(ident)))
    if ident == "::trash":
        m.addSeparator()
        act(m, "Empty Recycle Bin", host.trash_empty, enabled=bridge.EF.FeatureMixin._trash_full())
    elif ident == "::home":
        act(m, "Open in Terminal", lambda: core.open_terminal(core.HOME))
        clip, _cut = host.clipboard_files()
        m.addSeparator()
        act(m, "Paste", lambda: host.paste(core.HOME), enabled=bool(clip))
    elif ident == "::pc":
        m.addSeparator()
        if core.can_manage():               # Computer Management, only while it is installed
            act(m, "Manage", core.open_manage, icon_name="admin_shield")
        act(m, "Open Settings", core.open_settings)
    m.addSeparator()
    act(m, "Delete", lambda: hide_special(view, ident))
    act(m, "Rename", lambda: view.rename(ident))
    m.addSeparator()
    act(m, "Properties", lambda: special_properties(view, ident))
    m.exec(gpos)


def hide_special(view, ident):
    """Delete on a built-in icon: it only leaves the desktop."""
    name = view.items[ident].label if ident in view.items else "this"
    if bridge.yes_no(view.host, "Confirm Delete",
                     "Are you sure you want to remove the %s icon from your desktop?\n\n"
                     "To put it back, right-click the desktop, choose Personalize and then "
                     "Desktop icon settings." % name):
        view.change({"special": {bridge.SPECIAL_KEYS[ident]: False}})


def special_properties(view, ident):
    host = view.host
    if ident == "::pc":
        # Control Panel's System page ("View basic information about your
        # computer"), which is the Settings app's; without it, the Explorer's choice (xfce4-about)
        argv = view.cfg.get("system_command")
        ok = isinstance(argv, list) and argv and all(isinstance(a, str) for a in argv)
        import config as C
        argv = C.command(argv) if ok else argv
        exe = argv[0] if ok else ""
        if ok and os.access(exe, os.X_OK):
            import subprocess
            try:
                subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                 stderr=subprocess.DEVNULL, start_new_session=True, cwd=os.path.expanduser("~"))
                return
            except OSError as ex:
                bridge.log("This PC Properties: could not start %r: %s" % (argv, ex))
        core.system_info()
    elif ident == "::home":
        host.show_properties([core.HOME])
    elif ident == "::trash":
        if bridge.P is not None and hasattr(bridge.P, "show_recycle_bin_properties") and hasattr(host, "cfg"):
            bridge.show_recycle_bin_properties(view, host)
            return
        def done(r):
            if isinstance(r, Exception):
                host.message("Recycle Bin Properties", str(r), "error")
                return
            count, size, dirs = r
            host.message("Recycle Bin Properties",
                         "Recycle Bin\n\nContains: %d item%s\nSize: %s\n\nLocations:\n%s" % (
                             count, "" if count == 1 else "s", core.fmt_size(size),
                             "\n".join(dirs)), "info")
        # all of it on the worker thread, the bins' list too: it may look at network shares (H-10)
        core.run_async(lambda: (len(XT.list_trash()), XT.trash_size(), bridge.all_trash_dirs()), done)
