"""The settings stores behind the registry tree (no Qt). Each store is a tree of keys holding
named values; `sub` is a key path inside the store as a tuple of names.

    XfconfStore     HKEY_CURRENT_USER\\Software\\Xfce       live xfconf over D-Bus (org.xfce.Xfconf)
    XfconfDefaults  HKEY_LOCAL_MACHINE\\SOFTWARE\\Xfce      the XDG system defaults (XML), read-only
    DconfStore      HKEY_CURRENT_USER\\Software\\dconf      ~/.config/dconf/user (read: GVDB file;
                                                         write: dconf-service's Writer on D-Bus)
    DconfSystem     HKEY_LOCAL_MACHINE\\SOFTWARE\\dconf     /etc/dconf/db/* (read-only)
    AppsStore       HKEY_CURRENT_USER\\Software\\NFUA       each shell app through its own
                                                         --status / --set (never its file)

Store interface: keys(sub) -> [names], values(sub) -> {name: Val}, has_key(sub),
set(sub, name, val), delete(sub, name), writable, why_readonly, error (last read problem).
Write methods raise StoreError with a sentence for the user."""

import json
import os
import pwd
import shutil
import subprocess
import threading
import time
import xml.etree.ElementTree as ET

import gi
gi.require_version("Gio", "2.0")
gi.require_version("GLib", "2.0")
from gi.repository import Gio, GLib   # noqa: E402

import gvdb   # noqa: E402
import wire   # noqa: E402,F401  (the library on sys.path, the app's names)
from values import Val   # noqa: E402

XF_NAME, XF_PATH, XF_IFACE = "org.xfce.Xfconf", "/org/xfce/Xfconf", "org.xfce.Xfconf"
DC_NAME, DC_PATH, DC_IFACE = "ca.desrt.dconf", "/ca/desrt/dconf/Writer/user", "ca.desrt.dconf.Writer"


class StoreError(Exception):
    pass


def home():
    return os.environ.get("HOME") or pwd.getpwuid(os.getuid()).pw_dir


def config_home():
    return os.environ.get("XDG_CONFIG_HOME") or os.path.join(home(), ".config")


def config_dirs():
    return [d for d in (os.environ.get("XDG_CONFIG_DIRS") or "/etc/xdg").split(":") if d]


def _bus():
    try:
        return Gio.bus_get_sync(Gio.BusType.SESSION, None)
    except GLib.Error as e:
        raise StoreError("The session bus cannot be reached: %s" % e.message)


class Tree:
    """A plain in-memory tree {name: Tree} + values, built from flat paths."""

    def __init__(self):
        self.kids = {}
        self.vals = {}

    def node(self, sub, create=False):
        n = self
        for name in sub:
            if name not in n.kids:
                if not create:
                    return None
                n.kids[name] = Tree()
            n = n.kids[name]
        return n

    def put(self, parts, val):
        self.node(parts[:-1], create=True).vals[parts[-1]] = val


class Store:
    id = "store"
    writable = False
    atomic_many = False
    new_value_name = "New Value #%d"
    new_key_name = "New Key #%d"
    why_readonly = "This part of the registry is read-only."
    note = ""

    def __init__(self):
        self.error = None
        self._tree = None

    def tree(self):
        if self._tree is None:
            self._tree = self.load()
        return self._tree

    def load(self):
        return Tree()

    def refresh(self):
        self._tree = None
        self.error = None

    def keys(self, sub):
        n = self.tree().node(sub)
        return sorted(n.kids, key=str.lower) if n else []

    def values(self, sub):
        n = self.tree().node(sub)
        return dict(n.vals) if n else {}

    def has_key(self, sub):
        return self.tree().node(sub) is not None

    def get(self, sub, name):
        return self.values(sub).get(name)

    def set(self, sub, name, val):
        raise StoreError(self.why_readonly)

    def delete(self, sub, name):
        raise StoreError(self.why_readonly)

    def set_many(self, ops):
        """ops: [(sub, name, Val or None)] applied in order (None = delete)."""
        for sub, name, val in ops:
            if val is None:
                self.delete(sub, name)
            else:
                self.set(sub, name, val)

    def check_name(self, name):
        """None when the store can hold this key / value name, else why not."""
        if not name or "/" in name or "\\" in name:
            return "A name cannot be empty or contain \"/\" or \"\\\"."
        return None

    def canonical(self, sub, name=None):
        """The store's own name of a key or value (what guards match and the journal shows)."""
        return "%s:%s" % (self.id, "/".join(tuple(sub) + ((name,) if name is not None else ())))


