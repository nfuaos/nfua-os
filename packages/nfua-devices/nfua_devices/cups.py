"""Printing through CUPS' own commands (pycups is not used): reads with lpstat / lpoptions / lpq,
changes with lpadmin / lpoptions / cancel / lp / cupsenable / cupsdisable, and printing itself
(on / off) through systemd's D-Bus API: "Turn on printing" enables and starts cups.socket,
cups.path and cups-browsed.service (EnableUnitFiles + StartUnit; polkit asks for the password),
"Turn off printing" stops and disables them and cups.service.

Stand-in (tests): $NFUA_DEVICES_CUPS_BIN = a folder with stand-in commands of the same names;
inside a test harness without it nothing is run (the print service reads as "unreadable").

    state() {"service": "on" | "off" | "missing" | "unreadable", "text", "default",
             "printers": [{name, info, location, model, uri, state, reasons, accepting, jobs...}]}
"""

import os
import re
import shlex
import shutil
import subprocess
import threading

from nfua_devices import gate, sysbus

ENV = "NFUA_DEVICES_CUPS_BIN"
UNIT = "cups.service"
# printing on = these units enabled and started (socket activation starts cupsd on demand,
# cups-browsed pulls cups.service in and keeps network printers listed)
ON_UNITS = ("cups.socket", "cups.path", "cups-browsed.service")
ALL_UNITS = ("cups-browsed.service", "cups.path", "cups.socket", "cups.service")   # stop order
TEST_PAGE = "/usr/share/cups/data/testprint"
SERVICE_TEXT = {
    "on": "Printing is on",
    "off": "Printing is off",
    "missing": "The print service (CUPS) is not installed",
    "unreadable": "The print service cannot be read",
}
STATE_TEXT = {3: "Ready", 4: "Printing", 5: "Paused"}
# printers the page never shows as their own queue (none today: CUPS has no built-in virtual
# printers; a "Print to PDF" queue shows only when CUPS really has one)


def bin_dir():
    return os.environ.get(ENV) or None


def fake():
    return bin_dir() is not None


class Unavailable(Exception):
    pass


def cmd(name):
    d = bin_dir()
    if d:
        p = os.path.join(d, name)
        if not os.access(p, os.X_OK):
            raise Unavailable("no stand-in %s" % name)
        return p
    if gate.in_harness():
        raise Unavailable("inside a test harness the real print commands are never run")
    p = shutil.which(name) or (("/usr/sbin/" + name) if os.access("/usr/sbin/" + name, os.X_OK) else None)
    if not p:
        raise Unavailable("%s is not installed" % name)
    return p


def run(name, *args, timeout=10):
    """(exit code, output) of one print command, in the C locale (fixed wording and dates)."""
    env = dict(os.environ, LC_ALL="C", LANG="C")
    try:
        r = subprocess.run([cmd(name)] + list(args), capture_output=True, text=True, timeout=timeout, env=env)
    except subprocess.TimeoutExpired:
        return 124, "%s did not answer in %d s" % (name, timeout)
    except OSError as e:
        return 127, str(e)
    return r.returncode, (r.stdout + ("\n" + r.stderr if r.stderr.strip() else "")).strip()


def parse_options(text):
    """`lpoptions -p NAME` (one line of key=value, values quoted with ') -> dict."""
    out = {}
    try:
        parts = shlex.split(text)
    except ValueError:
        parts = text.split()
    for p in parts:
        k, eq, v = p.partition("=")
        out[k] = v if eq else ""
    return out


