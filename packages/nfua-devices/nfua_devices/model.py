"""The page's model: one TILE per physical device, in three groups (Devices, Printers,
Unspecified). Standard library only (no Qt): `--list --json` and the tests use it without a screen.

Where the facts come from (all read-only):
  - Device Manager's hardware model (`hw.py`: the udev database, sysfs, EDID), through peers;
    one tile per USB device (its interfaces, HID functions, input devices, sound card, disk,
    camera merged), one per connected monitor, one for this computer;
  - BlueZ for Bluetooth devices (paired ones are tiles; their input functions merge into them);
  - udisks2 for which USB disk can be ejected;
  - CUPS for printers (a USB printer with a queue is that queue's tile);
  - Avahi for printers announced on the network or by ipp-usb ("Found on the network": no queue
    yet, one click adds a driverless one; a USB printer without a queue gets ipp-usb's address);
  - GVfs (`gio mount -li`) for phones and cameras (MTP, AFC, gphoto2): Import photos and videos,
    Open; an AFC phone / tablet plugged in without a volume is locked or does not trust this PC yet.

A stand-in machine (tests): $NFUA_DEVICES_ROOT = a folder in hw.py's stand-in layout.
"""

import os
import re
import socket

from nfua_devices import avahi, bluez, cups, peers, phones, udisks

SECTIONS = (("devices", "Devices"), ("printers", "Printers"), ("found", "Found on the network"),
            ("unspecified", "Unspecified"))
AFC_PHONE_VID = "05ac"     # the USB vendor whose phones / tablets share files over AFC (usbmuxd)

# kind -> (label in "Category", the icon slot)
KINDS = {
    "computer": ("Computer", "devices.computer"),
    "computer_other": ("Computer", "devices.computer"),
    "monitor": ("Monitor", "devices.monitor"),
    "keyboard": ("Keyboard", "devices.keyboard"),
    "mouse": ("Mouse", "devices.mouse"),
    "gamepad": ("Game controller", "devices.gamepad"),
    "webcam": ("Camera", "devices.webcam"),
    "headset": ("Headset", "devices.headset"),
    "speakers": ("Speakers", "devices.speakers"),
    "microphone": ("Microphone", "devices.microphone"),
    "storage": ("Storage", "devices.storage"),
    "phone": ("Phone", "devices.phone"),
    "camera": ("Camera", "devices.camera"),
    "network": ("Network adapter", "devices.network"),
    "bluetooth_radio": ("Bluetooth adapter", "devices.bluetooth"),
    "bluetooth": ("Bluetooth device", "devices.bluetooth"),
    "printer": ("Printer", "devices.printer"),
    "printer_pdf": ("Printer", "devices.printer_pdf"),
    "printer_found": ("Printer", "devices.printer"),
    "unknown": ("Unknown", "devices.unknown"),
}
SECTION_OF = {k: "devices" for k in KINDS}
SECTION_OF.update(printer="printers", printer_pdf="printers", printer_found="found", unknown="unspecified",
                  network="unspecified", bluetooth_radio="unspecified")

# USB interface classes
CLS_AUDIO, CLS_HID, CLS_PRINTER, CLS_IMAGE, CLS_STORAGE, CLS_VIDEO, CLS_WIRELESS = \
    "01", "03", "07", "06", "08", "0e", "e0"


class Tile:
    def __init__(self, id, name, kind, **kw):
        self.id = id
        self.name = name
        self.kind = kind
        self.section = SECTION_OF.get(kind, "unspecified")
        self.bus = ""                 # usb, bluetooth, display, system, network, cups
        self.manufacturer = ""
        self.model = ""
        self.status = ""              # one line for the details pane
        self.problem = ""             # non-empty = the warning overlay (needs troubleshooting)
        self.default = False          # the default printer (green tick)
        self.connected = True
        self.devpath = None           # sysfs path Device Manager can open
        self.functions = []           # [(hw category name, function name)]
        self.details = []             # [(label, value)] for Properties > General
        self.actions = []             # action ids the page offers for it
        self.ref = {}                 # what an action needs (BlueZ paths, the udisks drive, the queue)
        for k, v in kw.items():
            setattr(self, k, v)

    @property
    def category(self):
        return KINDS.get(self.kind, KINDS["unknown"])[0]

    @property
    def slot(self):
        return KINDS.get(self.kind, KINDS["unknown"])[1]

    def as_json(self):
        return {"id": self.id, "name": self.name, "kind": self.kind, "category": self.category,
                "section": self.section, "slot": self.slot, "bus": self.bus,
                "manufacturer": self.manufacturer, "model": self.model, "status": self.status,
                "problem": self.problem, "default": self.default, "connected": self.connected,
                "devpath": self.devpath, "functions": [{"category": c, "name": n} for c, n in self.functions],
                "details": [{"label": k, "value": v} for k, v in self.details], "actions": list(self.actions)}

    def __repr__(self):
        return "<Tile %s %s %r>" % (self.section, self.kind, self.name)


