"""Power User Menu (Win+X / right-click on Start) and the "Shut Down NFUA OS" box.

    nfua-taskbar --winx              open the menu above the Start button
    nfua-taskbar --shutdown-dialog   open the box (works without a running taskbar too)

What each entry runs is in config.json: "winx" (the menu rows) and "power" (shut down, restart,
sign out, and "others": the "Restart to ..." entries of this PC, e.g. another system or the firmware
setup). A row whose program is not installed is left out.

Tests: with NFUA_TASKBAR_POWER_DRYRUN set, a power action is never run. It is only written to that
file (when the value is a path) and to the log.
"""
import os
import shlex
import shutil

import gi
gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, Gio, GLib, Gtk   # noqa: E402

# The three every PC has. id: (menu label, name in the box, what the box says under the list)
POWER = {
    "signout": ("S_ign out", "Sign out", "Closes all apps and signs you out."),
    "shutdown": ("Sh_ut down", "Shut down", "Closes all apps and turns off the PC."),
    "restart": ("_Restart", "Restart", "Closes all apps, turns off the PC and then turns it on again."),
}
FIXED = ("shutdown", "restart", "signout")
# The "Restart to ..." entries come from config "power" > "others": a list of
#   {"id": "fw", "label": "Restart to _BIOS", "name": "Restart to BIOS", "text": "what it does",
#    "command": "...", "icon": "restart_bios"}
# (label = the menu row with its access key, name = the box's tile, icon = a power icon name).
MAX_OTHERS = 9
# The user's own icon set (icons/power): one PNG per size, never scaled. A picture is drawn 1:1
# from the file of exactly size x screen scale px. Icons of this PC's own entries may also live in
# <config folder>/icons/power (same names), outside the program.
ICON_DIR = os.path.join(os.path.dirname(os.path.realpath(__file__)), "icons", "power")


def _icon_dirs():
    import config
    return [ICON_DIR, os.path.join(config.CONFIG_DIR, "icons", "power")]


def can_reboot_to_firmware_setup():
    """True when logind reports CanRebootToFirmwareSetup == 'yes' (UEFI machines)."""
    addr = os.environ.get("NFUA_TASKBAR_LOGIND_BUS")
    try:
        if addr:
            conn = Gio.DBusConnection.new_for_address_sync(
                addr, Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION,
                None, None)
        else:
            conn = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
        res = conn.call_sync("org.freedesktop.login1", "/org/freedesktop/login1", "org.freedesktop.login1.Manager",
                             "CanRebootToFirmwareSetup", None, GLib.VariantType("(s)"),
                             Gio.DBusCallFlags.NONE, 500, None)
        return bool(res and res.unpack()[0] == "yes")
    except GLib.Error:
        return False


def _has_firmware_entry(entries):
    for e in entries:
        eid = e["id"].lower()
        cmd = e["command"].lower()
        name = (e["name"] + " " + e["label"]).lower()
        if eid in ("bios", "uefi", "firmware") or "firmware-setup" in cmd or "bios" in name or "uefi" in name:
            return True
    return False


def others(cfg):
    """The configured "Restart to ..." entries, checked: [{id, label, name, text, command, icon}],
    plus the built-in UEFI "Restart to BIOS / UEFI" entry when logind reports CanRebootToFirmwareSetup == 'yes'
    and no custom BIOS/UEFI entry is already configured."""
    out, seen = [], set(FIXED)
    raw = ((cfg.get("power") if cfg is not None else None) or {}).get("others")
    for e in raw if isinstance(raw, list) else []:
        if not isinstance(e, dict):
            continue
        i = e.get("id")
        if not (isinstance(i, str) and 0 < len(i) <= 32 and i.replace("_", "").replace("-", "").isalnum()) or i in seen:
            continue
        name = e.get("name") if isinstance(e.get("name"), str) and e.get("name") else i
        seen.add(i)
        out.append({"id": i, "label": (e.get("label") if isinstance(e.get("label"), str) and e.get("label") else name)[:80],
                    "name": name[:80], "text": (e.get("text") if isinstance(e.get("text"), str) else "")[:300],
                    "command": e.get("command") if isinstance(e.get("command"), str) else "",
                    "icon": e.get("icon") if isinstance(e.get("icon"), str) and "/" not in e.get("icon") else i})
        if len(out) >= MAX_OTHERS:
            break
    if "bios" not in seen and len(out) < MAX_OTHERS and not _has_firmware_entry(out) and can_reboot_to_firmware_setup():
        has_custom_icon = os.path.exists(icon_file("restart_bios", TILE_ICON, 1))
        out.append({"id": "bios", "label": "Restart to _BIOS / UEFI", "name": "Restart to BIOS / UEFI",
                    "text": "Restarts the PC and opens the UEFI firmware setup.",
                    "command": "systemctl reboot --firmware-setup",
                    "icon": "restart_bios" if has_custom_icon else "restart"})
    return out


