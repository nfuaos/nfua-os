"""NetworkManager secret agent: answers NetworkManager when a connection needs a password that NetworkManager does
not keep itself (secret flags "agent-owned" or "not saved"): from the user's keyring, else by asking the user.

    a = Agent(asker)            asker(request, done): show a password window; done({key: value}, remember) or
                                done(None) when cancelled. request = {"id", "kind", "setting", "keys": [(key, flags,
                                label)], "retry": bool, "hints", "connection_id", "username"}; cancel via request["cancel"]
    a.start()                   register on the system bus (AgentManager.RegisterWithCapabilities)
    a.stop()                    unregister
    a.status()                  {"registered", "pending": [{"connection", "setting", "since"}], "keyring", "answered"}

What it does on each NetworkManager call (org.freedesktop.NetworkManager.SecretAgent):
    GetSecrets      only the setting asked for; only its agent-owned / not-saved secrets; keyring first (unless NM
                    says the last one was wrong), then the password window if NM allows interaction; never returns
                    a secret of another setting or profile
    CancelGetSecrets   closes the window, answers the waiting request with AgentCanceled
    SaveSecrets     stores the agent-owned secrets of a profile in the keyring (not the not-saved ones)
    DeleteSecrets   removes the profile's entries from the keyring
Nothing here writes a secret into a log, a status or an error text.

Where it may run: the user's own session only. agent_refused() says why not: an automation session, or a
test harness whose system bus or keyring bus is not a stand-in on the test's own private bus.
"""
import os
import threading
import time

import gi
gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib  # noqa: E402

from nfua_common import automation  # noqa: E402

from . import consts as K  # noqa: E402
from . import gate, keyring  # noqa: E402
from .nm import Profile  # noqa: E402

AGENT_PATH = "/org/freedesktop/NetworkManager/SecretAgent"
I_AGENT = "org.freedesktop.NetworkManager.SecretAgent"
I_AGENT_MANAGER = "org.freedesktop.NetworkManager.AgentManager"
AGENT_MANAGER = "/org/freedesktop/NetworkManager/AgentManager"
CAP_VPN_HINTS = 0x1
# NMSecretAgentGetSecretsFlags
ALLOW_INTERACTION, REQUEST_NEW, USER_REQUESTED = 0x1, 0x2, 0x4
# NMSettingSecretFlags
AGENT_OWNED, NOT_SAVED, NOT_REQUIRED = 0x1, 0x2, 0x4
E_CANCELED = "org.freedesktop.NetworkManager.SecretAgent.UserCanceled"
E_AGENT_CANCELED = "org.freedesktop.NetworkManager.SecretAgent.AgentCanceled"
E_NO_SECRETS = "org.freedesktop.NetworkManager.SecretAgent.NoSecrets"
E_FAILED = "org.freedesktop.NetworkManager.SecretAgent.Failed"

XML = """<node><interface name="org.freedesktop.NetworkManager.SecretAgent">
 <method name="GetSecrets"><arg type="a{sa{sv}}" direction="in"/><arg type="o" direction="in"/>
  <arg type="s" direction="in"/><arg type="as" direction="in"/><arg type="u" direction="in"/>
  <arg type="a{sa{sv}}" direction="out"/></method>
 <method name="CancelGetSecrets"><arg type="o" direction="in"/><arg type="s" direction="in"/></method>
 <method name="SaveSecrets"><arg type="a{sa{sv}}" direction="in"/><arg type="o" direction="in"/></method>
 <method name="DeleteSecrets"><arg type="a{sa{sv}}" direction="in"/><arg type="o" direction="in"/></method>
</interface></node>"""