# ====================================================================== xfconf
def _split_prop(prop):
    return [p for p in prop.split("/") if p]


XF_NAME_CHARS = set("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_-:.,[]{}<>")


class XfconfStore(Store):
    id = "xfconf"
    writable = True
    note = "xfconf: Xfce settings, live"
    new_value_name = "New_Value_%d"          # xfconf names: no spaces or "#"
    new_key_name = "New_Key_%d"

    def check_name(self, name):
        if not name or any(ch not in XF_NAME_CHARS for ch in name):
            return ("xfconf names can only use the letters A-Z and a-z, the digits 0-9 and _ - : . , [ ] { } < >"
                    " (no spaces).")
        return None

    def _call(self, method, args, rtype, timeout=4000):
        bus = _bus()
        try:
            return bus.call_sync(XF_NAME, XF_PATH, XF_IFACE, method, args,
                                 GLib.VariantType.new(rtype) if rtype else None,
                                 Gio.DBusCallFlags.NONE, timeout, None)
        except GLib.Error as e:
            msg = e.message
            if "ServiceUnknown" in msg or "was not provided" in msg:
                raise StoreError("The Xfce settings service (xfconfd) does not answer.")
            Gio.DBusError.strip_remote_error(e)
            raise StoreError("xfconf: %s" % e.message)

    def channels(self):
        return list(self._call("ListChannels", None, "(as)").unpack()[0])

    def load(self):
        t = Tree()
        try:
            chans = self.channels()
        except StoreError as e:
            self.error = str(e)
            return t
        for ch in chans:
            t.node((ch,), create=True)
            try:
                d = self._call("GetAllProperties", GLib.Variant("(ss)", (ch, "/")), "(a{sv})").get_child_value(0)
            except StoreError as e:
                self.error = str(e)
                continue
            for i in range(d.n_children()):
                e = d.get_child_value(i)
                parts = _split_prop(e.get_child_value(0).get_string())
                if parts:
                    t.put((ch,) + tuple(parts), Val.of_variant(e.get_child_value(1).get_variant()))
        return t

    @staticmethod
    def prop(sub, name):
        if not sub:
            raise StoreError("Values cannot be stored directly under Xfce: open a channel key first.")
        return sub[0], "/" + "/".join(tuple(sub[1:]) + (name,))

    def set(self, sub, name, val):
        if val.sig == "json":
            raise StoreError("xfconf cannot store a JSON value.")
        why = self.check_name(name)
        if why:
            raise StoreError(why)
        ch, p = self.prop(sub, name)
        var = val.v
        if val.sig == "as":                                    # xfconf keeps arrays as av
            var = GLib.Variant("av", [GLib.Variant("s", x) for x in val.py()])
        elif val.sig.startswith("a") and val.sig != "av":
            var = GLib.Variant("av", [GLib.Variant(val.sig[1:], x) for x in val.py()])
        self._call("SetProperty", GLib.Variant("(ssv)", (ch, p, var)), None)
        self._tree = None

    def delete(self, sub, name):
        ch, p = self.prop(sub, name)
        try:
            self._call("ResetProperty", GLib.Variant("(ssb)", (ch, p, False)), None)
        except StoreError as e:
            if "PropertyNotFound" not in str(e):     # only a system default: nothing of the user's to reset
                raise
        self._tree = None

    def read_one(self, sub, name):
        """Fresh read of one property straight from xfconfd (None when it does not exist)."""
        ch, p = self.prop(sub, name)
        try:
            r = self._call("GetProperty", GLib.Variant("(ss)", (ch, p)), "(v)")
        except StoreError:
            return None
        return Val.of_variant(r.get_child_value(0).get_variant())


XML_TYPES = {"string": "s", "int": "i", "uint": "u", "bool": "b", "double": "d", "int64": "x",
             "uint64": "t", "int16": "n", "uint16": "q", "uchar": "y", "char": "y"}