def info(cfg, i):
    """(menu label, box name, text, command, icon name) of one power id, or None."""
    if i in POWER:
        return POWER[i] + (((cfg.get("power") if cfg is not None else None) or {}).get(i), i)
    for e in others(cfg):
        if e["id"] == i:
            return (e["label"], e["name"], e["text"], e["command"], e["icon"])
    return None


def all_ids(cfg):
    return list(FIXED) + [e["id"] for e in others(cfg)]
MENU_ICON, ROW_ICON, TILE_ICON = 16, 24, 48     # logical px (32, 48 and 96 screen px at 200 %)
COLUMNS = 3                                     # the box as a grid: three tiles per row


def icon_file(name, size, scale):
    """The file of power icon `name` (an icon name) at exactly size x scale px: the program's own
    set first, then the config folder's; the program's path when neither has it."""
    base = "%s_%d.png" % (name, size * scale)
    for d in _icon_dirs():
        if os.path.exists(os.path.join(d, base)):
            return os.path.join(d, base)
    return os.path.join(ICON_DIR, base)


def icon_image(name, size):
    """A power icon at `size` logical px, drawn 1:1 from the file of exactly size x scale screen px
    (as a CSS background of that size: GTK then maps one file pixel to one screen pixel). Empty, but
    the same size, if that exact file is missing."""
    box = Gtk.Box()
    box.set_size_request(size, size)
    box.set_valign(Gtk.Align.CENTER)
    box.set_halign(Gtk.Align.CENTER)
    path = icon_file(name, size, box.get_scale_factor())
    if os.path.exists(path):
        css = Gtk.CssProvider()
        try:
            css.load_from_data(('* { background-image: url("%s"); background-size: %dpx %dpx; '
                                'background-repeat: no-repeat; background-position: center; }'
                                % (GLib.filename_to_uri(path, None), size, size)).encode("utf-8"))
            box.get_style_context().add_provider(css, Gtk.STYLE_PROVIDER_PRIORITY_USER + 20)
        except GLib.Error as e:
            _say("power icon: %s" % e.message)
    return box


MENU_ORDER = ["signout", "shutdown", "restart", None]          # then the "Restart to ..." entries
BOX_ORDER = ["shutdown", "restart", "signout"]                # then the "Restart to ..." entries

_menu = None
_dialog = None


def _say(*a):
    print(GLib.DateTime.new_now_local().format("%F %T"), *a, flush=True)


def available(command):
    """True when the program a command line starts (and the script it hands to python) exists."""
    if not isinstance(command, str) or not command.strip():
        return False
    if command.startswith("@"):
        return True
    import apps
    command = apps.fix_command(command)
    try:
        words = shlex.split(command)
    except ValueError:
        return False
    while words and (words[0] == "env" or ("=" in words[0] and "/" not in words[0].split("=")[0])):
        words.pop(0)
    if not words:
        return False
    prog = os.path.expanduser(words[0])
    if not (os.access(prog, os.X_OK) if "/" in prog else shutil.which(prog)):
        return False
    if os.path.basename(prog).startswith("python"):
        script = next((w for w in words[1:] if not w.startswith("-")), None)
        if script and not os.path.exists(os.path.expanduser(script)):
            return False
    return True


