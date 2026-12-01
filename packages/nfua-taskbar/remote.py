"""The front end: `nfua-taskbar --status | --get | --set | --quit | --reload | ...` talk to the running
taskbar over the session bus and never start one. GTK is not loaded here (only GLib / Gio for
the bus), so the hook words answer fast and also where no screen is.

Exit codes of the hook words (the same in every shell app, nfua_common.cli): 0 done, 1 refused
(unknown key, value not allowed, broken config.json, the taskbar did not take it), 2 the command
line itself is wrong.
"""
import json
import os
import sys

import wire
from nfua_common import cli

WORDS = ("--quit", "--reload", "--restart", "--refresh", "--status", "--pin", "--unpin", "--winx",
         "--shutdown-dialog", "--get", "--set", "--mixer", "--keys", "--logo-state",
         "--logo-patterns", "--logo-check", "--logo-render", "--windows")
ME = "nfua-taskbar"


def _fail(code, text):
    print("%s: %s" % (ME, text), file=sys.stderr)
    return code


def file_settings():
    """The configuration as the files say (no taskbar needed): (Config, {key: value})."""
    import config
    import settings
    cfg = config.Config()
    return cfg, settings.everything(cfg.stored)


def _set_many(words, has, hook):
    """`--set K1=V1 K2=V2 ...`: all checked first (one bad value: nothing changes, exit 1), then
    applied together: by the running taskbar with one rebuild, else written to the file at once."""
    import settings
    from gi.repository import GLib
    pairs = {}
    for w in words:
        k, v = w.split("=", 1)
        if not k or k in pairs:
            return _fail(cli.USAGE, "usage: nfua-taskbar --set KEY=VALUE KEY=VALUE ...  (each key once)")
        pairs[k] = v
    cfg = file_settings()[0]
    try:
        if cfg.error:
            raise settings.Bad("config.json is broken, fix it first: %s" % cfg.error)
        values = {k: settings.check(k, v, cfg.stored) for k, v in pairs.items()}
    except settings.Bad as e:
        return _fail(cli.REFUSED, "%s (nothing was changed)" % e)
    if not has:
        try:
            for k, v in values.items():
                if v != settings.read(cfg.stored, k):
                    settings.store(cfg, k, v)
        except OSError as e:
            return _fail(cli.REFUSED, "cannot write the settings: %s" % e)
        return cli.OK
    r = hook("SetMany", GLib.Variant("(s)", (json.dumps(values),)), "(bs)")
    if r is None:
        return _fail(cli.REFUSED, "the running taskbar did not answer (a copy from before this hook needs: "
                                  "nfua-taskbar --restart; log: %s)" % wire.LOG)
    if not r[0]:
        return _fail(cli.REFUSED, r[1])
    return cli.OK


