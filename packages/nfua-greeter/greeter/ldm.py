"""liblightdm-gobject-1 through ctypes (no GObject introspection: gir1.2-lightdm-1 is not installed).

Only the calls a greeter needs. The library speaks LightDM's greeter pipe protocol itself
(LIGHTDM_TO_SERVER_FD / LIGHTDM_FROM_SERVER_FD), so the protocol is always the one of the
installed daemon. Signals arrive from GLib's default main context; Qt's event loop runs that
context when Qt uses its GLib dispatcher (the default on Ubuntu), else `pump()` must be called
from a timer (greeter.py checks which).

Secrets: `respond()` takes a bytearray, hands liblightdm a pointer into it (no Python bytes copy)
and the caller wipes it afterwards. Nothing here logs a response.
"""
import ctypes
import ctypes.util

c_void_p, c_char_p, c_int, c_uint, c_ulong = (ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int,
                                               ctypes.c_uint, ctypes.c_ulong)
c_bool = ctypes.c_int                                  # gboolean

_gobject = ctypes.CDLL(ctypes.util.find_library("gobject-2.0") or "libgobject-2.0.so.0")
_glib = ctypes.CDLL(ctypes.util.find_library("glib-2.0") or "libglib-2.0.so.0")
LIBRARY = "liblightdm-gobject-1.so.0"
_l = ctypes.CDLL(LIBRARY)

PROMPT_QUESTION, PROMPT_SECRET = 0, 1
MESSAGE_INFO, MESSAGE_ERROR = 0, 1


class LightDMError(Exception):
    pass


class _GError(ctypes.Structure):
    _fields_ = [("domain", ctypes.c_uint32), ("code", c_int), ("message", c_char_p)]


class _GList(ctypes.Structure):
    pass


_GList._fields_ = [("data", c_void_p), ("next", ctypes.POINTER(_GList)), ("prev", ctypes.POINTER(_GList))]

_ERR = ctypes.POINTER(ctypes.POINTER(_GError))
_glib.g_error_free.argtypes = [ctypes.POINTER(_GError)]
_glib.g_main_context_iteration.argtypes = [c_void_p, c_bool]
_glib.g_main_context_iteration.restype = c_bool
_gobject.g_signal_connect_data.argtypes = [c_void_p, c_char_p, c_void_p, c_void_p, c_void_p, c_int]
_gobject.g_signal_connect_data.restype = c_ulong
_gobject.g_object_unref.argtypes = [c_void_p]


def _fn(name, restype, *argtypes):
    f = getattr(_l, name)
    f.restype = restype
    f.argtypes = list(argtypes)
    return f


_greeter_new = _fn("lightdm_greeter_new", c_void_p)
_connect = _fn("lightdm_greeter_connect_to_daemon_sync", c_bool, c_void_p, _ERR)
_get_hint = _fn("lightdm_greeter_get_hint", c_char_p, c_void_p, c_char_p)
_default_session = _fn("lightdm_greeter_get_default_session_hint", c_char_p, c_void_p)
_hide_users = _fn("lightdm_greeter_get_hide_users_hint", c_bool, c_void_p)
_manual_login = _fn("lightdm_greeter_get_show_manual_login_hint", c_bool, c_void_p)
_lock_hint = _fn("lightdm_greeter_get_lock_hint", c_bool, c_void_p)
_select_user = _fn("lightdm_greeter_get_select_user_hint", c_char_p, c_void_p)
_autologin_user = _fn("lightdm_greeter_get_autologin_user_hint", c_char_p, c_void_p)
_autologin_timeout = _fn("lightdm_greeter_get_autologin_timeout_hint", c_int, c_void_p)
_cancel_autologin = _fn("lightdm_greeter_cancel_autologin", None, c_void_p)
_authenticate = _fn("lightdm_greeter_authenticate", c_bool, c_void_p, c_char_p, _ERR)
_authenticate_autologin = _fn("lightdm_greeter_authenticate_autologin", c_bool, c_void_p, _ERR)
_respond = _fn("lightdm_greeter_respond", c_bool, c_void_p, c_void_p, _ERR)
_cancel = _fn("lightdm_greeter_cancel_authentication", c_bool, c_void_p, _ERR)
_in_auth = _fn("lightdm_greeter_get_in_authentication", c_bool, c_void_p)
_is_auth = _fn("lightdm_greeter_get_is_authenticated", c_bool, c_void_p)
_auth_user = _fn("lightdm_greeter_get_authentication_user", c_char_p, c_void_p)
_start_session = _fn("lightdm_greeter_start_session_sync", c_bool, c_void_p, c_char_p, _ERR)
_set_resettable = _fn("lightdm_greeter_set_resettable", None, c_void_p, c_bool)

_can = {k: _fn("lightdm_get_can_" + k, c_bool) for k in ("suspend", "hibernate", "restart", "shutdown")}
_do = {k: _fn("lightdm_" + k, c_bool, _ERR) for k in ("suspend", "hibernate", "restart", "shutdown")}
_hostname = _fn("lightdm_get_hostname", c_char_p)

