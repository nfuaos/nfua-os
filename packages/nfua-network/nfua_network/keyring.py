"""The user's keyring (the Secret Service, org.freedesktop.secrets on the session bus) for network passwords,
only under NetworkManager's own attribute schema, the one every NetworkManager secret agent uses:

    xdg:schema       = org.freedesktop.NetworkManager.Connection
    connection-uuid  = the profile's uuid
    setting-name     = 802-11-wireless-security | 802-1x | vpn | wireguard | gsm | ...
    setting-key      = psk | password | private-key | <the VPN plugin's secret name>

so passwords saved by another agent before (on another desktop) are found, and ours are found by them.

    k = Keyring()                         the session's Secret Service ($NFUA_NETWORK_SECRETS_BUS in tests)
    k.lookup(uuid, setting, key)          the text or None
    k.store(uuid, setting, key, value, label)
    k.delete(uuid, setting=None)          every entry of the profile (or of one setting); returns how many

Only one secret at a time is ever read (the one NetworkManager asked for); nothing here lists or exports the
keyring. Calls block: the agent runs them in a worker thread. Values are never logged.
Inside a test harness the real keyring is refused: only a stand-in on the test's own private bus is used.
"""
import os
import threading

import gi
gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib  # noqa: E402

from . import gate  # noqa: E402

SCHEMA = "org.freedesktop.NetworkManager.Connection"
BUS = "org.freedesktop.secrets"
ROOT = "/org/freedesktop/secrets"
DEFAULT = ROOT + "/aliases/default"
I_SERVICE, I_COLLECTION, I_ITEM, I_PROMPT = ("org.freedesktop.Secret.Service", "org.freedesktop.Secret.Collection",
                                             "org.freedesktop.Secret.Item", "org.freedesktop.Secret.Prompt")
TIMEOUT = 10000
PROMPT_WAIT = 120


class KeyringError(Exception):
    pass


def test_bus_ok(env=None):
    e = os.environ if env is None else env
    w = e.get("W", "")
    addr = e.get("NFUA_NETWORK_SECRETS_BUS", "")
    return bool(gate.test_bus(e) and len(w) > 4 and ("path=" + w + "/") in addr)


def refused(env=None):
    """Why the keyring may not be used here, or None."""
    e = os.environ if env is None else env
    if gate.in_harness(e) and not test_bus_ok(e):
        return "inside a test harness the real keyring is never used (only a stand-in on the test's bus)"
    return None


