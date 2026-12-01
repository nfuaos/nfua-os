#!/usr/bin/env python3
"""Test client: org.freedesktop.portal.FileChooser (the public API every toolkit uses) on the
session bus. argv: open|save|dir FOLDER JSON-OPTIONS. Prints one JSON line:
{"code": N, "uris": [...], "choices": [...], "current_filter": [...]} or {"closed": true}.
Options JSON: filters / current_filter / choices as nested lists, current_name, accept_label,
multiple, close_after_ms (the app closes its own request)."""
import json, os, sys, time
import dbus
from dbus.mainloop.glib import DBusGMainLoop
from gi.repository import GLib

mode, folder, extra = sys.argv[1], sys.argv[2], json.loads(sys.argv[3] if len(sys.argv) > 3 else "{}")
MARKS = os.environ.get("NFUA_FILEDIALOG_MARKS")
if MARKS:
    with open(MARKS, "a") as f:
        f.write(json.dumps({"ev": "ask", "who": "client", "mode": mode, "t": time.monotonic(), "pid": os.getpid()}) + "\n")
DBusGMainLoop(set_as_default=True)
bus = dbus.SessionBus()
loop = GLib.MainLoop()
token = "e2e%d" % os.getpid()
handle = "/org/freedesktop/portal/desktop/request/%s/%s" % (bus.get_unique_name()[1:].replace(".", "_"), token)


def flt(item):
    return dbus.Struct((item[0], dbus.Array([dbus.Struct((dbus.UInt32(k), p), signature="us") for k, p in item[1]],
                                            signature="(us)")), signature="sa(us)")


def plain(v):
    if isinstance(v, (dbus.Array, dbus.Struct, list, tuple)):
        return [plain(x) for x in v]
    if isinstance(v, (dbus.UInt32, dbus.Int32)):
        return int(v)
    return str(v)


def response(code, results):
    out = {"code": int(code)}
    out.update({str(k): plain(v) for k, v in results.items()})
    print(json.dumps(out), flush=True)
    loop.quit()


bus.add_signal_receiver(response, "Response", "org.freedesktop.portal.Request", path=handle)
fc = dbus.Interface(bus.get_object("org.freedesktop.portal.Desktop", "/org/freedesktop/portal/desktop"),
                    "org.freedesktop.portal.FileChooser")
opts = {"handle_token": token, "current_folder": dbus.ByteArray(folder.encode() + b"\0")}
if extra.get("filters"):
    opts["filters"] = dbus.Array([flt(f) for f in extra["filters"]], signature="(sa(us))")
if extra.get("current_filter"):
    opts["current_filter"] = flt(extra["current_filter"])
if extra.get("choices"):
    opts["choices"] = dbus.Array([dbus.Struct((c[0], c[1], dbus.Array([dbus.Struct(tuple(v), signature="ss") for v in c[2]],
                                                                      signature="(ss)"), c[3]), signature="ssa(ss)s")
                                  for c in extra["choices"]], signature="(ssa(ss)s)")
for k in ("current_name", "accept_label"):
    if extra.get(k):
        opts[k] = extra[k]
if extra.get("multiple"):
    opts["multiple"] = True
if mode == "dir":
    opts["directory"] = True
title = {"open": "Open", "save": "Save As", "dir": "Select Folder"}[mode]
h = (fc.SaveFile if mode == "save" else fc.OpenFile)("", title, dbus.Dictionary(opts, signature="sv"))
if extra.get("close_after_ms"):
    def close():
        dbus.Interface(bus.get_object("org.freedesktop.portal.Desktop", h), "org.freedesktop.portal.Request").Close()
        print(json.dumps({"closed": True}), flush=True)
        GLib.timeout_add(500, loop.quit)
        return False
    GLib.timeout_add(int(extra["close_after_ms"]), close)
GLib.timeout_add_seconds(30, lambda: (print(json.dumps({"timeout": True}), flush=True), loop.quit()))
loop.run()