def parse_jobs(text):
    """`lpstat -l -o` -> [{id, queue, number, user, size, date, held}]."""
    jobs = []
    for line in text.splitlines():
        m = re.match(r"^(\S+)-(\d+)\s+(\S+)\s+(\d+)\s+(.*\S)\s*$", line)
        if m:
            jobs.append({"id": "%s-%s" % (m.group(1), m.group(2)), "queue": m.group(1),
                         "number": int(m.group(2)), "user": m.group(3), "size": int(m.group(4)),
                         "date": m.group(5), "held": False, "alerts": ""})
        elif jobs and line.strip().startswith("Alerts:"):
            a = line.split(":", 1)[1].strip()
            jobs[-1]["alerts"] = a
            jobs[-1]["held"] = "job-hold-until-specified" in a or "job-held" in a
    return jobs


def parse_lpq(text):
    """`lpq -P NAME` -> {job number: {"rank", "title"}}."""
    out = {}
    for line in text.splitlines():
        m = re.match(r"^(\S+)\s+(\S+)\s+(\d+)\s+(.*?)\s+(\d+) bytes\s*$", line)
        if m:
            out[int(m.group(3))] = {"rank": m.group(1), "title": m.group(4).strip()}
    return out


def service_state():
    try:
        rc, out = run("lpstat", "-r", timeout=5)
    except Unavailable as e:
        return ("missing" if "not installed" in str(e) else "unreadable"), str(e)
    if "scheduler is running" in out:
        return "on", ""
    if "not running" in out:
        return "off", ""
    return "unreadable", out


def state():
    out = {"service": "unreadable", "printers": [], "default": None, "fake": fake()}
    out["service"], why = service_state()
    if why:
        out["why"] = why
    out["text"] = SERVICE_TEXT[out["service"]]
    out["units"] = units()
    out["enabled"] = printing_enabled(out["units"])
    if out["service"] != "on":
        return out
    rc, text = run("lpstat", "-d")
    m = re.search(r"destination:\s*(\S+)", text)
    out["default"] = m.group(1) if m else None
    rc, text = run("lpstat", "-e")
    names = [l.strip() for l in text.splitlines() if l.strip()] if rc == 0 else []
    rc, jtext = run("lpstat", "-l", "-o")
    jobs = parse_jobs(jtext) if rc == 0 else []
    for name in names:
        rc, t = run("lpoptions", "-p", name)
        o = parse_options(t) if rc == 0 else {}
        try:
            st = int(o.get("printer-state", "3"))
        except ValueError:
            st = 3
        reasons = [r for r in o.get("printer-state-reasons", "none").split(",") if r and r != "none"]
        mine = [j for j in jobs if j["queue"] == name]
        if mine:
            rc, q = run("lpq", "-P", name)
            ranks = parse_lpq(q) if rc == 0 else {}
            for j in mine:
                r = ranks.get(j["number"], {})
                j["title"] = r.get("title", "")
                j["printing"] = r.get("rank") == "active"
        status = STATE_TEXT.get(st, "Ready")
        if "offline-report" in reasons or "offline" in reasons:
            status = "Offline"
        out["printers"].append({
            "name": name, "info": o.get("printer-info") or name, "location": o.get("printer-location", ""),
            "model": o.get("printer-make-and-model", ""), "uri": o.get("device-uri", ""),
            "state": st, "status": status, "reasons": reasons,
            "accepting": o.get("printer-is-accepting-jobs", "true") == "true",
            "shared": o.get("printer-is-shared", "false") == "true",
            "default": name == out["default"], "jobs": mine, "pdf": is_pdf(name, o)})
    return out


def is_pdf(name, o):
    """A queue that writes PDF files (cups-pdf, a file: device or a 'PDF' model)."""
    uri = o.get("device-uri", "")
    return uri.startswith("cups-pdf:") or "pdf" in o.get("printer-make-and-model", "").lower() and \
        not uri.startswith(("ipp", "usb", "socket", "lpd", "dnssd", "smb", "http"))