_user_list = _fn("lightdm_user_list_get_instance", c_void_p)
_users = _fn("lightdm_user_list_get_users", ctypes.POINTER(_GList), c_void_p)
_user_str = {k: _fn("lightdm_user_get_" + k, c_char_p, c_void_p)
             for k in ("name", "real_name", "display_name", "image", "background", "session", "language",
                       "layout", "home_directory")}
_user_logged_in = _fn("lightdm_user_get_logged_in", c_bool, c_void_p)
_user_uid = _fn("lightdm_user_get_uid", c_uint, c_void_p)
_user_layouts = _fn("lightdm_user_get_layouts", ctypes.POINTER(c_char_p), c_void_p)

_sessions = _fn("lightdm_get_sessions", ctypes.POINTER(_GList))
_session_key = _fn("lightdm_session_get_key", c_char_p, c_void_p)
_session_name = _fn("lightdm_session_get_name", c_char_p, c_void_p)

_CB_TEXT = ctypes.CFUNCTYPE(None, c_void_p, c_char_p, c_int, c_void_p)   # show-prompt, show-message
_CB_VOID = ctypes.CFUNCTYPE(None, c_void_p, c_void_p)                     # the other signals


def _s(b):
    return b.decode("utf-8", "replace") if b else ""


def _call(fn, *args):
    """Calls a liblightdm function whose last argument is GError **; raises LightDMError."""
    err = ctypes.POINTER(_GError)()
    ok = fn(*args, ctypes.byref(err))
    if err:
        msg = _s(err.contents.message) or "LightDM error"
        _glib.g_error_free(err)
        raise LightDMError(msg)
    if not ok:
        raise LightDMError("LightDM refused the request")
    return True


def _glist(head):
    out = []
    node = head
    while node:
        out.append(node.contents.data)
        node = node.contents.next
    return out


def pump():
    """Runs pending GLib events once (only needed when Qt does not use the GLib dispatcher)."""
    n = 0
    while _glib.g_main_context_iteration(None, 0) and n < 50:
        n += 1
    return n


class Greeter:
    """A connection to the LightDM daemon. Handlers (set as attributes before connect()):
    on_prompt(text, secret: bool), on_message(text, error: bool), on_complete(),
    on_autologin(), on_idle(), on_reset(). Exceptions inside handlers are printed, never raised
    into GLib; then on_fatal() runs (the greeter exits and its launcher falls back)."""

    def __init__(self):
        self.g = _greeter_new()
        if not self.g:
            raise LightDMError("lightdm_greeter_new failed")
        self.on_fatal = None
        self.on_prompt = self.on_message = None
        self.on_complete = self.on_autologin = self.on_idle = self.on_reset = None
        self._keep = []                                  # the C callbacks must outlive the greeter
        self._signal("show-prompt", _CB_TEXT(lambda g, t, k, d: self._fire("on_prompt", _s(t), k == PROMPT_SECRET)))
        self._signal("show-message", _CB_TEXT(lambda g, t, k, d: self._fire("on_message", _s(t), k == MESSAGE_ERROR)))
        self._signal("authentication-complete", _CB_VOID(lambda g, d: self._fire("on_complete")))
        self._signal("autologin-timer-expired", _CB_VOID(lambda g, d: self._fire("on_autologin")))
        self._signal("idle", _CB_VOID(lambda g, d: self._fire("on_idle")))
        self._signal("reset", _CB_VOID(lambda g, d: self._fire("on_reset")))

    def _signal(self, name, cb):
        self._keep.append(cb)
        _gobject.g_signal_connect_data(self.g, name.encode(), ctypes.cast(cb, c_void_p), None, None, 0)

    def _fire(self, attr, *args):
        fn = getattr(self, attr)
        if fn is None:
            return
        try:
            fn(*args)
        except Exception:  # noqa: BLE001  (never let a Python error unwind through GLib)
            import traceback
            traceback.print_exc()
            if self.on_fatal is not None:          # the greeter leaves; its launcher falls back
                self.on_fatal()

    # ---- connection and hints
    def connect(self):
        return _call(_connect, self.g)

    def hint(self, name):
        return _s(_get_hint(self.g, name.encode()))

    @property
    def default_session(self):
        return _s(_default_session(self.g))

    @property
    def hide_users(self):
        return bool(_hide_users(self.g))

    @property
    def show_manual_login(self):
        return bool(_manual_login(self.g))

    @property
    def lock_hint(self):
        return bool(_lock_hint(self.g))

    @property
    def select_user(self):
        return _s(_select_user(self.g))

    @property
    def autologin_user(self):
        return _s(_autologin_user(self.g))

    @property
    def autologin_timeout(self):
        return int(_autologin_timeout(self.g))

    def set_resettable(self, on=True):
        _set_resettable(self.g, 1 if on else 0)

    # ---- authentication
    def authenticate(self, user=None):
        return _call(_authenticate, self.g, user.encode() if user else None)

    def authenticate_autologin(self):
        return _call(_authenticate_autologin, self.g)

    def cancel_autologin(self):
        _cancel_autologin(self.g)

    def respond(self, secret):
        """`secret`: bytearray (wiped by the caller afterwards) or str (questions only)."""
        if isinstance(secret, str):
            secret = bytearray(secret.encode())
        buf = bytearray(secret) if not isinstance(secret, bytearray) else secret
        buf.append(0)                                    # C string end, inside our own buffer
        ptr = None
        try:
            ptr = (ctypes.c_char * len(buf)).from_buffer(buf)
            return _call(_respond, self.g, ctypes.addressof(ptr))
        finally:
            ptr = None                                   # releases the buffer export
            buf.pop()

    def cancel(self):
        if self.in_authentication:
            return _call(_cancel, self.g)
        return True

    @property
    def in_authentication(self):
        return bool(_in_auth(self.g))

    @property
    def is_authenticated(self):
        return bool(_is_auth(self.g))

    @property
    def authentication_user(self):
        return _s(_auth_user(self.g))

    def start_session(self, session=None):
        return _call(_start_session, self.g, session.encode() if session else None)


