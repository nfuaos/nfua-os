"""Menus that tray applications publish over D-Bus (com.canonical.dbusmenu), shown as GTK menus."""
import gi
gi.require_version("Gtk", "3.0")
from gi.repository import GdkPixbuf, Gio, GLib, Gtk   # noqa: E402

from widgets import popup_menu, set_icon

IFACE = "com.canonical.dbusmenu"


MAX_BYTES, MAX_ENTRIES, MAX_PER_LEVEL, MAX_DEPTH = 2 << 20, 1500, 300, 6      # limits for a menu sent by a program

class DBusMenu:
    def __init__(self, conn, bus, path):
        self.conn, self.bus, self.path = conn, bus, path

    def _call(self, method, params, reply, done, timeout=3000):
        self.conn.call(self.bus, self.path, IFACE, method, params,
                       GLib.VariantType(reply) if reply else None,
                       Gio.DBusCallFlags.NONE, timeout, None, done)

    def popup(self, anchor, event, on_closed=None, on_failed=None):
        """Ask the app for its menu and open it above `anchor`."""
        event = event.copy() if event is not None else None

        def got_layout(conn, res):
            # The menu comes from another program: any size, any types. Nothing in it may raise
            # past here or freeze the bar; a menu that can't be shown falls back to the app's own.
            menu = None
            try:
                reply = conn.call_finish(res)
                if not anchor.get_mapped():            # the icon went away while we waited
                    return
                if reply.get_size() > MAX_BYTES:
                    raise ValueError("menu of %d bytes" % reply.get_size())
                _rev, layout = reply.unpack()
                self._left = MAX_ENTRIES
                menu = self._build(layout[2], anchor.get_scale_factor(), 0)
            except GLib.Error as e:
                print("nfua-taskbar: menu of %s: %s" % (self.bus, e.message[:200]), flush=True)
            except Exception as e:
                print("nfua-taskbar: menu of %s is not usable: %s" % (self.bus, str(e)[:200]), flush=True)
            if menu is None:
                if on_failed:
                    on_failed()
                return
            if not menu.get_children():
                menu.destroy()
                if on_failed:
                    on_failed()
                return
            if on_closed:
                menu.connect("deactivate", lambda *_: on_closed())
            popup_menu(menu, anchor, event)

        def about_shown(conn, res):
            try:
                conn.call_finish(res)
            except GLib.Error:
                pass                                   # optional call; many apps don't answer it
            self._call("GetLayout", GLib.Variant("(iias)", (0, -1, [])), "(u(ia{sv}av))", got_layout)

        self._call("AboutToShow", GLib.Variant("(i)", (0,)), None, about_shown, 1000)

    def _event(self, item_id):
        self._call("Event", GLib.Variant("(isvu)", (item_id, "clicked", GLib.Variant("i", 0),
                                                    Gtk.get_current_event_time())), None, None)

    def _build(self, children, scale, depth):
        menu = Gtk.Menu()
        menu.set_reserve_toggle_size(False)      # no empty gutter left of the icons
        children = [c for c in list(children)[:MAX_PER_LEVEL] if isinstance(c, (tuple, list)) and len(c) == 3
                    and isinstance(c[1], dict)]
        icons = any(c[1].get("icon-name") or c[1].get("icon-data") for c in children)
        for child in children:
            item_id, props, sub = child
            item_id = item_id if isinstance(item_id, int) else 0
            if self._left <= 0:
                break
            self._left -= 1
            if not props.get("visible", True):
                continue
            if props.get("type") == "separator":
                menu.append(Gtk.SeparatorMenuItem())
                continue
            label = props.get("label", "")
            label = label[:300] if isinstance(label, str) else ""
            toggle = props.get("toggle-type", "")
            if toggle in ("checkmark", "radio"):
                item = Gtk.CheckMenuItem.new_with_mnemonic(label)
                item.set_draw_as_radio(toggle == "radio")
                item.set_active(props.get("toggle-state", 0) == 1)
            else:
                item = Gtk.MenuItem()
                box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
                if icons:                              # an icon column only when some entry has one
                    img = Gtk.Image()
                    img.set_size_request(16, 16)
                    name, data = props.get("icon-name"), props.get("icon-data")
                    if not (isinstance(name, str) and name and set_icon(img, name, 16)) \
                            and isinstance(data, (bytes, list)) and 0 < len(data) <= 262144:
                        set_icon(img, self._png(bytes(data)), 16)
                    box.pack_start(img, False, False, 0)
                lab = Gtk.Label.new_with_mnemonic(label)
                lab.set_xalign(0)
                box.pack_start(lab, True, True, 0)
                item.add(box)
            item.set_sensitive(props.get("enabled", True) is not False)
            if sub and props.get("children-display") == "submenu" and depth < MAX_DEPTH:
                submenu = self._build(sub, scale, depth + 1)
                submenu.get_style_context().add_class("barmenu")
                item.set_submenu(submenu)
            else:
                item.connect("activate", lambda _i, n=item_id: self._event(n))
            menu.append(item)
        # no separators at the edges or doubled
        kids = menu.get_children()
        last_sep = True
        for k in kids:
            is_sep = isinstance(k, Gtk.SeparatorMenuItem)
            if is_sep and last_sep:
                menu.remove(k)
            else:
                last_sep = is_sep
        kids = menu.get_children()
        if kids and isinstance(kids[-1], Gtk.SeparatorMenuItem):
            menu.remove(kids[-1])
        return menu

    @staticmethod
    def _png(data):
        loader = GdkPixbuf.PixbufLoader()
        loader.connect("size-prepared", lambda ld, w, h: ld.set_size(min(w, 64), min(h, 64)))   # no picture bombs
        try:
            loader.write(data)
            loader.close()
            return loader.get_pixbuf()
        except (GLib.Error, ValueError, TypeError):
            try:
                loader.close()
            except GLib.Error:
                pass
            return None
