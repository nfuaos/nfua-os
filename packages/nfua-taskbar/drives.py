"""Removable drives: classic "Safely Remove Hardware and Eject Media" tray icon and AutoPlay.

  Drives       follows udisks2 (its object manager on the system bus): the removable drives (USB,
               or Removable / Ejectable) that carry at least one file system
  DriveItem    the tray icon, standing where tray.Item stands for a StatusNotifier icon; there only
               while such a drive is plugged in. A click (left or right) lists "Eject <name> (E:)"
               per drive; Eject = udisks Filesystem.Unmount of every mounted volume, then
               Drive.PowerOff (else Drive.Eject), then the "Safe To Remove Hardware" notification.
               A volume in use: a notification naming the programs holding it (/proc scan).
  Automount    (drives.automount, on) a file-system volume of a removable drive that is not mounted
               is mounted through udisks Filesystem.Mount as the user (no root; never one udisks
               marks HintIgnore / HintSystem / not HintAuto, never a system disk), once per plug-in;
               drives already plugged in when the taskbar starts too, without AutoPlay for them.
               From an automation session or a test harness the real drives are never mounted (noted
               in --status "would_mount" instead).
  AutoPlay     a volume of a removable drive mounted after the taskbar started: drives.autoplay
               "ask" = a notification "Open folder / Always open / Do nothing";
               "open" = the folder opens in the Explorer at once; "nothing".

Drive letters are the Explorer's (`--letters --json`, the same as This PC). The bus is the system
bus, or NFUA_TASKBAR_UDISKS_BUS (an address: tests/hidden.sh points every test at a private one, so
no test ever reaches the real udisks); from an automation session the real drives are only listed,
never ejected.
"""
import json
import os

import gi
gi.require_version("Gtk", "3.0")
from gi.repository import Gio, GLib, Gtk   # noqa: E402

import apps   # noqa: E402

UD = "org.freedesktop.UDisks2"
ROOT = "/org/freedesktop/UDisks2"
I = UD + "."
OM = "org.freedesktop.DBus.ObjectManager"
PROPS = "org.freedesktop.DBus.Properties"
NOTIFY = ("org.freedesktop.Notifications", "/org/freedesktop/Notifications", "org.freedesktop.Notifications")
ITEM_ID = "safely-remove"
TITLE = "Safely Remove Hardware and Eject Media"
_SEEN = set()           # (block path, mount point) pairs already known: AutoPlay only for new ones
_STARTED = [False]      # the first answer of udisks after the taskbar started was taken in
_NOTES = {}             # notification id -> (kind, data): answers of the AutoPlay buttons
_TRIED = set()          # block paths automount has asked for (once per plug-in)
_QUIET = set()          # block paths mounted for a drive already there at start: no AutoPlay


def log(text):
    print("drives: %s" % text, flush=True)


def _s(v):
    """A udisks byte string (ay, NUL-terminated) as text."""
    if isinstance(v, (bytes, bytearray)):
        return bytes(v).rstrip(b"\0").decode("utf-8", "replace")
    if isinstance(v, (list, tuple)):
        return bytes(x & 255 for x in v).rstrip(b"\0").decode("utf-8", "replace")
    return str(v or "")


def _automation_session():
    """Started from an automation session or a test harness: the real drives are only listed."""
    try:
        __import__("wire")
        from nfua_common import automation, legacy
        if automation.in_environ():
            return True
        if legacy.getenv("NFUA_HIDDEN_DISPLAY"):
            return True
    except Exception:
        return True
    return bool(os.environ.get("NFUA_TASKBAR_POWER_DRYRUN"))


def slot(sid, size):
    """The library's answer for one of this app's slots (assets/slots.json), or None."""
    try:
        __import__("wire")
        from nfua_common import assets
        return assets.load(os.path.join(os.path.dirname(os.path.realpath(__file__)), "assets", "slots.json")).resolve(sid, size)
    except Exception:
        return None