def _xml_scalar(el):
    t = el.get("type", "")
    v = el.get("value", "")
    sig = XML_TYPES.get(t)
    if sig is None:
        return None
    try:
        if sig == "s":
            return GLib.Variant("s", v)
        if sig == "b":
            return GLib.Variant("b", v.strip().lower() == "true")
        if sig == "d":
            return GLib.Variant("d", float(v))
        return GLib.Variant(sig, int(v))
    except ValueError:
        return None


def xml_channel(path):
    """[(parts, Val)] of one xfconf channel XML file."""
    out = []
    try:
        root = ET.parse(path).getroot()
    except (OSError, ET.ParseError):
        return out

    def walk(el, parts):
        for p in el.findall("property"):
            name = p.get("name")
            if not name:
                continue
            here = parts + (name,)
            t = p.get("type", "")
            if t == "array":
                items = [x for x in (_xml_scalar(v) for v in p.findall("value")) if x is not None]
                out.append((here, Val("av", GLib.Variant("av", [GLib.Variant("v", x) for x in items]))))
            elif t not in ("empty", ""):
                x = _xml_scalar(p)
                if x is not None:
                    out.append((here, Val.of_variant(x)))
            walk(p, here)
    walk(root, ())
    return out


class XfconfDefaults(Store):
    id = "xfconf-defaults"
    why_readonly = ("HKEY_LOCAL_MACHINE holds the system-wide defaults from %s: they belong to the "
                    "installed packages and would need root, which the Registry Editor never uses.")
    note = "Xfce system defaults"

    def __init__(self):
        super().__init__()
        self.why_readonly = self.why_readonly % ", ".join(
            os.path.join(d, "xfce4/xfconf/xfce-perchannel-xml") for d in config_dirs())

    def load(self):
        t = Tree()
        for d in reversed(config_dirs()):              # earlier dirs win: read them last
            folder = os.path.join(d, "xfce4", "xfconf", "xfce-perchannel-xml")
            try:
                names = sorted(os.listdir(folder))
            except OSError:
                continue
            for fn in names:
                if not fn.endswith(".xml"):
                    continue
                ch = fn[:-4]
                t.node((ch,), create=True)
                for parts, val in xml_channel(os.path.join(folder, fn)):
                    t.put((ch,) + parts, val)
        return t


# ====================================================================== dconf
def _dconf_put(t, path, val, prefix=()):
    parts = [p for p in path.split("/") if p]
    if parts:
        t.put(prefix + tuple(parts), val)


class DconfStore(Store):
    id = "dconf"
    writable = True
    atomic_many = True
    note = "dconf user database"

    def db_path(self):
        return os.path.join(config_home(), "dconf", "user")

    def load(self):
        t = Tree()
        try:
            for path, var in gvdb.read(self.db_path()).items():
                _dconf_put(t, path, Val.of_variant(var))
        except gvdb.Bad as e:
            self.error = "The dconf database %s cannot be read: %s" % (self.db_path(), e)
        return t

    @staticmethod
    def path(sub, name):
        return "/" + "/".join(tuple(sub) + (name,))

    def set_many(self, ops):
        changes = {}
        for sub, name, val in ops:
            if not name or "/" in name:
                raise StoreError("A dconf value name cannot be empty or contain \"/\".")
            if val is not None and val.sig == "json":
                raise StoreError("dconf cannot store a JSON value.")
            changes[self.path(sub, name)] = None if val is None else val.v
        if not changes:
            return
        blob = GLib.Variant("a{smv}", changes).get_data_as_bytes().get_data()
        bus = _bus()
        try:
            bus.call_sync(DC_NAME, DC_PATH, DC_IFACE, "Change", GLib.Variant("(ay)", (bytes(blob),)),
                          GLib.VariantType.new("(s)"), Gio.DBusCallFlags.NONE, 5000, None)
        except GLib.Error as e:
            raise StoreError("dconf did not take the change: %s" % e.message)
        self._wait_written(changes)
        self._tree = None

    def _wait_written(self, changes, seconds=2.0):
        """dconf-service writes the file after answering; wait until it shows the change."""
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            data = gvdb.read(self.db_path())
            if all((data.get(p) is None) if v is None else (p in data and data[p].equal(v))
                   for p, v in changes.items()):
                return
            time.sleep(0.03)

    def set(self, sub, name, val):
        self.set_many([(sub, name, val)])

    def delete(self, sub, name):
        self.set_many([(sub, name, None)])