def options(name):
    """`lpoptions -p NAME -l` -> [{"key", "label", "choices", "current"}] (the driver's options)."""
    rc, text = run("lpoptions", "-p", name, "-l")
    out = []
    if rc != 0:
        return out
    for line in text.splitlines():
        m = re.match(r"^([^/:\s]+)(?:/([^:]*))?:\s*(.*)$", line)
        if not m:
            continue
        choices, cur = [], None
        for c in m.group(3).split():
            if c.startswith("*"):
                c = c[1:]
                cur = c
            choices.append(c)
        out.append({"key": m.group(1), "label": (m.group(2) or m.group(1)).strip(), "choices": choices,
                    "current": cur})
    return out


def discover(timeout=12):
    """Printers the print service finds on the network and on USB: [{"uri", "info", "scheme"}]."""
    rc, text = run("lpinfo", "-l", "--include-schemes", "dnssd,ipp,ipps,usb,driverless", "-v",
                   timeout=timeout + 3)
    out, cur = [], None
    for line in text.splitlines():
        m = re.match(r"^Device:\s*uri\s*=\s*(\S+)", line)
        if m:
            cur = {"uri": m.group(1), "info": "", "make": "", "scheme": m.group(1).split(":", 1)[0],
                   "class": ""}
            out.append(cur)
            continue
        m = re.match(r"^\s+(\w[\w-]*)\s*=\s*(.*)$", line)
        if m and cur is not None:
            k, v = m.group(1), m.group(2).strip()
            if k == "info":
                cur["info"] = v
            elif k == "make-and-model":
                cur["make"] = v
            elif k == "class":
                cur["class"] = v
    return [d for d in out if "://" in d["uri"]]


def queue_name(text):
    """A CUPS queue name from a printer's name: letters, digits, _ and -; at most 127."""
    n = re.sub(r"[^A-Za-z0-9_-]+", "_", text.strip()).strip("_")
    return (n or "Printer")[:127]


# ------------------------------------------------------------------ changes (the user's click)
class Refused(Exception):
    pass


class Failed(Exception):
    pass


# lpoptions rewrites the user's whole ~/.cups/lpoptions file (read, change, write back): two at once lose
# one change, so this program runs one lpoptions change at a time (the window runs changes in workers)
LPOPTIONS_LOCK = threading.Lock()


def _change(name, *args, timeout=60):
    why = gate.check(fake())
    if why:
        raise Refused(why)
    if name == "lpoptions":
        with LPOPTIONS_LOCK:
            rc, out = run(name, *args, timeout=timeout)
    else:
        rc, out = run(name, *args, timeout=timeout)
    if rc != 0:
        raise Failed(out or "%s ended with code %d" % (name, rc))
    return out


def plan(action, **kw):
    """The command line an action would run (the --plan dry run and the warnings show it)."""
    p = {"set-default": ["lpoptions", "-d", kw.get("name", "")],
         "delete-printer": ["lpadmin", "-x", kw.get("name", "")],
         "add-printer": ["lpadmin", "-p", kw.get("name", ""), "-E", "-v", kw.get("uri", ""), "-m", "everywhere"] +
                        (["-D", kw["info"]] if kw.get("info") else []),
         "cancel-job": ["cancel", kw.get("job", "")],
         "cancel-all": ["cancel", "-a", kw.get("name", "")],
         "hold-job": ["lp", "-i", kw.get("job", ""), "-H", "hold"],
         "release-job": ["lp", "-i", kw.get("job", ""), "-H", "resume"],
         "restart-job": ["lp", "-i", kw.get("job", ""), "-H", "restart"],
         "pause-printer": ["cupsdisable", kw.get("name", "")],
         "resume-printer": ["cupsenable", kw.get("name", "")],
         "set-option": ["lpoptions", "-p", kw.get("name", "")] +       # every changed option in ONE call
                       [a for o in (kw.get("options") or [kw.get("option", "")]) for a in ("-o", o)],
         "test-page": ["lp", "-d", kw.get("name", ""), "-t", "Test Page", TEST_PAGE]}
    return p.get(action)


