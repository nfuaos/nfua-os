"""In-process stand-in org.freedesktop.PolicyKit1.Authority on a private dbus-daemon."""
from gi.repository import Gio, GLib

AUTHORITY_XML = """
<node>
  <interface name="org.freedesktop.PolicyKit1.Authority">
    <method name="RegisterAuthenticationAgent">
      <arg type="(sa{sv})" name="subject" direction="in"/>
      <arg type="s" name="locale" direction="in"/>
      <arg type="s" name="object_path" direction="in"/>
    </method>
    <method name="UnregisterAuthenticationAgent">
      <arg type="(sa{sv})" name="subject" direction="in"/>
      <arg type="s" name="object_path" direction="in"/>
    </method>
    <signal name="Changed"/>
    <property type="s" name="BackendName" access="read"/>
    <property type="s" name="BackendVersion" access="read"/>
    <property type="u" name="BackendFeatures" access="read"/>
  </interface>
</node>
""".strip()


class FakeAuthority:
    """Owns org.freedesktop.PolicyKit1 on a private bus connection and records registrations."""

    def __init__(self, conn):
        self.conn = conn
        self.registrations = []
        self.unregistrations = []
        self._reg_id = 0
        self._own_id = 0

    def start(self):
        node = Gio.DBusNodeInfo.new_for_xml(AUTHORITY_XML)
        iface = node.lookup_interface("org.freedesktop.PolicyKit1.Authority")
        self._reg_id = self.conn.register_object(
            "/org/freedesktop/PolicyKit1/Authority",
            iface,
            self._on_call,
            self._on_prop,
            None,
        )
        res = self.conn.call_sync(
            "org.freedesktop.DBus",
            "/org/freedesktop/DBus",
            "org.freedesktop.DBus",
            "RequestName",
            GLib.Variant("(su)", ("org.freedesktop.PolicyKit1", 0)),
            GLib.VariantType("(u)"),
            Gio.DBusCallFlags.NONE,
            2000,
            None,
        )
        return res.unpack()[0] in (1, 4)

    def _on_call(self, _conn, sender, _path, _iface, method, params, invocation):
        if method == "RegisterAuthenticationAgent":
            subject, locale, obj_path = params.unpack()
            self.registrations.append({"sender": sender, "subject": subject, "locale": locale, "object_path": obj_path})
            invocation.return_value(None)
            return
        if method == "UnregisterAuthenticationAgent":
            subject, obj_path = params.unpack()
            self.unregistrations.append({"sender": sender, "subject": subject, "object_path": obj_path})
            invocation.return_value(None)
            return
        invocation.return_dbus_error("org.freedesktop.DBus.Error.UnknownMethod", method)

    def _on_prop(self, _conn, _sender, _path, _iface, prop):
        if prop == "BackendName":
            return GLib.Variant("s", "fake-js")
        if prop == "BackendVersion":
            return GLib.Variant("s", "127")
        if prop == "BackendFeatures":
            return GLib.Variant("u", 1)
        return None

    def begin_auth_async(self, agent_bus_name, object_path, action_id, message, icon_name, details, cookie, identities, callback):
        """Invoke BeginAuthentication asynchronously on a registered agent."""
        packed_idents = []
        for kind, props in identities:
            vprops = {}
            for k, v in dict(props).items():
                if isinstance(v, GLib.Variant):
                    vprops[k] = v
                elif isinstance(v, int):
                    vprops[k] = GLib.Variant("u", v)
                else:
                    vprops[k] = GLib.Variant("s", str(v))
            packed_idents.append((kind, vprops))
        self.conn.call(
            agent_bus_name,
            object_path,
            "org.freedesktop.PolicyKit1.AuthenticationAgent",
            "BeginAuthentication",
            GLib.Variant(
                "(sssa{ss}sa(sa{sv}))",
                (action_id, message, icon_name, details, cookie, packed_idents),
            ),
            None,
            Gio.DBusCallFlags.NONE,
            15000,
            None,
            callback,
        )

    def cancel_auth(self, agent_bus_name, object_path, cookie, callback=None):
        """Invoke CancelAuthentication on a registered agent."""
        if callback is not None:
            self.conn.call(
                agent_bus_name,
                object_path,
                "org.freedesktop.PolicyKit1.AuthenticationAgent",
                "CancelAuthentication",
                GLib.Variant("(s)", (cookie,)),
                None,
                Gio.DBusCallFlags.NONE,
                2000,
                None,
                callback,
            )
            return
        self.conn.call_sync(
            agent_bus_name,
            object_path,
            "org.freedesktop.PolicyKit1.AuthenticationAgent",
            "CancelAuthentication",
            GLib.Variant("(s)", (cookie,)),
            None,
            Gio.DBusCallFlags.NONE,
            2000,
            None,
        )

    def stop(self):
        if self._reg_id:
            try:
                self.conn.unregister_object(self._reg_id)
            except Exception:
                pass
            self._reg_id = 0