# ---- power (logind through liblightdm, ConsoleKit fallback inside the library)
def can(action):
    return bool(_can[action]())


LOGIND_METHOD = {"suspend": "Suspend", "hibernate": "Hibernate", "restart": "Reboot", "shutdown": "PowerOff"}


class PowerRefused(LightDMError):
    """logind said no; `name` is the D-Bus error name (e.g. ...InteractiveAuthorizationRequired)."""

    def __init__(self, msg, name=""):
        super().__init__(msg)
        self.name = name


def power(action):
    """'suspend' | 'hibernate' | 'restart' | 'shutdown' through logind directly (non-interactive),
    so a refusal carries logind's own reason; liblightdm's call (which then also tries the absent
    ConsoleKit and reports ITS error) only when GIO is not available."""
    try:
        import gi
        gi.require_version("Gio", "2.0")
        from gi.repository import Gio, GLib
    except (ImportError, ValueError):
        return _call(_do[action])
    try:
        bus = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
        bus.call_sync("org.freedesktop.login1", "/org/freedesktop/login1", "org.freedesktop.login1.Manager",
                      LOGIND_METHOD[action], GLib.Variant("(b)", (False,)), None, Gio.DBusCallFlags.NONE,
                      10000, None)
    except GLib.Error as e:
        name = Gio.DBusError.get_remote_error(e) or ""
        msg = Gio.DBusError.strip_remote_error(e) or e.message
        raise PowerRefused(msg if isinstance(msg, str) else e.message, name)
    return True


def hostname():
    return _s(_hostname())


# ---- users and sessions
def users():
    """[{name, real_name, display_name, image, background, session, language, layouts, logged_in,
    uid}] as liblightdm lists them (AccountsService, else /etc/passwd + /etc/lightdm/users.conf)."""
    lst = _user_list()
    out = []
    for u in _glist(_users(lst)):
        d = {k: _s(f(u)) for k, f in _user_str.items()}
        d["logged_in"] = bool(_user_logged_in(u))
        d["uid"] = int(_user_uid(u))
        lay = _user_layouts(u)
        d["layouts"] = []
        i = 0
        while lay and lay[i]:
            d["layouts"].append(_s(lay[i]))
            i += 1
        out.append(d)
    return out


def login_times(names, timeout_ms=1000):
    """{user name: last login (seconds since the epoch)} from AccountsService's LoginTime, for the
    NAMES it knows; users it has no time for (never signed in, 0) are left out. {} without GIO or
    AccountsService. liblightdm's user objects do not carry it, so it is asked here directly (Wave A
    2026-11-27: the greeter pre-selects the user who signed in last, an autologin included)."""
    try:
        import gi
        gi.require_version("Gio", "2.0")
        from gi.repository import Gio, GLib
    except (ImportError, ValueError):
        return {}
    out = {}
    try:
        bus = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
    except GLib.Error:
        return {}
    for name in names:
        try:
            path = bus.call_sync("org.freedesktop.Accounts", "/org/freedesktop/Accounts", "org.freedesktop.Accounts",
                                 "FindUserByName", GLib.Variant("(s)", (name,)), GLib.VariantType("(o)"),
                                 Gio.DBusCallFlags.NO_AUTO_START, timeout_ms, None).unpack()[0]
            v = bus.call_sync("org.freedesktop.Accounts", path, "org.freedesktop.DBus.Properties", "Get",
                              GLib.Variant("(ss)", ("org.freedesktop.Accounts.User", "LoginTime")),
                              GLib.VariantType("(v)"), Gio.DBusCallFlags.NO_AUTO_START, timeout_ms, None).unpack()[0]
        except (GLib.Error, TypeError, ValueError, IndexError):
            continue
        if isinstance(v, int) and v > 0:
            out[name] = v
    return out


def sessions():
    return [{"key": _s(_session_key(s)), "name": _s(_session_name(s))} for s in _glist(_sessions())]