class DconfSystem(Store):
    id = "dconf-system"
    why_readonly = "HKEY_LOCAL_MACHINE\\SOFTWARE\\dconf shows the system databases in /etc/dconf/db: read-only (root)."
    note = "dconf system databases"

    def __init__(self, folder="/etc/dconf/db"):
        super().__init__()
        self.folder = wire.env("DCONF_SYSTEM") or folder

    def load(self):
        t = Tree()
        try:
            names = sorted(os.listdir(self.folder))
        except OSError:
            return t
        for fn in names:
            p = os.path.join(self.folder, fn)
            if not os.path.isfile(p):
                continue
            t.node((fn,), create=True)
            try:
                for path, var in gvdb.read(p).items():
                    _dconf_put(t, path, Val.of_variant(var), (fn,))
            except gvdb.Bad:
                continue
        return t


# ====================================================================== the shell apps
SHELL = "nfua-shell"            # the shell's project folder: apps.toml lists every app


def apps_base():
    """The folder that holds the shell apps' project folders (the library's `legacy.apps_dir`)."""
    from nfua_common import legacy
    return legacy.apps_dir()


def apps_toml():
    from nfua_common import apps
    folder = apps.folder(SHELL) or os.path.join(apps_base(), SHELL)
    return os.path.join(folder, "apps.toml")


# Apps whose --status has no "settings" block: the keys that are their settings (from each app's
# README key table); and the Explorer's copy dialog, which the shell's table does not list.
TOP_LEVEL_KEYS = {
    "taskmgr": ["themeMode", "alwaysOnTop", "minimizeOnUse", "hideWhenMinimized", "trayIcon", "keepRunning",
                "appHistory", "confirmEndTask", "font", "textSize", "netUnit", "updateSpeed", "graphSpan",
                "defaultTab"],
    "actioncenter": ["toast_ms", "keep_low_urgency", "toasts_over_fullscreen", "low_urgency_toasts", "tray_icon"],
}
EXTRA_APPS = [
    {"id": "copydialog", "name": "Explorer copy dialog",
     "status": ["/usr/bin/python3", "nfua-explorer/copydialog.py", "status"], "set": ["set"], "top": None},
]
EQ_APPS = {"photoviewer"}           # their --set takes KEY=VALUE only


def _expand(arg):
    if arg.startswith("~/"):
        return os.path.join(home(), arg[2:])
    return arg


def _current(arg):
    """An app's command or script under its current name: `~/.local/bin/<cmd>` -> the command the
    library finds for that app (new name first, `apps.command`); `<folder>/<file>` -> the file in
    the app's live folder (`apps.folder`). Anything else, or an app the library does not know,
    stays as given."""
    from nfua_common import apps
    if arg.startswith("~/.local/bin/") and "/" not in arg[len("~/.local/bin/"):]:
        name = arg[len("~/.local/bin/"):]
        found = apps.command(apps.new_name(name))
        return found or arg
    head, sep, rest = arg.partition("/")
    if sep and head and not arg.startswith(("/", "~")):
        folder = apps.folder(apps.new_name(head))
        if folder:
            return os.path.join(folder, rest)
    return arg


def _abs_argv(argv, base, resolve=True):
    out = []
    for i, a in enumerate(argv):
        if resolve and (i == 0 or (i == 1 and argv[0].endswith("python3"))):
            a = _current(a)
        a = _expand(a)
        if i > 0 and not a.startswith("-") and not os.path.isabs(a) and "/" in a:
            a = os.path.join(base, a)
        elif i == 0 and not os.path.isabs(a) and "/" in a:
            a = os.path.join(base, a)
        out.append(a)
    return out