class Keyring:
    def __init__(self):
        self._conn = None
        self._session = None
        self._lock = threading.Lock()

    def conn(self):
        if self._conn is not None and not self._conn.is_closed():
            return self._conn
        why = refused()
        if why:
            raise KeyringError(why)
        addr = os.environ.get("NFUA_NETWORK_SECRETS_BUS") if test_bus_ok() else None
        try:
            if addr:
                self._conn = Gio.DBusConnection.new_for_address_sync(
                    addr, Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION,
                    None, None)
            else:
                self._conn = Gio.bus_get_sync(Gio.BusType.SESSION, None)
                self._conn.set_exit_on_close(False)
        except GLib.Error as e:
            raise KeyringError("the keyring cannot be reached: %s" % e.message)
        self._session = None
        return self._conn

    def _call(self, path, iface, method, args, out):
        try:
            r = self.conn().call_sync(BUS, path, iface, method, args, GLib.VariantType(out) if out else None,
                                      Gio.DBusCallFlags.NONE, TIMEOUT, None)
        except GLib.Error as e:
            name = Gio.DBusError.get_remote_error(e) or ""
            raise KeyringError("%s%s" % (e.message, (" (%s)" % name) if name else ""))
        return r

    def available(self):
        try:
            r = self.conn().call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus",
                                      "NameHasOwner", GLib.Variant("(s)", (BUS,)), GLib.VariantType("(b)"),
                                      Gio.DBusCallFlags.NONE, 3000, None)
            if r.unpack()[0]:
                return True
            act = self.conn().call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus",
                                        "ListActivatableNames", None, GLib.VariantType("(as)"), Gio.DBusCallFlags.NONE,
                                        3000, None)
            return BUS in act.unpack()[0]
        except (KeyringError, GLib.Error):
            return False

    def session(self):
        if self._session:
            return self._session
        r = self._call(ROOT, I_SERVICE, "OpenSession", GLib.Variant("(sv)", ("plain", GLib.Variant("s", ""))), "(vo)")
        self._session = r.unpack()[1]
        return self._session

    @staticmethod
    def attrs(uuid, setting=None, key=None):
        a = {"xdg:schema": SCHEMA, "connection-uuid": uuid}
        if setting:
            a["setting-name"] = setting
        if key:
            a["setting-key"] = key
        return a

    def _prompt(self, prompt):
        """Let the keyring ask the user (unlock); wait for its Completed signal in a private main context."""
        if not prompt or prompt == "/":
            return True
        ctx = GLib.MainContext.new()
        ctx.push_thread_default()
        done = {}
        try:
            c = self.conn()
            sid = c.signal_subscribe(BUS, I_PROMPT, "Completed", prompt, None, Gio.DBusSignalFlags.NONE,
                                     lambda *a: done.setdefault("r", a[5].unpack()))
            self._call(prompt, I_PROMPT, "Prompt", GLib.Variant("(s)", ("",)), None)
            end = GLib.get_monotonic_time() + PROMPT_WAIT * 1000000
            while "r" not in done and GLib.get_monotonic_time() < end:
                ctx.iteration(False)
                GLib.usleep(20000)
            c.signal_unsubscribe(sid)
        finally:
            ctx.pop_thread_default()
        return bool(done.get("r") and not done["r"][0])

    def _search(self, attrs):
        r = self._call(ROOT, I_SERVICE, "SearchItems", GLib.Variant("(a{ss})", (attrs,)), "(aoao)")
        unlocked, locked = r.unpack()
        if locked:
            u = self._call(ROOT, I_SERVICE, "Unlock", GLib.Variant("(ao)", (list(locked),)), "(aoo)")
            more, prompt = u.unpack()
            if prompt != "/" and self._prompt(prompt):
                more = locked
            unlocked = list(unlocked) + list(more)
        return list(unlocked)

    def lookup(self, uuid, setting, key):
        with self._lock:
            items = self._search(self.attrs(uuid, setting, key))
            if not items:
                return None
            r = self._call(items[0], I_ITEM, "GetSecret", GLib.Variant("(o)", (self.session(),)), "((oayays))")
            sec = r.get_child_value(0)
            value = bytes(sec.get_child_value(2).get_data_as_bytes().get_data() or b"")
            return value.decode("utf-8", "replace")

    def store(self, uuid, setting, key, value, label):
        with self._lock:
            sec = GLib.Variant("(oayays)", (self.session(), b"", value.encode("utf-8"), "text/plain"))
            props = {"org.freedesktop.Secret.Item.Label": GLib.Variant("s", label),
                     "org.freedesktop.Secret.Item.Attributes": GLib.Variant("a{ss}", self.attrs(uuid, setting, key))}
            r = self._call(DEFAULT, I_COLLECTION, "CreateItem", GLib.Variant.new_tuple(
                GLib.Variant("a{sv}", props), sec, GLib.Variant("b", True)), "(oo)")
            item, prompt = r.unpack()
            if item == "/" and prompt != "/":
                if not self._prompt(prompt):
                    raise KeyringError("the keyring did not save the password (it stayed locked)")
            return True

    def delete(self, uuid, setting=None):
        with self._lock:
            n = 0
            for item in self._search(self.attrs(uuid, setting)):
                r = self._call(item, I_ITEM, "Delete", None, "(o)")
                self._prompt(r.unpack()[0])
                n += 1
            return n