def power_ids(cfg, order=BOX_ORDER):
    order = list(order) + [e["id"] for e in others(cfg)]
    return [i for i in order if i is None or available((info(cfg, i) or (None,) * 4)[3])]


def run_power(cfg, name):
    """Run one power action (or only note it, in a test)."""
    import apps
    command = (info(cfg, name) or (None,) * 4)[3]
    dry = os.environ.get("NFUA_TASKBAR_POWER_DRYRUN")
    if dry:
        _say("power (dry run): %s -> %r" % (name, command))
        if "/" in dry:
            with open(dry, "a", encoding="utf-8") as f:
                f.write("%s\t%s\n" % (name, command))
        return True
    _say("power: %s" % name)
    return apps.spawn(command)


# ------------------------------------------------------------------------------ the menu
def _item(label, callback=None, icon=None, picture=None):
    item = Gtk.MenuItem()
    lab = Gtk.Label(label=label, xalign=0, use_underline=True)
    if icon:
        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        box.pack_start(icon_image(picture or icon, MENU_ICON), False, False, 0)
        box.pack_start(lab, True, True, 0)
        item.add(box)
        item.icon_name = icon
    else:
        item.add(lab)
    item.text_label = lab
    if callback:
        item.connect("activate", lambda *_: callback())
    return item


def desktop_name(did):
    """The Name= of an installed program's .desktop file (its id, with or without .desktop), or None."""
    if not isinstance(did, str) or not did:
        return None
    import apps
    for one in apps.launcher_candidates(did):       # another app's launcher: new id, else its old one
        try:
            info_ = Gio.DesktopAppInfo.new(one + ".desktop")
        except (TypeError, GLib.Error):
            info_ = None
        name = info_.get_name() if info_ is not None else None
        if isinstance(name, str) and name.strip():
            return name.strip()
    return None


def with_keys(labels):
    """Labels with access keys (one "_" each), unique: the stock letter (the config label's "_X")
    when the name still has it, else the first free letter of the name. labels: [(name, stock
    letter or None[, the config label])]: a name equal to its config label keeps the "_" where
    the config put it. Returns the names with "_" put in."""
    orig = [(x[2] if len(x) > 2 else None) for x in labels]
    labels = [(x[0], x[1]) for x in labels]
    used, keys = set(), [None] * len(labels)
    for n, (name, stock) in enumerate(labels):
        if stock and stock.lower() in name.lower() and stock.lower() not in used:
            keys[n] = stock.lower()
            used.add(stock.lower())
    for n, (name, _stock) in enumerate(labels):
        if keys[n] is None:
            keys[n] = next((c.lower() for c in name if c.isalnum() and c.lower() not in used), None)
            if keys[n]:
                used.add(keys[n])
    out = []
    for (name, stock), k, o in zip(labels, keys, orig):
        if o and k and stock and k == stock.lower() and o.replace("_", "") == name:
            out.append(o)                                # unchanged name: the config's own place
            continue
        name = name.replace("_", "__")
        at = name.lower().find(k) if k else -1
        out.append(name[:at] + "_" + name[at:] if at >= 0 else name)
    return out


