"""Every change the page can make, in ONE place: what it does (`plan`, the dry run behind
`--plan` and the confirmation texts) and doing it (`perform`, only after the user's click;
the window runs it in a worker thread because polkit's password dialog may wait).

Each change goes to its owner: BlueZ (pair, connect, remove), udisks2 (eject), CUPS commands
(printers and documents), systemd (turn printing on / off). gate.check runs in each module.
Opening a phone (Explorer) or importing from it (the import app) only starts that program."""

import os

from nfua_devices import bluez, cups, gate, notify, sysbus, udisks

LABELS = {
    "eject": "Eject", "remove": "Remove device", "set-default": "Set as default printer",
    "delete-printer": "Remove device", "add-printer": "Add a printer", "cancel-job": "Cancel",
    "start-print-service": "Turn on printing", "printing-on": "Turn on printing",
    "printing-off": "Turn off printing", "add-found": "Add", "test-page": "Print a test page",
    "import": "Import photos and videos", "open-device": "Open", "pair": "Add a device",
    "connect": "Connect", "disconnect": "Disconnect",
}


def _fake_for(action):
    if action in ("eject", "pair", "connect", "disconnect", "start-print-service", "printing-on", "printing-off"):
        return sysbus.fake()
    if action in ("remove",):
        return None
    return cups.fake()


def plan(action, tile=None, extra="", page=None):
    """{"action", "tile", "possible", "why", "steps", "gate", "confirm"}: never changes anything."""
    res = {"action": action, "tile": tile.id if tile else None, "possible": False, "why": "",
           "steps": [], "confirm": None}
    steps = res["steps"]
    if action == "eject":
        if tile is None or tile.kind != "storage":
            res["why"] = "Eject works on USB storage only"
        elif "drive" not in tile.ref:
            res["why"] = tile.ref.get("eject_why") or "the disk service does not know this drive"
        else:
            steps += ["udisks2 " + s for s in udisks.plan(tile.ref["drive"])]
            res["possible"] = True
        res["gate"] = gate.check(sysbus.fake())
    elif action in ("remove", "delete-printer"):
        if tile is None:
            res["why"] = "no such device"
        elif tile.bus == "bluetooth":
            d = tile.ref["bt"]
            steps.append(bluez.plan("remove", d))
            res["confirm"] = "Are you sure you want to remove this device? To use %s again, add it again " \
                             "with Add a device." % tile.name
            res["possible"] = True
            res["gate"] = gate.check(sysbus.fake())
        elif tile.bus == "cups":
            q = tile.ref["queue"]
            steps.append(" ".join(cups.plan("delete-printer", name=q["name"])))
            n = len(q["jobs"])
            res["confirm"] = "Are you sure you want to remove the printer %s?%s" % (
                tile.name, " Its %d waiting document%s will not be printed." % (n, "" if n == 1 else "s") if n else "")
            res["possible"] = True
            res["gate"] = gate.check(cups.fake())
        else:
            res["why"] = "Only Bluetooth devices and printers can be removed here; a plugged-in device " \
                         "goes away when it is unplugged"
            res["gate"] = gate.check(False)
    elif action == "set-default":
        if tile is None or tile.bus != "cups":
            res["why"] = "only a printer can be the default printer"
        else:
            steps.append(" ".join(cups.plan("set-default", name=tile.ref["queue"]["name"])))
            res["possible"] = not tile.default
            res["why"] = "it is the default printer already" if tile.default else ""
        res["gate"] = gate.check(cups.fake())
    elif action in ("connect", "disconnect"):
        if tile is None or tile.bus != "bluetooth":
            res["why"] = "only a Bluetooth device can be connected here"
        else:
            steps.append("org.bluez %s Device1.%s()" % (tile.ref["bt"]["path"], action.capitalize()))
            res["possible"] = True
        res["gate"] = gate.check(sysbus.fake())
    elif action in ("start-print-service", "printing-on", "printing-off"):
        on = action != "printing-off"
        st = page.printing.get("service") if page else cups.service_state()[0]
        steps += cups.plan_printing(on)
        if on:
            res["possible"] = st == "off"
            res["why"] = "" if st == "off" else "printing is on already" if st == "on" else \
                cups.SERVICE_TEXT.get(st, st)
        else:
            res["possible"] = st == "on"
            res["why"] = "" if st == "on" else "printing is off already" if st == "off" else \
                cups.SERVICE_TEXT.get(st, st)
            n = sum(len(q["jobs"]) for q in (page.printing.get("printers", []) if page else []))
            res["confirm"] = "Turn off printing? Your printers stay set up%s; nothing can print until " \
                             "printing is turned on again." % (
                                 "; %d waiting document%s will print then" % (n, "" if n == 1 else "s") if n else "")
        res["gate"] = gate.check(sysbus.fake())
    elif action == "add-found":
        p = tile.ref.get("found") if tile is not None else None
        if p is None:
            res["why"] = "only a printer found on the network (or by ipp-usb) is added this way"
        else:
            st = page.printing.get("service") if page else cups.service_state()[0]
            if st != "on":
                steps += cups.plan_printing(True)
            steps.append(" ".join(cups.plan("add-printer", name=cups.queue_name(p["name"]), uri=p["uri"])))
            if page is not None and not page.printing.get("default"):
                steps.append(" ".join(cups.plan("set-default", name=cups.queue_name(p["name"]))))
            res["possible"] = st in ("on", "off")
            res["why"] = "" if res["possible"] else cups.SERVICE_TEXT.get(st, st)
        res["gate"] = gate.check(cups.fake()) or (None if (page and page.printing.get("service") == "on")
                                                  else gate.check(sysbus.fake()))
    elif action == "test-page":
        if tile is None or tile.bus != "cups":
            res["why"] = "only a printer prints a test page"
        else:
            steps.append(" ".join(cups.plan("test-page", name=tile.ref["queue"]["name"])))
            res["possible"] = True
        res["gate"] = gate.check(cups.fake())
    elif action in ("import", "open-device"):
        v = tile.ref.get("media") if tile is not None else None
        argv = media_command(action, v["uri"] if v else "")
        if v is None:
            res["why"] = (tile.status if tile is not None and tile.kind in ("phone", "camera") else
                          "only a phone or camera can be opened or imported from")
        elif argv is None:
            res["why"] = "%s is not installed" % ("the import app (nfua-import)" if action == "import"
                                                  else "the Explorer")
        else:
            steps.append(" ".join(argv))
            res["possible"] = True
        res["gate"] = None          # starting a program changes nothing
    elif action == "add-printer":
        uri = extra
        if not uri or "://" not in uri and not uri.startswith(("usb:", "dnssd:")):
            res["why"] = "give the printer's address (ipp://..., dnssd://... or usb://...)"
        else:
            name = cups.queue_name(uri.split("/")[-1].split("?")[0] or "Printer")
            steps.append(" ".join(cups.plan("add-printer", name=name, uri=uri)))
            res["possible"] = True
        res["gate"] = gate.check(cups.fake())
    elif action == "cancel-job":
        steps.append(" ".join(cups.plan("cancel-job", job=extra or "?")))
        res["possible"] = bool(extra)
        res["gate"] = gate.check(cups.fake())
    elif action == "pair":
        st = page.bt if page else bluez.state()
        if st.get("state") != "on":
            res["why"] = st.get("text") or "Bluetooth is not available"
        else:
            steps.append("org.bluez Adapter1.StartDiscovery(), then Device1.Pair() + Trusted + Connect()")
            res["possible"] = True
        res["gate"] = gate.check(sysbus.fake())
    else:
        res["why"] = "unknown action"
        res["gate"] = None
    if res.get("gate"):
        res["possible"] = False
        res["why"] = res["why"] or res["gate"]
    return res