# ------------------------------------------------------------------ helpers
def _base_actions(t):
    a = ["properties", "troubleshoot"]
    if t.devpath or t.kind == "computer":
        a.append("devmgr")
    return a


def _usb_class(src, path):
    v = (src.attr(path, "bInterfaceClass") or "").strip().lower()
    try:
        return "%02x" % int(v, 16)
    except ValueError:
        return ""


class Builder:
    def __init__(self, root=None, bt=None, disks=None, printing=None, found=None, media=None):
        self.hw = peers.hw()
        self.root = root if root is not None else (os.environ.get("NFUA_DEVICES_ROOT") or "/")
        self.scan = None
        self.why = []
        if self.hw is None:
            self.why.append("Device Manager's hardware model was not found")
        else:
            self.scan = self.hw.Scan(self.hw.Source(self.root))
        self.bt = bt if bt is not None else bluez.state()
        self.disks = disks if disks is not None else udisks.state()
        self.printing = printing if printing is not None else cups.state()
        self.found = found if found is not None else avahi.state()
        self.media = media if media is not None else phones.state()
        self.tiles = []

    # -------------------------------------------------------------- the whole page
    def build(self):
        if self.scan is not None:
            self._computer()
            self._monitors()
            self._usb()
        else:
            self._computer_plain()
        self._bluetooth()
        self._printers()
        self._found()
        self._media()
        order = {s: i for i, (s, _l) in enumerate(SECTIONS)}
        self.tiles.sort(key=lambda t: (order[t.section], t.kind != "computer", t.name.lower(), t.id))
        return self.tiles

    def add(self, t):
        if not t.actions:
            t.actions = _base_actions(t)
        self.tiles.append(t)
        return t

    # -------------------------------------------------------------- this computer
    def _hostname(self):
        if self.scan is not None:
            return self.scan.host
        return socket.gethostname().split(".")[0]

    def _computer_plain(self):
        self.add(Tile("computer", self._hostname().upper(), "computer", bus="system",
                      status="Device Manager's hardware model was not found"))

    def _computer(self):
        s = self.scan
        dmi = s.dmi
        vendor, model = dmi("sys_vendor"), dmi("product_name")
        if model.lower() in ("system product name", "to be filled by o.e.m.", "default string"):
            model = " ".join(x for x in (dmi("board_vendor"), dmi("board_name")) if x)
        t = Tile("computer", s.host.upper(), "computer", bus="system", manufacturer=vendor, model=model)
        cpu = next((d.name for d in s.devices.values() if d.category == "processor"), "")
        ncpu = sum(1 for d in s.devices.values() if d.category == "processor")
        t.details = [("Manufacturer", vendor), ("Model", model), ("Processor", cpu),
                     ("Logical processors", str(ncpu) if ncpu else ""),
                     ("Kernel", s.src.kernel_release()), ("Architecture", s.src.machine())]
        problems = [d for d in s.devices.values() if d.problem and not d.hidden and not self._is_usb_function(d)]
        if problems:
            t.problem = "%d device%s inside this computer need%s attention (see Device Manager)" % (
                len(problems), "" if len(problems) == 1 else "s", "s" if len(problems) == 1 else "")
        t.status = t.problem or "No problems found"
        t.details = [(k, v) for k, v in t.details if v]
        self.add(t)

    # -------------------------------------------------------------- monitors
    def _monitors(self):
        for d in self.scan.devices.values():
            if d.category != "monitor":
                continue
            t = Tile("monitor:" + d.id, d.name, "monitor", bus="display", devpath=d.devpath,
                     manufacturer=d.manufacturer, model=d.extra.get("Monitor name (EDID)", ""))
            t.functions = [(d.category_name, d.name)]
            t.details = [("Manufacturer", d.manufacturer), ("Model", t.model),
                         ("Connector", d.extra.get("Connector", "")),
                         ("Screen size", d.extra.get("Screen size", "")),
                         ("Preferred mode", d.extra.get("Preferred mode", "")),
                         ("Manufactured", d.extra.get("Manufactured", ""))]
            t.details = [(k, v) for k, v in t.details if v]
            t.status = d.status_text
            if d.problem:
                t.problem = d.problem[1]
            self.add(t)

    # -------------------------------------------------------------- USB devices
    def _usb_devices(self):
        """{devpath: udev record} of the USB devices that get a tile (no root hubs, no hubs)."""
        out = {}
        for r in self.scan.recs:
            if r.get("SUBSYSTEM") != "usb" or r.get("DEVTYPE") != "usb_device":
                continue
            p = r["_P"]
            base = os.path.basename(p)
            if re.fullmatch(r"usb\d+", base):
                continue
            if (self.scan.src.attr(p, "bDeviceClass") or "").lower() == "09":
                continue
            out[p] = r
        return out

    def _owner(self, path, owners):
        """The USB device (a key of `owners`) a sysfs path lies under, or None. Paths below a
        Bluetooth adapter belong to Bluetooth devices, not to the adapter's USB stick."""
        if "/bluetooth/" in path:
            return None
        p = path
        while p and p not in ("/", "/devices"):
            if p in owners:
                return p
            p = os.path.dirname(p)
        return None

    def _is_usb_function(self, d):
        return bool(d.devpath) and self._owner(d.devpath, self._usb_cache()) is not None

    def _usb_cache(self):
        if not hasattr(self, "_usbdevs"):
            self._usbdevs = self._usb_devices()
        return self._usbdevs

    def _usb(self):
        s = self.scan
        owners = self._usb_cache()
        funcs = {p: [] for p in owners}
        for d in s.devices.values():
            if d.devpath:
                o = self._owner(d.devpath, owners)
                if o:
                    funcs[o].append(d)
        recs = {p: [] for p in owners}
        for r in s.recs:
            o = self._owner(r["_P"], owners)
            if o:
                recs[o].append(r)
        for p, r in sorted(owners.items()):
            self._usb_tile(p, r, funcs[p], recs[p])

    def _usb_kind(self, p, rs):
        """The kind of one USB device from everything below it, and why (for the tests)."""
        src = self.scan.src
        classes = {}
        for r in rs:
            if r.get("DEVTYPE") == "usb_interface":
                num = (src.attr(r["_P"], "bInterfaceNumber") or "00").strip()
                classes[num] = _usb_class(src, r["_P"])
        cls = set(classes.values())
        if CLS_PRINTER in cls:
            return "printer"
        if any(r.get("ID_MTP_DEVICE") == "1" or r.get("ID_MEDIA_PLAYER") for r in rs):
            return "phone"
        if CLS_IMAGE in cls:      # picture transfer only: a camera, unless it is an AFC phone / tablet
            return "phone" if self._usb_cache()[p].get("ID_VENDOR_ID", "").lower() == AFC_PHONE_VID else "camera"
        if any(r.get("SUBSYSTEM") == "video4linux" and ":capture:" in r.get("ID_V4L_CAPABILITIES", ":capture:")
               for r in rs):
            return "webcam"
        if any(r.get("ID_INPUT_JOYSTICK") == "1" for r in rs):
            return "gamepad"
        pcm = [os.path.basename(r["_P"]) for r in rs if r.get("SUBSYSTEM") == "sound"
               and re.fullmatch(r"pcmC\d+D\d+[pc]", os.path.basename(r["_P"]))]
        play = any(n.endswith("p") for n in pcm)
        cap = any(n.endswith("c") for n in pcm)
        if play and cap:
            return "headset"
        if play:
            return "speakers"
        if cap:
            return "microphone"
        kb = [r for r in rs if r.get("ID_INPUT_KEYBOARD") == "1"]
        ms = [r for r in rs if r.get("ID_INPUT_MOUSE") == "1" or r.get("ID_INPUT_TOUCHPAD") == "1"
              or r.get("ID_INPUT_TABLET") == "1"]
        if kb and ms:
            return self._keyboard_or_mouse(kb, ms, p)
        if kb:
            return "keyboard"
        if ms:
            return "mouse"
        if any(r.get("SUBSYSTEM") == "block" and r.get("DEVTYPE") == "disk" for r in rs) or CLS_STORAGE in cls:
            return "storage"
        if CLS_WIRELESS in cls or any(r.get("SUBSYSTEM") == "bluetooth" for r in rs):
            return "bluetooth_radio"
        if any(r.get("SUBSYSTEM") == "net" for r in rs):
            return "network"
        return "unknown"

    def _keyboard_or_mouse(self, kb, ms, p):
        """A receiver with both: the name decides, else the function on the lowest interface."""
        r = self._usb_cache()[p]
        name = (self.scan.usb_name(r)[0] or "").lower()
        if "mouse" in name or "mice" in name:
            return "mouse"
        if "keyboard" in name or "kbd" in name:
            return "keyboard"

        def iface(rec):
            m = re.search(r"/\d+-[\d.]+:\d+\.(\d+)/", rec["_P"])
            return int(m.group(1)) if m else 99
        return "keyboard" if min(map(iface, kb)) <= min(map(iface, ms)) else "mouse"

    def _usb_tile(self, p, r, funcs, rs):
        s = self.scan
        name, vendor = s.usb_name(r)
        kind = self._usb_kind(p, rs)
        t = Tile("usb:" + p, name, kind, bus="usb", devpath=p, manufacturer=self.hw.short_vendor(vendor) or vendor)
        model = self.hw.decode_enc(r.get("ID_MODEL_ENC")) or s.src.attr(p, "product") or ""
        t.model = model
        shown = [d for d in funcs if not d.hidden]
        t.functions = sorted({(d.category_name, d.name) for d in shown})
        problems = [d for d in funcs if d.problem]
        if kind in ("phone", "camera"):   # phones and cameras talk MTP / PTP through user-space programs:
            problems = [d for d in problems if d.problem[0] != 28]     # no kernel driver is normal
        if problems:
            t.problem = problems[0].problem[1]
        if s.src.attr(p, "authorized") == "0":
            t.problem = self.hw.PROBLEM_TEXT[22]
        t.status = t.problem or "Connected"
        vid, pid = r.get("ID_VENDOR_ID", ""), r.get("ID_MODEL_ID", "")
        speed = s.src.attr(p, "speed") or ""
        t.details = [("Manufacturer", t.manufacturer), ("Model", model),
                     ("Connection", "USB" + (" (%s Mbit/s)" % speed if speed.isdigit() else "")),
                     ("Location", self._usb_location(p)),
                     ("Hardware id", "USB %s:%s" % (vid, pid) if vid else "")]
        t.details = [(k, v) for k, v in t.details if v]
        t.actions = _base_actions(t)
        if kind == "storage":
            self._storage(t, rs)
        if kind == "printer":
            t.ref["usb_printer"] = {"vendor": vendor, "model": model, "name": name}
        if kind in ("phone", "camera"):
            t.ref["usb_media"] = {"devname": r.get("DEVNAME", ""), "serial": r.get("ID_SERIAL_SHORT", ""),
                                  "afc_vendor": r.get("ID_VENDOR_ID", "").lower() == AFC_PHONE_VID}
        self.add(t)

    def _usb_location(self, p):
        base = os.path.basename(p)
        hub = os.path.basename(os.path.dirname(p))
        port = re.split(r"[.-]", base)[-1]
        return "Port %s on %s" % (port, "the computer" if re.fullmatch(r"usb\d+", hub) else "USB hub %s" % hub)

    def _storage(self, t, rs):
        nodes = [r.get("DEVNAME", "") for r in rs if r.get("SUBSYSTEM") == "block" and r.get("DEVTYPE") == "disk"]
        size = 0
        for r in rs:
            if r.get("SUBSYSTEM") == "block" and r.get("DEVTYPE") == "disk":
                try:
                    size = int(self.scan.src.attr(r["_P"], "size") or 0) * 512
                except ValueError:
                    pass
        if size:
            from nfua_common import fmt
            t.details.append(("Capacity", fmt.size(size)))
        drive = None
        if self.disks.get("ok"):
            for n in nodes:
                drive = self.disks.get("by_node", {}).get(n) or drive
        if drive:
            t.ref["drive"] = drive
            mounts = drive["mounts"]
            t.details.append(("Opened at", ", ".join(mounts) if mounts else "not opened"))
            t.actions.append("eject")
        else:
            t.ref["eject_why"] = self.disks.get("why") or "the disk service does not know this drive"

    # -------------------------------------------------------------- Bluetooth
    def _bluetooth(self):
        st = self.bt
        if st.get("state") == "no-service" and self.scan is not None and \
                not self.scan.src.listdir("/sys/class/bluetooth"):
            st["state"], st["text"] = "no-adapter", bluez.STATE_TEXT["no-adapter"]
        for d in bluez.paired(st):
            t = Tile("bt:" + d["address"], d["name"], d["kind"], bus="bluetooth", connected=d["connected"])
            t.status = "Connected" if d["connected"] else "Paired, not connected"
            if d["blocked"]:
                t.status, t.problem = "Blocked", "This device is blocked"
            t.details = [("Connection", "Bluetooth"), ("Address", d["address"]),
                         ("State", t.status)]
            if d.get("battery") is not None:
                t.details.append(("Battery", "%d %%" % d["battery"]))
            t.ref["bt"] = d
            t.actions = ["properties", "troubleshoot", "remove",
                         "disconnect" if d["connected"] else "connect"]
            hid = self._bt_functions(d["address"])
            t.functions = sorted({(f.category_name, f.name) for f in hid})
            if hid:
                t.devpath = hid[0].devpath
                t.actions.append("devmgr")
            self.add(t)

    def _bt_functions(self, address):
        """Device Manager's functions of a connected Bluetooth device (HID and input devices
        below the adapter whose address part matches)."""
        if self.scan is None:
            return []
        key = address.upper().replace(":", "")
        out = []
        for d in self.scan.devices.values():
            if d.devpath and "/bluetooth/" in d.devpath:
                uniq = (d.props.get("UNIQ") or d.props.get("HID_UNIQ") or "").strip('"').upper().replace(":", "")
                if uniq == key or key.lower() in d.devpath.lower().replace(":", ""):
                    out.append(d)
        return out

    # -------------------------------------------------------------- printers
    def _printers(self):
        pr = self.printing
        usb = [t for t in self.tiles if t.kind == "printer" and t.bus == "usb"]
        for q in pr.get("printers", []):
            t = Tile("printer:" + q["name"], q["info"] or q["name"], "printer_pdf" if q["pdf"] else "printer",
                     bus="cups", default=q["default"], manufacturer="", model=q["model"])
            jobs = len(q["jobs"])
            t.status = q["status"] + (", %d document%s in queue" % (jobs, "" if jobs == 1 else "s") if jobs else "")
            if q["reasons"] and q["state"] == 5:
                t.problem = ""
            t.details = [("Queue", q["name"]), ("Model", q["model"]), ("Location", q["location"]),
                         ("Connection", _uri_text(q["uri"])), ("State", q["status"]),
                         ("Documents", str(jobs))]
            t.details = [(k, v) for k, v in t.details if v]
            t.ref["queue"] = q
            t.actions = ["properties", "troubleshoot", "see_printing", "prefs", "test_page", "remove"]
            if not q["default"]:
                t.actions.insert(2, "set_default")
            # a USB printer with this queue is this tile
            for u in list(usb):
                if _same_printer(u, q, self.found.get("printers", [])):
                    t.devpath = u.devpath
                    t.functions = u.functions
                    t.actions.append("devmgr")
                    self.tiles.remove(u)
                    usb.remove(u)
            self.add(t)
        for u in usb:
            u.status = "No print queue: use Add a printer to set it up"
            u.actions = _base_actions(u) + ["add_printer"]

    # -------------------------------------------------------------- Found on the network
    def _found(self):
        """Printers Avahi hears that have no queue yet. A USB printer announced by ipp-usb joins
        its USB tile (that tile can then be added with one click); one that already has a queue
        (by UUID, its name as a queue name, or the same host and resource) is not listed."""
        queues = [t.ref["queue"] for t in self.tiles if t.bus == "cups"]
        usb_free = [t for t in self.tiles if t.kind == "printer" and t.bus == "usb"]
        self.queued_ids = set()
        for p in self.found.get("printers", []):
            if any(_queue_is(q, p) for q in queues):
                self.queued_ids.add((p.get("uuid") or p["name"]).lower())
                continue
            if p["usb"]:
                u = next((u for u in usb_free if _usb_matches(u, p)), None)
                if u is not None:
                    u.ref["found"] = p
                    u.status = "Ready to add (driverless, over USB)"
                    u.actions = _base_actions(u) + ["add_found", "add_printer"]
                    usb_free.remove(u)
                    continue
            t = Tile("found:" + p["id"], p["name"], "printer_found", bus="network",
                     manufacturer="", model=p["model"])
            t.status = "Ready to add" if self.printing.get("service") == "on" else \
                "Ready to add (turns printing on)"
            t.details = [("Model", p["model"]), ("Location", p["location"]),
                         ("Connection", "USB (shared by ipp-usb)" if p["usb"] else
                          "Network (%s)" % (p["host"] or p["address"])),
                         ("Address", p["uri"]), ("Secure printing", "Yes" if p["secure"] else ""),
                         ("Colour", "Yes" if p.get("color") else ""), ("Printer's web page", p["adminurl"])]
            t.details = [(k, v) for k, v in t.details if v]
            t.ref["found"] = p
            t.actions = ["add_found", "properties"]
            self.add(t)

    # -------------------------------------------------------------- phones and cameras
    def _media(self):
        """GVfs volumes of phones and cameras: matched to their USB tile (by the USB device node,
        else the serial); one with no USB tile gets its own."""
        vols = list(self.media.get("devices", []))
        for t in [t for t in self.tiles if t.kind in ("phone", "camera") and t.bus == "usb"]:
            um = t.ref.get("usb_media", {})
            v = next((v for v in vols if um.get("devname") and v["unix_device"] == um["devname"]), None)
            if v is None and um.get("serial"):
                s = phones.norm_serial(um["serial"])
                v = next((v for v in vols if s and phones.norm_serial(v["serial"]) == s), None)
            if v is None:
                if self.media.get("ok"):
                    if um.get("afc_vendor"):
                        t.status = "Unlock the phone and tap Trust on it"
                    elif t.kind == "phone":
                        t.status = "Unlock your phone and choose File transfer in its USB settings"
                    else:
                        t.status = "Turn the camera on (picture transfer)"
                continue
            vols.remove(v)
            self._media_ready(t, v)
        for v in vols:
            t = Tile("media:" + v["uri"], v["name"], "camera" if v["kind"] == "gphoto2" else "phone",
                     bus="usb", manufacturer="")
            t.details = [("Connection", "USB")]
            t.actions = _base_actions(t)
            self._media_ready(t, v)
            self.add(t)

    def _media_ready(self, t, v):
        t.ref["media"] = v
        t.status = "Ready: import photos and videos, or open it"
        t.details.append(("Transfer", phones.KIND_TEXT.get(v["kind"], v["kind"])))
        t.details.append(("Address", v["mount_uri"] or v["uri"]))
        t.actions = [a for a in t.actions if a not in ("import_media", "open_device")]
        t.actions[:0] = ["import_media", "open_device"]