def do(action, **kw):
    if action in ("start-service", "printing-on"):
        return printing_on()
    if action == "printing-off":
        return printing_off()
    argv = plan(action, **kw)
    if argv is None:
        raise ValueError("unknown printing action %r" % action)
    return _change(argv[0], *argv[1:])


def set_default(name):
    return do("set-default", name=name)


def delete_printer(name):
    return do("delete-printer", name=name)


def add_printer(name, uri, info=""):
    """A driverless queue; `info` is the name people see (the queue name is made from `name`)."""
    return do("add-printer", name=queue_name(name), uri=uri, info=info or name)


SD = ("org.freedesktop.systemd1", "/org/freedesktop/systemd1", "org.freedesktop.systemd1.Manager")


def units():
    """{unit: {"file": "enabled" | "disabled" | ..., "active": "active" | "inactive" | ...}} from
    systemd's D-Bus API (read-only), or {} when systemd cannot be read."""
    out = {}
    try:
        for u in ALL_UNITS:
            try:
                f = sysbus.call(*SD, "GetUnitFileState", (u,), "(s)", "(s)")[0]
            except sysbus.BusError:
                f = "missing"
            try:
                path = sysbus.call(*SD, "LoadUnit", (u,), "(s)", "(o)")[0]
                a = sysbus.get_property(SD[0], path, "org.freedesktop.systemd1.Unit", "ActiveState")
            except sysbus.BusError:
                a = "unknown"
            out[u] = {"file": f, "active": a}
    except sysbus.BusRefused:
        return {}
    return out


def printing_enabled(u):
    """True / False from units(); None when systemd could not be read."""
    if not u:
        return None
    return any(u.get(n, {}).get("file") in ("enabled", "static", "enabled-runtime") for n in ON_UNITS) or \
        any(u.get(n, {}).get("active") in ("active", "activating") for n in ("cups.socket", "cups.service"))


def plan_printing(on):
    """The systemd calls "Turn on / off printing" makes (the --plan dry run shows them)."""
    if on:
        return ["systemd EnableUnitFiles(%s)" % ", ".join(ON_UNITS)] + \
            ["systemd StartUnit(%s, replace)" % u for u in ON_UNITS]
    return ["systemd StopUnit(%s, replace)" % u for u in ALL_UNITS] + \
        ["systemd DisableUnitFiles(%s)" % ", ".join(ALL_UNITS)]


def _sd_change(method, args, sig, reply):
    why = gate.check(sysbus.fake())
    if why:
        raise Refused(why)
    return sysbus.call(*SD, method, args, sig, reply, auth=True)


def printing_on(wait=20.0):
    """Turn on printing: enable + start the units (polkit asks), then wait until the print
    service answers (socket activation) so a printer can be added right after."""
    _sd_change("EnableUnitFiles", (list(ON_UNITS), False, False), "(asbb)", "(ba(sss))")
    for u in ON_UNITS:
        _sd_change("StartUnit", (u, "replace"), "(ss)", "(o)")
    import time
    end = time.monotonic() + wait
    while time.monotonic() < end:
        if service_state()[0] == "on":
            return True
        time.sleep(0.3)
    raise Failed("Printing was turned on, but the print service does not answer yet. Try again in a moment.")


def printing_off():
    """Turn off printing: stop and disable every CUPS unit (documents waiting stay in the spool)."""
    for u in ALL_UNITS:
        try:
            _sd_change("StopUnit", (u, "replace"), "(ss)", "(o)")
        except sysbus.BusError as e:
            if "NoSuchUnit" not in e.name and "not loaded" not in str(e):
                raise
    _sd_change("DisableUnitFiles", (list(ALL_UNITS), False), "(asb)", "(a(sss))")
    return True


def start_service():
    """The old "Start the print service": now the same as Turn on printing."""
    return printing_on()


def test_page(name):
    """Print the print service's own test page on queue `name`."""
    return do("test-page", name=name)
