"""Troubleshoot: read-only checks of one tile, each with a plain answer. Nothing is changed;
an answer says what the user can do (and which button does it).

    checks(tile, page) -> [{"check", "ok", "answer"}]"""


def _c(check, ok, good, bad):
    return {"check": check, "ok": bool(ok), "answer": good if ok else bad}


def checks(t, page):
    out = []
    if t.bus == "cups":
        q = t.ref["queue"]
        svc = page.printing.get("service") if page else "on"
        out.append(_c("Print service", svc == "on", "The print service is running.",
                      "Printing is off: use 'Turn on printing' in the Printers group."))
        out.append(_c("Printer paused", q["state"] != 5, "The printer is not paused.",
                      "The printer is paused: open See what's printing and clear Printer > Pause Printing."))
        out.append(_c("Accepting documents", q["accepting"], "The printer takes new documents.",
                      "The printer refuses new documents; remove it and add it again if this stays."))
        held = [j for j in q["jobs"] if j["held"]]
        out.append(_c("Paused documents", not held, "No document is paused.",
                      "%d document(s) are paused: open See what's printing, select them and choose Resume." % len(held)))
        offline = "offline-report" in q["reasons"] or "offline" in q["reasons"]
        out.append(_c("Printer reachable", not offline, "The printer answers.",
                      "The printer does not answer: check that it is on and connected (%s)." % q["uri"]))
        if q["reasons"] and not offline:
            out.append(_c("Printer messages", False, "", "The printer reports: %s." % ", ".join(q["reasons"])))
        return out
    if t.bus == "bluetooth":
        bt = page.bt if page else {}
        on = bt.get("state") == "on"
        out.append(_c("Bluetooth", on, "Bluetooth is on.", "%s." % (bt.get("text") or "Bluetooth is not available")))
        d = t.ref["bt"]
        out.append(_c("Connected", d["connected"], "The device is connected.",
                      "The device is not connected: turn it on and bring it close, then choose Connect."))
        out.append(_c("Blocked", not d["blocked"], "The device is not blocked.",
                      "The device is blocked: remove it and add it again with Add a device."))
        if d.get("battery") is not None:
            out.append(_c("Battery", d["battery"] > 15, "The battery is at %d %%." % d["battery"],
                          "The battery is low (%d %%): charge the device." % d["battery"]))
        return out
    # wired devices and this computer
    out.append(_c("Driver", not t.problem, "Every function of the device has a working driver.",
                  "%s Device Manager shows which function and offers its properties." % (t.problem or "")))
    if t.kind == "storage":
        drv = t.ref.get("drive")
        out.append(_c("Disk service", drv is not None, "The disk service knows this drive.",
                      "The disk service does not know this drive (%s)." % t.ref.get("eject_why", "")))
        if drv is not None:
            out.append(_c("Opened", True, "Opened at %s." % ", ".join(drv["mounts"]) if drv["mounts"]
                          else "No file system on it is opened; it can be unplugged.", ""))
    if t.kind in ("printer",) and t.bus == "usb":
        out.append(_c("Print queue", False, "", "This printer has no print queue yet: use Add a printer."))
    if t.kind == "computer" and page is not None:
        out.append(_c("Print service", page.printing.get("service") == "on", "The print service is running.",
                      page.printing.get("text", "") + "."))
        out.append(_c("Bluetooth", page.bt.get("state") in ("on", "no-adapter"),
                      page.bt.get("text", "") + ".", page.bt.get("text", "") + "."))
    return out