def crisp(path, want, content):
    """A want x want picture from the user's exact-size set next to `path` (<name>_<size>.png):
    the biggest size whose artwork still fits `content` px (and the square), copied 1:1 and centred
    on its artwork: never resampled. Else the SVG drawn at `want`. (picture, file used) or (None, None)."""
    from gi.repository import GdkPixbuf
    d = os.path.dirname(path)
    name = os.path.splitext(os.path.basename(path))[0].rsplit("_", 1)[0]
    best = None
    for f in sorted(os.listdir(d)) if os.path.isdir(d) else []:
        n = f[len(name) + 1:-4]
        if not (f.startswith(name + "_") and f.endswith(".png") and n.isdigit()):
            continue
        try:
            pb = GdkPixbuf.Pixbuf.new_from_file(os.path.join(d, f))
        except GLib.Error:
            continue
        box = _art_box(pb)
        if box is None:
            continue
        w, h = box[2] - box[0], box[3] - box[1]
        if max(w, h) <= content and w <= want and h <= want and (best is None or max(w, h) > best[0]):
            best = (max(w, h), f, pb, box)
    if best is not None:
        _n, f, pb, (x0, y0, x1, y1) = best
        out = GdkPixbuf.Pixbuf.new(GdkPixbuf.Colorspace.RGB, True, 8, want, want)
        out.fill(0)
        src = pb if pb.get_has_alpha() else pb.add_alpha(False, 0, 0, 0)
        w, h = x1 - x0, y1 - y0
        src.copy_area(x0, y0, w, h, out, (want - w) // 2, (want - h) // 2)
        return out, f
    svg = os.path.join(d, name + ".svg")
    try:
        return GdkPixbuf.Pixbuf.new_from_file_at_size(svg, want, want), os.path.basename(svg)
    except GLib.Error:
        return None, None


def _art_box(pb):
    """(x0, y0, x1, y1) of a picture's visible pixels (alpha > 0), or None."""
    if not pb.get_has_alpha():
        return 0, 0, pb.get_width(), pb.get_height()
    w, h, rs, data = pb.get_width(), pb.get_height(), pb.get_rowstride(), pb.get_pixels()
    xs, ys = [], []
    for y in range(h):
        row = data[y * rs:y * rs + w * 4]
        hit = [x for x in range(w) if row[x * 4 + 3]]
        if hit:
            ys.append(y)
            xs += [hit[0], hit[-1]]
    return (min(xs), min(ys), max(xs) + 1, max(ys) + 1) if ys else None


def holders(mount):
    """Names of the programs that use something under `mount` (open file, working folder)."""
    names = set()
    if not mount or mount == "/":
        return []
    pre = mount.rstrip("/") + "/"
    me = os.getpid()
    for pid in os.listdir("/proc"):
        if not pid.isdigit() or int(pid) == me:
            continue
        base = "/proc/" + pid
        hit = False
        try:
            for link in ["cwd"] + ["fd/" + f for f in os.listdir(base + "/fd")][:2000]:
                try:
                    t = os.readlink(base + "/" + link)
                except OSError:
                    continue
                if t == mount or t.startswith(pre):
                    hit = True
                    break
        except OSError:
            continue
        if hit:
            try:
                with open(base + "/comm") as f:
                    names.add(f.read().strip())
            except OSError:
                pass
    return sorted(n for n in names if n)


class DriveItem:
    """The tray icon of removable drives (one unified icon for all of them). ItemIsMenu: a click
    opens its list, so the overflow stays open under it."""
    props = {"ItemIsMenu": GLib.Variant("b", True)}

    def __init__(self, tray, drives):
        from tray import TrayIcon
        self.tray, self.drives = tray, drives
        self.service = "internal:" + ITEM_ID
        self.ready = False
        self.icon = TrayIcon(tray, self)

    id = ITEM_ID
    title = property(lambda self: (TITLE, ""))

    def text(self, _name):
        return ""

    def has_menu(self):
        return True

    def destroy(self):
        self.icon.destroy()

    def render(self, icon):
        """Called by TrayIcon.refresh(): the picture of the slot taskbar.tray.removable (a file at
        exactly the screen size when the user has given one), else its theme icon, fitted like
        every tray icon; drives.icon (an icon name) overrides it."""
        from tray import pick, theme_candidates
        from widgets import set_icon
        size = self.tray.cfg["icon_size"]
        want = size * icon.get_scale_factor()
        name = self.drives.cfg.get("icon")
        if not name:
            r = slot("taskbar.tray.removable", size)
            self.drives.icon_from = (r.kind, r.path or r.name) if r is not None else None
            if r is not None and r.kind == "file" and r.path:
                pb, used = crisp(r.path, want, self.tray.content_px(want))
                self.drives.icon_from = ("file", used)
                if pb is not None and set_icon(icon.image, pb, size):
                    return
            name = r.name if r is not None and r.kind == "theme" and r.name else "media-eject"
        pb = pick(theme_candidates(name, want), want, self.tray.content_px(want))
        if pb is None or not set_icon(icon.image, pb, size):
            set_icon(icon.image, name, size, "drive-removable-media")

    def changed(self):
        first = not self.ready
        self.ready = True
        self.icon.refresh()
        if first:
            self.tray.item_ready(self)

    def activate(self, event):
        self.drives.show_menu(self.icon, event)

    def menu(self, event):
        self.drives.show_menu(self.icon, event)

    def secondary(self, event):
        pass

    def scroll(self, delta, orientation):
        pass


class Drives:
    def __init__(self, tray, cfg):
        self.tray, self.cfg = tray, cfg
        self.objs = {}                  # object path -> {interface: {property: value}}
        self.conn = None
        self.item = None
        self.letters = {}               # device or mount point -> letter
        self.rows = []                  # the open menu's rows (state, tests)
        self.last = None                # last message shown: {"summary", "body"} (state, tests)
        self.busy = set()               # drive paths being ejected
        self.mounted, self.mount_errors, self.would_mount = [], [], []      # automount (state, tests)
        self.icon_from = None
        self.why = ""
        self._subs = []
        self._watch = 0
        self._note_sub = 0
        self._alive = True
        self._letters_proc = None
        self.letter_asks = 0            # `nfua-explorer --letters` started (state, tests)
        self.letter_asks_skipped = 0    # updates with no removable drive: none started
        addr = os.environ.get("NFUA_TASKBAR_UDISKS_BUS")
        self.real = not addr
        try:
            if addr:
                self.conn = Gio.DBusConnection.new_for_address_sync(
                    addr, Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT
                    | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION, None, None)
            else:
                self.conn = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
        except GLib.Error as e:
            self.why = "no bus: %s" % e.message
            log(self.why)
            return
        self._watch = Gio.bus_watch_name_on_connection(self.conn, UD, 0, self._appeared, self._vanished)
        for member, iface, path in (("InterfacesAdded", OM, ROOT), ("InterfacesRemoved", OM, ROOT),
                                    ("PropertiesChanged", PROPS, None)):
            self._subs.append(self.conn.signal_subscribe(UD, iface, member, path, None,
                                                         Gio.DBusSignalFlags.NONE, self._signal))
        try:
            session = Gio.bus_get_sync(Gio.BusType.SESSION, None)
            self._note_sub = session.signal_subscribe(NOTIFY[0], NOTIFY[2], "ActionInvoked", NOTIFY[1], None,
                                                      Gio.DBusSignalFlags.NONE, self._action)
            self._session = session
        except GLib.Error:
            self._session = None

    def stop(self):
        self._alive = False
        if self.conn is not None:
            for s in self._subs:
                self.conn.signal_unsubscribe(s)
            self._subs = []
            if self._watch:
                Gio.bus_unwatch_name(self._watch)
                self._watch = 0
        if self._note_sub and self._session is not None:
            self._session.signal_unsubscribe(self._note_sub)
            self._note_sub = 0
        self._drop_item()

    # ---- following udisks
    def _appeared(self, _conn, _name, _owner):
        self.conn.call(UD, ROOT, OM, "GetManagedObjects", None, GLib.VariantType("(a{oa{sa{sv}}})"),
                       Gio.DBusCallFlags.NONE, 10000, None, self._got_objects)

    def _vanished(self, *_a):
        self.objs = {}
        self.update()

    def _got_objects(self, conn, res):
        try:
            objs = conn.call_finish(res).unpack()[0]
        except GLib.Error as e:
            self.why = "udisks: %s" % e.message
            log(self.why)
            return
        if not self._alive:
            return
        self.objs = {p: {i: dict(v) for i, v in ifs.items()} for p, ifs in objs.items()}
        self.update()

    def _signal(self, _conn, _sender, path, iface, member, params):
        if not self._alive:
            return
        if member == "InterfacesAdded":
            p, ifs = params.unpack()
            o = self.objs.setdefault(p, {})
            for i, v in ifs.items():
                o[i] = dict(v)
        elif member == "InterfacesRemoved":
            p, names = params.unpack()
            o = self.objs.get(p, {})
            for i in names:
                o.pop(i, None)
            if not o:
                self.objs.pop(p, None)
        elif member == "PropertiesChanged":
            i, changed, gone = params.unpack()
            o = self.objs.get(path)
            if o is None or i not in o:
                return
            o[i].update(changed)
            for k in gone:
                o[i].pop(k, None)
        else:
            return
        self.update()

    def drives(self):
        """The removable drives with a file system: [{path, name, volumes: [{path, dev, label,
        mounts}], power_off, eject}], in device order."""
        out = []
        for path, ifs in self.objs.items():
            d = ifs.get(I + "Drive")
            if not d:
                continue
            if not (d.get("ConnectionBus") == "usb" or d.get("Removable") or d.get("Ejectable")):
                continue
            vols = []
            system = False
            for bpath, bifs in self.objs.items():
                b = bifs.get(I + "Block")
                if not b or b.get("Drive") != path or b.get("HintIgnore"):
                    continue
                mounts = [_s(m) for m in (bifs.get(I + "Filesystem") or {}).get("MountPoints", [])]
                if b.get("HintSystem") and any(m in ("/", "/boot", "/boot/efi", "/home") for m in mounts):
                    system = True
                if I + "Filesystem" not in bifs:
                    continue
                vols.append({"path": bpath, "dev": _s(b.get("PreferredDevice") or b.get("Device")),
                             "label": b.get("IdLabel") or "", "mounts": [m for m in mounts if m],
                             "system": bool(b.get("HintSystem")), "auto": bool(b.get("HintAuto", True)),
                             "type": b.get("IdType") or ""})
            if system or not vols:
                continue
            vols.sort(key=lambda v: v["dev"])
            model = " ".join(x for x in (d.get("Vendor", "").strip(), d.get("Model", "").strip()) if x)
            label = next((v["label"] for v in vols if v["label"]), "") or model or "USB Drive"
            out.append({"path": path, "name": label, "model": model or "USB Mass Storage Device",
                        "volumes": vols, "power_off": bool(d.get("CanPowerOff")), "eject": bool(d.get("Ejectable"))})
        out.sort(key=lambda x: x["volumes"][0]["dev"])
        return out

    def update(self):
        drives = self.drives() if self.cfg.get("enabled", True) else []
        first = not _STARTED[0]
        _STARTED[0] = True
        if self.cfg.get("automount", True) and self.conn is not None:
            self._automount(drives, first)
        new = []
        for d in drives:
            for v in d["volumes"]:
                for m in v["mounts"]:
                    k = (v["path"], m)
                    if k not in _SEEN:
                        _SEEN.add(k)
                        if not first and v["path"] not in _QUIET:
                            new.append((d, v, m))
                        _QUIET.discard(v["path"])
        live = {(v["path"], m) for d in drives for v in d["volumes"] for m in v["mounts"]}
        for k in list(_SEEN):                          # unplugged / unmounted: a new AutoPlay next time
            if k not in live:
                _SEEN.discard(k)
        if drives:
            if self.item is None:
                self.item = DriveItem(self.tray, self)
                self.tray.items[self.item.service] = self.item
                self.item.changed()
        else:
            self._drop_item()
        if not drives:
            # nothing removable: no letters to show, so no Explorer process (udisks sends a
            # PropertiesChanged for every disk now and then; a desktop has no removable drive)
            self.letters = {}
            self.letter_asks_skipped += 1
            return
        # AutoPlay names the drive with its letter: after the Explorer has answered
        self._read_letters(lambda: [self.autoplay(d, v, m) for d, v, m in new] if new and self._alive else None)

    # ---- automount: removable volumes mounted as the user, as a desktop's automounter does
    def _automount(self, drives, first):
        here = {v["path"] for d in drives for v in d["volumes"]}
        for p in list(_TRIED):                          # pulled out: mounted again when plugged back in
            if p not in here:
                _TRIED.discard(p)
                _QUIET.discard(p)
        for d in drives:
            if d["path"] in self.busy:
                continue
            for v in d["volumes"]:
                if v["mounts"] or v["system"] or not v["auto"] or v["path"] in _TRIED:
                    continue
                _TRIED.add(v["path"])
                if first:
                    _QUIET.add(v["path"])               # there before the taskbar: no AutoPlay for it
                if self.real and _automation_session():
                    self.would_mount.append(v["dev"])
                    log("would mount %s (an automation session / test harness never mounts real drives)" % v["dev"])
                    continue
                self._mount(v)

    def _mount(self, v):
        def done(conn, res, v=v):
            try:
                where = conn.call_finish(res).unpack()[0]
                self.mounted.append(v["dev"])
                log("mounted %s at %s" % (v["dev"], where))
            except GLib.Error as e:
                self.mount_errors.append("%s: %s" % (v["dev"], e.message))
                log("mount %s failed: %s" % (v["dev"], e.message))
        opts = {"auth.no_user_interaction": GLib.Variant("b", True)}
        self.conn.call(UD, v["path"], I + "Filesystem", "Mount", GLib.Variant("(a{sv})", (opts,)),
                       GLib.VariantType("(s)"), Gio.DBusCallFlags.NONE, 30000, None, done)

    def _drop_item(self):
        if self.item is not None:
            item, self.item = self.item, None
            if self.tray.items.get(item.service) is item:
                self.tray._removed(item.service)

    # ---- drive letters: the Explorer's
    def explorer_argv(self, *args):
        cmd = self.cfg.get("explorer")
        if cmd:
            return list(cmd) + list(args) if isinstance(cmd, list) else cmd.split() + list(args)
        try:
            __import__("wire")                     # puts the common library on sys.path
            from nfua_common import apps as common_apps
            argv = common_apps.run_args("nfua-explorer", *args)
            if argv:
                return argv
            folder = common_apps.folder("nfua-explorer")
        except Exception:
            folder = None
        if folder and os.path.isfile(os.path.join(folder, "run.py")):
            return ["/usr/bin/python3", os.path.join(folder, "run.py")] + list(args)
        return None

    def _read_letters(self, then=None):
        """Ask the Explorer for the drive letters (async); `then` runs after its answer (or at
        once when there is no Explorer)."""
        then = then or (lambda: None)
        argv = self.explorer_argv("--letters", "--json")
        if argv is None:
            then()
            return
        try:
            proc = Gio.Subprocess.new(argv, Gio.SubprocessFlags.STDOUT_PIPE | Gio.SubprocessFlags.STDERR_SILENCE)
        except GLib.Error:
            then()
            return
        self.letter_asks += 1
        self._letters_proc = proc
        timer = [0]

        def late():                       # a slow Explorer never holds AutoPlay back long
            timer[0] = 0
            then()
            then_done[0] = True
            return False
        then_done = [False]
        timer[0] = GLib.timeout_add(5000, late)

        def done(p, res):
            self._letters_proc = None
            if timer[0]:
                GLib.source_remove(timer[0])
                timer[0] = 0
            try:
                _ok, out, _err = p.communicate_utf8_finish(res)
                data = json.loads(out or "{}")
            except (GLib.Error, ValueError):
                data = {}
            letters = {}
            for d in data.get("drives", []) if isinstance(data, dict) else []:
                if isinstance(d, dict) and d.get("letter"):
                    for k in ("dev", "mount"):
                        if d.get(k):
                            letters[str(d[k])] = str(d["letter"]).rstrip(":")
            if letters or data:
                self.letters = letters
            if not then_done[0]:
                then()
        proc.communicate_utf8_async(None, None, done)

    def letter(self, v):
        for k in [v["dev"]] + v["mounts"]:
            if k in self.letters:
                return self.letters[k]
        return None

    def row_name(self, d):
        ls = [x for x in (self.letter(v) for v in d["volumes"]) if x]
        return "Eject %s%s" % (d["name"], " (%s)" % ", ".join(x + ":" for x in ls) if ls else "")

    # ---- the menu and Eject
    def show_menu(self, anchor, event):
        from widgets import menu_item, popup_menu
        menu = Gtk.Menu()
        menu.set_reserve_toggle_size(False)
        self.rows = []
        for d in self.drives():
            text = self.row_name(d)
            menu.append(menu_item(text, lambda d=d: self.eject(d["path"]), indent=True))
            self.rows.append(text)
        if not self.rows:
            return
        menu.connect("deactivate", lambda *_: setattr(self, "rows", []))
        popup_menu(menu, anchor, event)

    def eject(self, drive_path):
        d = next((x for x in self.drives() if x["path"] == drive_path), None)
        if d is None or drive_path in self.busy:
            return
        if self.real and _automation_session():
            log("eject of %s refused: started from an automation session (real drives are only listed)" % d["name"])
            self.message("Problem Ejecting %s" % d["model"], "Not from an automation session.")
            return
        self.busy.add(drive_path)
        _TRIED.update(v["path"] for v in d["volumes"])      # ejected: automount leaves it alone
        todo = [v for v in d["volumes"] if v["mounts"]]

        def step():
            if not self._alive:
                return
            if todo:
                v = todo.pop(0)
                self.conn.call(UD, v["path"], I + "Filesystem", "Unmount", GLib.Variant("(a{sv})", ({},)), None,
                               Gio.DBusCallFlags.NONE, 60000, None, unmounted, v)
                return
            method = "PowerOff" if d["power_off"] else "Eject" if d["eject"] else None
            if method is None:
                finish(None)
                return
            self.conn.call(UD, drive_path, I + "Drive", method, GLib.Variant("(a{sv})", ({},)), None,
                           Gio.DBusCallFlags.NONE, 60000, None, powered, None)

        def unmounted(conn, res, v):
            try:
                conn.call_finish(res)
            except GLib.Error as e:
                self.busy.discard(drive_path)
                remote = Gio.DBusError.get_remote_error(e) or ""
                if remote.endswith(".DeviceBusy") or "busy" in e.message.lower():
                    who = []
                    for m in v["mounts"]:
                        who += holders(m)
                    who = sorted(set(who))
                    body = ("This device is currently in use by %s. Close %s and then try again."
                            % (", ".join(who), "it" if len(who) == 1 else "them")) if who else \
                        "This device is currently in use. Close any programs or windows that might be " \
                        "using the device, and then try again."
                else:
                    Gio.DBusError.strip_remote_error(e)
                    body = e.message
                log("eject %s: %s" % (d["name"], body))
                self.message("Problem Ejecting %s" % d["model"], body)
                return
            step()

        def powered(conn, res, _x):
            try:
                conn.call_finish(res)
            except GLib.Error as e:
                log("power off %s: %s" % (d["name"], e.message))      # unmounted: still safe to pull
            finish(None)

        def finish(_e):
            self.busy.discard(drive_path)
            self.message("Safe To Remove Hardware",
                         "The '%s' device can now be safely removed from the computer." % d["model"])
        step()

    # ---- notifications (the Action Center is the server)
    def message(self, summary, body, actions=(), kind=None, data=None, app="Safely Remove Hardware"):
        self.last = {"summary": summary, "body": body, "actions": list(actions[1::2])}
        if getattr(self, "_session", None) is None:
            return
        icon = self.cfg.get("icon") or "media-eject"          # (the notification's icon name)

        def sent(conn, res):
            try:
                nid = conn.call_finish(res).unpack()[0]
            except GLib.Error as e:
                log("notification: %s" % e.message)
                return
            if kind:
                if len(_NOTES) > 50:
                    _NOTES.clear()
                _NOTES[nid] = (kind, data)
        self._session.call(NOTIFY[0], NOTIFY[1], NOTIFY[2], "Notify",
                           GLib.Variant("(susssasa{sv}i)", (app, 0, icon, summary, body, list(actions), {}, -1)),
                           GLib.VariantType("(u)"), Gio.DBusCallFlags.NONE, 5000, None, sent)

    # ---- AutoPlay
    def autoplay(self, d, v, mount):
        mode = self.cfg.get("autoplay", "ask")
        if mode == "nothing":
            return
        if mode == "open":
            self.open_folder(mount)
            return
        letter = self.letter(v)
        name = "%s (%s:)" % (v["label"] or d["name"], letter) if letter else (v["label"] or d["name"])
        self.message(name, "Select to choose what happens with removable drives.",
                     ("open", "Open folder", "always", "Always open",
                      "none", "Do nothing"), kind="autoplay", data=mount, app="AutoPlay")

    def open_folder(self, mount):
        argv = self.explorer_argv(mount)
        log("AutoPlay: open %s" % mount)
        if argv:
            apps.spawn(argv)

    def _action(self, _conn, _sender, _path, _iface, _member, params):
        nid, key = params.unpack()
        note = _NOTES.pop(nid, None)
        if note is None or note[0] != "autoplay" or not self._alive:
            return
        mount = note[1]
        if key == "always":
            if self.tray.bar.cfg.error:
                log("AutoPlay: config.json is broken, not saved")
            else:
                import settings
                try:
                    settings.store(self.tray.bar.cfg, "drives.autoplay", "open")
                    self.cfg["autoplay"] = "open"
                except Exception as e:
                    log("AutoPlay: could not save: %s" % e)
        if key in ("open", "always", "default"):
            self.open_folder(mount)

    def state(self):
        return {"drives": [{"name": d["name"], "row": self.row_name(d),
                            "mounts": [m for v in d["volumes"] for m in v["mounts"]]} for d in self.drives()],
                "icon": self.item is not None, "menu": list(self.rows), "last": self.last,
                "letters": dict(self.letters), "why": self.why, "real": self.real,
                "automount": bool(self.cfg.get("automount", True)), "mounted": list(self.mounted),
                "mount_errors": list(self.mount_errors), "would_mount": list(self.would_mount),
                "icon_from": list(self.icon_from) if self.icon_from else None,
                "letter_asks": self.letter_asks, "letter_asks_skipped": self.letter_asks_skipped}