def main(argv):
    cmd = argv[1]
    arg = argv[2] if len(argv) > 2 else ""
    arg2 = argv[3] if len(argv) > 3 else None
    import settings
    # ---- the Start logo patterns (patterns.py, logorender.py): no taskbar needed
    if cmd == "--logo-patterns":
        import patterns
        data, err = patterns.read()
        print(json.dumps({"file": patterns.path(), "error": err, "patterns": patterns.listing(data or {})}
                         if arg != "--json" else patterns.listing(data or {}), ensure_ascii=False, indent=1))
        return cli.OK
    if cmd == "--logo-check":
        import patterns
        if not arg:
            return _fail(cli.USAGE, "usage: nfua-taskbar --logo-check FILE")
        data, err = patterns.read(arg)
        if err:
            sys.stderr.write(err + "\n")
            return 1
        print("ok: %d patterns, %d rules" % (len(data["patterns"]), len(data["rules"])))
        return cli.OK
    if cmd == "--logo-render":
        import logorender
        code, text = logorender.main(argv[2:])
        (sys.stderr if code else sys.stdout).write(text + "\n")
        return code
    if cmd == "--windows":                      # the open windows' programs (the configurator's picker)
        import gi
        gi.require_version("Wnck", "3.0")
        from gi.repository import Wnck
        import patterns
        scr = Wnck.Screen.get_default()
        if scr is None:
            return _fail(cli.REFUSED, "no display")
        scr.force_update()
        act = scr.get_active_window()
        out = []
        for w in scr.get_windows():
            if w.get_window_type() not in (Wnck.WindowType.NORMAL, Wnck.WindowType.DIALOG):
                continue
            pr = patterns.program_of(w.get_pid(), w.get_class_group_name(), w.get_class_instance_name(),
                                     act is not None and w.get_xid() == act.get_xid())
            out.append({"process": pr["process"], "exe": pr["exe"], "wm_class": pr["wm_class"], "instance": pr["instance"],
                        "title": w.get_name(), "pid": pr["pid"], "front": pr["front"]})
        print(json.dumps(out, ensure_ascii=False, indent=1))
        return cli.OK
    if cmd == "--keys":                         # every settable key: a Markdown table (no taskbar needed)
        if arg == "--json":                     # the same as JSON, for the Settings page
            print(json.dumps(settings.keys_json(), ensure_ascii=False, indent=1))
            return cli.OK
        print(settings.keys_table())
        return cli.OK
    if cmd == "--get":                          # the file is the truth: the taskbar saves every change at once
        if len(argv) != 3:
            return _fail(cli.USAGE, "usage: nfua-taskbar --get KEY")
        try:
            print(json.dumps(settings.read(file_settings()[0].stored, arg), ensure_ascii=False))
        except settings.Bad as e:
            return _fail(cli.REFUSED, e)
        return cli.OK

    from gi.repository import Gio, GLib
    bus, obj, hooks = wire.names(wire.APP_ID)
    try:
        conn = Gio.bus_get_sync(Gio.BusType.SESSION, None)

        def owned(name):
            return conn.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "NameHasOwner",
                                  GLib.Variant("(s)", (name,)), GLib.VariantType("(b)"), 0, 3000, None).unpack()[0]
        has = owned(bus)
    except GLib.Error:
        conn, has = None, False

    def action(name, param=None):
        conn.call_sync(bus, obj, "org.gtk.Actions", "Activate",
                       GLib.Variant("(sava{sv})", (name, [param] if param is not None else [], {})),
                       None, 0, 10000, None)

    def hook(method, args, reply):
        """The answer of the running taskbar, or None when it has no such hook (a copy started
        before the hooks came: it needs `nfua-taskbar --restart`) or does not answer."""
        try:
            return conn.call_sync(bus, obj, hooks, method, args,
                                  GLib.VariantType(reply), 0, 10000, None).unpack()
        except GLib.Error:
            return None

    if cmd == "--set" and len(argv) > 3 and all("=" in a for a in argv[2:]):
        return _set_many(argv[2:], has, hook)
    if cmd == "--set":
        key, text = (arg.split("=", 1) + [None])[:2] if arg2 is None else (arg, arg2)
        if text is None or len(argv) > 4:
            return _fail(cli.USAGE, "usage: nfua-taskbar --set KEY VALUE   (or KEY=VALUE)")
        cfg = file_settings()[0]
        try:
            if cfg.error:
                raise settings.Bad("config.json is broken, fix it first: %s" % cfg.error)
            value = settings.check(key, text, cfg.stored)
        except settings.Bad as e:
            return _fail(cli.REFUSED, e)
        if not has:                             # nobody to tell: write the file ourselves
            try:
                if value != settings.read(cfg.stored, key):
                    settings.store(cfg, key, value)
            except OSError as e:
                return _fail(cli.REFUSED, "cannot write the settings: %s" % e)
            return cli.OK
        r = hook("Set", GLib.Variant("(ss)", (key, json.dumps(value))), "(bs)")
        if r is None:
            return _fail(cli.REFUSED, "%s: the running taskbar did not answer (a copy from before this hook "
                                      "needs: nfua-taskbar --restart; log: %s)" % (key, wire.LOG))
        if not r[0]:
            return _fail(cli.REFUSED, r[1])
        return cli.OK
    if cmd == "--logo-state":
        argv4 = argv[4] if len(argv) > 4 else "0"
        if not arg or arg2 not in ("on", "off") or len(argv) > 5 or not argv4.isdigit():
            return _fail(cli.USAGE, "usage: nfua-taskbar --logo-state NAME on|off [SECONDS]")
        if not has:
            return _fail(cli.REFUSED, "not running")
        r = hook("LogoState", GLib.Variant("(ssu)", (arg, arg2, int(argv4))), "(bs)")
        if r is None:
            return _fail(cli.REFUSED, "the running taskbar did not answer (a copy from before this hook "
                                      "needs: nfua-taskbar --restart)")
        if not r[0]:
            return _fail(cli.REFUSED, r[1])
        return cli.OK
    if cmd == "--status":
        text = hook("Status", None, "(s)") if has else None
        if text is not None:
            sys.stdout.write(text[0] + "\n")
            return cli.OK
        import look
        cfg, values = file_settings()
        st = {"running": False, "pid": 0, "config_error": cfg.error, "settings": values}
        if has:                                 # it holds the name but gave no status
            try:
                pid = conn.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus",
                                     "GetConnectionUnixProcessID", GLib.Variant("(s)", (bus,)),
                                     GLib.VariantType("(u)"), 0, 3000, None).unpack()[0]
            except GLib.Error:
                pid = 0
            st = {"running": True, "pid": pid, "answering": False,
                  "note": "running but did not answer the status hook (a copy from before it needs: nfua-taskbar --restart)",
                  "config_error": cfg.error, "settings": values}
        st.update(look.status_fields())
        print(json.dumps(st, indent=1, ensure_ascii=False))
        print("nfua-taskbar %s" % ("did not answer" if has else "is not running"), file=sys.stderr)
        return cli.OK

    if cmd == "--shutdown-dialog" and arg:
        import power
        ids = power.all_ids(file_settings()[0])
        if arg not in ids:
            return _fail(cli.USAGE, "--shutdown-dialog takes one of: %s" % ", ".join(ids))
    if not has and cmd == "--shutdown-dialog":
        import power
        return power.standalone(arg or None)
    if not has and cmd == "--mixer":
        import mixer
        return mixer.standalone()
    if not has:
        print("nfua-taskbar is not running")
        return 1
    if cmd == "--shutdown-dialog" and arg:
        action("shutdown-dialog-at", GLib.Variant("s", arg))
    elif cmd in ("--refresh", "--pin", "--unpin"):
        if cmd != "--refresh" and os.path.exists(arg):
            arg = os.path.abspath(arg)
        action(cmd[2:], GLib.Variant("s", arg))
    else:
        try:
            action(cmd[2:])
        except GLib.Error:
            if cmd != "--quit":            # quitting can cut the reply short
                raise
    return 0