def _uri_text(uri):
    if not uri:
        return ""
    scheme = uri.split(":", 1)[0]
    host = re.sub(r"^[a-z]+://", "", uri).split("/", 1)[0]
    return {"usb": "USB", "ipp": "Network (%s)" % host, "ipps": "Network (%s)" % host,
            "dnssd": "Network (found automatically)", "socket": "Network (%s)" % host,
            "lpd": "Network (%s)" % host, "smb": "Shared printer (%s)" % host,
            "file": "File", "cups-pdf": "PDF file"}.get(scheme, scheme)


def _queue_is(q, p):
    """Does the CUPS queue `q` already print to the announced printer `p`?"""
    from urllib.parse import unquote
    uri = unquote(q.get("uri", "")).lower()
    if p["uuid"] and p["uuid"] in uri:
        return True
    if q["name"].lower() == cups.queue_name(p["name"]).lower():
        return True
    if uri.startswith("dnssd://") and uri[8:].startswith(p["name"].lower() + "."):
        return True
    hosts = {h for h in (p["host"].lower(), p["host"].lower().rsplit(".local", 1)[0], p["address"]) if h}
    m = re.match(r"^ipps?://([^/:]+)(?::(\d+))?/(.*)$", uri)
    if m and m.group(1) in hosts and m.group(3).strip("/") == p["rp"].lower():
        return not p["usb"] or (m.group(2) or "631") == str(p["port"])
    return False