def _rows(bar):
    """[(label, callback or submenu rows) or None for a line], only rows that can work here. A row
    [label, command, desktop id]: its label is that program's own Name= (read each time the menu
    opens, so a renamed program shows its new name), the config label only when there is none;
    access keys are given out afterwards (with_keys)."""
    import apps
    cfg = bar.cfg
    rows, names = [], []
    for entry in cfg.get("winx") or []:
        if entry == "-":
            rows.append(None)
            continue
        if not (isinstance(entry, list) and len(entry) in (2, 3) and all(isinstance(x, str) for x in entry)):
            continue
        label, command = entry[0][:80], entry[1]
        stock = label[label.index("_") + 1] if "_" in label[:-1] else None
        named = desktop_name(entry[2]) if len(entry) == 3 else None
        if named is None and len(entry) == 3:            # a renamed program's launcher under its other name
            import apps as _apps
            for other in sorted(_apps.aliases(entry[2]) - {entry[2].lower()}):
                named = desktop_name(other)
                if named:
                    break
        label = (named or label.replace("_", ""))[:80]
        n0 = len(rows)
        if command == "@power":
            sub = [None if i is None else (info(cfg, i)[0], lambda i=i: run_power(cfg, i), i, info(cfg, i)[4])
                   for i in power_ids(cfg, MENU_ORDER)]
            if any(sub):
                rows.append((label, _tidy(sub)))
        elif command == "@desktop":
            rows.append((label, bar.x.toggle_show_desktop))
        elif command == "@shutdown-dialog":
            rows.append((label, lambda: show_dialog(bar.cfg, bar.x)))
        elif available(command):
            rows.append((label, lambda c=command: apps.spawn(c)))
        if len(rows) > n0:
            names.append((len(rows) - 1, label, stock, entry[0][:80]))
    keyed = with_keys([(lab, st, o) for _i, lab, st, o in names])
    for (i, _lab, _st, _o), k in zip(names, keyed):
        rows[i] = (k,) + tuple(rows[i][1:])
    return _tidy(rows)


def _tidy(rows):
    """No line first, last or twice in a row."""
    out = []
    for r in rows:
        if r is None and (not out or out[-1] is None):
            continue
        out.append(r)
    while out and out[-1] is None:
        out.pop()
    return out


def _fill(menu, rows):
    for r in rows:
        if r is None:
            menu.append(Gtk.SeparatorMenuItem())
        elif isinstance(r[1], list):
            item = _item(r[0])
            sub = Gtk.Menu()
            sub.set_reserve_toggle_size(False)
            sub.get_style_context().add_class("barmenu")
            _fill(sub, r[1])
            item.set_submenu(sub)
            menu.append(item)
        else:
            menu.append(_item(r[0], r[1], r[2] if len(r) > 2 else None, r[3] if len(r) > 3 else None))


def close_menu():
    if _menu is not None:
        _menu.deactivate()


def open_menu(bar, event=None):
    """Above the Start button, left edges in line. Called from a hotkey the keyboard
    can still be held by the program that saw the key, so opening is tried again for a moment."""
    global _menu
    from widgets import Flyout
    Flyout.dismiss()
    if getattr(bar, "autohide", None) is not None:
        bar.autohide.reveal("winx", instant=True)      # an auto-hidden bar comes out first: the menu sits on it
    if bar.strip is not None:
        bar.strip.list.hide_now()
    if _menu is not None:                      # Win+X again: close
        close_menu()
        return
    rows = _rows(bar)
    if not rows:
        return
    menu = Gtk.Menu()
    menu.set_reserve_toggle_size(False)
    ctx = menu.get_style_context()
    ctx.add_class("barmenu")
    ctx.add_class("winx")
    _fill(menu, rows)
    menu.show_all()
    anchor = bar.parts.get("start") or bar
    menu.attach_to_widget(anchor, None)
    _menu = menu

    def gone(m):
        global _menu
        if _menu is m:
            _menu = None
        GLib.idle_add(lambda: (m.get_attach_widget() is not None and m.detach(), m.destroy()) and False)
    menu.connect("deactivate", gone)

    top = anchor.get_toplevel()
    rect = Gdk.Rectangle()
    if anchor is not top:
        pos = anchor.translate_coordinates(top, 0, 0)
        rect.x, rect.y = tuple(pos)[-2:] if pos else (0, 0)
    rect.width, rect.height = anchor.get_allocated_width(), anchor.get_allocated_height()
    tries = [0]

    def pop():
        if _menu is not menu:
            return False
        from widgets import menu_gravity
        menu.popup_at_rect(top.get_window(), rect, *menu_gravity(corner=True), event)
        tries[0] += 1
        if menu.get_mapped() or tries[0] > 30:
            if not menu.get_mapped():
                _say("power menu: could not take the keyboard and mouse")
                gone(menu)
            return False
        return True
    if pop():
        GLib.timeout_add(50, pop)