# setting -> [(secret key, its flags key, label)]
SECRET_TABLE = {
    "802-11-wireless-security": [("psk", "psk-flags", "Network security key"),
                                 ("wep-key0", "wep-key-flags", "Network security key"),
                                 ("leap-password", "leap-password-flags", "Password")],
    "802-1x": [("password", "password-flags", "Password"),
               ("private-key-password", "private-key-password-flags", "Private key password"),
               ("pin", "pin-flags", "PIN")],
    "wireguard": [("private-key", "private-key-flags", "Private key")],
    "gsm": [("password", "password-flags", "Password"), ("pin", "pin-flags", "PIN")],
    "cdma": [("password", "password-flags", "Password")],
    "pppoe": [("password", "password-flags", "Password")],
}
VPN_LABELS = {"password": "Password", "cert-pass": "Certificate password", "Xauth password": "Password",
              "IPSec secret": "Group password", "http-proxy-password": "Proxy password", "otp": "One-time code"}


def agent_refused(env=None):
    e = os.environ if env is None else env
    if gate.automation_session(env, parents=env is None) and not gate.test_bus(e):
        return "refused: started from an %s; the password agent runs only in your own session" % automation.label()
    if gate.in_harness(e) and not (gate.test_bus(e) and keyring.test_bus_ok(e)):
        return "refused: inside a test harness the agent talks only to stand-ins on the test's own buses"
    return None


def _flags(v):
    try:
        return int(v)
    except (TypeError, ValueError):
        return 0


def needed_keys(profile, setting, hints=()):
    """[(key, flags, label)] the agent answers for: secrets NM leaves to agents (agent-owned or not saved)."""
    out = []
    if setting == "vpn":
        data = profile.get("vpn", "data", {}) or {}
        names = [h for h in hints if h and not h.startswith("x-")]
        if not names:
            names = [k[:-6] for k in data if k.endswith("-flags") and k[:-6]]
        for n in names:
            f = _flags(data.get(n + "-flags", AGENT_OWNED))
            if f & NOT_REQUIRED or not f & (AGENT_OWNED | NOT_SAVED):
                continue
            out.append((n, f, VPN_LABELS.get(n, n.replace("-", " ").capitalize())))
        return out
    if setting == "802-11-wireless-security":
        km = profile.get(setting, "key-mgmt", "") or ""
        want = {"wpa-psk": "psk", "sae": "psk", "none": "wep-key0", "ieee8021x": "leap-password"}.get(km)
        rows = [r for r in SECRET_TABLE[setting] if r[0] == want] if want else []
    else:
        rows = SECRET_TABLE.get(setting, [])
        if setting == "802-1x":
            eap = profile.get("802-1x", "eap", []) or []
            rows = [r for r in rows if (r[0] == "private-key-password") == ("tls" in eap)]
    for key, fkey, label in rows:
        f = _flags(profile.get(setting, fkey, 0))
        if f & NOT_REQUIRED or not f & (AGENT_OWNED | NOT_SAVED):
            continue
        out.append((key, f, label))
    if hints:
        named = [h for h in hints if not h.startswith("x-")]
        if named:
            out = [r for r in out if r[0] in named] or out
    return out


def kind_of(profile, setting):
    if setting == "vpn" or profile.type in ("vpn", "wireguard"):
        return "vpn"
    if setting == "802-1x":
        return "enterprise"
    if profile.type == "802-11-wireless":
        return "wifi"
    if profile.type in ("gsm", "cdma"):
        return "mobile"
    return "other"


def reply_variant(setting, values):
    if setting == "vpn":
        return GLib.Variant("(a{sa{sv}})", ({"vpn": {"secrets": GLib.Variant("a{ss}", dict(values))}},))
    return GLib.Variant("(a{sa{sv}})", ({setting: {k: GLib.Variant("s", v) for k, v in values.items()}},))