def app_table(path=None):
    """[{id, name, status: argv, set: argv prefix, top, eq}] of the shell apps that have a JSON
    --status. From the shell's apps.toml (or $NFUA_REGEDIT_APPS in tests: then the commands are
    taken as written, relative to $NFUA_REGEDIT_APPS_BASE)."""
    import tomllib
    test_table = wire.env("APPS")
    path = path or test_table or apps_toml()
    base = wire.env("APPS_BASE") or apps_base()
    resolve = not test_table
    try:
        with open(path, "rb") as f:
            data = tomllib.load(f)
    except (OSError, ValueError):
        return []
    out = []
    for a in data.get("app", []):
        st = a.get("status")
        if a.get("status_kind") != "json" or not isinstance(st, list) or not st or st[-1] != "--status":
            continue
        argv = _abs_argv(st, base, resolve)
        out.append({"id": a.get("id", ""), "name": a.get("name") or a.get("id"), "status": argv,
                    "set": argv[:-1] + ["--set"], "top": TOP_LEVEL_KEYS.get(a.get("id")),
                    "eq": a.get("id") in EQ_APPS})
    if not test_table:
        for x in EXTRA_APPS:
            argv = _abs_argv(x["status"], base)
            out.append({"id": x["id"], "name": x["name"], "status": argv, "set": argv[:-1] + x["set"],
                        "top": x["top"], "eq": False})
    return out


def _run(argv, timeout=6):
    try:
        r = subprocess.run(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                           timeout=timeout, text=True)
        return r.returncode, r.stdout, r.stderr
    except subprocess.TimeoutExpired:
        return -1, "", "timed out after %d s" % timeout
    except OSError as e:
        return -1, "", str(e)


def as_text(v):
    """A value as the apps' --set takes it (the same rule as the Settings app)."""
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (list, dict)):
        return json.dumps(v)
    if isinstance(v, float):
        r = repr(v)
        return r[:-2] if r.endswith(".0") else r
    return str(v)


class AppsStore(Store):
    """One key per shell app, its settings as values. Read from `--status`, written only with the
    app's own `--set` (checked and applied by the app, never by editing its file)."""
    id = "apps"
    writable = True
    note = "the app's own options, changed through its --set"

    def __init__(self):
        super().__init__()
        self.apps = {}
        self.problems = {}

    def load(self):
        t = Tree()
        table = app_table()
        results = {}

        def ask(a):
            results[a["name"]] = (a, _run(a["status"]))
        threads = [threading.Thread(target=ask, args=(a,), daemon=True) for a in table]
        for th in threads:
            th.start()
        for th in threads:
            th.join(10)
        self.apps, self.problems = {}, {}
        for name, (a, (rc, out, err)) in sorted(results.items()):
            try:
                data = json.loads(out)
            except ValueError:
                data = None
            if not isinstance(data, dict):
                line = (err or out).strip().splitlines()
                self.problems[name] = line[-1] if line else "exit code %s" % rc
                continue
            if a["top"] is not None:
                settings = {k: data[k] for k in a["top"] if k in data}
            elif a["id"] == "copydialog":
                settings = data
            else:
                settings = data.get("settings")
            if not isinstance(settings, dict) or not settings:
                continue
            self.apps[name] = a
            n = t.node((name,), create=True)
            for k, v in settings.items():
                n.vals[k] = Val.of_json(v)
        return t

    def keys(self, sub):
        return sorted(super().keys(sub), key=str.lower)

    def set(self, sub, name, val):
        if len(sub) != 1:
            raise StoreError("Each app's options are values of its own key.")
        self.tree()
        a = self.apps.get(sub[0])
        if a is None:
            raise StoreError("%s is not a shell app with options." % sub[0])
        if self.get(sub, name) is None:
            raise StoreError("%s has no option \"%s\": the apps define their own options; new values "
                             "cannot be added here." % (sub[0], name))
        text = as_text(val.json_value())
        argv = a["set"] + (["%s=%s" % (name, text)] if a["eq"] else [name, text])
        rc, out, err = _run(argv, timeout=60)
        self._tree = None
        if rc != 0:
            line = (err or out).strip().splitlines()
            raise StoreError("%s refused the change: %s" % (sub[0], line[-1] if line else "exit code %s" % rc))

    def delete(self, sub, name):
        raise StoreError("The shell apps define their own options: they cannot be deleted or renamed "
                         "here, only changed (through the app's --set).")


def dconf_writer_ok():
    return os.path.exists("/usr/libexec/dconf-service") or bool(shutil.which("dconf-service"))