def menu_state():
    def labels(m):
        out = []
        for it in m.get_children():
            if isinstance(it, Gtk.SeparatorMenuItem):
                out.append("-")
            else:
                text = it.text_label.get_text()
                sub = it.get_submenu()
                out.append([text, labels(sub)] if sub else text)
        return out
    return labels(_menu) if _menu is not None else None


def menu_icons():
    """Which power icon each submenu row shows (tests)."""
    out = []
    for it in (_menu.get_children() if _menu is not None else []):
        sub = it.get_submenu() if not isinstance(it, Gtk.SeparatorMenuItem) else None
        for row in (sub.get_children() if sub else []):
            if not isinstance(row, Gtk.SeparatorMenuItem):
                out.append(getattr(row, "icon_name", None))
    return out


# ------------------------------------------------------------------------------ the box
class ShutdownDialog(Gtk.Window):
    def __init__(self, cfg, on_done=None):
        super().__init__(type=Gtk.WindowType.TOPLEVEL, title="Shut Down NFUA OS")
        self.cfg, self.on_done = cfg, on_done
        self.ids = power_ids(cfg)
        self.set_type_hint(Gdk.WindowTypeHint.DIALOG)
        self.set_resizable(False)
        self.set_position(Gtk.WindowPosition.CENTER)
        self.set_keep_above(True)
        self.set_skip_taskbar_hint(True)
        self.set_icon_name("system-shutdown")
        self.set_wmclass("nfua-shutdown", "Nfua-shutdown")
        self.get_style_context().add_class("shutdown")

        try:
            from gi.repository import GdkPixbuf
            self.set_icon(GdkPixbuf.Pixbuf.new_from_file(icon_file("shutdown", 64, 1)))
        except GLib.Error:
            pass

        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        col.get_style_context().add_class("body")
        col.pack_start(Gtk.Label(label="What do you want the computer to do?", xalign=0), False, False, 0)
        self.layout = "list" if (cfg.get("power") or {}).get("box_layout") == "list" else "grid"
        plain = [i for i in self.ids if i in ("shutdown", "restart", "signout")]
        if self.layout == "grid":
            # 3 x 2 tiles: big icon with the name under it; a missing action leaves no gap
            self.icon_size = TILE_ICON
            self.list = Gtk.FlowBox()
            self.list.set_selection_mode(Gtk.SelectionMode.BROWSE)
            self.list.set_activate_on_single_click(False)    # click selects, double-click runs
            self.list.set_homogeneous(True)
            self.list.set_min_children_per_line(min(COLUMNS, len(self.ids)))
            self.list.set_max_children_per_line(COLUMNS)
            self.list.set_halign(Gtk.Align.START)
            self.list.get_style_context().add_class("tiles")
            for i in self.ids:
                tile = Gtk.FlowBoxChild()
                tile.power_id = i
                box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
                box.pack_start(icon_image(info(cfg, i)[4], TILE_ICON), False, False, 0)
                lab = Gtk.Label(label=info(cfg, i)[1])
                lab.set_justify(Gtk.Justification.CENTER)
                box.pack_start(lab, False, False, 0)
                tile.add(box)
                tile.set_size_request(124, -1)
                self.list.add(tile)
            self.list.connect("selected-children-changed", lambda *_: self._describe())
            self.list.connect("child-activated", lambda _l, tile: self.finish(tile.power_id))
        else:
            # icon + name rows; a line parts the "Restart to ..." rows from the first three
            self.icon_size = ROW_ICON
            self.list = Gtk.ListBox()
            self.list.set_selection_mode(Gtk.SelectionMode.BROWSE)
            self.list.set_activate_on_single_click(False)
            self.list.get_style_context().add_class("choices")
            for i in self.ids:
                row = Gtk.ListBoxRow()
                row.power_id = i
                box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
                box.pack_start(icon_image(info(cfg, i)[4], ROW_ICON), False, False, 0)
                box.pack_start(Gtk.Label(label=info(cfg, i)[1], xalign=0), True, True, 0)
                row.add(box)
                self.list.add(row)

            def header(row, before):
                line = before is not None and before.power_id in plain and row.power_id not in plain
                row.set_header(Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL) if line else None)
            self.list.set_header_func(header)
            self.list.set_size_request(320, -1)
            self.list.connect("row-selected", lambda *_: self._describe())
            self.list.connect("row-activated", lambda _l, row: self.finish(row.power_id))
        col.pack_start(self.list, False, False, 0)
        self.text = Gtk.Label(xalign=0, yalign=0)
        self.text.set_line_wrap(True)
        self.text.set_max_width_chars(46)
        self.text.set_size_request(320, 34)
        self.text.get_style_context().add_class("dim")
        col.pack_start(self.text, False, False, 0)
        outer.pack_start(col, True, True, 0)

        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        row.get_style_context().add_class("buttons")
        self.cancel_button = Gtk.Button(label="Cancel")
        self.cancel_button.connect("clicked", lambda *_: self.finish(None))
        self.ok_button = Gtk.Button(label="OK")
        self.ok_button.get_style_context().add_class("default")
        self.ok_button.connect("clicked", lambda *_: self.finish(self.selected()))
        for b in (self.cancel_button, self.ok_button):
            b.set_size_request(76, -1)
            row.pack_end(b, False, False, 0)
        outer.pack_start(row, False, False, 0)
        self.add(outer)
        self.connect("key-press-event", self._key)
        self.connect("delete-event", lambda *_: self.finish(None) or True)
        self.show_all()
        self.select(0)

    def _picked(self):
        if self.layout == "grid":
            got = self.list.get_selected_children()
            return got[0] if got else None
        return self.list.get_selected_row()

    def selected(self):
        row = self._picked()
        return row.power_id if row is not None else None

    def select(self, index):
        """Select choice number `index` and give it the keyboard."""
        child = self.list.get_children()[index]
        if self.layout == "grid":
            self.list.select_child(child)
        else:
            self.list.select_row(child)
        child.grab_focus()
        self._describe()

    def _grid_key(self, keyval):
        """Arrow keys, Home and End in the grid, with wrap. Returns True when the key was one of them."""
        n = len(self.ids)
        at = self.ids.index(self.selected()) if self.selected() in self.ids else 0
        col, rows = at % COLUMNS, (n + COLUMNS - 1) // COLUMNS
        if keyval in (Gdk.KEY_Right, Gdk.KEY_KP_Right):
            to = (at + 1) % n
        elif keyval in (Gdk.KEY_Left, Gdk.KEY_KP_Left):
            to = (at - 1) % n
        elif keyval in (Gdk.KEY_Down, Gdk.KEY_KP_Down, Gdk.KEY_Up, Gdk.KEY_KP_Up):
            step = 1 if keyval in (Gdk.KEY_Down, Gdk.KEY_KP_Down) else -1
            to = ((at // COLUMNS + step) % rows) * COLUMNS + col
            if to >= n:                      # a short last row: no tile in this column
                to = n - 1 if rows > 1 and step == 1 and at // COLUMNS != rows - 1 else col
        elif keyval in (Gdk.KEY_Home, Gdk.KEY_KP_Home):
            to = 0
        elif keyval in (Gdk.KEY_End, Gdk.KEY_KP_End):
            to = n - 1
        else:
            return False
        self.select(to)
        return True

    def _describe(self):
        i = self.selected()
        self.text.set_text(info(self.cfg, i)[2] if i else "")

    def _key(self, _w, ev):
        if ev.keyval == Gdk.KEY_Escape:
            self.finish(None)
            return True
        if ev.keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter, Gdk.KEY_ISO_Enter):
            # Enter is OK wherever the focus is, except on Cancel
            self.finish(None if self.cancel_button.is_focus() else self.selected())
            return True
        if ev.keyval in (Gdk.KEY_Tab, Gdk.KEY_ISO_Left_Tab):
            # list -> OK -> Cancel -> list (the list is one stop: Tab never walks through its rows)
            stops = [self._picked() or self.list.get_children()[0], self.ok_button, self.cancel_button]
            focus = self.get_focus()
            at = stops.index(focus) if focus in stops else 0
            back = ev.keyval == Gdk.KEY_ISO_Left_Tab or ev.state & Gdk.ModifierType.SHIFT_MASK
            stops[(at + (-1 if back else 1)) % 3].grab_focus()
            return True
        if self.layout == "grid" and not isinstance(self.get_focus(), Gtk.Button) and self._grid_key(ev.keyval):
            return True
        if ev.keyval in (Gdk.KEY_space, Gdk.KEY_KP_Space) and not isinstance(self.get_focus(), Gtk.Button):
            return True                      # Space on a row must not run it by accident
        return False

    def finish(self, choice):
        global _dialog
        if _dialog is self:
            _dialog = None
        self.destroy()
        if choice:
            run_power(self.cfg, choice)
        if self.on_done:
            self.on_done()

    def state(self):
        from widgets import screen_rect
        return {"options": list(self.ids), "selected": self.selected(), "layout": self.layout,
                "rows": {r.power_id: screen_rect(r) for r in self.list.get_children()},
                "icons": [os.path.basename(icon_file(info(self.cfg, i)[4], self.icon_size, self.get_scale_factor()))
                          for i in self.ids if os.path.exists(icon_file(info(self.cfg, i)[4], self.icon_size, self.get_scale_factor()))],
                "text": self.text.get_text(), "active": self.is_active()}


def show_dialog(cfg, x=None, on_done=None, choice=None):
    """Open the box, or bring the open one to the front. `choice` (shutdown, restart, signout or
    the id of a "Restart to ..." entry) is only preselected, never run; one not on offer is ignored."""
    global _dialog
    close_menu()
    if _dialog is None:
        if not power_ids(cfg):
            return None
        _dialog = ShutdownDialog(cfg, on_done)
    d = _dialog
    if choice in d.ids:
        d.select(d.ids.index(choice))
    d.present_with_time(Gdk.CURRENT_TIME)

    def front():
        if _dialog is d and d.get_window() is not None:
            if x is not None:
                x.activate(d.get_window().get_xid())
            else:
                d.get_window().focus(Gdk.CURRENT_TIME)
        return False
    GLib.idle_add(front)
    return d


def state():
    return {"menu": menu_state(), "menu_icons": menu_icons(), "dialog": _dialog.state() if _dialog is not None else None}


def standalone(choice=None):
    """The box without a running taskbar (same look: the taskbar's style sheets). One box only:
    a second call hands over to the first, which comes to the front (and takes over the second
    call's preselected choice), and returns at once."""
    import config
    from gi.repository import Gio
    app = Gtk.Application(application_id=__import__("wire").APP_ID + ".ShutdownBox",
                          flags=Gio.ApplicationFlags.FLAGS_NONE)
    held = [False]

    def done():
        if held[0]:
            held[0] = False
            app.release()

    def show(pick):
        pick = pick or None
        if _dialog is None:
            cfg = config.Config()
            import look
            from nfua_common import theme
            sheets = look.Sheets(Gdk.Screen.get_default())       # dark or light, as the shell says
            theme.on_change(sheets.load)                          # and follows a change while open
            if show_dialog(cfg, None, done, pick) is not None:
                held[0] = True
                app.hold()
        else:
            show_dialog(None, choice=pick)
    act = Gio.SimpleAction.new("show", GLib.VariantType("s"))
    act.connect("activate", lambda _a, p: show(p.get_string()))
    app.add_action(act)
    app.connect("activate", lambda _app: show(choice))
    app.register(None)
    if app.get_is_remote():                      # a box is already open: hand over and leave
        app.activate_action("show", GLib.Variant("s", choice or ""))
        app.get_dbus_connection().flush_sync(None)
        return 0
    # before the screen locks the box closes (it would keep the lock screen from the keyboard): lockwatch.py
    import lockwatch
    watch = lockwatch.Watch(lockwatch.release)
    try:
        return app.run([])
    finally:
        watch.close()