class Agent:
    def __init__(self, asker=None, client_address=None):
        self.asker = asker
        self.keyring = keyring.Keyring()
        self.conn = None
        self.reg_id = None
        self.registered = False
        self.pending = {}            # (path, setting) -> request dict
        self.answered = 0
        self.identifier = None
        self._owner_sub = None
        self.last_error = ""

    # ---- system bus, registration
    def _bus(self):
        if self.conn is not None and not self.conn.is_closed():
            return self.conn
        self.conn = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
        self.conn.set_exit_on_close(False)
        return self.conn

    def start(self):
        why = agent_refused()
        if why:
            raise RuntimeError(why)
        from nfua_common import dbus as ndbus
        self.identifier = ndbus.bus_name("NetworkAgent")
        c = self._bus()
        node = Gio.DBusNodeInfo.new_for_xml(XML)
        self.reg_id = c.register_object(AGENT_PATH, node.interfaces[0], self._on_call, None, None)
        self._owner_sub = c.signal_subscribe("org.freedesktop.DBus", "org.freedesktop.DBus", "NameOwnerChanged",
                                             "/org/freedesktop/DBus", K.BUS, Gio.DBusSignalFlags.NONE, self._nm_owner)
        self.register()

    def register(self):
        try:
            self._bus().call_sync(K.BUS, AGENT_MANAGER, I_AGENT_MANAGER, "RegisterWithCapabilities",
                                  GLib.Variant("(su)", (self.identifier, CAP_VPN_HINTS)), None, Gio.DBusCallFlags.NONE,
                                  10000, None)
            self.registered = True
            self.last_error = ""
        except GLib.Error as e:
            Gio.DBusError.strip_remote_error(e)
            self.registered = False
            self.last_error = e.message
        return self.registered

    def _nm_owner(self, _c, _s, _p, _i, _sig, params):
        name, old, new = params.unpack()
        if new:
            GLib.timeout_add(500, lambda: (self.register(), False)[1])     # NetworkManager came (back): register again
        else:
            self.registered = False
            for req in list(self.pending.values()):
                self._finish(req, error=(E_AGENT_CANCELED, "NetworkManager went away"))

    def stop(self):
        c = self.conn
        if c is None:
            return
        for req in list(self.pending.values()):
            self._finish(req, error=(E_AGENT_CANCELED, "the agent is closing"))
        if self.registered:
            try:
                c.call_sync(K.BUS, AGENT_MANAGER, I_AGENT_MANAGER, "Unregister", None, None, Gio.DBusCallFlags.NONE,
                            3000, None)
            except GLib.Error:
                pass
        self.registered = False
        if self.reg_id:
            c.unregister_object(self.reg_id)
            self.reg_id = None
        if self._owner_sub:
            c.signal_unsubscribe(self._owner_sub)
            self._owner_sub = None

    def status(self):
        return {"registered": self.registered, "identifier": self.identifier, "answered": self.answered,
                "pending": [{"connection": r["id"], "setting": r["setting"], "since": int(r["since"])}
                            for r in self.pending.values()],
                "keyring": self.keyring.available(), "error": self.last_error}

    # ---- calls from NetworkManager
    def _on_call(self, conn, sender, path, iface, method, params, inv):
        try:
            if method == "GetSecrets":
                raw, cpath, setting, hints, flags = (params.get_child_value(0), params.get_child_value(1).get_string(),
                                                     params.get_child_value(2).get_string(),
                                                     list(params.get_child_value(3).unpack()),
                                                     params.get_child_value(4).get_uint32())
                self.get_secrets(Profile.from_variant(cpath, raw), cpath, setting, hints, flags, inv)
            elif method == "CancelGetSecrets":
                cpath, setting = params.unpack()
                req = self.pending.get((cpath, setting))
                if req:
                    self._finish(req, error=(E_AGENT_CANCELED, "NetworkManager canceled the request"))
                inv.return_value(None)
            elif method == "SaveSecrets":
                prof = Profile.from_variant(params.get_child_value(1).get_string(), params.get_child_value(0))
                self._in_thread(lambda: self.save_secrets(prof), lambda r, e: inv.return_value(None) if e is None else
                                inv.return_dbus_error(E_FAILED, "the keyring did not take the secrets"))
            elif method == "DeleteSecrets":
                prof = Profile.from_variant(params.get_child_value(1).get_string(), params.get_child_value(0))
                self._in_thread(lambda: self.keyring.delete(prof.uuid), lambda r, e: inv.return_value(None))
            else:
                inv.return_dbus_error("org.freedesktop.DBus.Error.UnknownMethod", method)
        except Exception as e:                  # never leave NetworkManager waiting
            inv.return_dbus_error(E_FAILED, type(e).__name__)

    def _in_thread(self, work, then):
        def run():
            try:
                r, err = work(), None
            except Exception as e:
                r, err = None, e
            GLib.idle_add(lambda: (then(r, err), False)[1])
        threading.Thread(target=run, daemon=True, name="nfua-network-agent-keyring").start()

    def get_secrets(self, prof, cpath, setting, hints, flags, inv):
        keys = needed_keys(prof, setting, hints)
        if not keys:
            inv.return_value(GLib.Variant("(a{sa{sv}})", ({},)))
            return
        req = {"id": prof.id, "uuid": prof.uuid, "path": cpath, "setting": setting, "keys": keys, "hints": hints,
               "flags": flags, "retry": bool(flags & REQUEST_NEW), "kind": kind_of(prof, setting), "inv": inv,
               "since": time.time(), "cancel": None, "done": False,
               "username": (prof.get("vpn", "data", {}) or {}).get("username", "") if setting == "vpn" else
               (prof.get("802-1x", "identity", "") if setting == "802-1x" else ""),
               "ssid": prof.get("802-11-wireless", "ssid", b"")}
        old = self.pending.get((cpath, setting))
        if old:
            self._finish(old, error=(E_AGENT_CANCELED, "a newer request came"))
        self.pending[(cpath, setting)] = req

        def look():
            if flags & REQUEST_NEW:
                return {}
            found = {}
            for key, f, _label in keys:
                if f & NOT_SAVED:
                    continue
                v = self.keyring.lookup(prof.uuid, setting, key)
                if v is not None:
                    found[key] = v
            return found

        def after(found, err):
            if req["done"]:
                return
            found = found or {}
            if all(k in found for k, _f, _l in keys):
                self._finish(req, values=found)
                return
            if not flags & ALLOW_INTERACTION or self.asker is None:
                self._finish(req, error=(E_NO_SECRETS, "no saved password, and asking is not allowed"))
                return
            req["known"] = found
            self.asker(req, lambda values, remember=True: self._answered(req, values, remember))
        self._in_thread(look, after)

    def _answered(self, req, values, remember):
        if req["done"]:
            return
        if values is None:
            self._finish(req, error=(E_CANCELED, "the user canceled"))
            return
        keep = {k: values[k] for k, f, _l in req["keys"] if k in values and remember and not f & NOT_SAVED}
        if keep:
            label = "Network secret for %s/%s" % (req["id"], req["setting"])

            def store():
                for k, v in keep.items():
                    self.keyring.store(req["uuid"], req["setting"], k, v, label + "/" + k)
            self._in_thread(store, lambda r, e: setattr(self, "last_error", "" if e is None else "the keyring did not save it"))
        self._finish(req, values={k: values[k] for k, _f, _l in req["keys"] if k in values})

    def _finish(self, req, values=None, error=None):
        if req["done"]:
            return
        req["done"] = True
        self.pending.pop((req["path"], req["setting"]), None)
        if req.get("cancel"):
            try:
                req["cancel"]()
            except Exception:
                pass
        if error:
            req["inv"].return_dbus_error(error[0], error[1])
        else:
            self.answered += 1
            req["inv"].return_value(reply_variant(req["setting"], values or {}))

    def save_secrets(self, prof):
        """Agent-owned secrets of PROF into the keyring (never the not-saved ones)."""
        n = 0
        label = "Network secret for %s" % prof.id
        if prof.has("vpn"):
            data = prof.get("vpn", "data", {}) or {}
            for name, value in (prof.get("vpn", "secrets", {}) or {}).items():
                f = _flags(data.get(name + "-flags", 0))
                if f & AGENT_OWNED and not f & NOT_SAVED and value:
                    self.keyring.store(prof.uuid, "vpn", name, value, "%s/vpn/%s" % (label, name))
                    n += 1
        for setting, rows in SECRET_TABLE.items():
            for key, fkey, _l in rows:
                value = prof.get(setting, key)
                f = _flags(prof.get(setting, fkey, 0))
                if value and f & AGENT_OWNED and not f & NOT_SAVED:
                    self.keyring.store(prof.uuid, setting, key, str(value), "%s/%s/%s" % (label, setting, key))
                    n += 1
        return n