IMPORT_APP = "nfua-import"
EXPLORER_APP = "nfua-explorer"


def media_command(action, uri):
    """argv that imports from / opens a phone or camera at its GVfs address, or None when the
    program is not installed. Tests: $NFUA_DEVICES_IMPORT_CMD / $NFUA_DEVICES_EXPLORER_CMD."""
    from nfua_common import apps
    var, app, args = (("NFUA_DEVICES_IMPORT_CMD", IMPORT_APP, ["--device", uri]) if action == "import"
                      else ("NFUA_DEVICES_EXPLORER_CMD", EXPLORER_APP, [uri]))
    given = os.environ.get(var)
    if given is not None:
        return [given] + args if given and os.access(given, os.X_OK) else None
    return apps.run_args(app, *args)


class Refused(Exception):
    pass


def perform(action, tile=None, **kw):
    """Do it (the user clicked and confirmed). Raises Refused / sysbus.BusError / cups.Failed
    with a message the window shows; returns a short text on success."""
    try:
        if action == "eject":
            udisks.eject(tile.ref["drive"])
            return "It is now safe to remove %s." % tile.name
        if action in ("remove", "delete-printer"):
            if tile.bus == "bluetooth":
                d = tile.ref["bt"]
                bluez.remove(d["adapter"], d["path"])
            else:
                cups.delete_printer(tile.ref["queue"]["name"])
            return "%s was removed." % tile.name
        if action == "set-default":
            cups.set_default(tile.ref["queue"]["name"])
            return "%s is now the default printer." % tile.name
        if action == "connect":
            bluez.connect(tile.ref["bt"]["path"])
            return "%s is connected." % tile.name
        if action == "disconnect":
            bluez.disconnect(tile.ref["bt"]["path"])
            return "%s is disconnected." % tile.name
        if action in ("start-print-service", "printing-on"):
            cups.printing_on()
            return "Printing is on."
        if action == "printing-off":
            cups.printing_off()
            return "Printing is off."
        if action == "add-found":
            return add_found(tile, kw.get("page"))
        if action == "test-page":
            cups.test_page(tile.ref["queue"]["name"])
            return "A test page was sent to %s." % tile.name
        if action == "add-printer":
            if cups.service_state()[0] != "on":
                cups.printing_on()
            cups.add_printer(kw["name"], kw["uri"])
            return "%s was added." % kw["name"]
        if action == "pair":
            bluez.pair(kw["device"])
            return "The device is ready to go."
        if action in ("cancel-job", "hold-job", "release-job", "restart-job", "cancel-all",
                      "pause-printer", "resume-printer", "set-option"):
            cups.do(action, **kw)
            return ""
        if action == "power-on":
            bluez.power_on(kw["adapter"])
            return "Bluetooth is on."
        if action == "search":
            bluez.start_search(kw["adapter"])
            return ""
    except (bluez.Refused, udisks.Refused, cups.Refused) as e:
        raise Refused(str(e))
    raise ValueError("unknown action %r" % action)


def add_found(tile, page=None):
    """One click: printing on (when off), a driverless queue for the found printer, and it
    becomes the default printer when there is none yet."""
    p = tile.ref["found"]
    name = cups.queue_name(p["name"])
    if cups.service_state()[0] != "on":
        cups.printing_on()
    cups.add_printer(name, p["uri"], p["name"])
    default = cups.run("lpstat", "-d")[1]
    if "no system default" in default:
        try:
            cups.set_default(name)
        except (cups.Failed, cups.Refused):
            pass
    notify.first_time([p])          # it is set up now: no "Printer ready" toast for it later
    return "%s was added and is ready to print." % p["name"]