def _usb_matches(usb_tile, p):
    """ipp-usb's announcement for this USB printer (by model name)."""
    want = usb_tile.ref.get("usb_printer", {})
    words = [w.lower() for w in (want.get("model") or "").split() if len(w) > 1]
    text = (p["model"] + " " + p["name"]).lower()
    return bool(words) and all(w in text for w in words)


def _same_printer(usb_tile, q, announced=()):
    """Is the queue `q` this USB printer? (a usb:// queue naming its model, or a queue on
    ipp-usb's localhost address that ipp-usb announces for this model)"""
    m = re.match(r"^ipps?://(?:localhost|127\.0\.0\.1|\[::1\]):(\d+)/", q["uri"])
    if m:
        return any(p["usb"] and str(p["port"]) == m.group(1) and _usb_matches(usb_tile, p) for p in announced)
    if not q["uri"].startswith("usb:"):
        return False
    from urllib.parse import unquote
    u = unquote(q["uri"]).lower()
    want = usb_tile.ref.get("usb_printer", {})
    model = (want.get("model") or "").lower()
    return bool(model) and model in u


# ------------------------------------------------------------------ the page
class Page:
    """One read of everything: tiles, Bluetooth / print service / disk service states."""

    def __init__(self, root=None, bt=None, disks=None, printing=None, found=None, media=None):
        b = Builder(root, bt, disks, printing, found, media)
        self.tiles = b.build()
        self.bt = b.bt
        self.disks = b.disks
        self.printing = b.printing
        self.found = b.found
        self.media = b.media
        self.queued_ids = getattr(b, "queued_ids", set())
        self.why = b.why
        self.by_id = {t.id: t for t in self.tiles}

    def section(self, key):
        return [t for t in self.tiles if t.section == key]

    def find(self, text):
        t = (text or "").strip()
        if t in self.by_id:
            return self.by_id[t]
        low = t.lower()
        for x in self.tiles:
            if x.name.lower() == low:
                return x
        for x in self.tiles:
            if low and low in x.name.lower():
                return x
        return None

    def counts(self):
        return {k: len(self.section(k)) for k, _l in SECTIONS}

    def as_json(self):
        bt = {k: self.bt.get(k) for k in ("state", "text", "fake")}
        bt["adapters"] = [{"name": a["name"], "powered": a["powered"]} for a in self.bt.get("adapters", [])]
        return {"sections": [{"key": k, "title": l, "count": len(self.section(k))} for k, l in SECTIONS],
                "tiles": [t.as_json() for t in self.tiles],
                "bluetooth": bt,
                "print_service": {"state": self.printing.get("service"), "text": self.printing.get("text"),
                                  "enabled": self.printing.get("enabled"), "units": self.printing.get("units", {}),
                                  "default": self.printing.get("default"), "fake": self.printing.get("fake")},
                "zeroconf": {"ok": self.found.get("ok"), "why": self.found.get("why", ""),
                             "printers": len(self.found.get("printers", []))},
                "phones": {"ok": self.media.get("ok"), "why": self.media.get("why", ""),
                           "devices": self.media.get("devices", [])},
                "disk_service": {"ok": self.disks.get("ok"), "why": self.disks.get("why", "")},
                "notes": self.why}

    def text(self):
        out = []
        for k, title in SECTIONS:
            ts = self.section(k)
            out.append("%s (%d)" % (title, len(ts)))
            for t in ts:
                flags = ("  [default]" if t.default else "") + ("  [!]" if t.problem else "")
                out.append("    %-40s %-18s %s%s" % (t.name, t.category, t.status, flags))
        out.append("")
        out.append("Bluetooth: %s" % self.bt.get("text"))
        out.append("Printing: %s" % self.printing.get("text"))
        if not self.found.get("ok"):
            out.append("Zero-config printers: %s" % self.found.get("why"))
        return "\n".join(out)
