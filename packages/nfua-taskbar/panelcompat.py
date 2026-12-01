"""Stand-in for the old Xfce panel on D-Bus.

Scripts written for xfce4-panel talk to it with commands like
    xfce4-panel --plugin-event=genmon-25:refresh:bool:true      (the Action Center does, on every count change)
    xfce4-panel -r
With no panel running those commands wait forever. The taskbar therefore answers on the panel's
D-Bus name (org.xfce.Panel) while the real panel is not running:
    plugin event "refresh"  -> script parts re-run, Action Center button re-reads its count
    restart (-r)            -> the taskbar reloads its config and style
    quit (--quit)           -> ignored (stop the taskbar with `nfua-taskbar --quit`)
While the taskbar holds the name a real xfce4-panel refuses to start ("already running"), so two
bars can't end up on screen; `install.py --undo` stops the taskbar first. Off: "xfce_panel_compat": false.
"""
from gi.repository import Gio, GLib

NAME, PATH = "org.xfce.Panel", "/org/xfce/Panel"
XML = """<node><interface name="org.xfce.Panel">
<method name="DisplayPreferencesDialog"><arg type="u" direction="in"/><arg type="u" direction="in"/></method>
<method name="DisplayItemsDialog"><arg type="u" direction="in"/></method>
<method name="Save"/>
<method name="AddNewItem"><arg type="s" direction="in"/><arg type="as" direction="in"/></method>
<method name="PluginEvent"><arg type="s" direction="in"/><arg type="s" direction="in"/><arg type="v" direction="in"/>
<arg type="b" direction="out"/></method>
<method name="Terminate"><arg type="b" direction="in"/></method>
</interface></node>"""


class PanelCompat:
    def __init__(self, bar, log):
        self.bar, self.log = bar, log
        self.conn = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        # object first, then the name: callers must never find the name without the object
        info = Gio.DBusNodeInfo.new_for_xml(XML).interfaces[0]
        self._reg = self.conn.register_object(PATH, info, self._call, None, None)
        self._own = Gio.bus_own_name_on_connection(self.conn, NAME, Gio.BusNameOwnerFlags.NONE, None, None)

    def _call(self, _conn, _sender, _path, _iface, method, params, invocation):
        try:
            if method == "PluginEvent":
                plugin, name, _value = params.unpack()
                if name == "refresh":
                    self.bar.refresh_all()
                invocation.return_value(GLib.Variant("(b)", (True,)))
                return
            if method == "Terminate":
                if params.unpack()[0]:
                    GLib.idle_add(lambda: self.bar.reload() and False)
                else:
                    self.log("ignored 'xfce4-panel --quit' (use: nfua-taskbar --quit)")
            invocation.return_value(None)
        except Exception as e:                      # never leave a caller waiting
            invocation.return_dbus_error("org.freedesktop.DBus.Error.Failed", str(e))

    def stop(self):
        if self._reg:
            self.conn.unregister_object(self._reg)
            self._reg = 0
        Gio.bus_unown_name(self._own)
